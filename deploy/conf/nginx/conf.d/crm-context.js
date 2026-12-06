(function(){
 const LABELS={name:'名称',mobile:'手机',email:'邮箱',telephone:'电话',website:'网址',remark:'备注',industry:'客户行业',level:'客户级别',customer_id:'客户ID',leads_id:'线索ID',id:'ID'};
 const FORM={name:['客户名称','线索名称','名称'],mobile:['手机'],email:['邮箱'],telephone:['电话'],website:['网址'],remark:['备注'],industry:['客户行业'],level:['客户级别']};
 function readContext(){
  const fromSearch=new URLSearchParams(location.search).get('ai_context');
  const fromHash=new URLSearchParams((location.hash.split('?')[1]||'')).get('ai_context');
  const value=fromSearch||fromHash;
  if(!value||value.length>24000)return null;
  try{const s=value.replace(/-/g,'+').replace(/_/g,'/');return JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(s),x=>x.charCodeAt(0))))}catch(e){return null}
 }
 function setNative(el,value){
  const proto=el.tagName==='TEXTAREA'?HTMLTextAreaElement:HTMLInputElement;
  const desc=Object.getOwnPropertyDescriptor(proto.prototype,'value');
  if(desc&&desc.set)desc.set.call(el,value);else el.value=value;
  el.dispatchEvent(new Event('input',{bubbles:true}));
  el.dispatchEvent(new Event('change',{bubbles:true}));
 }
 function visible(el){return !!(el&&el.getClientRects().length)}
 function dialog(){
  return [...document.querySelectorAll('.el-dialog__wrapper')].find(node=>visible(node)&&/新建客户|新建线索/.test(node.innerText||''));
 }
 function fillForm(context){
  const box=dialog();if(!box)return false;
  const fields=context.fields||{};
  let filled=0;
  for(const key of Object.keys(FORM)){
    const value=fields[key];if(value==null||value==='')continue;
    const item=[...box.querySelectorAll('.el-form-item')].find(row=>{
      const label=(row.querySelector('.el-form-item__label')||{}).textContent||'';
      return FORM[key].some(name=>label.replace(/\s/g,'').includes(name));
    });
    if(!item)continue;
    const input=item.querySelector('textarea, input.el-input__inner, input');
    if(!input||input.type==='hidden')continue;
    setNative(input,String(value));
    filled++;
    if(key==='email'&&context.error){
      input.style.borderColor='#f56c6c';
      if(!item.querySelector('.ai-field-error')){
        const tip=document.createElement('div');
        tip.className='ai-field-error';
        tip.style.cssText='color:#f56c6c;font-size:12px;line-height:1.4;margin-top:4px';
        tip.textContent=context.error.message||'邮箱格式不正确';
        (item.querySelector('.el-form-item__content')||item).append(tip);
      }
    }
  }
  return filled>0;
 }
 function cellText(el){return (el.textContent||'').replace(/\s/g,'').trim()}
 function dataRows(){return [...document.querySelectorAll('.el-table__body tr')].filter(row=>visible(row)&&row.querySelector('.cell'))}
 function clickRow(row){const cell=row.querySelector('.cell')||row;(cell.closest('td')||cell).click()}
 function markChoose(){
  const note=document.querySelector('#ai-context-card p:nth-of-type(2)');
  if(note)note.textContent='列表里有多条记录，无法按 ID 唯一确定。请在列表中自己选择，这里不会打开第一条。';
 }
 function openLocate(context){
  if(window.__aiLocateDone||window.__aiLocateTimer)return;
  const isCustomer=context.module==='customer';
  const target=isCustomer?'#/crm/customer':'#/crm/leads';
  const name=((context.fields||{}).name||'').trim();
  const recordId=String((context.fields||{}).id||'').trim();
  const placeholder=isCustomer?'请输入客户名称/手机/电话':'请输入线索名称/手机/电话';
  if(location.hash.indexOf('/login')<0&&!location.hash.startsWith(target))location.hash=target;
  let tries=0, searched=false;
  const finish=()=>{window.__aiLocateDone=true;clearInterval(timer);window.__aiLocateTimer=null};
  const timer=setInterval(()=>{
    tries++;
    if(location.hash.indexOf('/login')>=0){if(tries>40)finish();return}
    if(!location.hash.startsWith(target))location.hash=target;
    const input=[...document.querySelectorAll('input')].find(el=>visible(el)&&el.getAttribute('placeholder')===placeholder);
    if(!searched){
      if(!input){if(tries>40)finish();return}
      if(name)setNative(input,name);
      const wrap=input.closest('.el-input')||input.parentElement;
      const button=wrap&&[...wrap.querySelectorAll('button')].find(node=>/搜索/.test(node.textContent||''));
      if(button)button.click();
      else input.dispatchEvent(new KeyboardEvent('keyup',{key:'Enter',code:'Enter',bubbles:true}));
      searched=true;
      return;
    }
    const rows=dataRows();
    if(!rows.length){if(tries>40)finish();return}
    const byId=recordId?rows.filter(row=>[...row.querySelectorAll('.cell')].some(cell=>cellText(cell)===recordId)):[];
    if(byId.length===1){clickRow(byId[0]);finish();return}
    if(rows.length===1){clickRow(rows[0]);finish();return}
    markChoose();
    finish();
  },500);
  window.__aiLocateTimer=timer;
 }
 function openCreate(context){
  if(window.__aiCreateStarted)return;
  window.__aiCreateStarted=true;
  const isCustomer=context.module==='customer'||String(context.tool||'').indexOf('customer')>=0;
  const target=isCustomer?'#/crm/customer':'#/crm/leads';
  if(!location.hash.startsWith(target))location.hash=target;
  let tries=0;
  const timer=setInterval(()=>{
    tries++;
    if(fillForm(context)||tries>20){clearInterval(timer);return}
    const button=[...document.querySelectorAll('button')].find(node=>visible(node)&&((isCustomer&&node.textContent.includes('新建客户'))||(!isCustomer&&node.textContent.includes('新建线索'))));
    if(button)button.click();
  },400);
 }
 function render(){
  const old=document.getElementById('ai-context-card');if(old)old.remove();
  const c=readContext();if(!c)return;
  const isCustomer=c.module==='customer'||String(c.tool||'').indexOf('customer')>=0;
  const card=document.createElement('aside');card.id='ai-context-card';card.style.cssText='position:fixed;right:20px;bottom:20px;width:350px;max-height:65vh;overflow:auto;background:#fff8e8;border:1px solid #e9bd65;border-radius:12px;padding:18px;z-index:2147483647;box-shadow:0 8px 28px #0002;color:#25344b;font:14px/1.6 sans-serif';
  const locating=c.action==='locate';
  const title=document.createElement('strong');title.textContent=locating?'AI 工作台 · 查询定位':'AI 工作台 · 待处理上下文';card.append(title);
  const close=document.createElement('button');close.textContent='关闭';close.style.cssText='float:right;cursor:pointer';close.onclick=()=>card.remove();card.append(close);
  const error=document.createElement('p');
  const recordName=(c.fields&&c.fields.name)||'';
  error.textContent=locating?(recordName?('正在打开'+(isCustomer?'客户':'线索')+'「'+recordName+'」'):'正在打开对应列表'):(c.error?.message||'请核对以下信息后继续操作。');
  card.append(error);
  const note=document.createElement('p');
  note.textContent=locating?'会按 ID 定位。同名有多条、又对不上 ID 时，保留列表请自己选择。':'正在打开新建'+(isCustomer?'客户':'线索')+'，并填入已填写的内容。请修正标红字段后再保存。';
  card.append(note);
  const text=Object.entries(c.fields||{}).map(([k,v])=>(LABELS[k]||k)+'：'+String(v)).join('\n');
  const pre=document.createElement('pre');pre.textContent=text;pre.style.cssText='white-space:pre-wrap;word-break:break-word';card.append(pre);
  document.body.append(card);
  if(locating)openLocate(c);
  else if(c.tool==='create_customer'||c.tool==='create_lead')openCreate(c);
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',render);else render();window.addEventListener('hashchange',render);
})();
