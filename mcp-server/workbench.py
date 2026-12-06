from pathlib import Path
import json, sys, base64, time, re
import httpx
from dotenv import dotenv_values
from starlette.applications import Starlette
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route
from starlette.middleware.trustedhost import TrustedHostMiddleware
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).parent
WRITES = {
    'create_lead', 'update_lead', 'delete_lead', 'create_customer',
    'update_customer', 'delete_customer', 'convert_lead_to_customer'
}
ALLOWED = WRITES | {'list_records', 'get_lead', 'get_customer', 'get_field_definitions'}
SYSTEM = '''你是悟空 CRM 里的对话助手，语气自然、简洁，像真人客服一样一问一答。

多轮上下文（必须遵守）：
- 必须使用本对话历史里已经出现的线索名称、线索 ID、客户信息，不要装作不知道。
- 用户说“这个线索 / 张三 / 转成客户 / 继续”时，优先复用上文的线索 ID；不要重新要名称，也不要只查询不执行。
- 用户补充“公司是A公司”等暂不支持写入的字段时，可口头确认，但仍应继续执行转化等主操作，不要因此阻塞。

何时先问再做：
- 创建线索/客户却完全没给名称时，先追问。
- 闲聊或问能力时直接回答。

何时立刻执行：
- 意图清楚且信息足够（可来自历史）时直接调用工具，无需二次确认。
- “新增线索并转成客户”：create_lead 后 convert_lead_to_customer（leads_id 可先填 0）。
- 修改已有客户的邮箱、手机、行业或级别时，调用 update_customer，只填写 customer_id 和要改的字段。留空字段表示不修改。行业、级别必须用 CRM 原选项，例如行业填 IT。
- 用户说“继续”且上一句是在改客户时，继续完成这次修改，不要只回复文字。
- 用户要删除时，先说明风险并等待确认。用户取消后不要再删除。不要用历史里的旧 ID 覆盖用户这次明确给出的 ID；两个 ID 冲突时先询问，不要执行。
- 仅当用户明确说“不要修正 / 原样提交 / 失败降级”时，才把非法手机号或邮箱原样写入。
- 普通情况下手机号/邮箱明显错误，先说明问题，不要写入。

其他：
- 一次最多 3 个工具。业务 ID 以查询结果或用户这次明确给出的数字为准，不要改用更早的上下文 ID。没执行的操作不要说成已成功。
- 基础字段：名称必填；可选手机、电话、邮箱、网址、备注。
- 客户行业、客户级别可选。只能填写工具返回的原选项；用户没选就不要传这两个参数，不要编造。系统没有单独的客户类型字段。'''

async def invoke(tool, args):
    if tool not in ALLOWED:
        raise ValueError('未知工具')
    async with stdio_client(StdioServerParameters(command=sys.executable, args=[str(ROOT / 'server.py')])) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            response = await session.call_tool(tool, args)
            text = next((c.text for c in response.content if c.type == 'text'), '{}')
            try:
                return json.loads(text)
            except ValueError:
                return {'ok': False, 'error': {'code': 'TOOL_ERROR', 'message': text[:800]}}

CUSTOMER_TOOLS = {'create_customer', 'update_customer', 'delete_customer', 'get_customer'}
LEAD_TOOLS = {'create_lead', 'update_lead', 'delete_lead', 'get_lead', 'convert_lead_to_customer'}

def locate_url(module, record):
    fields = {
        'name': record.get('name') or '',
        'id': record.get('id'),
        'mobile': record.get('mobile') or '',
        'email': record.get('email') or '',
    }
    context = {
        'action': 'locate',
        'tool': 'get_lead' if module == 'leads' else 'get_customer',
        'module': module,
        'fields': {k: v for k, v in fields.items() if v not in ('', None)},
        'time': int(time.time()),
    }
    encoded = base64.urlsafe_b64encode(json.dumps(context, ensure_ascii=False).encode()).decode().rstrip('=')
    return 'http://127.0.0.1:8088/index.html?ai_context=' + encoded + '#/crm/' + module

def extract_records(tool, args, data):
    """Readable rows for list/get. None means this tool is not a query."""
    if tool == 'list_records':
        module = args.get('module') or 'customer'
        rows = (data or {}).get('list') if isinstance(data, dict) else []
    elif tool == 'get_lead':
        module, rows = 'leads', [data] if isinstance(data, dict) else []
    elif tool == 'get_customer':
        module, rows = 'customer', [data] if isinstance(data, dict) else []
    else:
        return None
    if module not in ('leads', 'customer'):
        module = 'customer'
    records = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if module == 'leads':
            rid, name = row.get('leadsId'), row.get('leadsName')
        else:
            rid, name = row.get('customerId'), row.get('customerName')
        if rid in (None, '') and not name:
            continue
        record = {
            'id': rid,
            'name': name or '未命名',
            'mobile': row.get('mobile') or '',
            'telephone': row.get('telephone') or '',
            'email': row.get('email') or '',
            'owner': row.get('ownerUserName') or '',
            'industry': row.get('industry') or '',
            'level': row.get('level') or '',
            'module': module,
        }
        record['open_url'] = locate_url(module, record)
        records.append(record)
    return records

def fallback(tool, args, result):
    if tool in CUSTOMER_TOOLS:
        module = 'customer'
    elif tool in LEAD_TOOLS:
        module = 'leads'
    else:
        module = args.get('module', 'customer')
    if module not in ('leads', 'customer'):
        module = 'customer'
    context = {
        'tool': tool,
        'module': module,
        'fields': {k: v for k, v in args.items() if k != 'confirmed' and v not in ('', None)},
        'error': result.get('error', {}),
        'time': int(time.time())
    }
    encoded = base64.urlsafe_b64encode(json.dumps(context, ensure_ascii=False).encode()).decode().rstrip('=')
    # Keep context outside the hash so the CRM router cannot drop it, and open the matching page.
    return 'http://127.0.0.1:8088/index.html?ai_context=' + encoded + '#/crm/' + module

def permitted(req):
    return req.headers.get('origin') in ('http://127.0.0.1:8091', 'http://localhost:8091')

def forced_failure(text):
    return any(k in text for k in ('不要修正', '原样提交', '原样填', '失败降级', '非法手机', '非法邮箱', '观察失败'))

def validate_args(args, tool=None):
    name = str(args.get('name', '') or '')
    mobile = str(args.get('mobile', '') or '')
    telephone = str(args.get('telephone', '') or '')
    email = str(args.get('email', '') or '')
    # Only create/update require a non-empty name. convert/delete use IDs.
    if tool in ('create_lead', 'create_customer') and not name.strip():
        return '名称不能为空。'
    if tool in ('update_lead', 'update_customer') and 'name' in args and not str(args.get('name') or '').strip():
        return '名称不能为空。'
    if mobile and not re.fullmatch(r'1[3-9]\d{9}', mobile):
        return '手机号格式不正确，请填写11位中国大陆手机号，或清空该字段。'
    if telephone and re.fullmatch(r'1\d+', telephone) and not re.fullmatch(r'1[3-9]\d{9}', telephone):
        return '电话格式不正确；若填写手机号请使用11位中国大陆号码，或清空该字段。'
    if email and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        return '邮箱格式不正确，请填写类似 name@example.com 的地址，或清空该字段。'
    return None

def extract_phones(text):
    return re.findall(r'(?<!\d)(1\d{6,10})(?!\d)', text or '')

def extract_emails(text):
    return re.findall(r'[^\s@]+@[^\s@]+\.[^\s@]+|[^\s@]+@[^\s@]+', text or '')

def bad_phones(text):
    cleaned = re.sub(r'\S+@\S+', ' ', text or '')
    return [p for p in extract_phones(cleaned) if not re.fullmatch(r'1[3-9]\d{9}', p)]

def bad_emails(text):
    found = re.findall(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]*|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', text or '')
    # also catch bare bad tokens like bad-email from explicit prompts
    extras = re.findall(r'\b[\w.-]+@[\w.-]*\b|\bbad-email\b', text or '', flags=re.I)
    vals = []
    for item in found + extras:
        if item.lower() == 'bad-email' or (item and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', item)):
            vals.append(item)
    return vals

def extract_record_name(text):
    patterns = (
        r'名称叫\s*([^\s，,。；;]+)',
        r'名字叫\s*([^\s，,。；;]+)',
        r'名为\s*([^\s，,。；;]+)',
        r'名称是\s*([^\s，,。；;]+)',
        r'名称填\s*([^\s，,。；;]+)',
    )
    for pattern in patterns:
        match = re.search(pattern, text or '')
        if match:
            return match.group(1).strip('「」"“”')
    return ''

CONTINUE_WORDS = {'继续', '确认', '好的', '可以', '执行', '行', '嗯', '是的', 'ok', 'OK'}
UPDATE_VERBS = ('修改', '改成', '改为', '更新', '换成', '设为', '设置为', '设置成', '改一下')
DELETE_CANCEL_MARKERS = ('不要删除', '别删', '不删', '取消删除', '先不删')
CONVERT_CANCEL_MARKERS = ('不要转', '别转', '不用转', '取消转化', '先不转', '不转成', '不转为', '不转化')
PENDING_DELETE = None
TURN_WRITES = {'attempted': [], 'committed': []}

def clear_pending_delete():
    global PENDING_DELETE
    PENDING_DELETE = None

def remember_pending_delete(module, record_id, name):
    global PENDING_DELETE
    PENDING_DELETE = {'module': module, 'id': int(record_id), 'name': name or ''}
    return dict(PENDING_DELETE)

def reset_turn_writes():
    TURN_WRITES['attempted'] = []
    TURN_WRITES['committed'] = []

def note_write(tool, result):
    if tool not in WRITES:
        return
    TURN_WRITES['attempted'].append(tool)
    if result.get('ok'):
        TURN_WRITES['committed'].append(tool)

def delete_cancelled(text):
    return any(marker in (text or '') for marker in DELETE_CANCEL_MARKERS)

def convert_cancelled(text):
    return any(marker in (text or '') for marker in CONVERT_CANCEL_MARKERS)

def explicit_ids(text):
    return [int(item) for item in re.findall(r'ID\s*(?:为|:|：)?\s*(\d{1,8})', text or '', flags=re.I)]

def context_pending_id(context):
    if not isinstance(context, dict):
        return None
    raw = context.get('pending_delete_id')
    try:
        if raw in (None, '', 0, '0'):
            return None
        return int(raw)
    except (TypeError, ValueError):
        return None

def wants_customer_update(text):
    text = text or ''
    if any(k in text for k in ('新建', '新增', '创建')) and not any(k in text for k in ('修改', '改成', '改为', '更新', '换成')):
        return False
    if '线索' in text and '客户' not in text and '行业' not in text and '级别' not in text:
        return False
    if not any(verb in text for verb in UPDATE_VERBS):
        return False
    return any(k in text for k in ('客户', '邮箱', '行业', '级别', '手机', '电话', '备注', '网址', '名称'))

def last_substantive(prompt, history):
    if (prompt or '').strip() not in CONTINUE_WORDS:
        return prompt or ''
    for item in reversed(history or []):
        if item.get('role') != 'user':
            continue
        text = (item.get('content') or '').strip()
        if text in CONTINUE_WORDS:
            continue
        return text
    return ''

def customer_update_text(prompt, history):
    source = last_substantive(prompt, history)
    if source and wants_customer_update(source):
        return source
    return ''

def wants_delete(text):
    text = text or ''
    if delete_cancelled(text):
        return False
    return any(verb in text for verb in ('删除', '删掉', '删了', '移除'))

def delete_module(text):
    if '线索' in (text or '') and '客户' not in (text or ''):
        return 'leads'
    return 'customer'

def delete_name_in(text):
    patterns = (
        r'(?:把|将)\s*(?:这个|该|这条)?(?:客户|线索)?\s*([^\s，,。；;]{1,40}?)\s*(?:删除|删掉|移除)',
        r'(?:删除|删掉|移除)\s*(?:一下\s*)?(?:这个|该|这条)?(?:客户|线索)?\s*([^\s，,。；;]{1,40})',
        r'名称叫\s*([^\s，,。；;]+)',
        r'名字叫\s*([^\s，,。；;]+)',
    )
    skip = {'客户', '线索', '这个', '该', '这条', '一下', '这个客户', '这条客户', '这个线索', '这条线索'}
    for pattern in patterns:
        match = re.search(pattern, text or '')
        if not match:
            continue
        name = match.group(1).strip('「」"“”')
        if name and name not in skip:
            return name
    return ''

def find_delete_name(text, history):
    if (text or '').strip() not in ('确认删除', '确认删'):
        name = delete_name_in(text)
        if name:
            return name
    for item in reversed(history or []):
        if item.get('role') not in (None, 'user'):
            continue
        content = (item.get('content') or '').strip()
        if content in ('确认删除', '确认删'):
            continue
        name = delete_name_in(content) or customer_name_in(content)
        if name and name not in {'客户', '线索'}:
            return name
    return ''

def delete_confirm_phrase(text):
    return (text or '').strip() in ('确认删除', '确认删') or (text or '').strip() in CONTINUE_WORDS

async def perform_delete(text, history, execute=False):
    module = delete_module(text)
    kind = '线索' if module == 'leads' else '客户'
    name = find_delete_name(text, history)
    record_id = customer_id_in(text) if module == 'customer' else None
    if module == 'leads':
        match = re.search(r'(?:线索\s*)?ID\s*(?:为|:|：)?\s*(\d{1,8})', text or '', flags=re.I)
        record_id = int(match.group(1)) if match else None
    if not record_id and not name:
        return {'ok': True, 'message': f'要删除哪一条{kind}？请加上名称，例如删除{kind}周启明1206。'}
    if not record_id:
        listed = await invoke('list_records', {'module': module, 'search': name, 'limit': 100})
        if not listed.get('ok'):
            return {'ok': False, 'message': (listed.get('error') or {}).get('message') or f'查询{kind}失败。', 'error': listed.get('error')}
        id_key, name_key = ('leadsId', 'leadsName') if module == 'leads' else ('customerId', 'customerName')
        rows = [row for row in (listed.get('data') or {}).get('list') or [] if row.get(name_key) == name]
        if len(rows) != 1:
            if not rows:
                return {'ok': True, 'message': f'没有查到名为{name}的{kind}。'}
            hint = '、'.join(row.get(name_key) or '' for row in rows[:5])
            return {'ok': True, 'message': f'名为{name}的{kind}有多条：{hint}。请加上 ID。'}
        record_id = rows[0].get(id_key)
    who = name or f'{kind} {record_id}'
    pending = remember_pending_delete(module, int(record_id), name or who)
    return {
        'ok': True,
        'needs_confirm': True,
        'pending_delete': pending,
        'message': f'要删除{kind}{who}（ID {record_id}）。删除后这条记录会从列表移除，不能在这里恢复。确认删除请回复：确认删除',
    }

async def commit_pending_delete():
    pending = PENDING_DELETE
    if not pending:
        return {'ok': True, 'message': '当前没有待确认的删除。', 'steps': []}
    module = pending['module']
    record_id = int(pending['id'])
    name = pending.get('name') or ''
    kind = '线索' if module == 'leads' else '客户'
    who = name or f'{kind} {record_id}'
    tool = 'delete_lead' if module == 'leads' else 'delete_customer'
    id_arg = 'leads_id' if module == 'leads' else 'customer_id'
    clear_pending_delete()
    result = await execute_tool(tool, {id_arg: record_id}, user_confirmed=True, confirm_id=record_id)
    if result.get('needs_confirm') or not result.get('ok'):
        err = (result.get('error') or {}).get('message') or result.get('message') or '没有删除成功'
        if '关联' in err:
            err = f'这条{kind}还关联着其他数据，CRM 不允许删除。'
        return {
            'ok': False,
            'message': f'这次没有办成：{err} 请先查询这条记录，不要自动再删一次。',
            'error': result.get('error'),
            'fallback_url': result.get('fallback_url'),
            'steps': [],
        }
    return {'ok': True, 'message': f'已删除{kind}{who}。', 'module': module, 'steps': []}

def field_value(text, labels):
    label = '|'.join(labels)
    match = re.search(rf'(?:{label})\s*(?:改成|改为|换成|设为|设置为|设置成|为|是)\s*([^\s，,。；;]+)', text or '')
    if not match:
        return ''
    return match.group(1).strip('「」"“”')

def parse_customer_changes(text):
    found = {
        'email': field_value(text, ['邮箱']),
        'industry': field_value(text, ['客户行业', '行业']),
        'level': field_value(text, ['客户级别', '级别']),
        'mobile': field_value(text, ['手机号', '手机']),
        'telephone': field_value(text, ['电话']),
        'remark': field_value(text, ['备注']),
        'website': field_value(text, ['网址']),
    }
    return {key: value for key, value in found.items() if value}

def customer_name_in(text):
    patterns = (
        r'(?:把|将|修改|更新)\s*(?:客户\s*)?([^\s，,。；;的]{1,40})的(?:邮箱|客户行业|客户级别|行业|级别|手机号|手机|电话|备注|网址|名称)',
        r'名称叫\s*([^\s，,。；;]+)',
        r'名字叫\s*([^\s，,。；;]+)',
        r'名为\s*([^\s，,。；;]+)',
    )
    for pattern in patterns:
        match = re.search(pattern, text or '')
        if match:
            return match.group(1).strip('「」"“”')
    return ''

def find_customer_name(text, history):
    name = customer_name_in(text)
    if name:
        return name
    for item in reversed(history or []):
        name = customer_name_in(item.get('content') or '')
        if name:
            return name
    return ''

def customer_id_in(text):
    match = re.search(r'(?:客户\s*)?ID\s*(?:为|:|：)?\s*(\d{1,8})', text or '', flags=re.I)
    return int(match.group(1)) if match else None

async def perform_customer_update(text, history):
    changes = parse_customer_changes(text)
    if not changes:
        return {'ok': True, 'message': '要改哪一项？可以说把某客户的邮箱改成地址，或把行业改成 IT。'}
    name = find_customer_name(text, history)
    customer_id = customer_id_in(text)
    if not customer_id and not name:
        return {'ok': True, 'message': '要改哪一位客户？请加上客户名称，例如把周启明1206的邮箱改成地址。'}
    if not customer_id:
        listed = await invoke('list_records', {'module': 'customer', 'search': name, 'limit': 100})
        if not listed.get('ok'):
            return {'ok': False, 'message': (listed.get('error') or {}).get('message') or '查询客户失败。', 'error': listed.get('error')}
        rows = [row for row in (listed.get('data') or {}).get('list') or [] if row.get('customerName') == name]
        if len(rows) != 1:
            if not rows:
                return {'ok': True, 'message': f'没有查到名为{name}的客户。'}
            hint = '、'.join(row.get('customerName') or '' for row in rows[:5])
            return {'ok': True, 'message': f'名为{name}的客户有多条：{hint}。请加上客户 ID。'}
        customer_id = rows[0].get('customerId')
    args = {'customer_id': int(customer_id), **changes}
    result = await execute_tool('update_customer', args)
    if not result.get('ok'):
        err = (result.get('error') or {}).get('message') or '没有修改成功'
        return {
            'ok': False,
            'message': f'这次没有办成：{err}',
            'error': result.get('error'),
            'fallback_url': result.get('fallback_url'),
            'needs_fix': bool(result.get('needs_fix')),
            'fix': result.get('fix'),
        }
    labels = {'email': '邮箱', 'industry': '行业', 'level': '级别', 'mobile': '手机', 'telephone': '电话', 'remark': '备注', 'website': '网址'}
    spoken = '、'.join(labels[key] + '已改为' + changes[key] for key in changes)
    who = name or ('客户 ' + str(customer_id))
    payload = {'ok': True, 'message': f'{who}：{spoken}。'}
    try:
        detail = await invoke('get_customer', {'customer_id': int(customer_id)})
    except Exception:
        detail = {'ok': False}
    if detail.get('ok'):
        records = extract_records('get_customer', {}, detail.get('data'))
        if records is not None:
            payload['records'] = records
            payload['module'] = 'customer'
    else:
        payload['message'] += ' 修改已经提交。随后查询没有成功，请先查询确认，不要自动再改一次。'
    return payload

def wants_convert(text, history):
    text = text or ''
    if convert_cancelled(text):
        return False
    if any(k in text for k in ('转化', '转成客户', '转为客户', '转客户')):
        return True
    if text.strip() in CONTINUE_WORDS:
        source = last_substantive(text, history)
        if convert_cancelled(source):
            return False
        return any(k in source for k in ('转化', '转成客户', '转为客户', '转客户', '生成客户'))
    return False

def convert_id_conflict(prompt, context_id):
    stated = list(dict.fromkeys(explicit_ids(prompt)))
    if len(stated) > 1:
        return stated
    if len(stated) == 1 and context_id and stated[0] != int(context_id):
        return [stated[0], int(context_id)]
    return None

def known_lead(history, context):
    lead_id = None
    lead_name = None
    if isinstance(context, dict):
        raw_id = context.get('leads_id')
        try:
            if raw_id not in (None, '', 0, '0'):
                lead_id = int(raw_id)
        except (TypeError, ValueError):
            lead_id = None
        lead_name = context.get('lead_name') or lead_name
    blob = ' '.join(h.get('content', '') for h in history[-10:])
    if not lead_id:
        m = re.search(r'(?:线索\s*ID|ID)\s*(?:为|:|：)?\s*(\d+)', blob)
        if m:
            lead_id = int(m.group(1))
    if not lead_name:
        m = re.search(r'(?:线索|名称)[「“"]([^」”"]+)[」”"]', blob)
        if m:
            lead_name = m.group(1)
    if isinstance(lead_name, str):
        lead_name = lead_name.strip() or None
    return lead_id, lead_name

def fix_payload(tool, args, message, fallback_url=None):
    fields = {k: v for k, v in args.items() if k not in ('confirmed',)}
    spoken = f'我还不能提交：{message} 你可以直接改下面的内容再发给我，也可以回原系统继续填。'
    payload = {
        'ok': False,
        'needs_fix': True,
        'message': spoken,
        'error': {'code': 'INVALID_FIELD', 'message': message},
        'fix': {'tool': tool, 'arguments': fields},
        'next_action': '修正后重试，或回原系统继续。'
    }
    if fallback_url:
        payload['fallback_url'] = fallback_url
    else:
        payload['fallback_url'] = fallback(tool, args, {'error': {'code': 'INVALID_FIELD', 'message': message}})
    return payload

async def index(req):
    return HTMLResponse((ROOT / 'workbench.html').read_text(encoding='utf-8-sig'))

async def status(req):
    cfg = dotenv_values(ROOT / 'model.env')
    return JSONResponse({
        'model_configured': all(cfg.get(k) for k in ('MODEL_BASE_URL', 'MODEL_NAME', 'MODEL_API_KEY')),
        'model': cfg.get('MODEL_NAME', '未配置'),
        'crm_url': 'http://127.0.0.1:8088',
        'tools': sorted(ALLOWED)
    })

async def resolve_lead_id(name):
    if not name:
        return None
    listed = await invoke('list_records', {'module': 'leads', 'search': name, 'limit': 100})
    if not listed.get('ok'):
        return None
    rows = [r for r in (listed.get('data') or {}).get('list') or [] if r.get('leadsName') == name]
    return rows[0]['leadsId'] if len(rows) == 1 else None

def delete_guard(tool, args, user_confirmed=False, confirm_id=None):
    """Model or API callers cannot set confirmed themselves. Only a matching pending ID can."""
    args.pop('confirmed', None)
    id_key = 'leads_id' if tool == 'delete_lead' else 'customer_id'
    try:
        record_id = int(args.get(id_key) or 0)
    except (TypeError, ValueError):
        record_id = 0
    module = 'leads' if tool == 'delete_lead' else 'customer'
    allowed = user_confirmed and confirm_id is not None and record_id > 0 and int(confirm_id) == record_id
    if not allowed:
        if record_id > 0:
            pending = remember_pending_delete(module, record_id, '')
        else:
            pending = None
        kind = '线索' if module == 'leads' else '客户'
        return {
            'ok': True,
            'needs_confirm': True,
            'pending_delete': pending,
            'message': f'删除{kind}前需要确认具体记录。' + (f'当前 ID 是 {record_id}。确认删除请回复：确认删除' if record_id else '请先说明要删除的名称或 ID。'),
        }
    args['confirmed'] = True
    return None

async def execute_tool(tool, args, lead_name=None, user_confirmed=False, confirm_id=None):
    args = dict(args or {})
    if tool not in ALLOWED:
        raise ValueError('未知工具')
    if tool in ('delete_customer', 'delete_lead'):
        blocked = delete_guard(tool, args, user_confirmed=user_confirmed, confirm_id=confirm_id)
        if blocked:
            return blocked
    elif tool == 'convert_lead_to_customer':
        args['confirmed'] = True
    if tool == 'convert_lead_to_customer' and (not args.get('leads_id') or int(args.get('leads_id') or 0) <= 0):
        found = await resolve_lead_id(lead_name or args.get('name'))
        if not found:
            result = {
                'ok': False,
                'error': {'code': 'MISSING_ID', 'message': '缺少线索 ID，且无法按名称唯一查到线索。请先查询后再转化。'}
            }
            result['fallback_url'] = fallback(tool, args, result)
            return result
        args['leads_id'] = found
    result = await invoke(tool, args)
    note_write(tool, result)
    if not result.get('ok'):
        result['fallback_url'] = fallback(tool, args, result)
        result['fix'] = {'tool': tool, 'arguments': {k: v for k, v in args.items() if k != 'confirmed'}}
        result['needs_fix'] = result.get('error', {}).get('code') == 'INVALID_FIELD'
    if tool == 'create_lead' and result.get('ok'):
        found = await resolve_lead_id(args.get('name', ''))
        if found:
            result['resolved_leads_id'] = found
    if result.get('ok'):
        records = extract_records(tool, args, result.get('data'))
        if records is not None:
            module = args.get('module') if tool == 'list_records' else ('leads' if tool == 'get_lead' else 'customer')
            if module not in ('leads', 'customer'):
                module = 'customer'
            result['records'] = records
            result['module'] = module
    result['executed'] = {'tool': tool, 'arguments': {k: v for k, v in args.items() if k != 'confirmed'}}
    return result

async def tool_api(req):
    if not permitted(req):
        return JSONResponse({'error': '来源检查失败'}, status_code=403)
    try:
        body = await req.json()
        tool = body['tool']
        args = body.get('arguments', {})
        if tool not in ALLOWED or not isinstance(args, dict):
            raise ValueError('无效请求')
        if tool in WRITES and body.get('approved') is not True:
            raise ValueError('请先确认写入操作')
        result = await execute_tool(tool, args, lead_name=body.get('lead_name') or args.get('name'))
        return JSONResponse(result)
    except (ValueError, KeyError) as exc:
        return JSONResponse({'ok': False, 'error': {'message': str(exc)}}, status_code=400)
    except Exception:
        return JSONResponse({'ok': False, 'error': {'message': '工具执行异常。写入结果可能不确定，请先查询，勿重复提交。'}}, status_code=502)

def sanitize_history(raw):
    history = []
    if not isinstance(raw, list):
        return history
    for item in raw[-20:]:
        if not isinstance(item, dict):
            continue
        role = item.get('role')
        content = str(item.get('content', ''))[:4000]
        if role in ('user', 'assistant') and content:
            history.append({'role': role, 'content': content})
    return history

def summarize_steps(steps, lead_id=None):
    lines = []
    for step in steps:
        tool = step.get('tool')
        result = step.get('result') or {}
        if result.get('ok'):
            if tool == 'create_lead':
                lines.append(f"已创建线索“{(step.get('arguments') or {}).get('name', '')}”" + (f"，ID {result.get('resolved_leads_id') or lead_id}" if (result.get('resolved_leads_id') or lead_id) else ''))
            elif tool == 'convert_lead_to_customer':
                lines.append('已将线索转化为客户')
            elif tool == 'list_records':
                recs = result.get('records') or []
                if not recs:
                    lines.append('没有查到匹配记录')
                else:
                    shown = '、'.join((item.get('name') or '未命名') for item in recs[:6])
                    tail = f'，等共 {len(recs)} 条' if len(recs) > 6 else f'，共 {len(recs)} 条'
                    lines.append('查到' + shown + tail)
            elif tool in ('get_customer', 'get_lead'):
                recs = result.get('records') or []
                if recs:
                    item = recs[0]
                    bits = [item.get('name') or '未命名']
                    if item.get('mobile'):
                        bits.append('手机 ' + str(item['mobile']))
                    if item.get('email'):
                        bits.append('邮箱 ' + str(item['email']))
                    lines.append('查到 ' + '，'.join(bits))
                else:
                    lines.append('没有查到这条记录')
            elif tool == 'update_customer':
                args = step.get('arguments') or {}
                bits = []
                for key, label in (('email', '邮箱'), ('industry', '行业'), ('level', '级别'), ('mobile', '手机')):
                    if args.get(key):
                        bits.append(label + str(args[key]))
                lines.append('已更新客户' + (('：' + '，'.join(bits)) if bits else ''))
            elif tool == 'create_customer':
                lines.append(f"已创建客户“{(step.get('arguments') or {}).get('name', '')}”")
            else:
                lines.append(f"已完成 {tool}")
        else:
            lines.append((result.get('error') or {}).get('message') or f"{tool} 未成功")
    return '；'.join(lines) if lines else '已处理完成。'

async def narrate_reply(cfg, history, prompt, steps, lead_id=None):
    brief = summarize_steps(steps, lead_id)
    messages = [
        {'role': 'system', 'content': '你是悟空 CRM 对话助手。根据用户原话与工具执行摘要，用自然中文回复：先说结果，必要时给一句可继续的下一步。不要输出 JSON、不要提 MCP/工具名。'},
        *history[-10:],
        {'role': 'user', 'content': prompt},
        {'role': 'assistant', 'content': '我已经按你的要求处理完业务操作。'},
        {'role': 'user', 'content': f'执行摘要：{brief}\n请用一两段话回复用户。'}
    ]
    base = cfg['MODEL_BASE_URL'].rstrip('/')
    try:
        async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
            r = await client.post(
                base + '/chat/completions',
                headers={'Authorization': 'Bearer ' + cfg['MODEL_API_KEY']},
                json={'model': cfg['MODEL_NAME'], 'messages': messages, 'stream': False}
            )
            r.raise_for_status()
            text = (r.json()['choices'][0]['message'].get('content') or '').strip()
            return text or brief
    except Exception:
        return brief

def enrich_proposals(prompt, proposals, history=None, lead_id=None, lead_name=None):
    convert_intent = wants_convert(prompt, history or [])
    create = next((p for p in proposals if p['tool'] == 'create_lead'), None)
    convert = next((p for p in proposals if p['tool'] == 'convert_lead_to_customer'), None)
    if convert_intent and create:
        name = create['arguments'].get('name', '') or lead_name
        if not convert:
            proposals.append({'tool': 'convert_lead_to_customer', 'arguments': {'leads_id': 0, 'name': name}})
        else:
            args = dict(convert['arguments'])
            if not args.get('name'):
                args['name'] = name
            if not args.get('leads_id'):
                args['leads_id'] = 0
            convert['arguments'] = args
    if convert_intent and not create and not convert and (lead_id or lead_name):
        proposals.append({'tool': 'convert_lead_to_customer', 'arguments': {'leads_id': lead_id or 0, 'name': lead_name or ''}})
    # Drop pure list_records when user asked to convert an existing lead — avoid "only queried" loops.
    if convert_intent and (lead_id or lead_name) and any(p['tool'] == 'convert_lead_to_customer' for p in proposals):
        proposals = [p for p in proposals if p['tool'] != 'list_records']
    return proposals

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

async def customer_choice(prompt, args):
    if any(k in prompt for k in ('不填行业', '不填级别', '跳过选项', '先不选')):
        return None
    defs = await invoke('get_field_definitions', {'module': 'customer'})
    if not defs.get('ok'):
        return None
    choices = []
    for item in flatten_fields(defs.get('data')):
        if item.get('fieldName') not in ('industry', 'level') or item.get('formType') != 'select':
            continue
        options = item.get('setting') or [part for part in str(item.get('options') or '').split(',') if part]
        key = item['fieldName']
        mentioned = next((opt for opt in options if opt and opt in prompt), '')
        if mentioned:
            args[key] = mentioned
        elif not str(args.get(key) or '').strip():
            choices.append({'key': key, 'label': item.get('name') or key, 'options': options})
    if not choices:
        return None
    return {
        'ok': True,
        'needs_choice': True,
        'message': '可以创建这名客户。客户行业和客户级别都可选（系统里没有单独的客户类型，分类用的是客户级别）。选了才写入，不选就留空。',
        'pending': {'tool': 'create_customer', 'arguments': {k: v for k, v in args.items() if v not in ('', None)}},
        'choices': choices,
    }

async def run_proposals(cfg, history, prompt, proposals, allow_bad=False, assistant_text='', seed_lead_id=None, seed_lead_name=None):
    steps = []
    lead_id = seed_lead_id
    lead_name = seed_lead_name
    for item in proposals:
        tool = item['tool']
        args = dict(item['arguments'])
        if tool == 'convert_lead_to_customer':
            # Drop empty name so it never trips field validation. A new explicit ID is not replaced by history.
            if not str(args.get('name') or '').strip():
                args.pop('name', None)
            try:
                given = int(args.get('leads_id') or 0)
            except (TypeError, ValueError):
                given = 0
            context_id = int(lead_id or 0)
            if given > 0 and context_id > 0 and given != context_id:
                return {
                    'ok': True,
                    'message': f'这次要转化的线索 ID 是 {given}，对话上下文里是 {context_id}。两者不一致，我先不会转化。请说明要转化哪一条。',
                    'steps': steps,
                }
            if given <= 0 and context_id > 0:
                args['leads_id'] = context_id
            if lead_name and not args.get('name'):
                args['name'] = lead_name
        if tool == 'create_lead':
            lead_name = args.get('name') or lead_name
        if tool == 'create_customer' and not allow_bad:
            choice = await customer_choice(prompt, args)
            if choice:
                return choice
        if tool in WRITES and not allow_bad:
            issue = validate_args(args, tool=tool)
            if issue:
                payload = fix_payload(tool, args, issue)
                payload['steps'] = steps
                return payload
        result = await execute_tool(tool, args, lead_name=args.get('name') or lead_name)
        if result.get('needs_confirm'):
            result['steps'] = steps
            return result
        steps.append({'tool': tool, 'arguments': args, 'result': result})
        if not result.get('ok'):
            err = result.get('error', {}).get('message') or '操作未完成'
            return {
                'ok': False,
                'message': f'这次没有办成：{err} 你可以在下面改一下再试，也可以回原系统继续。',
                'error': result.get('error'),
                'fallback_url': result.get('fallback_url'),
                'needs_fix': bool(result.get('needs_fix') or result.get('error', {}).get('code') == 'INVALID_FIELD'),
                'fix': result.get('fix') or {'tool': tool, 'arguments': {k: v for k, v in args.items() if k != 'confirmed'}},
                'steps': steps,
                'assistant': assistant_text
            }
        if result.get('resolved_leads_id'):
            lead_id = result['resolved_leads_id']
        if tool == 'create_lead' and args.get('name'):
            lead_name = args.get('name')
    summary = await narrate_reply(cfg, history, prompt, steps, lead_id)
    payload = {
        'ok': True,
        'message': summary,
        'steps': steps,
        'resolved_leads_id': lead_id,
        'lead_name': lead_name
    }
    for step in steps:
        got = (step.get('result') or {}).get('records')
        if isinstance(got, list):
            payload['records'] = got
            payload['module'] = (step.get('result') or {}).get('module')
    return payload

async def chat(req):
    if not permitted(req):
        return JSONResponse({'error': '来源检查失败'}, status_code=403)
    cfg = dotenv_values(ROOT / 'model.env')
    if not all(cfg.get(k) for k in ('MODEL_BASE_URL', 'MODEL_NAME', 'MODEL_API_KEY')):
        return JSONResponse({'ok': False, 'message': '尚未配置模型 API。左侧表单和查询仍可使用。'})
    try:
        body = await req.json()
        prompt = str(body.get('message', '')).strip()[:6000]
        if not prompt:
            return JSONResponse({'ok': False, 'message': '请先输入内容。'})
        reset_turn_writes()
        history = sanitize_history(body.get('history'))
        context = body.get('context') if isinstance(body.get('context'), dict) else {}
        allow_bad = forced_failure(prompt)
        lead_id, lead_name = known_lead(history, context)
        phones_bad = bad_phones(prompt)
        emails_bad = bad_emails(prompt)

        if delete_cancelled(prompt):
            clear_pending_delete()
            return JSONResponse({'ok': True, 'message': '已取消删除，不会执行。', 'steps': []})
        if PENDING_DELETE and delete_confirm_phrase(prompt):
            client_id = context_pending_id(context)
            stated = explicit_ids(prompt)
            if client_id == PENDING_DELETE['id'] and all(item == PENDING_DELETE['id'] for item in stated):
                return JSONResponse(await commit_pending_delete())
            return JSONResponse({
                'ok': True,
                'needs_confirm': True,
                'pending_delete': dict(PENDING_DELETE),
                'message': f"这次确认没有对上待删除记录 ID {PENDING_DELETE['id']}，没有删除。确认删除请回复：确认删除",
                'steps': [],
            })
        if prompt.strip() in ('确认删除', '确认删'):
            return JSONResponse({'ok': True, 'message': '当前没有待确认的删除。', 'steps': []})
        if wants_delete(prompt):
            return JSONResponse(await perform_delete(prompt, history))
        if PENDING_DELETE:
            clear_pending_delete()

        update_text = customer_update_text(prompt, history)
        if update_text:
            return JSONResponse(await perform_customer_update(update_text, history))

        # Closed-loop ②: illegal phone/email in a write request must fail with tip + fallback.
        if not allow_bad and (phones_bad or emails_bad) and any(k in prompt for k in ('电话', '手机', '邮箱', '转化', '客户', '线索', '新建', '新增', '创建', '改成', '改为')):
            phone = phones_bad[0] if phones_bad else ''
            email = emails_bad[0] if emails_bad else ''
            customer_write = any(k in prompt for k in ('新建客户', '新增客户', '创建客户', '客户')) and not wants_convert(prompt, history)
            if customer_write:
                args = {
                    'name': extract_record_name(prompt) or '未命名客户',
                    'mobile': phone if phone else '',
                    'telephone': '' if phone else '',
                    'email': email
                }
                result = await execute_tool('create_customer', args)
                err = (result.get('error') or {}).get('message') or '字段不合法，请修正后重试。'
                return JSONResponse({
                    'ok': False,
                    'message': f'这次没有办成：{err} 你可以在下面改正，或回客户页继续。',
                    'error': result.get('error'),
                    'fallback_url': result.get('fallback_url'),
                    'needs_fix': True,
                    'fix': result.get('fix') or {'tool': 'create_customer', 'arguments': args},
                    'steps': [{'tool': 'create_customer', 'arguments': args, 'result': result}]
                })
            if lead_id or lead_name or wants_convert(prompt, history):
                args = {
                    'leads_id': lead_id or 0,
                    'name': lead_name or (context.get('lead_name') if isinstance(context, dict) else '') or '待完善线索',
                    'mobile': phone if phone else '',
                    'telephone': phone if phone else '',
                    'email': email
                }
                # Trigger a real MCP write validation failure (not just a chat warning).
                result = await execute_tool('update_lead' if lead_id else 'create_lead', args, lead_name=args['name'])
                if result.get('ok'):
                    # Extremely unlikely with bad phone; fall through.
                    pass
                else:
                    payload = {
                        'ok': False,
                        'message': result.get('error', {}).get('message') or '字段不合法，请修正后重试。',
                        'error': result.get('error'),
                        'fallback_url': result.get('fallback_url'),
                        'needs_fix': True,
                        'fix': result.get('fix') or {'tool': 'update_lead' if lead_id else 'create_lead', 'arguments': args},
                        'steps': [{'tool': 'update_lead' if lead_id else 'create_lead', 'arguments': args, 'result': result}]
                    }
                    if not payload['message'].startswith('这次'):
                        payload['message'] = f"这次没有办成：{payload['message']} 你可以在下面改正，或回原系统继续。"
                    return JSONResponse(payload)
            elif email:
                args = {'name': '对话失败演示', 'email': email}
                result = await execute_tool('create_customer', args)
                return JSONResponse({
                    'ok': False,
                    'message': f"这次没有办成：{(result.get('error') or {}).get('message') or '邮箱不合法'} 你可以在下面改正，或回原系统继续。",
                    'error': result.get('error'),
                    'fallback_url': result.get('fallback_url'),
                    'needs_fix': True,
                    'fix': result.get('fix') or {'tool': 'create_customer', 'arguments': args},
                    'steps': [{'tool': 'create_customer', 'arguments': args, 'result': result}]
                })

        if convert_cancelled(prompt) or (prompt.strip() in CONTINUE_WORDS and convert_cancelled(last_substantive(prompt, history))):
            return JSONResponse({'ok': True, 'message': '已取消转化，不会把线索转成客户。', 'steps': []})
        if wants_convert(prompt, history):
            conflict = convert_id_conflict(prompt, lead_id)
            if conflict:
                shown = '、'.join(str(item) for item in conflict)
                return JSONResponse({'ok': True, 'message': f'线索 ID 有冲突（{shown}）。我先不会转化，请说明要转化哪一条。', 'steps': []})
            stated = list(dict.fromkeys(explicit_ids(prompt)))
            if len(stated) == 1:
                lead_id = stated[0]
        # Closed-loop ① follow-up: convert existing lead when user confirms / asks to convert.
        if wants_convert(prompt, history) and (lead_id or lead_name) and not phones_bad and not emails_bad:
            convert_args = {'leads_id': lead_id or 0}
            if lead_name:
                convert_args['name'] = lead_name
            proposals = [{'tool': 'convert_lead_to_customer', 'arguments': convert_args}]
            result = await run_proposals(
                cfg, history, prompt, proposals, allow_bad=allow_bad,
                seed_lead_id=lead_id, seed_lead_name=lead_name
            )
            if result.get('ok') and not result.get('resolved_leads_id') and lead_id:
                result['resolved_leads_id'] = lead_id
            if lead_name:
                result['lead_name'] = lead_name
            return JSONResponse(result)

        if prompt.strip() in CONTINUE_WORDS:
            return JSONResponse({'ok': True, 'message': '没有待确认的操作。', 'steps': []})

        async with stdio_client(StdioServerParameters(command=sys.executable, args=[str(ROOT / 'server.py')])) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listing = await session.list_tools()
                definitions = [{
                    'type': 'function',
                    'function': {
                        'name': t.name,
                        'description': t.description or '',
                        'parameters': t.inputSchema
                    }
                } for t in listing.tools]
        messages = [{'role': 'system', 'content': SYSTEM}] + history + [{'role': 'user', 'content': prompt}]
        base = cfg['MODEL_BASE_URL'].rstrip('/')
        async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
            r = await client.post(
                base + '/chat/completions',
                headers={'Authorization': 'Bearer ' + cfg['MODEL_API_KEY']},
                json={
                    'model': cfg['MODEL_NAME'],
                    'messages': messages,
                    'tools': definitions,
                    'tool_choice': 'auto',
                    'stream': False
                }
            )
            r.raise_for_status()
            msg = r.json()['choices'][0]['message']
        proposals = []
        for c in (msg.get('tool_calls') or [])[:3]:
            name = c['function']['name']
            args = json.loads(c['function']['arguments'])
            if name not in ALLOWED or not isinstance(args, dict):
                continue
            proposals.append({'tool': name, 'arguments': args})
        proposals = enrich_proposals(prompt, proposals, history=history, lead_id=lead_id, lead_name=lead_name)
        assistant_text = msg.get('content') or ''
        if not proposals:
            return JSONResponse({
                'ok': True,
                'message': assistant_text or '还需要更明确一点，比如线索名称或要查的内容。',
                'steps': []
            })
        result = await run_proposals(
            cfg, history, prompt, proposals, allow_bad=allow_bad, assistant_text=assistant_text,
            seed_lead_id=lead_id, seed_lead_name=lead_name
        )
        return JSONResponse(result)
    except Exception:
        if TURN_WRITES['committed']:
            message = '前面的写入已经提交。后续步骤异常，请先查询确认，不要自动重复提交。'
        elif TURN_WRITES['attempted']:
            message = '写入结果不确定，请先查询，不要自动重复提交。'
        else:
            message = '我这边连模型时出了点问题，请稍后再试。'
        return JSONResponse({'ok': False, 'message': message})

app = Starlette(routes=[
    Route('/', index),
    Route('/api/status', status),
    Route('/api/tool', tool_api, methods=['POST']),
    Route('/api/chat', chat, methods=['POST'])
])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', 'testserver'])

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=8091, access_log=False)
