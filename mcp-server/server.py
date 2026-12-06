"""Local Wukong CRM MCP adapter. No direct database writes."""
import os, re
from pathlib import Path
from typing import Literal, Optional
import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

ROOT = Path(__file__).parent
load_dotenv(ROOT / '.env')
BASE = os.getenv('CRM_BASE_URL', 'http://127.0.0.1:8088').rstrip('/')
mcp = FastMCP('Wukong CRM', host='127.0.0.1', port=8090)

def error(code, message, module='customer'):
    return {'ok': False, 'error': {'code': code, 'message': message},
            'next_action': '修正字段后重试；如登录失效，请在本机重新配置令牌。',
            'crm_url': BASE + '/index.html#/crm/' + module,
            'context_prefill_supported': False}

def request(path, payload, module='customer'):
    token = os.getenv('CRM_TOKEN', '').strip()
    if not token:
        return error('AUTH_REQUIRED', '请先运行 configure.cmd，在本机配置 CRM 登录令牌。', module)
    try:
        with httpx.Client(timeout=30, trust_env=False, follow_redirects=False) as client:
            r = client.post(BASE + path, json=payload, headers={'Admin-Token': token})
            r.raise_for_status()
            data = r.json()
        if not isinstance(data, dict):
            return error('UPSTREAM_ERROR', 'CRM返回了非预期响应。', module)
        if str(data.get('code')) == '302':
            result = error('AUTH_REQUIRED', '工作台的 CRM 授权已失效，请运行本机登录程序；已填写的内容无需清空。', module)
            result['next_action'] = '运行 configure.cmd 重新授权后，先查询已有记录，避免重复创建。'
            return result
        if data.get('code') != 0:
            return error(str(data.get('code', 'CRM_ERROR')), str(data.get('msg', 'CRM调用失败')), module)
        return {'ok': True, 'data': data.get('data')}
    except (httpx.HTTPError, ValueError):
        return error('UPSTREAM_ERROR', 'CRM连接失败或响应异常；写入结果可能不确定，请先查询，勿自动重复提交。', module)

def validate(name, mobile, email, telephone=''):
    if not name or not name.strip(): return '名称不能为空。'
    if mobile and not re.fullmatch(r'1[3-9]\d{9}', mobile): return '手机号格式不正确，请填写11位中国大陆手机号，或清空该字段。'
    if telephone and re.fullmatch(r'1\d+', telephone) and not re.fullmatch(r'1[3-9]\d{9}', telephone):
        return '电话格式不正确；若填写手机号请使用11位中国大陆号码，或清空该字段。'
    if email and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email): return '邮箱格式不正确，请填写类似 name@example.com 的地址，或清空该字段。'
    return None

def flatten_fields(data):
    found = []
    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict) and node.get('fieldName'):
            found.append(node)
    walk(data)
    return found

def select_catalog(module='customer'):
    """Real CRM dropdowns. Empty means the caller should not write the field."""
    result = request('/crm'+module.title()+'/field', {}, module)
    if not result.get('ok'):
        return result
    catalog = {}
    for item in flatten_fields(result.get('data')):
        if item.get('fieldName') not in ('industry', 'level') or item.get('formType') != 'select':
            continue
        options = item.get('setting') or [part for part in str(item.get('options') or '').split(',') if part]
        catalog[item['fieldName']] = {
            'fieldId': item.get('fieldId'),
            'name': item.get('name'),
            'type': item.get('type'),
            'fieldType': item.get('fieldType'),
            'options': options,
        }
    return {'ok': True, 'data': catalog}

def option_labels(item):
    raw = item.get('setting') or [part for part in str(item.get('options') or '').split(',') if part]
    labels = []
    for opt in raw:
        if isinstance(opt, dict):
            labels.append(str(opt.get('value') or opt.get('name') or ''))
        else:
            labels.append(str(opt))
    return [label for label in labels if label]

def pick_value(new, old):
    text = str(new).strip() if new not in (None, '') else ''
    if text:
        return text
    if old in (None, ''):
        return ''
    return str(old)

def custom_field_entries(module, current, overrides):
    """Rebuild custom fields so an update does not wipe industry, level or source."""
    result = request('/crm' + module.title() + '/field', {}, module)
    if not result.get('ok'):
        return None, result
    fields = []
    for item in flatten_fields(result.get('data')):
        if item.get('fieldType') == 1:
            continue
        key = item.get('fieldName')
        if not key:
            continue
        if overrides.get(key):
            value = overrides[key]
        else:
            value = pick_value('', current.get(key))
        if not value:
            continue
        options = option_labels(item) if item.get('formType') == 'select' else []
        if options and value not in options and value.endswith('行业') and value[:-2] in options:
            value = value[:-2]
        if options and value not in options:
            if overrides.get(key):
                label = item.get('name') or key
                return None, error('INVALID_FIELD', label + '不在可选范围内。请从下列选项选择：' + '、'.join(options), module)
            continue
        fields.append({
            'fieldId': item.get('fieldId'),
            'fieldName': key,
            'name': item.get('name') or key,
            'type': item.get('type'),
            'fieldType': item.get('fieldType'),
            'value': value,
        })
    return fields, None

def merge_optional(new, old):
    """None means the caller did not send the field. An empty string is an explicit clear."""
    if new is None:
        if old in (None, ''):
            return ''
        return str(old)
    return str(new)

def update_lead_record(record_id, name=None, mobile=None, email=None, telephone=None, remark=None):
    if record_id <= 0:
        return error('INVALID_ID', 'ID必须为正整数。', 'leads')
    current_result = request('/crmLeads/queryById/' + str(record_id), {}, 'leads')
    if not current_result.get('ok'):
        return current_result
    current = current_result.get('data') or {}
    if not isinstance(current, dict):
        return error('UPSTREAM_ERROR', '没有读到这条线索，无法修改。', 'leads')
    merged_name = merge_optional(name, current.get('leadsName'))
    merged_mobile = merge_optional(mobile, current.get('mobile'))
    merged_email = merge_optional(email, current.get('email'))
    merged_telephone = merge_optional(telephone, current.get('telephone'))
    merged_remark = merge_optional(remark, current.get('remark'))
    issue = validate(
        merged_name,
        merged_mobile if mobile is not None else '',
        merged_email if email is not None else '',
        merged_telephone if telephone is not None else '',
    )
    if issue:
        return error('INVALID_FIELD', issue, 'leads')
    entity = {
        'leadsId': record_id,
        'leadsName': merged_name,
        'mobile': merged_mobile,
        'email': merged_email,
        'telephone': merged_telephone,
        'remark': merged_remark,
    }
    if current.get('batchId'):
        entity['batchId'] = current.get('batchId')
    fields, failed = custom_field_entries('leads', current, {})
    if failed:
        return failed
    return request('/crmLeads/update', {'entity': entity, 'field': fields}, 'leads')

def update_customer_record(record_id, name='', mobile='', email='', telephone='', remark='', website='', industry='', level=''):
    if record_id <= 0:
        return error('INVALID_ID', 'ID必须为正整数。')
    current_result = request('/crmCustomer/queryById/' + str(record_id), {})
    if not current_result.get('ok'):
        return current_result
    current = current_result.get('data') or {}
    if not isinstance(current, dict):
        return error('UPSTREAM_ERROR', '没有读到这名客户，无法修改。')
    # Only validate fields the caller is actually changing. An old phone must not block an email or industry edit.
    issue = validate(
        pick_value(name, current.get('customerName')),
        mobile if str(mobile or '').strip() else '',
        email if str(email or '').strip() else '',
        telephone if str(telephone or '').strip() else '',
    )
    if issue:
        return error('INVALID_FIELD', issue)
    entity = {
        'customerId': record_id,
        'customerName': pick_value(name, current.get('customerName')),
        'mobile': pick_value(mobile, current.get('mobile')),
        'email': pick_value(email, current.get('email')),
        'telephone': pick_value(telephone, current.get('telephone')),
        'remark': pick_value(remark, current.get('remark')),
        'website': pick_value(website, current.get('website')),
    }
    if current.get('batchId'):
        entity['batchId'] = current.get('batchId')
    overrides = {'industry': str(industry or '').strip(), 'level': str(level or '').strip()}
    fields, failed = custom_field_entries('customer', current, overrides)
    if failed:
        return failed
    return request('/crmCustomer/update', {'entity': entity, 'field': fields})

def select_fields(module, industry='', level=''):
    wanted = {'industry': (industry or '').strip(), 'level': (level or '').strip()}
    if not any(wanted.values()):
        return [], None
    catalog = select_catalog(module)
    if not catalog.get('ok'):
        return None, catalog
    fields = []
    for key, value in wanted.items():
        if not value:
            continue
        info = catalog['data'].get(key) or {}
        options = info.get('options') or []
        label = info.get('name') or key
        if value not in options:
            return None, error('INVALID_FIELD', label + '不在可选范围内。请从下列选项选择，或不填：' + '、'.join(options), module)
        fields.append({
            'fieldId': info.get('fieldId'),
            'fieldName': key,
            'name': label,
            'type': info.get('type'),
            'fieldType': info.get('fieldType'),
            'value': value,
        })
    return fields, None

def save(module, name, mobile='', email='', telephone='', remark='', record_id=None, website='', industry='', level=''):
    if record_id is not None and module == 'customer':
        return update_customer_record(record_id, name, mobile, email, telephone, remark, website, industry, level)
    issue = validate(name, mobile, email, telephone)
    if issue: return error('INVALID_FIELD', issue, module)
    entity = {module+'Name': name.strip(), 'mobile': mobile, 'email': email, 'telephone': telephone, 'remark': remark}
    fields = []
    if module == 'customer':
        entity['website'] = website or ''
        built, failed = select_fields(module, industry, level)
        if failed:
            return failed
        fields = built
    if record_id is not None:
        if record_id <= 0: return error('INVALID_ID', 'ID必须为正整数。', module)
        entity[module+'Id'] = record_id
    return request('/crm'+module.title()+'/'+('update' if record_id else 'add'), {'entity': entity, 'field': fields}, module)

@mcp.tool()
def get_field_definitions(module: Literal['leads', 'customer']) -> dict:
    """读取CRM真实字段及下拉选项；行业、级别必须使用这里的原文，不得编造。"""
    return request('/crm'+module.title()+'/field', {}, module)

@mcp.tool()
def create_lead(name: str, mobile: str='', email: str='', telephone: str='', remark: str='') -> dict:
    """新增线索；仅名称必填。对应原系统线索新建表单的基础字段。"""
    return save('leads', name, mobile, email, telephone, remark)

@mcp.tool()
def get_lead(leads_id: int) -> dict:
    """查询一条线索详情。"""
    if leads_id <= 0: return error('INVALID_ID', 'ID必须为正整数。', 'leads')
    return request('/crmLeads/queryById/'+str(leads_id), {}, 'leads')

@mcp.tool()
def update_lead(leads_id: int, name: Optional[str]=None, mobile: Optional[str]=None, email: Optional[str]=None, telephone: Optional[str]=None, remark: Optional[str]=None) -> dict:
    """更新线索。未传入的字段保持原值；传入空字符串才会清空该字段。"""
    return update_lead_record(leads_id, name, mobile, email, telephone, remark)

@mcp.tool()
def delete_lead(leads_id: int, confirmed: bool=False) -> dict:
    """删除线索，需用户明确确认，仅删除指定ID。"""
    if not confirmed: return error('CONFIRMATION_REQUIRED', '请先让用户确认要删除的线索名称和ID。', 'leads')
    if leads_id <= 0: return error('INVALID_ID', 'ID必须为正整数。', 'leads')
    return request('/crmLeads/deleteByIds', [leads_id], 'leads')

@mcp.tool()
def convert_lead_to_customer(leads_id: int, confirmed: bool=False) -> dict:
    """使用CRM原生转化接口；必须先向用户展示线索并获得确认。"""
    if not confirmed: return error('CONFIRMATION_REQUIRED', '请用户确认将指定线索转化为客户。', 'leads')
    if leads_id <= 0: return error('INVALID_ID', 'ID必须为正整数。', 'leads')
    return request('/crmLeads/transfer', [leads_id], 'leads')

@mcp.tool()
def create_customer(name: str, mobile: str='', email: str='', telephone: str='', remark: str='', website: str='', industry: str='', level: str='') -> dict:
    """新增客户。名称必填。industry=客户行业，level=客户级别；必须是CRM原选项，留空则不写入。"""
    return save('customer', name, mobile, email, telephone, remark, website=website, industry=industry, level=level)

@mcp.tool()
def get_customer(customer_id: int) -> dict:
    """查询客户详情。"""
    if customer_id <= 0: return error('INVALID_ID', 'ID必须为正整数。')
    return request('/crmCustomer/queryById/'+str(customer_id), {})

@mcp.tool()
def list_records(module: Literal['customer', 'leads']='customer', page: int=1, limit: int=15, search: str='') -> dict:
    """分页查询客户或线索，最多100条。"""
    if page < 1 or not 1 <= limit <= 100: return error('INVALID_PAGE', '页码须大于0，每页1至100条。', module)
    return request('/crm'+module.title()+'/queryPageList', {'page':page, 'limit':limit, 'search':search}, module)

@mcp.tool()
def update_customer(customer_id: int, name: str='', mobile: str='', email: str='', telephone: str='', remark: str='', website: str='', industry: str='', level: str='') -> dict:
    """更新客户。留空的字段保持原值，不会清空。industry、level 只能填 CRM 原选项，例如行业 IT。"""
    return save('customer', name, mobile, email, telephone, remark, customer_id, website=website, industry=industry, level=level)

@mcp.tool()
def delete_customer(customer_id: int, confirmed: bool=False) -> dict:
    """删除客户，需用户明确确认，仅删除指定ID。"""
    if not confirmed: return error('CONFIRMATION_REQUIRED', '请先让用户确认要删除的客户名称和ID。')
    if customer_id <= 0: return error('INVALID_ID', 'ID必须为正整数。')
    return request('/crmCustomer/deleteByIds', [customer_id])

if __name__ == '__main__':
    mcp.run(transport='stdio')
