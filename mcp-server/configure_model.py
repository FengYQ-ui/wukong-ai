import json
from getpass import getpass
from pathlib import Path
from urllib.parse import urlparse
root=Path(__file__).parent
print('配置兼容 OpenAI Chat Completions 的模型 API；密钥不显示，请勿发送到聊天。')
base=input('API Base URL（例如 https://api.deepseek.com）: ').strip().rstrip('/')
model=input('模型名称（以服务商控制台为准）: ').strip()
key=getpass('API Key（不回显）: ').strip()
u=urlparse(base)
if u.scheme!='https' or not u.netloc or u.username or u.query or u.fragment or not model or not key:
    raise SystemExit('配置无效：请输入 HTTPS API 地址、模型名称和密钥。')
values={'MODEL_BASE_URL':base,'MODEL_NAME':model,'MODEL_API_KEY':key}
(root/'model.env').write_text(''.join(k+'='+json.dumps(v)+'\n' for k,v in values.items()),encoding='utf-8')
print('配置已保存。工作台会在下次请求时读取；首次对话时会向该模型服务发送你的指令及工具定义。')
