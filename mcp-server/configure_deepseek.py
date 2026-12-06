from pathlib import Path
from getpass import getpass
import json
import httpx
ROOT=Path(__file__).parent

def check_key(key):
    try:
        r=httpx.get('https://api.deepseek.com/models',headers={'Authorization':'Bearer '+key},timeout=30,trust_env=False)
    except httpx.TimeoutException:
        return None,'连接超时，未保存。网络可能暂时不稳定，请稍后重试。'
    except httpx.HTTPError:
        return None,'网络或 TLS 连接失败，未保存。请检查网络或代理状态后重试。'
    if r.status_code != 200:
        reasons={401:'官方接口拒绝了此密钥。请重新复制 DeepSeek 开放平台的完整 API Key，确认不是登录密码，也不是其他服务商的密钥。',402:'账户余额不足，请检查 DeepSeek 开放平台账户。',403:'访问被拒绝，请检查账户权限。',429:'请求频率受限，请稍后再试。'}
        return None,'HTTP '+str(r.status_code)+'：'+reasons.get(r.status_code,'服务响应异常，请稍后重试。')+' 配置未保存。'
    try:
        body=r.json()
        models=[x['id'] for x in body['data'] if isinstance(x,dict) and isinstance(x.get('id'),str)]
        if not models:raise ValueError()
    except (ValueError,KeyError,TypeError):
        return None,'接口已连接，但模型列表格式异常或为空，未保存。'
    return models,None

def main():
    print('DeepSeek 本机配置（不会显示或记录密钥）')
    print('请从 https://platform.deepseek.com 的 API Keys 页面复制完整密钥。')
    print('这不是 DeepSeek 登录密码。输入不显示字符；可右键粘贴，再按回车。')
    key=getpass('DeepSeek API Key: ').strip()
    if not key:
        print('没有收到密钥，未保存。请确认粘贴后再按回车。');return 1
    if not key.isascii() or any(ch.isspace() for ch in key) or any(ch in key for ch in '\"\''):
        print('输入包含空格、引号或非英文字符，未发送。请只复制密钥本身。');return 1
    models,error=check_key(key)
    if error:print(error);return 1
    preferred=['deepseek-flash','deepseek-chat','deepseek-v4-pro']
    model=next((m for m in preferred if m in models),models[0])
    print('密钥验证成功。选用可用模型：'+model)
    values={'MODEL_BASE_URL':'https://api.deepseek.com','MODEL_NAME':model,'MODEL_API_KEY':key}
    temp=ROOT/'model.env.tmp'
    temp.write_text(''.join(k+'='+json.dumps(v)+'\n' for k,v in values.items()),encoding='utf-8')
    temp.replace(ROOT/'model.env')
    print('配置成功。对话指令和工具定义将发给 DeepSeek，并按 API 用量计费。')
    print('请回到聊天回复：DeepSeek 配置成功。无需重新登录 CRM。')
    return 0
if __name__=='__main__':raise SystemExit(main())
