import json,base64,unittest
from unittest.mock import patch,AsyncMock
from starlette.testclient import TestClient
import workbench
class WorkbenchTests(unittest.TestCase):
 def setUp(self):
  self.client=TestClient(workbench.app);self.headers={'origin':'http://127.0.0.1:8091'}
  workbench.clear_pending_delete();workbench.reset_turn_writes()
  self.model=patch.object(workbench,'dotenv_values',return_value={'MODEL_BASE_URL':'http://127.0.0.1:9','MODEL_NAME':'test-model','MODEL_API_KEY':'test-key'})
  self.model.start();self.addCleanup(self.model.stop);self.addCleanup(workbench.clear_pending_delete)
 def test_cross_origin_blocked(self):
  with patch.object(workbench,'invoke',new_callable=AsyncMock) as invoke:
   self.assertEqual(self.client.post('/api/tool',json={'tool':'create_lead','approved':True}).status_code,403);invoke.assert_not_called()
 def test_write_requires_approval(self):
  with patch.object(workbench,'invoke',new_callable=AsyncMock) as invoke:
   self.assertEqual(self.client.post('/api/tool',headers=self.headers,json={'tool':'create_lead'}).status_code,400);invoke.assert_not_called()
 def test_error_preserves_context(self):
  with patch.object(workbench,'invoke',new_callable=AsyncMock,return_value={'ok':False,'error':{'code':'INVALID_FIELD','message':'手机号格式不正确'}}):
   r=self.client.post('/api/tool',headers=self.headers,json={'tool':'create_lead','approved':True,'arguments':{'name':'测试','mobile':'123'}}).json()
   encoded=r['fallback_url'].split('ai_context=')[1].split('#')[0];c=json.loads(base64.urlsafe_b64decode(encoded+'='*(-len(encoded)%4)))
   self.assertEqual(c['fields']['mobile'],'123');self.assertEqual(c['fields']['name'],'测试');self.assertIn('ai_context=',r['fallback_url']);self.assertIn('#/crm/leads',r['fallback_url'])
 def test_customer_failure_opens_customer_page(self):
  with patch.object(workbench,'invoke',new_callable=AsyncMock,return_value={'ok':False,'error':{'code':'INVALID_FIELD','message':'邮箱格式不正确'}}):
   r=self.client.post('/api/tool',headers=self.headers,json={'tool':'create_customer','approved':True,'arguments':{'name':'测试客户','email':'bad-email'}}).json()
   self.assertIn('#/crm/customer',r['fallback_url']);self.assertIn('ai_context=',r['fallback_url']);self.assertNotIn('#/crm/leads',r['fallback_url'])
 def test_list_returns_named_records_and_page_links(self):
  payload={'ok':True,'data':{'list':[{'customerId':14,'customerName':'林晓桐1206','mobile':'19181112097','email':'','ownerUserName':'admin','industry':'IT','level':'A（重点客户）'}],'totalRow':1}}
  with patch.object(workbench,'invoke',new_callable=AsyncMock,return_value=payload):
   r=self.client.post('/api/tool',headers=self.headers,json={'tool':'list_records','arguments':{'module':'customer','search':'1206','limit':15}}).json()
  self.assertTrue(r['ok']);self.assertEqual(r['module'],'customer');self.assertEqual(r['records'][0]['name'],'林晓桐1206')
  self.assertIn('#/crm/customer',r['records'][0]['open_url']);self.assertIn('ai_context=',r['records'][0]['open_url'])
  encoded=r['records'][0]['open_url'].split('ai_context=')[1].split('#')[0]
  context=json.loads(base64.urlsafe_b64decode(encoded+'='*(-len(encoded)%4)))
  self.assertEqual(context['action'],'locate');self.assertEqual(context['fields']['name'],'林晓桐1206');self.assertEqual(context['module'],'customer')
 def test_empty_list_is_explicit(self):
  with patch.object(workbench,'invoke',new_callable=AsyncMock,return_value={'ok':True,'data':{'list':[],'totalRow':0}}):
   r=self.client.post('/api/tool',headers=self.headers,json={'tool':'list_records','arguments':{'module':'leads','search':'没有这个名字','limit':15}}).json()
  self.assertTrue(r['ok']);self.assertEqual(r['records'],[]);self.assertEqual(r['module'],'leads')
 def test_unknown_tool_rejected(self):
  self.assertEqual(self.client.post('/api/tool',headers=self.headers,json={'tool':'shell'}).status_code,400)
 def test_missing_model_explicit(self):
  with patch.object(workbench,'dotenv_values',return_value={}):
   r=self.client.post('/api/chat',headers=self.headers,json={'message':'hi'}).json();self.assertFalse(r['ok'])
 def test_email_update_is_not_reported_as_bad_phone(self):
  calls=[]
  async def fake(tool, args):
   calls.append((tool, dict(args)))
   if tool=='list_records':
    return {'ok':True,'data':{'list':[{'customerId':17,'customerName':'周启明1206','mobile':'19181112098'}],'totalRow':1}}
   if tool=='get_customer':
    return {'ok':True,'data':{'customerId':17,'customerName':'周启明1206','mobile':'19181112098','email':'qi1918111@qq.com'}}
   return {'ok':True,'data':{'customerId':17}}
  with patch.object(workbench,'invoke',new=fake):
   r=self.client.post('/api/chat',headers=self.headers,json={'message':'把周启明1206的邮箱改成 qi1918111@qq.com','history':[],'context':{}}).json()
  self.assertTrue(r['ok'], r)
  self.assertNotIn('手机号格式', r.get('message',''))
  self.assertIn('邮箱已改为qi1918111@qq.com', r['message'])
  self.assertEqual([name for name,_ in calls], ['list_records','update_customer','get_customer'])
  self.assertEqual(calls[1][1].get('email'), 'qi1918111@qq.com')
  self.assertFalse(calls[1][1].get('mobile'))
 def test_continue_applies_industry_update(self):
  calls=[]
  async def fake(tool, args):
   calls.append((tool, dict(args)))
   if tool=='list_records':
    return {'ok':True,'data':{'list':[{'customerId':17,'customerName':'周启明1206'}],'totalRow':1}}
   if tool=='get_customer':
    return {'ok':True,'data':{'customerId':17,'customerName':'周启明1206','industry':'IT','mobile':'19181112098'}}
   return {'ok':True,'data':{'customerId':17}}
  history=[
   {'role':'user','content':'请直接新建客户，名称叫周启明1206，手机号19181112098。不要从线索转化。'},
   {'role':'assistant','content':'客户已创建。行业和级别都留空了。'},
   {'role':'user','content':'把行业改成IT'},
   {'role':'assistant','content':'好的，我继续处理。'},
  ]
  with patch.object(workbench,'invoke',new=fake):
   r=self.client.post('/api/chat',headers=self.headers,json={'message':'继续','history':history,'context':{}}).json()
  self.assertTrue(r['ok'], r)
  self.assertIn('行业已改为IT', r['message'])
  self.assertEqual(calls[1][0], 'update_customer')
  self.assertEqual(calls[1][1].get('industry'), 'IT')
  self.assertEqual(calls[1][1].get('customer_id'), 17)
 def test_delete_customer_warns_before_removing(self):
  calls=[]
  async def fake(tool, args):
   calls.append((tool, dict(args)))
   if tool=='list_records':
    return {'ok':True,'data':{'list':[{'customerId':21,'customerName':'周启明1206'}],'totalRow':1}}
   return {'ok':True,'data':None}
  with patch.object(workbench,'invoke',new=fake):
   r=self.client.post('/api/chat',headers=self.headers,json={'message':'删除客户周启明1206','history':[],'context':{}}).json()
  self.assertTrue(r['ok'], r)
  self.assertTrue(r.get('needs_confirm'))
  self.assertIn('不能在这里恢复', r['message'])
  self.assertIn('确认删除请回复', r['message'])
  self.assertNotIn('delete_customer', [name for name,_ in calls])
 def test_confirm_then_deletes(self):
  calls=[]
  async def fake(tool, args):
   calls.append((tool, dict(args)))
   if tool=='list_records':
    return {'ok':True,'data':{'list':[{'customerId':21,'customerName':'周启明1206'}],'totalRow':1}}
   return {'ok':True,'data':None}
  history=[
   {'role':'user','content':'删除客户周启明1206'},
   {'role':'assistant','content':'要删除客户周启明1206（ID 21）。删除后这条记录会从列表移除，不能在这里恢复。确认删除请回复：确认删除'},
  ]
  with patch.object(workbench,'invoke',new=fake):
   first=self.client.post('/api/chat',headers=self.headers,json={'message':'删除客户周启明1206','history':[],'context':{}}).json()
   self.assertEqual(first['pending_delete']['id'], 21)
   r=self.client.post('/api/chat',headers=self.headers,json={'message':'确认删除','history':history,'context':{'pending_delete_id':21}}).json()
  self.assertTrue(r['ok'], r)
  self.assertIn('已删除客户周启明1206', r['message'])
  self.assertEqual(calls[-1][0], 'delete_customer')
  self.assertEqual(calls[-1][1].get('customer_id'), 21)
  self.assertTrue(calls[-1][1].get('confirmed'))
 def test_cancel_then_ok_does_not_delete(self):
  calls=[]
  async def fake(tool, args):
   calls.append((tool, dict(args)))
   if tool=='list_records':
    return {'ok':True,'data':{'list':[{'customerId':21,'customerName':'周启明1206'}],'totalRow':1}}
   return {'ok':True,'data':None}
  with patch.object(workbench,'invoke',new=fake):
   self.client.post('/api/chat',headers=self.headers,json={'message':'删除客户周启明1206','history':[],'context':{}}).json()
   cancelled=self.client.post('/api/chat',headers=self.headers,json={'message':'不要删除了','history':[{'role':'user','content':'删除客户周启明1206'}],'context':{'pending_delete_id':21}}).json()
   later=self.client.post('/api/chat',headers=self.headers,json={'message':'好的','history':[{'role':'user','content':'删除客户周启明1206'},{'role':'assistant','content':'确认删除请回复：确认删除'},{'role':'user','content':'不要删除了'}],'context':{'pending_delete_id':21}}).json()
  self.assertIn('已取消删除', cancelled['message'])
  self.assertNotIn('已删除', later['message'])
  self.assertNotIn('delete_customer', [name for name,_ in calls])
 def test_negated_convert_does_not_run(self):
  self.assertFalse(workbench.wants_convert('不要转成客户', []))
  self.assertFalse(workbench.wants_convert('好的', [{'role':'user','content':'不要转成客户'}]))
  calls=[]
  async def fake(tool, args):
   calls.append(tool)
   return {'ok':True,'data':{}}
  with patch.object(workbench,'invoke',new=fake):
   r=self.client.post('/api/chat',headers=self.headers,json={'message':'不要转成客户','history':[],'context':{'leads_id':2}}).json()
  self.assertIn('不会把线索转成客户', r['message'])
  self.assertEqual(calls, [])
 def test_explicit_lead_id_is_not_replaced_by_context(self):
  calls=[]
  async def fake(tool, args):
   calls.append((tool, dict(args)))
   return {'ok':True,'data':{}}
  history=[{'role':'assistant','content':'线索 ID 为 2，已经建好。'}]
  with patch.object(workbench,'invoke',new=fake):
   r=self.client.post('/api/chat',headers=self.headers,json={'message':'把线索 ID 99 转成客户','history':history,'context':{'leads_id':2}}).json()
  self.assertIn('冲突', r['message'])
  self.assertNotIn('convert_lead_to_customer', [name for name,_ in calls])
 def test_direct_delete_call_still_needs_confirmation(self):
  with patch.object(workbench,'invoke',new_callable=AsyncMock) as invoke:
   r=self.client.post('/api/tool',headers=self.headers,json={'tool':'delete_customer','approved':True,'arguments':{'customer_id':21,'confirmed':True}}).json()
  self.assertTrue(r.get('needs_confirm'))
  invoke.assert_not_called()
  self.assertEqual(workbench.PENDING_DELETE['id'], 21)
 def test_query_failure_after_update_does_not_claim_unwritten(self):
  async def fake(tool, args):
   if tool=='list_records':
    return {'ok':True,'data':{'list':[{'customerId':17,'customerName':'周启明1206'}],'totalRow':1}}
   if tool=='update_customer':
    return {'ok':True,'data':{'customerId':17}}
   raise RuntimeError('query down')
  with patch.object(workbench,'invoke',new=fake):
   r=self.client.post('/api/chat',headers=self.headers,json={'message':'把周启明1206的邮箱改成 qi1918111@qq.com','history':[],'context':{}}).json()
  self.assertNotIn('没有写入', r.get('message',''))
  self.assertIn('修改已经提交', r['message'])
  self.assertIn('请先查询', r['message'])
 def test_create_sentence_is_not_an_update(self):
  self.assertFalse(workbench.wants_customer_update('请直接新建客户，名称叫周启明1206，邮箱填 bad-email，不要修正'))
  self.assertEqual(workbench.bad_phones('把邮箱改成 qi1918111@qq.com'), [])
 def test_validate_args_and_forced_failure(self):
  self.assertIsNotNone(workbench.validate_args({'name':'x','email':'bad-email'}))
  self.assertTrue(workbench.forced_failure('不要修正邮箱，直接提交以便观察失败降级'))
  self.assertFalse(workbench.forced_failure('帮我新建客户，邮箱 demo@example.com'))
if __name__=='__main__':unittest.main()
