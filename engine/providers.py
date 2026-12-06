"""Real service adapters. No fixture fallback. Credentials never leave server headers."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import math, os, json, sqlite3, threading, secrets, urllib.request, urllib.error, subprocess, time, io, wave, socket

class ServiceError(Exception):
    def __init__(self,code,message,status=502):
        self.code=code; self.message=message; self.status=status
        super().__init__(message)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        # Never forward credentials or infer "not sent" after an earlier redirected POST.
        return None

class UnsentError(ServiceError):
    """Transport evidence that no HTTP request reached the service."""
    def __init__(self,retryable):
        self.retryable=retryable
        super().__init__('upstream_not_sent','连接建立前失败，请求未送达；未产生本次服务用量')

def timestamp():return datetime.now(timezone.utc).isoformat(timespec='seconds')

class Ledger:
    """Project-local spend journal, shared across workspaces and retained across task DBs."""
    def __init__(self,path,limit=5):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True);self.limit=min(5.0,float(limit))
        with self.connect() as c:
            legacy=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='calls'").fetchone()
            traced=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='call_trace'").fetchone()
            if legacy and not traced:
                backup=self.path.with_suffix('.before-call-trace.sqlite3')
                if not backup.exists():
                    with sqlite3.connect(str(backup)) as dest:c.backup(dest)
                    backup.chmod(0o600)
            c.execute('CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY, workspace TEXT,run_id TEXT,step_id TEXT,kind TEXT,model TEXT,status TEXT,reserved REAL,calculated REAL,usage TEXT,note TEXT,created_at TEXT,updated_at TEXT)')
            # One-to-one trace preserves the legacy calls layout and all amounts.
            # Old calls remain NULL on the joined view; never invent old attempts.
            c.execute('CREATE TABLE IF NOT EXISTS call_trace(call_id TEXT PRIMARY KEY REFERENCES calls(id) ON DELETE CASCADE,invocation_id TEXT NOT NULL,attempt INTEGER NOT NULL,tier TEXT NOT NULL,route_reason TEXT NOT NULL,task_id TEXT,task_version INTEGER,input_id TEXT,duration_ms REAL)')
        self.path.chmod(0o600)
    def connect(self):
        c=sqlite3.connect(str(self.path),timeout=15);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c
    def reserve(self,workspace,kind,model,estimate,run_id='',step_id='',task_budget=None,trace=None,once=False):
        if not math.isfinite(estimate) or estimate<0 or estimate>self.limit:raise ServiceError('budget_limit','本次预计费用超过上限，未开始处理。请到设置查看用量。',409)
        trace=trace or {};attempt=trace.get('attempt',1)
        if once and (not isinstance(trace.get('invocation_id'),str) or not 8<=len(trace['invocation_id'])<=200):raise ServiceError('invalid_call_trace','缺少独立调用标识',400)
        if type(attempt) is not int or attempt not in (1,2):raise ServiceError('invalid_call_trace','调用尝试编号无效',400)
        version=trace.get('task_version')
        if version is not None and (type(version) is not int or version<0):raise ServiceError('invalid_call_trace','调用任务版本无效',400)
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            if once and c.execute('SELECT 1 FROM call_trace WHERE invocation_id=? LIMIT 1',(trace['invocation_id'],)).fetchone():raise ServiceError('call_already_reserved','这次调用已经记录，不会重复提交',409)
            if c.execute("SELECT 1 FROM calls WHERE status='unknown' LIMIT 1").fetchone():
                raise ServiceError('cost_unknown','存在结果／费用待核调用，已停止新增付费调用。请先核对账单。',409)
            spent=c.execute('SELECT COALESCE(SUM(COALESCE(calculated,reserved)),0) FROM calls').fetchone()[0]
            if spent+estimate>self.limit:raise ServiceError('budget_limit','已达到费用上限，已停止继续处理。请到设置查看用量。',409)
            if task_budget is not None:
                total=c.execute('SELECT COALESCE(SUM(COALESCE(calculated,reserved)),0) FROM calls WHERE run_id=?',(run_id,)).fetchone()[0]
                if total+estimate>task_budget:raise ServiceError('task_budget','本次运行预算不足，请明确提高预算后继续。',409)
            cid=secrets.token_hex(12);ts=timestamp()
            c.execute('INSERT INTO calls VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(cid,workspace,run_id,step_id,kind,model,'pending',estimate,None,'{}','调用前预留；按配置费率估算，非账单证明',ts,ts))
            c.execute('INSERT INTO call_trace VALUES(?,?,?,?,?,?,?,?,NULL)',(cid,trace.get('invocation_id') or secrets.token_hex(12),attempt,str(trace.get('tier') or kind)[:30],str(trace.get('route_reason') or '调用方未提供路由说明')[:240],trace.get('task_id'),version,trace.get('input_id')))
        return cid
    def record_duration(self,cid,milliseconds):
        if not math.isfinite(milliseconds) or milliseconds<0:raise ServiceError('invalid_duration','调用耗时无效',500)
        with self.connect() as c:c.execute('UPDATE call_trace SET duration_ms=? WHERE call_id=?',(milliseconds,cid))
    def finish(self,cid,calculated,usage=None,note=''):
        with self.connect() as c:c.execute('UPDATE calls SET status=?,calculated=?,usage=?,note=?,updated_at=? WHERE id=?',('complete' if calculated is not None else 'unknown',calculated,json.dumps(usage or {},ensure_ascii=False),note,timestamp(),cid))
    def failed(self,cid,reason):
        self.finish(cid,None,{},reason+'；是否计费待核，不自动重试')
    def recover(self):
        with self.connect() as c:c.execute("UPDATE calls SET status='unknown',note='服务重启，结果／费用待核，不自动重发',updated_at=? WHERE status='pending'",(timestamp(),))
    def day_window(self,now=None):
        # This local demo uses the user's agreed Shanghai calendar, not the
        # host browser timezone. Call start time owns the accounting day.
        now=now or datetime.now(timezone.utc)
        if now.tzinfo is None:raise ValueError('day_window requires an aware datetime')
        local=now.astimezone(ZoneInfo('Asia/Shanghai'));start=local.replace(hour=0,minute=0,second=0,microsecond=0)
        return {'date':start.date().isoformat(),'timezone':'Asia/Shanghai',
                'start_utc':start.astimezone(timezone.utc).isoformat(timespec='seconds'),
                'end_utc':(start+timedelta(days=1)).astimezone(timezone.utc).isoformat(timespec='seconds')}
    def summary(self,workspace=None,now=None):
        window=self.day_window(now);today=None
        with self.connect() as c:
            # All displayed scopes describe one ledger snapshot, even if a
            # provider completes between the project and daily SELECTs.
            c.execute('BEGIN')
            total=c.execute("SELECT COALESCE(SUM(calculated),0),COALESCE(SUM(CASE WHEN calculated IS NULL THEN reserved ELSE 0 END),0),SUM(status='unknown') FROM calls").fetchone()
            rows=[dict(x) for x in c.execute('SELECT c.id,c.run_id,c.step_id,c.kind,c.model,c.status,c.reserved,c.calculated,c.note,c.created_at,t.invocation_id,t.attempt,t.tier,t.route_reason,t.task_id,t.task_version,t.input_id,t.duration_ms FROM calls c LEFT JOIN call_trace t ON t.call_id=c.id '+('WHERE c.workspace=? ' if workspace is not None else '')+'ORDER BY c.created_at DESC,c.rowid DESC LIMIT 100',(workspace,) if workspace is not None else ())]
            if workspace is not None:
                values=c.execute("SELECT COALESCE(SUM(calculated),0),COALESCE(SUM(CASE WHEN calculated IS NULL THEN reserved ELSE 0 END),0),COUNT(*),COALESCE(SUM(calculated IS NOT NULL),0),COALESCE(SUM(calculated IS NULL),0),COALESCE(SUM(status='pending'),0),COALESCE(SUM(status='unknown'),0) FROM calls WHERE workspace=? AND julianday(created_at)>=julianday(?) AND julianday(created_at)<julianday(?)",(workspace,window['start_utc'],window['end_utc'])).fetchone()
                today={**window,**dict(zip(('calculated_usd','reserved_usd','call_count','known_count','unverified_count','pending_count','unknown_count'),values)),
                       'label':'当前工作区本日，按调用开始时间归日；已知核算与未核调用分开，不是账户账单'}
        return {'limit_usd':self.limit,'calculated_usd':total[0],'reserved_usd':total[1],'unknown_count':total[2] or 0,'label':'模型用量预估，不是账户账单','calls':rows,'workspace_today':today}
    def reconcile(self,cid,amount,note):
        if not note.strip() or not isinstance(amount,(float,int)) or isinstance(amount,bool) or not math.isfinite(amount) or amount<0:raise ServiceError('invalid_reconciliation','请填写核对金额和依据',400)
        with self.connect() as c:
            if not c.execute("SELECT 1 FROM calls WHERE id=? AND status='unknown'",(cid,)).fetchone():raise ServiceError('not_unknown','该调用不处于待核状态',409)
            c.execute("UPDATE calls SET status='complete',calculated=?,note=?,updated_at=? WHERE id=?",(amount,'用户账单核对：'+note[:300],timestamp(),cid))

class Providers:
    service_label='DeepSeek'
    single_model=False
    billing_note='按公开峰时费率保守核算；缓存与非高峰优惠未扣减，非实际账单'
    # Conservative peak/cache-miss reserve; actual usage calculated with same documented
    # upper-bound rates, explicitly not a provider-invoice claim. Updated 2026-12-05.
    rates={'deepseek-flash':(.30,1.20),'deepseek-v4-pro':(1.32,3.96)}
    def __init__(self,ledger):
        self._open=urllib.request.build_opener(NoRedirect()).open;self._local=threading.local();self.ledger=ledger;self.key=os.getenv('DEEPSEEK_API_KEY','');self.base=os.getenv('DEEPSEEK_BASE_URL','https://api.deepseek.com').rstrip('/')
        if self.base!='https://api.deepseek.com':raise ServiceError('invalid_provider','本版密钥仅发送到已确认的 DeepSeek 官方地址',400)
        self.low=os.getenv('DEEPSEEK_LOW_MODEL','deepseek-flash');self.high=os.getenv('DEEPSEEK_HIGH_MODEL','deepseek-v4-pro')
        self.cli=os.getenv('ZHIHU_CLI_PATH',str(Path.home()/'Library/Application Support/zhihu-cli/current/zhihu-cli'))
    def with_guard(self,guard,fn):
        previous=getattr(self._local,'guard',None);self._local.guard=guard
        try:return fn()
        finally:self._local.guard=previous
    def with_trace(self,trace,fn):
        previous=getattr(self._local,'trace',None);self._local.trace=dict(trace)
        try:return fn()
        finally:self._local.trace=previous
    def request(self,path,body=None,content_type='application/json',timeout=100):
        if not self.key:raise ServiceError('provider_not_configured','请到设置连接模型。',409)
        req=urllib.request.Request(self.base+path,data=body,headers={'Authorization':'Bearer '+self.key,'Content-Type':content_type})
        try:
            response=self._open(req,timeout=timeout)
        except urllib.error.HTTPError as e:
            raise ServiceError('upstream_http',f'{self.service_label} 返回 HTTP {e.code}；费用未核实，不自动重发') from None
        except urllib.error.URLError as e:
            reason=e.reason
            if isinstance(reason,ConnectionRefusedError):raise UnsentError(True) from None
            if isinstance(reason,socket.gaierror):raise UnsentError(reason.errno==socket.EAI_AGAIN) from None
            raise ServiceError('upstream_unreachable',self.service_label+' 请求未完成；是否已送达与费用待核') from None
        except Exception as e:
            raise ServiceError('upstream_unreachable',self.service_label+' 请求未完成：'+type(e).__name__) from None
        try:
            with response as r:
                limit=getattr(self,'response_limit',None)
                raw=r.read(limit+1) if limit is not None else r.read()
                if limit is not None and len(raw)>limit:raise ValueError('response too large')
                return raw
        except Exception as e:
            raise ServiceError('upstream_read_failed',self.service_label+' 响应未完整取得：'+type(e).__name__+'；费用待核') from None
    def paid_request(self,workspace,kind,model,estimate,path,body,content_type='application/json',run_id='',step_id='',task_budget=None,tier='',route_reason=''):
        # At most two attempts per invocation. Unknown costs override retryability.
        trace=dict(getattr(self._local,'trace',None) or {})
        trace.update(invocation_id=secrets.token_hex(12),tier=tier or kind,route_reason=trace.get('route_reason') or route_reason or '固定语音路由：'+kind)
        for attempt in (1,2):
            guard=getattr(self._local,'guard',None)
            if guard:guard()
            cid=self.ledger.reserve(workspace,kind,model,estimate,run_id,step_id,task_budget,trace={**trace,'attempt':attempt});started=time.monotonic()
            try:
                try:raw=self.request(path,body,content_type)
                finally:self.ledger.record_duration(cid,round((time.monotonic()-started)*1000,3))
                return cid,raw,attempt
            except UnsentError as e:
                self.ledger.finish(cid,0,{'request_sent':False,'attempt':attempt},f'第{attempt}次尝试；连接建立前失败，HTTP 请求未送达，服务用量为0')
                if not e.retryable or attempt==2:raise
                time.sleep(.25)
            except Exception as e:
                self.ledger.failed(cid,f'第{attempt}次尝试；'+(str(e) if isinstance(e,ServiceError) else type(e).__name__))
                raise
    def models(self):
        d=json.loads(self.request('/models'));return [x['id'] for x in d.get('data',[])]
    def completion_options(self,max_tokens):
        return {'thinking':{'type':'disabled'},'max_tokens':max_tokens}
    @property
    def voice_configured(self):
        return bool(getattr(self,'voice_provider',self) and getattr(self,'voice_provider',self).key)
    def delegated_audio(self,method,*args):
        voice=self.voice_provider
        if not voice or not voice.key:raise ServiceError('voice_not_configured','请连接语音服务，或先用文字交代任务',409)
        return voice.with_guard(getattr(self._local,'guard',None),lambda:voice.with_trace(getattr(self._local,'trace',None) or {},lambda:getattr(voice,method)(*args)))
    def llm(self,workspace,system,payload,tier='low',run_id='',step_id='',task_budget=None):
        model=self.low if tier=='low' else self.high
        if model not in self.rates:raise ServiceError('price_missing','当前模型没有已核对费率，停止调用',409)
        data=json.dumps(payload,ensure_ascii=False);max_tokens=3500
        # UTF-8 bytes conservatively overestimate input tokens, plus protocol overhead.
        estimate=((len(system.encode())+len(data.encode())+1000)*self.rates[model][0]+max_tokens*self.rates[model][1])/1e6
        if not self.key:raise ServiceError('provider_not_configured','请到设置连接模型。',409)
        body=json.dumps({'model':model,'messages':[{'role':'system','content':system},{'role':'user','content':data}],'response_format':{'type':'json_object'},**self.completion_options(max_tokens)}).encode()
        cid,raw,attempt=self.paid_request(workspace,'llm',model,estimate,'/chat/completions',body,run_id=run_id,step_id=step_id,task_budget=task_budget,tier=tier,route_reason='固定低成本档：材料提取' if tier=='low' else '固定强档：理解、综合或核验')
        try:
            result=json.loads(raw)
            usage=result.get('usage',{});pt=usage.get('prompt_tokens');ct=usage.get('completion_tokens')
            amount=(pt*self.rates[model][0]+ct*self.rates[model][1])/1e6 if type(pt) is int and type(ct) is int and pt>=0 and ct>=0 else None
            self.ledger.finish(cid,amount,usage,f'第{attempt}次尝试；'+self.billing_note)
        except Exception as e:
            self.ledger.failed(cid,str(e) if isinstance(e,ServiceError) else type(e).__name__);raise
        if amount is None:raise ServiceError('cost_unknown','用量缺失或无效，费用待核；不发布结果、不继续调用',409)
        try:
            choice=result['choices'][0]
            if choice.get('finish_reason')!='stop':raise ValueError('truncated')
            obj=json.loads(choice['message']['content'])
            if not isinstance(obj,dict):raise ValueError('not object')
            return obj
        except Exception:raise ServiceError('invalid_model_output','模型输出不完整或格式错误；已记录调用，不自动重试') from None
    def tts(self,workspace,text):
        if hasattr(self,'voice_provider'):return self.delegated_audio('tts',workspace,text)
        if not self.key:raise ServiceError('provider_not_configured','请先配置 DeepSeek',409)
        text=text.strip()[:500]
        if not text:raise ServiceError('empty_text','没有可播报内容',400)
        chars=sum(2 if '\u3400'<=x<='\u9fff' else 1 for x in text);estimated=chars/10000*.45
        cid,audio,attempt=self.paid_request(workspace,'tts','DeepSeek TTS',estimated,'/v1/tools/tts',json.dumps({'text':text,'voice_id':'stella','format':'wav'}).encode())
        try:
            with wave.open(io.BytesIO(audio),'rb') as w:
                params=w.getparams();frames=w.readframes(w.getnframes())
                if not frames:raise ValueError('empty wave')
            # Streaming WAV may use a sentinel RIFF/data size. Finalize the header
            # after the complete response so browsers and ASR see the real duration.
            final=io.BytesIO()
            with wave.open(final,'wb') as w:
                w.setnchannels(params.nchannels);w.setsampwidth(params.sampwidth);w.setframerate(params.framerate);w.writeframes(frames)
            audio=final.getvalue()
            self.ledger.finish(cid,estimated,{'characters':chars},f'第{attempt}次尝试；按非优惠公开费率保守核算，非实际账单');return audio
        except Exception as e:
            self.ledger.failed(cid,str(e) if isinstance(e,ServiceError) else type(e).__name__);raise
    def asr(self,workspace,audio):
        if hasattr(self,'voice_provider'):return self.delegated_audio('asr',workspace,audio)
        if not self.key:raise ServiceError('provider_not_configured','请先配置 DeepSeek',409)
        try:
            with wave.open(io.BytesIO(audio),'rb') as w:
                duration=w.getnframes()/w.getframerate()
                valid=w.getsampwidth()==2 and w.getnchannels()==1 and w.getframerate() in [8000,16000,22050,24000,32000,44100,48000]
            if not valid or duration<=0 or duration>120 or len(audio)>8*1024*1024:raise ValueError()
        except Exception:raise ServiceError('invalid_audio','需要120秒以内、单声道16位PCM WAV录音',400)
        import math
        estimated=math.ceil(duration)/3600*.116
        boundary='Kanshan'+secrets.token_hex(16)
        body=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="voice.wav"\r\nContent-Type: audio/wav\r\n\r\n').encode()+audio+f'\r\n--{boundary}--\r\n'.encode()
        cid,raw,attempt=self.paid_request(workspace,'asr','DeepSeek ASR',estimated,'/v1/tools/asr',body,'multipart/form-data; boundary='+boundary)
        try:
            result=json.loads(raw)
            if not isinstance(result.get('text'),str):raise ValueError('no transcript')
            self.ledger.finish(cid,estimated,{'duration_seconds':duration},f'第{attempt}次尝试；按非优惠公开费率保守核算，非实际账单');return result['text'][:12000]
        except Exception as e:
            self.ledger.failed(cid,str(e) if isinstance(e,ServiceError) else type(e).__name__);raise
    def zhihu(self,query):
        guard=getattr(self._local,'guard',None)
        if guard:guard()
        if not Path(self.cli).is_file():raise ServiceError('zhihu_unavailable','未找到已配置的知乎 CLI',409)
        try:
            proc=subprocess.run([self.cli,'search','zhihu','--query',query,'--count','5','--timeout','45s'],capture_output=True,text=True,timeout=50)
            obj=json.loads(proc.stdout)
            if proc.returncode or obj.get('Code',0)!=0 or obj.get('ok') is False:raise ValueError('upstream error')
            items=obj.get('Data',{}).get('Items',[])
            if not isinstance(items,list):raise ValueError('invalid schema')
        except Exception as e:raise ServiceError('zhihu_failed','知乎检索未完成：'+type(e).__name__+'；未使用模拟来源') from None
        result=[]
        for i,it in enumerate(items):
            url=it.get('Url','')
            if not isinstance(url,str) or not url.startswith(('https://','http://')):url=''
            text=it.get('ContentText') or it.get('Content') or it.get('Summary') or ''
            if not isinstance(text,str):text=json.dumps(text,ensure_ascii=False)
            result.append({'id':'Z'+str(i+1),'title':str(it.get('Title','知乎检索结果')),'text':text[:10000],'url':url,'kind':'zhihu_search_excerpt','mode':'live','retrieved_at':timestamp(),'scope':'搜索接口取得的内容片段，不宣称完整原文'})
        return result
