"""Implemented task routes, not a promise of access or execution authorization."""
import re
from .providers import ServiceError

EXTERNAL = ('codex', 'claude_code')

ROUTES = {
    'builtin': {'capabilities': ('read_materials', 'write_document', 'zhihu_search'),
                'output_format': 'document', 'scope': 'provided_materials_and_consented_search'},
    'codex': {'capabilities': ('read_materials', 'write_document', 'create_files', 'run_local_code', 'run_python', 'zhihu_search'),
              'coordinator_capabilities': ('zhihu_search', 'write_document'),
              'output_format': 'files', 'scope': 'current_task_directory'},
}
ROUTES['claude_code'] = {'capabilities': ('read_materials', 'write_document', 'create_files', 'run_python', 'zhihu_search'), 'coordinator_capabilities': ('zhihu_search', 'write_document'), 'output_format': 'files', 'scope': 'current_task_directory_python_only'}

LABELS = {'read_materials': '读取资料', 'write_document': '制作文稿',
          'zhihu_search': '检索知乎', 'create_files': '制作文件',
          'run_python': '运行 Python', 'run_local_code': '运行代码', 'browse_web': '浏览网页',
          'control_apps': '操作其他软件', 'send_message': '发送消息',
          'publish': '对外发布', 'purchase': '付款',
          'install_dependencies': '安装软件'}

def validate(value):
    if (not isinstance(value, list) or len(value) > 20 or
        any(not isinstance(x, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', x) for x in value)):
        raise ServiceError('invalid_capabilities', '请重新说明需要完成的操作', 422)
    return list(dict.fromkeys(value))

def catalog(connected=()):
    return [{'id': key, **value, 'capabilities': list(value['capabilities']),
             'connected': key in connected, 'requires_confirmation': True}
            for key, value in ROUTES.items()]

def needed(spec):
    result=validate(spec.get('required_capabilities', []))
    if spec.get('query') and 'zhihu_search' not in result:result.append('zhihu_search')
    return result

def ensure_supported(spec):
    # No text keyword heuristics: check declared operations against actual adapters.
    if spec.get('task_type') != 'general':return
    if 'zhihu_search' in needed(spec) and not spec.get('query'):
        raise ServiceError('search_query_required', '请补充本次知乎搜索词', 422)
    route=ROUTES.get(spec.get('executor', 'builtin'))
    missing=[x for x in needed(spec) if not route or x not in route['capabilities']]
    if missing:
        labels=list(dict.fromkeys(LABELS.get(x, '所需操作') for x in missing))
        raise ServiceError('capability_missing', '还不能完成'+ '、'.join(labels)+'。请调整要求或选择其他工具。', 409)

def operation_change(before, after):
    """Plain-language review data derived from saved and proposed specs, not model prose."""
    if 'required_capabilities' not in before:return {'added': [], 'removed': []}
    old=validate(before['required_capabilities'])
    new=validate(after.get('required_capabilities', []))
    labels=lambda values:[LABELS.get(x, '其他操作') for x in values]
    return {'added': labels([x for x in new if x not in old]),
            'removed': labels([x for x in old if x not in new])}

def route(proposal, previous=None, *, require_declaration=False, connected=None):
    """Route a proposed general task; never change the requested action to a guide.

    Legacy saved/proposed tasks without capability declarations retain their old
    route. This is not a semantic guarantee that a model captured every operation.
    """
    if proposal.get('intent') not in ('new', 'modify'):return proposal
    current=(previous or {}) if proposal.get('intent')=='modify' else {}
    if proposal.get('task_type', current.get('task_type'))!='general':return proposal
    if require_declaration and not proposal.get('required_capabilities'):
        return {'intent': 'clarify', 'reply': '请补充这次要完成的操作和交付物。'}
    if proposal.get('requested_executor') is not None and not isinstance(proposal['requested_executor'],str):
        raise ServiceError('invalid_executor', '请重新说明希望使用的工具', 422)
    if proposal.get('requested_executor') is not None and proposal['requested_executor'] not in ROUTES:
        return {'intent': 'clarify', 'reply': '这个工具还没有接入。要换用已连接的工具吗？',
                'required_capabilities': validate(proposal.get('required_capabilities', current.get('required_capabilities', [])))}
    if 'required_capabilities' not in proposal and 'required_capabilities' not in current and 'requested_executor' not in proposal:return proposal
    required=validate(proposal.get('required_capabilities', current.get('required_capabilities', [])))
    prior=validate(current.get('required_capabilities', []))
    removed=[]
    if 'capability_change' in proposal:
        change=proposal['capability_change']
        if not current or not isinstance(change,dict) or set(change)!={'remove'}:
            raise ServiceError('invalid_capability_change', '请重新说明要取消哪些操作', 422)
        removed=validate(change['remove'])
        if any(x not in prior or x in required for x in removed):
            raise ServiceError('invalid_capability_change', '保留与取消的要求有冲突，请重新核对', 422)
    if current:required=list(dict.fromkeys([*[x for x in prior if x not in removed], *required]))
    spec={**current, **proposal, 'required_capabilities': required}
    if 'zhihu_search' in removed and spec.get('query'):
        return {'intent': 'clarify', 'reply': '要取消知乎检索吗？请同时清空搜索词。', 'required_capabilities': required}
    if 'zhihu_search' in needed(spec) and not spec.get('query'):
        return {'intent': 'clarify', 'reply': '这次希望在知乎搜索什么？', 'required_capabilities': required}
    requested=proposal.get('requested_executor')
    output=spec.get('output_format')
    candidates=[key for key,value in ROUTES.items()
                if all(x in value['capabilities'] for x in needed(spec))
                and (not output or output==value['output_format'])
                and (requested is None or key==requested)]
    if not candidates:
        return {'intent': 'clarify', 'reply': '现有工具还不能完整完成这件事。要调整要求，还是保留原要求稍后处理？', 'required_capabilities': required}
    if not current and requested is None and connected is not None:
        ready=[key for key in candidates if key in connected]
        if ready:candidates=ready
    preferred=spec.get('executor', 'builtin')
    selected=preferred if preferred in candidates else candidates[0]
    return {**proposal, 'required_capabilities': required, 'executor': selected,
            'output_format': ROUTES[selected]['output_format']}
