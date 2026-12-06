import asyncio,json,sys,uuid
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
ROOT=Path(__file__).parent
async def main():
 report={'name':'MCP-CRUD-test-'+uuid.uuid4().hex[:8],'steps':[]}
 path=ROOT/'crud-report.json'
 async with stdio_client(StdioServerParameters(command=sys.executable,args=[str(ROOT/'server.py')])) as (read,write):
  async with ClientSession(read,write) as session:
   await session.initialize()
   async def call(tool,args):
    response=await session.call_tool(tool,args)
    result=json.loads(next(c.text for c in response.content if c.type=='text'))
    assert result.get('ok'),result
    report['steps'].append({'tool':tool,'ok':True})
    path.write_text(json.dumps(report,indent=2),encoding='utf-8')
    return result['data']
   await call('create_customer',{'name':report['name'],'remark':'Disposable MCP CRUD test'})
   data=await call('list_records',{'search':report['name'],'limit':100})
   rows=[r for r in data['list'] if r.get('customerName')==report['name']]
   assert len(rows)==1
   cid=rows[0]['customerId'];report['customer_id']=cid
   before=await call('get_customer',{'customer_id':cid})
   assert before['customerName']==report['name']
   await call('update_customer',{'customer_id':cid,'name':report['name'],'remark':'CRUD update verified'})
   after=await call('get_customer',{'customer_id':cid})
   assert after['remark']=='CRUD update verified'
   await call('delete_customer',{'customer_id':cid,'confirmed':True})
   data=await call('list_records',{'search':report['name'],'limit':100})
   assert not [r for r in data['list'] if r.get('customerId')==cid]
   report['status']='PASS';report['test_customer_deleted']=True
   path.write_text(json.dumps(report,indent=2),encoding='utf-8')
   print(json.dumps(report))
if __name__=='__main__':asyncio.run(main())
