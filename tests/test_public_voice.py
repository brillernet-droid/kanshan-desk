import unittest,tempfile,sys,time,io,wave,threading,json,sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.public_voice import PublicRuntime,PublicLedger,ServiceError
from public_server import create_app
from fastapi.testclient import TestClient
class Fake:
    key='test-only';calls=0
    def with_guard(self,g,f):g();return f()
    def llm(self,pid,prompt,payload,*a,**kw):
        self.calls+=1
        if 'conversation' in payload and 'format' not in payload:
            text=payload['conversation'][-1]['text']
            if '需要追问' in text:return {'action':'ask','reply':'给谁看？'}
            return {'action':'execute','reply':'我来整理。','title':'活动方案','goal':'整理活动方案','requirements':['清楚'],'format':'csv' if 'CSV' in text else 'docx'}
        return {'action':'deliver','summary':'整理好了','sections':[{'heading':'活动安排','paragraphs':['第一步准备材料。']}],'table':{'columns':['事项','人数'],'rows':[['=1+1',3]]}}
    def asr(self,pid,audio):return '整理活动方案'
    def synthesize(self,pid,text,voice):
        self.calls+=1;out=io.BytesIO()
        with wave.open(out,'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(bytes(3200))
        return out.getvalue()
class PublicTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.fake=Fake();self.rt=PublicRuntime(self.tmp.name,self.fake,self.fake);self.app=create_app(self.rt,'https://testserver');self.client=TestClient(self.app,base_url='https://testserver');self.client.get('/api/state');self.client.post('/api/settings',json={'consent':True})
        self.pid=self.rt.visitor(self.client.cookies.get('kanshan_public'),'unused')[0]
    def tearDown(self):self.rt.pool.shutdown(wait=True);self.tmp.cleanup()
    def submit(self,text='整理活动方案',tid=None,rid='a'*32):return self.client.post('/api/turns',json={'text':text,'task_id':tid,'request_id':rid})
    def wait(self):
        for _ in range(200):
            s=self.client.get('/api/state').json()
            if s['tasks'] and s['tasks'][0]['status'] not in ('understanding','working'):return s
            time.sleep(.01)
        self.fail('timeout')
    def test_real_word_container(self):
        res=self.submit();self.assertEqual(res.status_code,200,res.text);s=self.wait();self.assertEqual(s['tasks'][0]['status'],'done',s)
        out=self.client.get('/api/tasks/'+res.json()['task_id']+'/download');self.assertEqual(out.status_code,200);self.assertTrue(out.content.startswith(b'PK'))
    def test_clarification_same_task(self):
        tid=self.submit('需要追问').json()['task_id'];s=self.wait();self.assertEqual(s['tasks'][0]['status'],'waiting')
        self.submit('给评委看',tid,'b'*32);s=self.wait();self.assertEqual(len(s['tasks']),1);self.assertEqual(len(s['tasks'][0]['history']),4)
    def test_idempotent_turn(self):
        r=self.submit();self.wait();calls=self.fake.calls;r2=self.submit();self.assertEqual(r.json(),r2.json());self.assertEqual(calls,self.fake.calls)
    def test_reused_id_different_text(self):self.submit();self.wait();self.assertEqual(self.submit('different').status_code,409)
    def test_other_visitor_cannot_download(self):
        tid=self.submit().json()['task_id'];self.wait();other=TestClient(self.app,base_url='https://testserver');self.assertEqual(other.get('/api/tasks/'+tid+'/download').status_code,404)
    def test_cross_origin_write(self):self.assertEqual(self.client.post('/api/clear',json={},headers={'Origin':'https://evil.test'}).status_code,403)
    def test_invalid_host(self):self.assertEqual(self.client.get('/api/state',headers={'Host':'evil.test'}).status_code,400)
    def test_secure_cookie(self):
        c=TestClient(self.app,base_url='https://testserver');cookie=c.get('/api/state').headers['set-cookie'];self.assertIn('HttpOnly',cookie);self.assertIn('Secure',cookie)
    def test_no_local_routes(self):self.assertEqual(self.client.post('/api/v1/executors/codex/connect',json={}).status_code,404)
    def test_csv_formula_neutralized(self):
        tid=self.submit('CSV表格').json()['task_id'];self.wait();content=self.client.get('/api/tasks/'+tid+'/download').content.decode('utf-8-sig');self.assertIn("'=1+1",content)
    def test_preview_cached_no_second_charge(self):
        a=self.client.post('/api/speech',json={'preview':True});b=self.client.post('/api/speech',json={'preview':True});self.assertEqual(a.status_code,200,a.text[:100]);self.assertEqual(a.content,b.content);self.assertEqual(self.fake.calls,1)
    def test_invalid_voice(self):self.assertEqual(self.client.post('/api/settings',json={'voice':'unknown'}).status_code,400)
    def test_no_consent(self):
        other=TestClient(self.app,base_url='https://testserver');self.assertEqual(other.post('/api/turns',json={'text':'你好','request_id':'b'*32}).status_code,403)
    def test_clear_does_not_reset_quota(self):
        for i in range(3):self.submit(rid=str(i)*32);self.wait();self.client.post('/api/clear',json={})
        self.assertEqual(self.submit(rid='f'*32).status_code,429)
    def test_quiet_blocks_audio(self):self.client.post('/api/settings',json={'quiet':True});self.assertEqual(self.client.post('/api/speech',json={'preview':True}).status_code,409)
    def test_ttl_deletes_content(self):
        self.submit();self.wait()
        with self.rt.db() as c:c.execute('UPDATE visitors SET expires=0')
        self.rt.cleanup()
        with self.rt.db() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM tasks').fetchone()[0],0)
    def test_raw_audio_not_stored(self):
        audio=self.fake.synthesize('', '', '');result=self.rt.submit(self.pid,'c'*32,audio=audio);self.wait()
        with self.rt.db() as c:row=c.execute('SELECT * FROM turns').fetchone();self.assertNotIn('RIFF',str(dict(row)))
class BudgetTests(unittest.TestCase):
    def test_atomic_reservation_and_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            l=PublicLedger(Path(tmp)/'cost.db',limit_cny=10,cny_per_usd=8)
            one=l.reserve('p','llm','m',1)
            with self.assertRaises(ServiceError):l.reserve('q','llm','m',.3)
            l.failed(one,'network failure')
            with self.assertRaises(ServiceError):l.reserve('q','llm','m',.01)
    def test_restart_preserves_uncertain_cost(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'cost.db';l=PublicLedger(p);l.reserve('p','tts','m',.1);l2=PublicLedger(p)
            with self.assertRaises(ServiceError):l2.reserve('p','tts','m',.1)
    def test_new_shanghai_day_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            l=PublicLedger(Path(tmp)/'cost.db');cid=l.reserve('p','llm','m',1);l.finish(cid,1)
            with l.connect() as c:c.execute("UPDATE calls SET created_at='2020-01-01T00:00:00+00:00'")
            self.assertTrue(l.reserve('p','llm','m',1))

class WaveTests(unittest.TestCase):
    def test_streaming_wav_sentinel_rebuilt(self):
        from engine.public_voice import PublicProvider
        from unittest.mock import Mock
        import struct
        out=io.BytesIO()
        with wave.open(out,'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(24000);w.writeframes(bytes(2400))
        raw=bytearray(out.getvalue());struct.pack_into('<I',raw,4,0xffffffff);struct.pack_into('<I',raw,40,0xffffffff)
        ledger=Mock();p=PublicProvider(ledger);p.paid_request=lambda *a,**k:('id',bytes(raw),1)
        repaired=p.synthesize('p','你好','stella')
        with wave.open(io.BytesIO(repaired)) as w:self.assertEqual(w.getnframes(),1200)
        ledger.finish.assert_called_once();ledger.failed.assert_not_called()

class BoundaryTests(unittest.TestCase):
    setUp=PublicTests.setUp
    tearDown=PublicTests.tearDown
    submit=PublicTests.submit
    wait=PublicTests.wait
    def test_invalid_task_identifier_is_400(self):self.assertEqual(self.submit(tid={}).status_code,400)
    def test_other_owner_turn_id_is_not_reexecuted(self):
        self.submit();self.wait();other=TestClient(self.app,base_url='https://testserver');other.get('/api/state');other.post('/api/settings',json={'consent':True})
        self.assertEqual(other.post('/api/turns',json={'request_id':'a'*32,'text':'different visitor'}).status_code,409)
    def test_speech_requires_real_event_id(self):self.assertEqual(self.client.post('/api/speech',json={'event_id':{}}).status_code,400)
    def test_no_arbitrary_provider_configuration(self):self.assertEqual(self.client.post('/api/settings',json={'base_url':'http://127.0.0.1'}).status_code,400)

if __name__=='__main__':unittest.main()
