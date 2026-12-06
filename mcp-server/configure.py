"""Interactive local CRM login. Passwords are never persisted or logged."""
from getpass import getpass
from pathlib import Path
import json
import httpx

ROOT = Path(__file__).resolve().parent
BASE = 'http://127.0.0.1:8088'

def configure(username, password):
    with httpx.Client(base_url=BASE, trust_env=False, timeout=30, follow_redirects=False) as client:
        response = client.post('/login', json={'username': username, 'password': password, 'loginType': 1, 'type': 2})
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or result.get('code') != 0:
            raise ValueError('登录失败，请核对 CRM 账号和密码；程序不会自动重复尝试。')
        data = result.get('data')
        token = data.get('adminToken') if isinstance(data, dict) else None
        if not isinstance(token, str) or not token.strip() or any(c in token for c in '\r\n'):
            raise ValueError('登录响应中未找到有效令牌，尚未保存配置。')
        check = client.post('/crmCustomer/queryPageList', headers={'Admin-Token': token}, json={'page': 1, 'limit': 1})
        check.raise_for_status()
        body = check.json()
        if not isinstance(body, dict) or body.get('code') != 0:
            raise ValueError('登录后未通过客户查询权限检查，尚未保存配置。')
    # Only the session token is saved; never the username or password.
    content = 'CRM_BASE_URL=' + BASE + '\nCRM_TOKEN=' + json.dumps(token, ensure_ascii=False) + '\n'
    temp = ROOT / '.env.tmp'
    temp.write_text(content, encoding='utf-8')
    temp.replace(ROOT / '.env')

def main():
    print('悟空 CRM — 本机登录授权')
    print('仅连接本机 http://127.0.0.1:8088，不经过代理。')
    print('工作台使用 CRM 的移动端登录通道，与浏览器 PC 登录分开；同账号移动端再次登录仍可能使它失效。')
    print('密码输入不显示字符，不会保存密码。登录令牌保存在本目录 .env，请勿分享。')
    username = input('CRM 账号: ').strip()
    password = getpass('CRM 密码（输入时不显示）: ')
    if not username or not password:
        print('账号或密码为空，未进行登录。')
        return 1
    try:
        configure(username, password)
    except ValueError as exc:
        print(str(exc))
        return 1
    except httpx.HTTPError:
        print('无法连接本机 CRM 或服务响应异常。请确认 CRM 页面可以打开，再重新运行。')
        return 1
    finally:
        password = None
    print('授权验证成功，已保存本机配置。请回到聊天回复“授权成功”。')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
