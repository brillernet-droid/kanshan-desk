"""Document-capable general tasks within the existing durable task/consent state machine.
Not an external desktop executor; missing tools block rather than fabricate execution.
"""
from pathlib import Path
import hashlib, json
from .providers import ServiceError, timestamp
from . import capabilities, material_scope
PROMPTS=Path(__file__).with_name('prompts')
def prompt(name):return (PROMPTS/(name+'.txt')).read_text()
def require(ok,msg,code='invalid_general_task'):
    if not ok:raise ServiceError(code,msg,422)
def text(value,name,maximum,empty=False):
    require(isinstance(value,str) and (empty or value.strip()) and len(value)<=maximum, name+'格式不正确')
    return value.strip()
def strings(value,name,maximum=20,size=2000):
    require(isinstance(value,list) and len(value)<=maximum,name+'格式不正确')
    return [text(x,name,size) for x in value]
def sections(value,empty=False):
    require(isinstance(value,list) and (empty or value) and len(value)<=30,'文稿章节不完整')
    result=[]
    for sec in value:
        require(isinstance(sec,dict),'文稿章节格式不正确')
        paragraphs=strings(sec.get('paragraphs'),'正文',40,6000);require(paragraphs,'文稿章节不能为空')
        result.append({'heading':text(sec.get('heading',''),'章节名称',160,True),'paragraphs':paragraphs})
    require(sum(len(p) for s in result for p in [s['heading'],*s['paragraphs']])<=16000,'文稿过长，请缩小本次范围')
    return result

def normalize(data,previous=None,model=False):
    require(isinstance(data,dict),'任务格式不正确')
    goal=text(data.get('goal',''),'任务目标',2000)
    executor=data.get('executor',(previous or {}).get('executor','builtin'))
    require(executor in ('builtin',*capabilities.EXTERNAL),'请选择已支持的工作台','invalid_executor')
    output='files' if executor in capabilities.EXTERNAL else 'document'
    require(data.get('output_format',output)==output,'请核对交付方式','invalid_output_format')
    base=data.get('base_execution_id','') if executor in capabilities.EXTERNAL else ''
    require(isinstance(base,str) and (not base or __import__('re').fullmatch('[a-f0-9]{24}',base)),'原成果编号不正确')
    mats=data.get('materials',[]);require(isinstance(mats,list) and len(mats)<=15,'最多添加15份资料')
    clean=[]
    for m in mats:
        require(isinstance(m,dict),'资料格式不正确');body=text(m.get('text',''),'资料正文',16000,True);url=text(m.get('url',''),'来源地址',2000,True)
        require(not url or url.startswith(('https://','http://')),'来源地址需为网页链接')
        kind='unread_link' if url and not body else 'pasted'
        clean.append({'id':'M'+hashlib.sha256((body+'\n'+url).encode()).hexdigest()[:12],'title':text(m.get('title','资料'),'资料名称',120),'text':body,'url':url,'kind':kind,'mode':'sample' if data.get('sample') else 'user','scope':'仅链接，未读取' if kind=='unread_link' else '用户提供的资料',**material_scope.fields(m,body,url)})
    require(sum(len(m['text']) for m in clean)<=45000,'资料合计最多45000字')
    raw=text(data.get('request_text',goal),'原始要求',12000)
    revision=text(data.get('revision_request',''),'修改要求',4000,True)
    # Original wording is durable; a later user edit does not silently replace it.
    if previous and previous.get('request_text'):raw=previous['request_text']
    draft=sections(data.get('draft_sections',[]),empty=True)
    if previous and previous.get('materials',[])!=clean:
        # A removed/changed source must not be smuggled back through an old draft.
        draft=[];base=''
    result={'task_type':'general','goal':goal,'request_text':raw,'deliverable':text(data.get('deliverable','成果文件' if executor in capabilities.EXTERNAL else 'Word 文稿'),'交付物',300),'constraints':strings(data.get('constraints',[]),'约束'), 'acceptance':strings(data.get('acceptance',[]),'交付要求'), 'audience':text(data.get('audience','自己与团队'),'阅读者',200),'output_format':output,'materials':clean,'query':text(data.get('query',''),'搜索词',300,True),'sample':bool(data.get('sample',False)), 'revision_request':revision,'draft_sections':draft,'objects':[],'dimensions':[],'field_origins':{'audience':previous.get('field_origins',{}).get('audience','user') if previous and data.get('audience','自己与团队')==previous.get('audience') else 'model' if model else 'user','output_format':'user'}}

    if 'required_capabilities' in data or 'required_capabilities' in (previous or {}):
        result['required_capabilities']=capabilities.validate(data.get('required_capabilities', (previous or {}).get('required_capabilities')))
    # Only retain a server-established file snapshot unchanged. Incoming metadata
    # cannot confer provenance or read another task's files.
    if previous and previous.get('file_draft'):
        if data.get('file_draft')==previous['file_draft'] and clean==previous.get('materials',[]):
            result['file_draft']=previous['file_draft']
        elif draft==previous.get('draft_sections',[]):result['draft_sections']=[]
    withdrawn=list((previous or {}).get('withdrawn_file_artifacts',[]))
    if previous and previous.get('file_draft') and 'file_draft' not in result:
        withdrawn=list(dict.fromkeys([*withdrawn,previous['file_draft']['artifact_id']]))
    if withdrawn:result['withdrawn_file_artifacts']=withdrawn
    if executor in capabilities.EXTERNAL:result.update(executor=executor,base_execution_id=base)
    if previous and executor!=previous.get('executor','builtin'):
        capabilities.ensure_supported(result)
    return result

def validate_document(obj,sources,requirements=None):
    require(isinstance(obj,dict),'没有取得完整文稿','invalid_model_output')
    clean={'summary':text(obj.get('summary',''),'摘要',2000,True),'sections':sections(obj.get('sections')),'open_questions':strings(obj.get('open_questions',[]),'待补资料',30,2000),'references':[]}
    refs=obj.get('references',[]);require(isinstance(refs,list) and len(refs)<=60,'引用格式不正确','invalid_model_output')
    by_id={s['id']:s for s in sources}
    for ref in refs:
        require(isinstance(ref,dict),'引用格式不正确','invalid_model_output');sid=ref.get('source_id');quote=ref.get('quote')
        require(isinstance(sid,str) and sid in by_id and isinstance(quote,str) and 0<len(quote)<=180 and quote in by_id[sid].get('text',''),'引用未匹配原文，请修改后重新处理','unverified_reference')
        clean['references'].append({'source_id':sid,'quote':quote,'offset':by_id[sid]['text'].index(quote)})
    if requirements is not None:
        checks=obj.get('checks');require(isinstance(checks,list) and len(checks)==len(requirements),'交付检查未覆盖全部要求','incomplete_review')
        for expected,check in zip(requirements,checks):
            require(isinstance(check,dict) and check.get('requirement')==expected and type(check.get('passed')) is bool,'交付检查与任务要求不一致','incomplete_review')
            text(check.get('note',''),'检查记录',2000,True)
        failed=[c['requirement'] for c in checks if not c['passed']]
        require(not failed,'还未满足这些要求：'+'；'.join(failed)[:500]+'。请补充资料或调整要求后重试。','incomplete_delivery')
        clean['checks']=checks
    return clean

def step(rt,r,step,s,outputs,preferences):
    capabilities.ensure_supported(s)
    kind=step['kind'];pid=r['profile_id'];rid=r['id']
    def call(role,payload,tier='high'):
        return rt.call_provider('llm',pid,prompt(role),payload,tier,rid,step['id'],r['budget'],run_id=rid)
    if kind=='search':
        allowed=['read_materials','write_document']+(['zhihu_search'] if s['query'] else [])
        plan=call('plan',{'task':s,'allowed_tools':allowed})
        require(isinstance(plan,dict),'任务计划不完整','invalid_plan')
        require(type(plan.get('can_execute')) is bool,'任务计划不完整','invalid_plan')
        require(plan['can_execute'],text(plan.get('reason','请补充所需资料或连接相应工具'),'执行条件',500),'capability_missing')
        steps=plan.get('steps');require(isinstance(steps,list) and 1<=len(steps)<=6,'任务计划不完整','invalid_plan')
        for item in steps:
            require(isinstance(item,dict) and item.get('tool') in allowed,'当前连接不支持所需操作，请连接对应工具','capability_missing');text(item.get('title'),'步骤名称',200)
        requirements=strings(plan.get('requirements',[]),'计划要求',20,2000);require(requirements,'任务计划缺少交付要求','invalid_plan')
        # Explicit constraints and acceptance criteria cannot disappear from model-generated coverage.
        requirements=list(dict.fromkeys([s['goal'],*s['constraints'],*s['acceptance'],s['revision_request'],*requirements]));requirements=[x for x in requirements if x]
        plan={'steps':steps,'requirements':requirements}
        sources=list(s['materials'])
        if s['query']:
            for row in rt.call_provider('zhihu',s['query'],run_id=rid):
                row={**row,'id':'Z'+hashlib.sha256((row['url']+row['text']).encode()).hexdigest()[:12]};sources.append(row)
        return {'plan':plan,'sources':sources,'query':s['query']}
    sources=outputs['search']['sources'];plan=outputs['search']['plan']
    if kind=='extract':
        return validate_document(call('delegate',{'task':s,'plan':plan,'sources':sources},'low'),sources)
    if kind=='review':
        return validate_document(call('verify',{'task':s,'plan':plan,'draft':outputs['extract'],'sources':sources,'preferences':preferences}),sources,plan['requirements'])
    result=dict(outputs['review']);result.update(kind='document',sources=sources,target=s,mode=getattr(rt.provider,'mode','live'),sample_materials=s['sample'],version=r['version'],created_at=timestamp(),plan=plan)
    # Structural/evidence checks are programmatic; semantic checks are model review, not human acceptance.
    result['validation']={'structure':True,'reference_quotes_matched':True,'semantic_review':'model','user_accepted':False}
    return result

def word_document(title,a):
    from docx import Document
    from docx.shared import Pt, Inches, RGBColor
    from docx.oxml.ns import qn
    d=Document();page=d.sections[0];page.page_width=Inches(8.5);page.page_height=Inches(11)
    page.top_margin=page.bottom_margin=page.left_margin=page.right_margin=Inches(1)
    for name,size in [('Normal',12),('Title',18),('Heading 1',15),('List Bullet',12)]:
        style=d.styles[name];style.font.name='Times New Roman';style.font.size=Pt(size);style.font.color.rgb=RGBColor(0,0,0)
        fonts=style.element.get_or_add_rPr().rFonts
        for key in ('asciiTheme','hAnsiTheme','eastAsiaTheme','cstheme'):fonts.attrib.pop(qn('w:'+key),None)
        fonts.set(qn('w:eastAsia'),'Songti SC');style.paragraph_format.line_spacing=1.1;style.paragraph_format.space_after=Pt(6)
        if name in ('Title','Heading 1'):style.paragraph_format.keep_with_next=True
    d.styles['Heading 1'].paragraph_format.space_before=Pt(12)
    for border in d.styles['Title'].element.xpath('./w:pPr/w:pBdr/w:bottom'):border.set(qn('w:val'),'nil')
    d.add_heading(title,0);p=a['payload']
    for sec in p['sections']:
        if sec['heading']:d.add_heading(sec['heading'],1)
        for paragraph in sec['paragraphs']:d.add_paragraph(paragraph)
    if p['open_questions']:
        d.add_heading('待补充与核对',1)
        for x in p['open_questions']:d.add_paragraph(x,style='List Bullet')
    if p['references']:
        d.add_heading('资料来源',1);lookup={s['id']:s for s in p['sources']}
        for ref in p['references']:
            source=lookup[ref['source_id']];d.add_paragraph(source['title'])
            if source.get('reading_scope') or source.get('kind')=='zhihu_search_excerpt':d.add_paragraph(source['scope'])
            d.add_paragraph(ref['quote'])
            if source.get('url'):d.add_paragraph(source['url'])
    if p.get('mode')!='live' or p.get('sample_materials'):d.add_paragraph('本文件包含示例内容。')
    return d
