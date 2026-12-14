/* V4.1 P1-10 独立真实 Edge + HTTP 完整闭环。隔离 SQLite、合成家庭成员，不改政策数据。 */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {existsSync,mkdtempSync,mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {resolve,join} from 'node:path';

const root=resolve(import.meta.dirname,'..');
const evidence=join(root,'evidence','v41-p110');
const shots=join(evidence,'screenshots');mkdirSync(shots,{recursive:true});
const workdir=mkdtempSync(join(root,'evidence','v41-p110','edge-'));
const port=28830,origin='http://127.0.0.1:'+port;
const token=crypto.randomUUID();
const server=spawn('python',['-B','-X','utf8','backend/server.py'],{cwd:root,windowsHide:true,stdio:'ignore',
  env:{...process.env,PF_FOLLOWUP_SQLITE:'1',PF_FOLLOWUP_DB:join(workdir,'p110.db'),
    PF_FOLLOWUP_ACCESS_TOKEN:token,HOST:'127.0.0.1',PORT:String(port)}});
const edgePath=['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
assert(edgePath,'Microsoft Edge 未找到');
const profile=mkdtempSync(join(workdir,'edge-profile-'));
const browser=spawn(edgePath,['--headless=new','--disable-gpu','--remote-debugging-port=0',
  '--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:'ignore'});
const sleep=ms=>new Promise(ok=>setTimeout(ok,ms));
async function until(read,label,attempts=200){for(let i=0;i<attempts;i++){
  try{const value=await read();if(value)return value;}catch{}await sleep(150);
}throw Error('等待超时：'+label);}
const checks=[];const check=(label,value)=>{assert(value,label);checks.push(label);};
let exitCode=0;
try{
  await until(async()=>{try{return (await(await fetch(origin+'/api/health')).json()).ok===true;}catch{return false;}},'隔离服务');
  const session=await fetch(origin+'/api/followup/session',{method:'POST',headers:{'Content-Type':'application/json','X-PF-Local':'1',Origin:origin},body:JSON.stringify({accessToken:token})});
  const cookie=(session.headers.get('set-cookie')||'').split(';')[0];assert(cookie.startsWith('pf_preview_'));
  const authed={'Content-Type':'application/json','X-PF-Local':'1',Origin:origin,Cookie:cookie};
  const post=async(path,body,expected=true)=>{const response=await fetch(origin+path,{method:'POST',headers:authed,body:JSON.stringify(body)});
    const data=await response.json();if(expected)assert(response.ok,path+' → '+(data.detail||response.status));return{status:response.status,data};};
  const get=async path=>{const response=await fetch(origin+path,{headers:{Cookie:cookie}});const data=await response.json();assert(response.ok,path);return data;};
  const members=await get('/api/followup/members');
  const self=members.members.find(row=>row.relation==='本人');assert(self);
  const father=(await post('/api/followup/members',{name:'协助父亲',relation:'父亲',operationId:crypto.randomUUID()})).data.member;
  await until(()=>existsSync(join(profile,'DevToolsActivePort')),'Edge 调试端口');
  const debugPort=Number(readFileSync(join(profile,'DevToolsActivePort'),'utf8').split('\n')[0]);
  const tabs=await(await fetch('http://127.0.0.1:'+debugPort+'/json/list')).json();
  const socket=new WebSocket(tabs.find(tab=>tab.type==='page').webSocketDebuggerUrl);
  await new Promise((ok,fail)=>{socket.addEventListener('open',ok,{once:true});socket.addEventListener('error',fail,{once:true});});
  const pending=new Map();let nextId=0;const exceptions=[];
  socket.addEventListener('message',({data})=>{const {id,result,error,method,params}=JSON.parse(data);
    if(id){const request=pending.get(id);pending.delete(id);if(error)request.fail(Error(error.message));else request.ok(result);}
    if(method==='Runtime.exceptionThrown')exceptions.push(params.exceptionDetails?.exception?.description||params.exceptionDetails?.exceptionDetails?.text||params.exceptionDetails?.text);
  });
  const send=(method,params={})=>new Promise((ok,fail)=>{const id=++nextId;pending.set(id,{ok,fail});socket.send(JSON.stringify({id,method,params}));});
  const js=async expression=>{const response=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if(response.exceptionDetails)throw Error(response.result?.description||response.exceptionDetails.text);return response.result.value;};
  const wait=expression=>until(()=>js(expression),expression);
  const click=async selector=>{const point=await js(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(!e)return null;e.scrollIntoView({block:'center',behavior:'instant'});const b=e.getBoundingClientRect();return{x:b.x+b.width/2,y:b.y+b.height/2};})()`);
    assert(point,'找不到点击目标 '+selector);for(const type of ['mousePressed','mouseReleased'])await send('Input.dispatchMouseEvent',{type,...point,button:'left',clickCount:1});};
  const field=(selector,value,event='input')=>js(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event(${JSON.stringify(event)},{bubbles:true}));return e.value;})()`);
  const navigate=async path=>{await send('Page.navigate',{url:origin+path});await wait('document.readyState==="complete"');};
  const screenshot=async(name,selector='')=>{await js(selector?`document.querySelector(${JSON.stringify(selector)}).scrollIntoView({block:'start',behavior:'instant'});true`:'scrollTo(0,0);true');await sleep(100);
    const shot=await send('Page.captureScreenshot',{format:'png'});writeFileSync(join(shots,name+'.png'),Buffer.from(shot.data,'base64'));};
  await send('Page.enable');await send('Network.enable');await send('Runtime.enable');
  await send('Network.setCookie',{name:cookie.split('=')[0],value:cookie.split('=')[1],url:origin+'/api'});
  await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  const open=async(member,query='')=>{await navigate('/life-events.html?member='+encodeURIComponent(member)+(query?'&query='+encodeURIComponent(query):''));
    await wait('document.querySelector("#memberSelect")?.options.length>=2');await wait('document.querySelector("#eventList")?.getAttribute("aria-busy")==="false"');};
  const addAndConfirm=async description=>{await field('#eventType','hospital_expense','change');await field('#eventDesc',description);await field('#eventRegion','佛山市','change');
    await click('#saveEvent');await wait('[...document.querySelectorAll("#eventList .le-event-desc")].some(n=>n.textContent.includes('+JSON.stringify(description)+'))');
    await click('#eventList .le-event:first-child button[data-action="confirm"]');await wait('document.querySelector("#eventList .le-event:first-child .le-badge")?.textContent==="已确认"');};
  const run=async()=>{await field('#impactRegion','佛山市','change');await field('#impactAge','70');await click('#runImpact');await wait('!!document.querySelector("[data-event-query]")');
    await wait('!document.querySelector("#runImpact").disabled');};
  const id='document.querySelector("[data-event-query]")?.dataset.eventQuery';
  const empty='!document.querySelector("#impactResults a,#impactResults article,#impactScenes *,#sceneReview *,[data-event-query]") && !new URL(location.href).searchParams.has("query")';
  const analyze=async()=>{await click('#runImpact');await wait('!!'+id);return js(id);};
  const historyOf=q=>get('/api/followup/query-history/'+q+'?memberId='+self.id);
  await open(self.id);await addAndConfirm('住院后自付费用较高。');
  for(const [width,height] of [[390,844],[375,812],[320,720]]){
    await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:true});
    const shot=name=>screenshot(width+'-'+name,'.le-impact-card');
    for(const mode of ['region','age','both']){
      await run();
      const q=await js(id);
      console.log(width,mode,'Foshan 70',q);
      await js('window.oldLink=document.querySelector("#impactResults a[href^=policy]");true');
      assert(await js('!!oldLink'));
      const oldUrl=new URL(await js('oldLink.href'));
      if(mode!=='age')await field('#impactRegion','广州市','change');
      if(mode!=='region')await field('#impactAge','35');
      if(process.argv.includes('--baseline')){
        assert.equal(await js(id),q);console.log('reproduced: unchanged query',q);await shot('before-'+mode);continue;
      }
      check(width+mode,await js(empty+' && impactStatus.textContent.includes("分析条件已变更，请重新分析")'));
      await js('oldLink.click();true');await sleep(120);
      assert(await js('location.pathname.endsWith("life-events.html") && document.documentElement.scrollWidth<=innerWidth'));
      await shot('after-'+mode);
      await until(async()=>!(await historyOf(q)).sourceFreshness.fresh,'stale');
      const denied=await post('/api/followup/commands',{type:'intent',queryId:q,memberId:self.id,policyId:'fs_med_001',intent:'verify',expectedRevision:0,operationId:crypto.randomUUID()},false);
      assert.equal(denied.status,409);assert.equal(denied.data.error,'source_stale');
      console.log('intent blocked',q,denied.status,denied.data.error);
      if(mode==='both'){
        const newId=await analyze();assert.notEqual(q,newId);
        console.log('Guangzhou 35',newId);
        const h=await historyOf(newId);assert.equal(h.region,'广州市');assert.equal(h.profile.age,35);
        assert(h.sourceFreshness.fresh);await shot('new');
        await navigate(oldUrl.pathname+oldUrl.search);
        await wait('document.querySelector("#policyActionStatus")?.textContent.includes("已失效")');
        assert(await js('document.querySelectorAll("[data-policy-action]:disabled").length===3'));
        await open(self.id,q);await wait('impactAge.value==="70" && impactRegion.value==="佛山市" && impactStatus.textContent.includes("历史")');
        assert(await js('!!document.querySelector("#impactResults details li") && !document.querySelector("#impactResults a")'));
      }else{
        await field('#impactAge','70');await field('#impactRegion','佛山市','change');assert(await js(empty));
      }
    }
    if(process.argv.includes('--baseline'))continue;
    await run();
    const backId=await js(id);
    await js('document.querySelector("#impactResults a[href^=policy]").click();true');
    await wait('location.pathname.endsWith("policy.html") && document.readyState==="complete"');
    await js('history.back();true');await wait(id+'==='+JSON.stringify(backId));
    await field('#impactAge','35');assert(await js(empty));
    await js('window.realWrite=PFBusiness.write;PFBusiness.write=(p,b)=>p==="event-queries"?Promise.reject(Error("模拟失败")):realWrite(p,b);true');
    await click('#runImpact');await wait('impactStatus.textContent.includes("模拟失败")');assert(await js(empty));
    await js('PFBusiness.write=realWrite;true');await run();
    for(const mode of ['region','age','member']){
      await js(`window.release=null;window.calls=0;PFBusiness.write=async(p,b)=>{
        if(p==='event-queries')window.calls++;
        const data=await realWrite(p,b);
        if(p==='event-queries'){window.held=data.queryId;PFBusiness.write=realWrite;await new Promise(r=>window.release=r)}
        return data};runImpact.click();runImpact.click();true`);
      await wait('!!window.release');assert.equal(await js('window.calls'),1);
      if(mode==='member'){
        await field('#memberSelect',father.id,'change');await field('#memberSelect',self.id,'change');
      }else if(mode==='age')await field('#impactAge','35');
      else await field('#impactRegion','广州市','change');
      assert(await js(empty));
      const held=await js('window.held');
      await until(async()=>!(await historyOf(held)).sourceFreshness.fresh,'late source invalidated');
      const next=mode==='member'?null:await analyze();
      console.log(width,mode,'discard',held,'current',next);
      await js('release();true');await sleep(180);
      check(width+' late '+mode,next?await js(id)===next:await js(empty));
      await run();
    }
    await shot('retry');
    const active=await js(id);
    const planBody={queryId:active,memberId:self.id,operationId:crypto.randomUUID()};
    if(width===320){
      await post('/api/followup/commands',{...planBody,type:'intent',policyId:'fs_med_001',intent:'verify',expectedRevision:0});
      const created=await post('/api/followup/commands',{...planBody,operationId:crypto.randomUUID(),type:'createPlan',ids:['fs_med_001']});
      check('reanalysis plan',!!created.data.planId);
    }
  }
  assert.deepEqual(exceptions,[]);
  console.log('P110',process.argv.slice(2),checks);

}catch(error){exitCode=1;console.error('P1-10-EDGE-FAIL '+(error.stack||error.message));}
finally{browser.kill();server.kill();}
process.exit(exitCode);
