import asyncio, unittest, sys
from unittest.mock import patch
from pathlib import Path
import server
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
class ValidationTests(unittest.TestCase):
 def test_invalid_mobile_never_calls_crm(self):
  with patch.object(server,'request') as req:
   r=server.create_lead('测试','13800138')
   self.assertFalse(r['ok']); req.assert_not_called()
 def test_email_and_empty_name(self):
  self.assertIsNotNone(server.validate('x','','bad-email'))
  self.assertIsNotNone(server.validate('  ','',''))
  self.assertIsNone(server.validate('x','',''))
  self.assertIn('邮箱', server.validate('客户','','a@b') or '')
  self.assertIsNotNone(server.validate('客户','','',telephone='19190000'))
 def test_confirmation(self):
  with patch.object(server,'request') as req:
   self.assertFalse(server.delete_customer(1)['ok'])
   self.assertFalse(server.delete_lead(1)['ok'])
   self.assertFalse(server.convert_lead_to_customer(1)['ok']); req.assert_not_called()
 def test_transfer_uses_native_endpoint(self):
  with patch.object(server,'request',return_value={'ok':True}) as req:
   server.convert_lead_to_customer(12,True)
   req.assert_called_once_with('/crmLeads/transfer',[12],'leads')
 def test_customer_update_keeps_phone_and_sets_email_or_industry(self):
  current={'customerId':17,'customerName':'周启明1206','mobile':'19181112098','email':None,'telephone':'','remark':'','website':'','batchId':'abc','industry':None,'level':None,'source':'促销'}
  fields=[[
   {'fieldName':'email','name':'邮箱','fieldType':1,'type':14,'formType':'email'},
   {'fieldName':'industry','name':'客户行业','fieldType':2,'type':3,'formType':'select','fieldId':1,'setting':['IT','金融业']},
   {'fieldName':'level','name':'客户级别','fieldType':2,'type':3,'formType':'select','fieldId':3,'setting':['A（重点客户）']},
   {'fieldName':'source','name':'客户来源','fieldType':2,'type':3,'formType':'select','fieldId':2,'setting':['促销']},
  ]]
  calls=[]
  def side(path, payload, module='customer'):
   calls.append((path, payload))
   if path.startswith('/crmCustomer/queryById/'): return {'ok':True,'data':dict(current)}
   if path.endswith('/field'): return {'ok':True,'data':fields}
   return {'ok':True,'data':{'customerId':17}}
  with patch.object(server,'request',side_effect=side):
   email_result=server.update_customer(17, email='qi1918111@qq.com')
   self.assertTrue(email_result['ok'])
   entity=calls[-1][1]['entity']
   self.assertEqual(entity['email'],'qi1918111@qq.com')
   self.assertEqual(entity['mobile'],'19181112098')
   self.assertEqual(entity['batchId'],'abc')
   self.assertEqual(entity['customerName'],'周启明1206')
   self.assertTrue(any(item['fieldName']=='source' and item['value']=='促销' for item in calls[-1][1]['field']))
   self.assertFalse(any(item['fieldName']=='industry' for item in calls[-1][1]['field']))
   industry_result=server.update_customer(17, industry='IT')
   self.assertTrue(industry_result['ok'])
   saved=calls[-1][1]
   self.assertEqual(saved['entity']['mobile'],'19181112098')
   self.assertTrue(any(item['fieldName']=='industry' and item['value']=='IT' for item in saved['field']))
   self.assertTrue(any(item['fieldName']=='source' and item['value']=='促销' for item in saved['field']))
   bad=server.update_customer(17, industry='不存在的行业')
   self.assertFalse(bad['ok']); self.assertIn('客户行业', bad['error']['message'])
   self.assertTrue(calls[-1][0].endswith('/field'))
 def test_update_and_delete_lead(self):
  current={'leadsId':9,'leadsName':'旧线索','mobile':'19181112099','email':'old@example.com','telephone':'010','remark':'原备注','batchId':'lead-batch'}
  calls=[]
  def side(path, payload, module='customer'):
   calls.append((path, payload, module))
   if 'queryById' in path: return {'ok':True,'data':dict(current)}
   if path.endswith('/field'): return {'ok':True,'data':[]}
   return {'ok':True,'data':{'leadsId':9}}
  with patch.object(server,'request',side_effect=side) as req:
   email_result=server.update_lead(9, email='new@example.com')
   self.assertTrue(email_result['ok'])
   entity=calls[-1][1]['entity']
   self.assertEqual(entity['email'],'new@example.com')
   self.assertEqual(entity['mobile'],'19181112099')
   self.assertEqual(entity['telephone'],'010')
   self.assertEqual(entity['remark'],'原备注')
   self.assertEqual(entity['leadsName'],'旧线索')
   self.assertEqual(entity['batchId'],'lead-batch')
   cleared=server.update_lead(9, mobile='')
   self.assertTrue(cleared['ok'])
   self.assertEqual(calls[-1][1]['entity']['mobile'],'')
   self.assertEqual(calls[-1][1]['entity']['email'],'old@example.com')
   server.delete_lead(9,True)
   req.assert_called_with('/crmLeads/deleteByIds',[9],'leads')
async def protocol_test():
 params=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).with_name('server.py'))])
 async with stdio_client(params) as (read,write):
  async with ClientSession(read,write) as session:
   await session.initialize()
   tools=await session.list_tools()
   names={t.name for t in tools.tools}
   assert names>={'create_lead','update_lead','delete_lead','convert_lead_to_customer','create_customer','update_customer','delete_customer','list_records','get_lead','get_customer','get_field_definitions'}, names
   assert len(tools.tools)==11, len(tools.tools)
   result=await session.call_tool('create_lead',{'name':'协议测试','mobile':'123'})
   assert 'INVALID_FIELD' in str(result)
   result=await session.call_tool('create_customer',{'name':'协议测试','email':'bad-email'})
   assert 'INVALID_FIELD' in str(result)
   print('MCP initialize/list_tools/call_tool: PASS; 11 tools')
if __name__=='__main__':
 suite=unittest.defaultTestLoader.loadTestsFromTestCase(ValidationTests)
 if not unittest.TextTestRunner().run(suite).wasSuccessful():sys.exit(1)
 asyncio.run(protocol_test())
