"""Only public Zhihu content search. No personal-data, publishing, or arbitrary URLs."""
from pathlib import Path
import os,json,time,sqlite3,threading,urllib.request,urllib.parse
from .providers import NoRedirect,ServiceError,timestamp
from .public_voice import day,require
class ZhihuSearch:
    def __init__(self,directory):
        self.secret=os.getenv('KANSHAN_PUBLIC_ZHIHU_SECRET','')
        # Quota counts are not a price guarantee. Operator must explicitly verify
        # that these calls are included, otherwise public calls remain disabled.
        self.enabled=bool(self.secret) and os.getenv('KANSHAN_ZHIHU_INCLUDED_QUOTA')=='1'
        self.path=Path(directory)/'zhihu-quota.sqlite3';self.lock=threading.Lock()
        self.open=urllib.request.build_opener(NoRedirect()).open
        with sqlite3.connect(self.path) as c:c.execute('CREATE TABLE IF NOT EXISTS searches(day TEXT PRIMARY KEY,used INTEGER NOT NULL)')
        self.path.chmod(0o600)
    def request(self,path,params):
        url='https://developer.zhihu.com'+path+'?'+urllib.parse.urlencode(params)
        req=urllib.request.Request(url,headers={'Authorization':'Bearer '+self.secret,'X-Request-Timestamp':str(int(time.time())),'Content-Type':'application/json'})
        try:
            with self.open(req,timeout=30) as r:raw=r.read(1024*1024+1)
            require(len(raw)<=1024*1024,'知乎返回内容过大。','zhihu_response',502)
            data=json.loads(raw)
            require(isinstance(data,dict) and data.get('Code')==0,'知乎检索暂时不可用，请稍后再试。','zhihu_failed',502)
            return data
        except ServiceError:raise
        except Exception:raise ServiceError('zhihu_failed','知乎检索没有完成，未使用模拟资料。',502) from None
    def search(self,query):
        require(self.enabled,'知乎检索尚未开通，可以先提供材料正文。','zhihu_not_ready',409)
        require(isinstance(query,str) and 0<len(query.strip())<=200,'请使用200字以内的搜索问题。')
        with self.lock:
            quotas=self.request('/api/v1/quota',{'APIIDs':'zhihu_search'}).get('Data')
            require(isinstance(quotas,list),'没有取得知乎额度。','zhihu_quota',502)
            quota=next((q for q in quotas if isinstance(q,dict) and q.get('APIID')=='zhihu_search'),{})
            remaining=quota.get('RemainingQuota');require(type(remaining) is int and remaining>0,'今天的知乎检索额度已用完，请提供材料或稍后再试。','zhihu_quota',429)
            with sqlite3.connect(self.path) as c:
                c.execute('BEGIN IMMEDIATE');c.execute('INSERT OR IGNORE INTO searches VALUES(?,0)',(day(),))
                used=c.execute('SELECT used FROM searches WHERE day=?',(day(),)).fetchone()[0]
                require(used<30,'今天的公开检索次数已用完，可以用已有材料继续。','zhihu_daily_limit',429)
                c.execute('UPDATE searches SET used=used+1 WHERE day=?',(day(),))
            # No retry: a failed request may already consume the account quota.
            data=self.request('/api/v1/content/zhihu_search',{'Query':query.strip(),'Count':3})
        items=data.get('Data',{}).get('Items');require(isinstance(items,list),'知乎没有返回有效结果。','zhihu_response',502)
        sources=[]
        for item in items[:3]:
            if not isinstance(item,dict):continue
            url=item.get('Url','');parsed=urllib.parse.urlsplit(url) if isinstance(url,str) else None
            if not parsed or parsed.scheme!='https' or parsed.username or parsed.password or not (parsed.hostname=='zhihu.com' or (parsed.hostname or '').endswith('.zhihu.com')):continue
            text=item.get('ContentText','')
            if not isinstance(text,str) or not text.strip():continue
            sources.append({'id':'Z'+str(len(sources)+1),'title':str(item.get('Title','知乎内容'))[:200],'text':text[:5000],'url':url,'author':str(item.get('AuthorName',''))[:100],'kind':'zhihu_search_excerpt','scope':'知乎搜索接口返回的内容片段，未读取完整原文','retrieved_at':timestamp()})
        return sources
