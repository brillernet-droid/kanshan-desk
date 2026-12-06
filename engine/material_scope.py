"""Conservative reading limits, not authenticated file provenance or permissions.

Only fixed enum values are accepted. A marker never proves an untouched file,
grants an extra tool, or upgrades a user-provided source to verified evidence.
"""
import hashlib
from .providers import ServiceError

SCOPES = {
    'text_file': '文本文件正文（可能经编辑）；不包含其他附件或链接内容。',
    'word_body_tables': 'Word 正文与表格文字（可能经编辑）；未读取图片、自动编号、页眉页脚、脚注、批注及版式。',
}


def fields(material, text, url):
    value = material.get('reading_scope')
    if value is None:
        return {}
    if not isinstance(value, str) or value not in SCOPES:
        raise ServiceError('invalid_reading_scope', '资料读取范围不正确，请重新导入或粘贴正文。', 422)
    if not text.strip():
        return {}  # Removing text cannot turn an unread link into a read source.
    key = text + '\n' + url + '\nreading_scope:' + value
    return {'id': 'M' + hashlib.sha256(key.encode()).hexdigest()[:12],
            'reading_scope': value, 'scope': SCOPES[value]}
