import unittest,tempfile,sys,io,zipfile,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.zhihu_search import ZhihuSearch
from engine.public_voice import PublicRuntime,ServiceError
class Search(ZhihuSearch):
 def __init__(self,root):
  super().__init__(root);self.enabled=True;self.called=[]
  self.remaining=10;self.items=[{'Title':'经验','Url':'https://www.zhihu.com/question/1/answer/2','ContentText':'短句追问可以减少交互负担。','AuthorName':'作者'}]
 def request(self,path,params):
  self.called.append((path,params))
  return {'Code':0,'Data':[{'APIID':'zhihu_search','RemainingQuota':self.remaining}]} if path.endswith('quota') else {'Code':0,'Data':{'Items':self.items}}
class Model:
 key='test-only'
 def with_guard(self,g,f):g();return f()
 def llm(self,pid,prompt,payload,*a,**kw):
  if 'format' not in payload:return {'action':'execute','reply':'我来检索整理。','title':'交互调研','goal':'调研','requirements':['带来源'],'format':'docx','query':'语音交互'}
  return {'action':'deliver','summary':'有来源的调研','sections':[{'heading':'建议','paragraphs':['采用短句追问。[Z1]']}],'references':[{'source_id':'Z1','quote':'短句追问可以减少交互负担。'}]}
class SearchTests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.search=Search(self.tmp.name)
 def tearDown(self):self.tmp.cleanup()
 def test_allowlisted_endpoint_and_source_scope(self):
  sources=self.search.search('语音交互');self.assertEqual(len(sources),1);self.assertEqual(self.search.called[1][1]['Count'],3);self.assertIn('未读取完整原文',sources[0]['scope'])
 def test_empty_sources_are_not_fabricated(self):self.search.items=[];self.assertEqual(self.search.search('无结果'),[])
 def test_exhaustion_stops_before_search(self):
  self.search.remaining=0
  with self.assertRaises(ServiceError):self.search.search('测试')
  self.assertEqual(len(self.search.called),1)
 def test_external_or_script_urls_rejected(self):
  self.search.items=[{'Title':'恶意','ContentText':'text','Url':'https://evil.test/a'},{'Title':'恶意','ContentText':'text','Url':'javascript:alert(1)'}];self.assertEqual(self.search.search('测试'),[])
 def test_daily_cap_persists(self):
  import sqlite3
  from engine.public_voice import day
  with sqlite3.connect(self.search.path) as c:c.execute('INSERT INTO searches VALUES(?,30)',(day(),))
  with self.assertRaises(ServiceError):self.search.search('测试')
 def test_new_capability_requires_new_consent(self):
  r=PublicRuntime(self.tmp.name,Model(),Model(),self.search);pid,_=r.visitor(None,'ip')
  with r.db() as c:c.execute('UPDATE visitors SET consent=1')
  self.assertFalse(r.state(pid)['consent']);r.settings(pid,{'consent':True});self.assertTrue(r.state(pid)['consent']);r.pool.shutdown()
 def test_unmatched_quote_is_rejected(self):self.check_invalid_reference('quote')
 def test_unknown_inline_reference_is_rejected(self):self.check_invalid_reference('inline')
 def check_invalid_reference(self,kind):
  class InvalidModel(Model):
   def llm(self,pid,prompt,payload,*a,**kw):
    result=super().llm(pid,prompt,payload,*a,**kw)
    if 'format' in payload:
     if kind=='quote':result['references'][0]['quote']='原文没有说过这句话。'
     else:result['sections'][0]['paragraphs']=['无法支持的结论。[Z99]']
    return result
  r=PublicRuntime(self.tmp.name,InvalidModel(),Model(),self.search)
  try:
   pid,_=r.visitor(None,'ip');r.settings(pid,{'consent':True});r.submit(pid,'b'*32,text='调研')
   for _ in range(100):
    task=r.state(pid)['tasks'][0]
    if task['status'] not in ('understanding','working'):break
    time.sleep(.01)
   self.assertEqual(task['status'],'error');self.assertEqual(task['result'],{})
  finally:r.pool.shutdown()
 def test_research_word_preserves_source(self):
  r=PublicRuntime(self.tmp.name,Model(),Model(),self.search);pid,_=r.visitor(None,'ip');r.settings(pid,{'consent':True});tid=r.submit(pid,'a'*32,text='调研语音交互')['task_id']
  for _ in range(100):
   s=r.state(pid)
   if s['tasks'][0]['status'] not in ('understanding','working'):break
   time.sleep(.01)
  self.assertEqual(s['tasks'][0]['status'],'done',s)
  blob,_,_=r.export(pid,tid)
  with zipfile.ZipFile(io.BytesIO(blob)) as z:xml=z.read('word/document.xml').decode();self.assertIn('https://www.zhihu.com/question/1/answer/2',xml);self.assertIn('短句追问',xml);self.assertIn('[Z1] 经验 — 作者',xml)
  r.pool.shutdown()
if __name__=='__main__':unittest.main()
