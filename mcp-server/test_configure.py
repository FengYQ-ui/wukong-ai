import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import httpx
import configure

class LoginTests(unittest.TestCase):
    def test_login_saves_only_token_after_read_check(self):
        seen=[]
        def handler(request):
            seen.append(request.url.path)
            if request.url.path == '/login':
                self.assertEqual(json.loads(request.content)['type'],2)
                return httpx.Response(200,json={'code':0,'data':{'adminToken':'test-session'}})
            self.assertEqual(request.headers['Admin-Token'],'test-session')
            return httpx.Response(200,json={'code':0,'data':{}})
        client=httpx.Client(base_url=configure.BASE,transport=httpx.MockTransport(handler))
        with tempfile.TemporaryDirectory() as folder, patch.object(configure,'ROOT',Path(folder)), patch.object(configure.httpx,'Client',return_value=client):
            configure.configure('local-user','never-save-password')
            content=(Path(folder)/'.env').read_text()
            self.assertIn('test-session',content)
            self.assertNotIn('never-save-password',content)
            self.assertNotIn('local-user',content)
        self.assertEqual(seen,['/login','/crmCustomer/queryPageList'])
    def test_failed_login_preserves_existing_config(self):
        client=httpx.Client(base_url=configure.BASE,transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'code':400})))
        with tempfile.TemporaryDirectory() as folder, patch.object(configure,'ROOT',Path(folder)), patch.object(configure.httpx,'Client',return_value=client):
            path=Path(folder)/'.env'
            path.write_text('old-config')
            with self.assertRaises(ValueError):configure.configure('user','password')
            self.assertEqual(path.read_text(),'old-config')

if __name__=='__main__':unittest.main()
