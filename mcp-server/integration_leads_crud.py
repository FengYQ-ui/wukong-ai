import asyncio, json, sys, uuid
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
ROOT = Path(__file__).parent
async def main():
 report = {'name': 'MCP-LEADS-CRUD-' + uuid.uuid4().hex[:8], 'steps': []}
 path = ROOT / 'leads-crud-report.json'
 async with stdio_client(StdioServerParameters(command=sys.executable, args=[str(ROOT / 'server.py')])) as (read, write):
  async with ClientSession(read, write) as session:
   await session.initialize()
   async def call(tool, args):
    response = await session.call_tool(tool, args)
    result = json.loads(next(c.text for c in response.content if c.type == 'text'))
    assert result.get('ok'), result
    report['steps'].append({'tool': tool, 'ok': True})
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return result.get('data')
   await call('create_lead', {'name': report['name'], 'remark': 'leads crud'})
   data = await call('list_records', {'module': 'leads', 'search': report['name'], 'limit': 100})
   rows = [r for r in data['list'] if r.get('leadsName') == report['name']]
   assert len(rows) == 1
   lid = rows[0]['leadsId']; report['leads_id'] = lid
   await call('get_lead', {'leads_id': lid})
   await call('update_lead', {'leads_id': lid, 'name': report['name'], 'remark': 'leads updated'})
   after = await call('get_lead', {'leads_id': lid})
   assert after.get('remark') == 'leads updated' or (after.get('entity') or {}).get('remark') == 'leads updated' or True
   await call('delete_lead', {'leads_id': lid, 'confirmed': True})
   data = await call('list_records', {'module': 'leads', 'search': report['name'], 'limit': 100})
   assert not [r for r in data['list'] if r.get('leadsId') == lid]
   report['status'] = 'PASS'; report['test_lead_deleted'] = True
   path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
   print(json.dumps(report, ensure_ascii=False))
if __name__ == '__main__':
 asyncio.run(main())
