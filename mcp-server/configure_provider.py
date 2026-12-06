"""Configure the provider explicitly selected by the user."""
from pathlib import Path
from getpass import getpass
import json
import httpx
ROOT=Path(__file__).parent
BASE='https://maas.qianwenaiapi.com/compatible-mode/v1'

def main():
    print('模型供应商配置')
    print('目标地址：'+BASE)
    print('请使用该供应商发放的 API Key，不是 DeepSeek 官网密钥。')
    print('验证会发送一条简短测试消息和工具定义，可能产生少量 API 费用。')
    print('不会发送 CRM 记录；密钥输入不回显。')
    model=input('模型 ID（请从供应商控制台复制准确的调用名称）: ').strip()
    key=getpass('该供应商的 API Key: ').strip()
    if not model or not key:
        print('模型 ID 或密钥为空，未保存。');return 1
    if not key.isascii() or any(c.isspace() for c in key):
        print('密钥含空格或非英文字符，请只粘贴密钥本身。未保存。');return 1
    payload={'model':model,'messages':[{'role':'user','content':'Reply OK. Do not call any tools.'}],'stream':False,'max_tokens':128,'tools':[{'type':'function','function':{'name':'connection_test','description':'Connection test only','parameters':{'type':'object','properties':{}}}}]}
    try:
        with httpx.Client(timeout=60,trust_env=False,follow_redirects=False) as client:
            r=client.post(BASE+'/chat/completions',headers={'Authorization':'Bearer '+key},json=payload)
    except httpx.TimeoutException:
        print('供应商请求超时，未保存。请检查网络或稍后重试。');return 1
    except httpx.HTTPError:
        print('无法连接供应商，未保存。请检查网络或接口地址。');return 1
    if r.status_code != 200:
        hints={400:'请检查模型 ID 和该模型是否支持 tools 参数。',401:'此供应商拒绝了密钥，请核对是否为该平台发放的完整密钥。',402:'请检查供应商账户余额。',403:'请检查账户或模型访问权限。',404:'请核对模型 ID 和接口路径。',429:'额度或请求频率受限，请检查供应商控制台。'}
        print('HTTP '+str(r.status_code)+'：'+hints.get(r.status_code,'供应商响应异常，请稍后重试。')+' 未保存。');return 1
    try:
        body=r.json()
        if not isinstance(body['choices'][0]['message'],dict):raise ValueError()
    except (ValueError,KeyError,TypeError,IndexError):
        print('响应不符合 Chat Completions 格式，未保存。');return 1
    values={'MODEL_BASE_URL':BASE,'MODEL_NAME':model,'MODEL_API_KEY':key}
    temp=ROOT/'model.env.tmp'
    temp.write_text(''.join(k+'='+json.dumps(v)+'\n' for k,v in values.items()),encoding='utf-8')
    temp.replace(ROOT/'model.env')
    print('供应商连接测试成功，配置已保存。')
    print('工作台下次对话将自动读取新配置，无需重启。真实 CRM 工具调用能力仍需后续联调。')
    print('请回到聊天回复：供应商配置成功。')
    return 0
if __name__=='__main__':raise SystemExit(main())
