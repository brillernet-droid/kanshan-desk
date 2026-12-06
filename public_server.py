"""Production public entrypoint, independent of server.py and local workspace."""
from pathlib import Path
from contextlib import asynccontextmanager
import asyncio, os, json, hashlib, hmac, secrets, base64, time, threading
from urllib.parse import urlsplit
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse, FileResponse
from engine.public_voice import PublicRuntime, ServiceError, require
ROOT=Path(__file__).resolve().parent

def create_app(runtime=None, origin=None):
    origin=(origin or os.getenv('KANSHAN_PUBLIC_ORIGIN','http://127.0.0.1:8791')).rstrip('/')
    parsed=urlsplit(origin);require(parsed.scheme in ('http','https') and parsed.netloc and not parsed.path,'公开地址配置无效')
    require(parsed.scheme=='https' or parsed.hostname in ('127.0.0.1','localhost'),'公开服务必须使用 HTTPS')
    if runtime is None:
        directory=Path(os.getenv('KANSHAN_PUBLIC_DATA',str(ROOT/'data-public'))).resolve()
        require(directory!=ROOT/'data' and ROOT/'data' not in directory.parents,'公开服务不能使用本机任务目录')
        runtime=PublicRuntime(directory)
    rt=runtime
    secretpath=rt.root/'session-secret'
    if not secretpath.exists():
        fd=os.open(secretpath,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f:f.write(secrets.token_hex(32))
    salt=secretpath.read_bytes();stream_counts={};stream_lock=threading.Lock()
    @asynccontextmanager
    async def lifespan(app):
        async def clean():
            while True:
                await asyncio.sleep(60);await asyncio.to_thread(rt.cleanup)
        task=asyncio.create_task(clean())
        yield
        task.cancel();rt.pool.shutdown(wait=False,cancel_futures=True)
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    app.state.runtime=rt
    @app.middleware('http')
    async def policy(request:Request,call_next):
        try:
            require(request.headers.get('host')==parsed.netloc,'访问地址不正确。','invalid_host',400)
            if request.method not in ('GET','HEAD'):
                require(request.headers.get('origin',origin)==origin,'不接受跨站操作。','cross_origin',403)
                require(request.headers.get('content-type','').split(';')[0]=='application/json','请求格式不正确。','json_required',415)
                data=bytearray()
                async for chunk in request.stream():
                    data.extend(chunk);require(len(data)<=6*1024*1024,'这次输入太长，请缩短后重试。','too_large',413)
                request._body=bytes(data)
            token=None
            if request.url.path.startswith('/api/') and request.url.path!='/api/health':
                ip=request.client.host if request.client else 'unknown'
                if os.getenv('KANSHAN_TRUST_PROXY')=='1':ip=request.headers.get('x-forwarded-for',ip).split(',')[-1].strip()
                digest=hmac.new(salt,ip.encode(),hashlib.sha256).hexdigest()
                pid,token=await asyncio.to_thread(rt.visitor,request.cookies.get('kanshan_public'),digest)
                request.state.pid=pid
            response=await call_next(request)
            if token:response.set_cookie('kanshan_public',token,max_age=86400,secure=parsed.scheme=='https',httponly=True,samesite='strict')
        except ServiceError as e:response=JSONResponse({'error':{'code':e.code,'message':str(e)}},status_code=e.status)
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','X-Frame-Options':'DENY','Permissions-Policy':'microphone=(self), camera=(), geolocation=()', 'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"})
        return response
    @app.exception_handler(ServiceError)
    async def service_error(request,exc):return JSONResponse({'error':{'code':exc.code,'message':str(exc)}},status_code=exc.status)
    async def body(request):
        try:data=await request.json()
        except Exception:raise ServiceError('invalid_json','请求内容不正确。',400)
        require(isinstance(data,dict),'请求内容不正确。');return data
    @app.get('/api/health')
    def health():return {'ok':True,'service':'kanshan-public','model_ready':bool(rt.model.key),'voice_ready':bool(rt.voice.key)}
    @app.get('/api/state')
    def state(request:Request,after:int=0):return rt.state(request.state.pid,max(0,after))
    @app.post('/api/settings')
    async def settings(request:Request):return await asyncio.to_thread(rt.settings,request.state.pid,await body(request))
    @app.get('/api/voices')
    def voices():return {'voices':[{'id':'stella','name':'Stella · 女声'},{'id':'tide','name':'Tide · 男声'}] if rt.voice.key else []}
    @app.post('/api/voice/session')
    async def session(request:Request):
        data=await body(request);require(data.get('action') in ('start','end'),'会话操作不正确')
        with rt.lock,rt.db() as c:rt.check(c,request.state.pid,data['action']=='start')
        return {'ok':True,'action':data['action']}
    @app.post('/api/turns')
    async def turn(request:Request):
        data=await body(request);audio=None
        if data.get('audio'):
            try:audio=base64.b64decode(data['audio'],validate=True)
            except Exception:raise ServiceError('invalid_audio','录音格式不正确。',400)
        return await asyncio.to_thread(rt.submit,request.state.pid,data.get('request_id'),data.get('text',''),data.get('task_id'),audio)
    @app.get('/api/tasks/{tid}/download')
    def download(request:Request,tid:str):
        content,mime,name=rt.export(request.state.pid,tid)
        return Response(content,media_type=mime,headers={'Content-Disposition':f'attachment; filename="{name}"'})
    @app.post('/api/speech')
    async def speech(request:Request):
        data=await body(request);require(type(data.get('preview',False)) is bool,'试听参数不正确')
        content,parts=await asyncio.to_thread(rt.speech,request.state.pid,data.get('event_id'),data.get('part',0),data.get('preview',False))
        return Response(content,media_type='audio/wav',headers={'X-Audio-Parts':str(parts)})
    @app.post('/api/speech/stop')
    async def stop(request:Request):
        await body(request)
        # Playback is client-owned. Does not cancel an already submitted paid request or task.
        return {'ok':True}
    @app.post('/api/clear')
    async def clear(request:Request):await body(request);await asyncio.to_thread(rt.clear,request.state.pid);return {'ok':True}
    @app.get('/api/events')
    async def events(request:Request,after:int=0):
        pid=request.state.pid
        with stream_lock:
            require(stream_counts.get(pid,0)<2 and sum(stream_counts.values())<20,'连接较多，请关闭重复窗口。','stream_limit',429)
            stream_counts[pid]=stream_counts.get(pid,0)+1
        async def stream():
            cursor=max(after,0)
            try:
                while not await request.is_disconnected():
                    data=await asyncio.to_thread(rt.state,pid,cursor)
                    if data['events']:
                        cursor=data['events'][-1]['id']
                        yield 'id: '+str(cursor)+'\nevent: update\ndata: '+json.dumps(data,ensure_ascii=False)+'\n\n'
                    else:yield ': heartbeat\n\n'
                    await asyncio.sleep(1)
            except ServiceError:yield 'event: expired\ndata: {}\n\n'
            finally:
                with stream_lock:
                    stream_counts[pid]-=1
                    if not stream_counts[pid]:del stream_counts[pid]
        return StreamingResponse(stream(),media_type='text/event-stream',headers={'X-Accel-Buffering':'no'})
    @app.get('/')
    def home():return FileResponse(ROOT/'public_web/index.html')
    @app.get('/{asset}')
    def asset(asset:str):
        require(asset in ('app.js','style.css','voice.js','recorder-worklet.js'),'页面不存在。','not_found',404)
        return FileResponse(ROOT/'public_web'/asset)
    @app.get('/assets/kanshan.png')
    def mascot():return FileResponse(ROOT/'web/assets/kanshan.png')
    return app
