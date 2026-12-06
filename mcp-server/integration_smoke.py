"""Explicit live smoke test: creates one marked lead/customer, leaves evidence."""
import asyncio,json,sys,uuid
from datetime import datetime
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
ROOT=Path(__file__).parent
async def main():
 report={'name':'MCP联调测试-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:4],'steps':[]}
 path=ROOT/'integration-report.json'
 def record(step, result):
  report['steps'].append({'step':step,'result':result})
  path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 async with stdio_client(StdioServerParameters(command=sys.executable,args=[str(ROOT/'server.py')])) as (read,write):
  async with ClientSession(read,write) as session:
   await session.initialize()
   async def call(name,args):
    response=await session.call_tool(name,args)
    result=json.loads(next(c.text for c in response.content if c.type=='text'))
    if not result.get('ok'):raise RuntimeError(json.dumps(result,ensure_ascii=True))
    return result
   bad=await session.call_tool('create_lead',{'name':report['name'],'mobile':'123'})
   bad_data=json.loads(next(c.text for c in bad.content if c.type=='text'))
   assert bad_data['error']['code']=='INVALID_FIELD'
   record('invalid_mobile_blocked',bad_data)
   result=await call('create_lead',{'name':report['name'],'remark':'MCP自动联调专用测试数据，可用于演示线索转客户。'})
   record('create_lead',result)
   leads=[]
   for attempt in range(5):
    result=await call('list_records',{'module':'leads','search':report['name'],'limit':100})
    leads=[r for r in result['data']['list'] if r.get('leadsName')==report['name']]
    if leads:break
    await asyncio.sleep(1)
   assert len(leads)==1, 'Cannot uniquely locate new test lead; no retry of create.'
   lid=leads[0]['leadsId'];report['leads_id']=lid
   record('get_lead',{'ok':(await call('get_lead',{'leads_id':lid}))['ok'],'leads_id':lid})
   record('convert_lead',await call('convert_lead_to_customer',{'leads_id':lid,'confirmed':True}))
   customers=[]
   for attempt in range(5):
    result=await call('list_records',{'module':'customer','search':report['name'],'limit':100})
    customers=[r for r in result['data']['list'] if r.get('customerName')==report['name']]
    if customers:break
    await asyncio.sleep(1)
   assert len(customers)==1, 'Cannot uniquely locate converted customer.'
   cid=customers[0]['customerId'];report['customer_id']=cid
   detail=await call('get_customer',{'customer_id':cid})
   assert detail['data']['customerName']==report['name']
   record('verify_customer',{'ok':True,'customer_id':cid,'customer_name':detail['data']['customerName']})
   report['status']='PASS'
   path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
   print(json.dumps({'status':'PASS','name':report['name'],'leads_id':lid,'customer_id':cid},ensure_ascii=True))
if __name__=='__main__':asyncio.run(main())
