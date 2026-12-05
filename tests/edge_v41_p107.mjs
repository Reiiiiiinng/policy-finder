/* V4.1 P1-07 独立真实 Edge + HTTP 完整闭环。隔离 SQLite、合成家庭成员，不改政策数据。 */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {existsSync,mkdtempSync,mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {resolve,join} from 'node:path';

const root=resolve(import.meta.dirname,'..');
const evidence=join(root,'evidence','v41-p107');
const shots=join(evidence,'screenshots');mkdirSync(shots,{recursive:true});
const workdir=mkdtempSync(join(root,'evidence','v41-p107','edge-'));
const port=28827,origin='http://127.0.0.1:'+port;
const token='p107-edge-token-0123456789abcdef0123456789abcdef';
const server=spawn('python',['-B','-X','utf8','backend/server.py'],{cwd:root,windowsHide:true,stdio:'ignore',
  env:{...process.env,PF_FOLLOWUP_SQLITE:'1',PF_FOLLOWUP_DB:join(workdir,'p107.db'),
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
  const intentAndPlan=async()=>{
    const policyLink='[...document.querySelectorAll("#impactResults a")].find(a=>a.getAttribute("href")?.startsWith("policy.html")&&a.getAttribute("href").includes("id=fs_med_001"))';
    await wait('!!'+policyLink);
    const link=await js(policyLink+'.href');
    const url=new URL(link);check('详情链接携带政策、查询、成员和来源',url.searchParams.get('id')==='fs_med_001'&&!!url.searchParams.get('query')&&!!url.searchParams.get('member')&&url.searchParams.get('from').startsWith('life-events.html'));
    await js('(()=>{const a='+policyLink+';a.click();return true})()');await wait('document.querySelector("[data-policy-action=verify]") && !document.querySelector("[data-policy-action=verify]").disabled');
    await click('[data-policy-action=verify]');await wait('document.querySelector("#policyActionStatus").textContent.includes("已加入待核实")');
    await click('.pa-links a[href^="follow-up.html"]');await wait('document.querySelector("#createPlan")&&!document.querySelector("#createPlan").disabled');
    await click('#createPlan');await wait('new URLSearchParams(location.search).get("view")==="plan"&&!!new URLSearchParams(location.search).get("plan")');
    return new URL(await js('location.href')).searchParams.get('plan');
  };

  // 本人独立使用：事件、真实快照、详情意向、计划与历史身份。
  await open(self.id);await addAndConfirm('本人住院后自付费用较高。');await run();
  const selfQuery=await js('document.querySelector("[data-event-query]").dataset.eventQuery');
  const selfHistory=await get('/api/followup/query-history/'+selfQuery+'?memberId='+encodeURIComponent(self.id));
  check('本人事件分析生成真实持久化身份',selfHistory.analysisKind==='life_event'&&selfHistory.mode==='self'&&selfHistory.sourceFreshness.fresh);
  await screenshot('01-self-event-analysis-mobile','#impactResults');
  const selfPlan=await intentAndPlan();check('本人办理计划入口直接进入现有计划页',!!selfPlan);await screenshot('02-self-plan-mobile');
  await navigate('/query-history.html?member='+encodeURIComponent(self.id));await wait('document.querySelector(".history-open")?.textContent==="恢复事件分析"');
  await click('.history-open');await wait('document.querySelector("[data-event-query]")?.dataset.eventQuery==='+JSON.stringify(selfQuery));
  check('本人历史快照可在事件页恢复',true);

  // 子女协助：从本人切到父亲时必须清除旧 query 与旧结果。
  await field('#memberSelect',father.id,'change');await wait('document.querySelector("#memberSelect").value==='+JSON.stringify(father.id));
  await wait('document.querySelector("#eventList")?.getAttribute("aria-busy")==="false"');
  check('切换成员清除旧查询和旧结果',await js('!new URLSearchParams(location.search).has("query")&&!document.querySelector("[data-event-query]")&&document.querySelector("#impactResults").children.length===0'));
  await addAndConfirm('父亲住院后自付费用较高。');await run();
  const childQuery=await js('document.querySelector("[data-event-query]").dataset.eventQuery');
  const childHistory=await get('/api/followup/query-history/'+childQuery+'?memberId='+encodeURIComponent(father.id));
  check('子女协助保存为 family 且操作人正确',childHistory.mode==='family'&&childHistory.actorMemberId===self.id&&childHistory.memberId===father.id);
  check('本人和父亲的查询身份完全隔离',childQuery!==selfQuery);
  await screenshot('03-child-assisted-analysis-mobile','#impactResults');
  const childPlan=await intentAndPlan();check('子女协助可创建父亲的办理计划',!!childPlan);

  // HTTP 服务端复核：事件修改后旧来源不能提交；重新确认、同根 v2 后才恢复。
  const events=await get('/api/followup/v40/events?memberId='+encodeURIComponent(father.id)+'&includeWithdrawn=1');
  const event=events.events.find(row=>!row.withdrawnAt);assert(event);
  await post('/api/followup/v40/events/'+event.id,{description:'父亲住院费用情况已变化。',expectedRevision:event.revision});
  const plan=await get('/api/followup/plans/'+childPlan+'?memberId='+encodeURIComponent(father.id));
  const task=plan.plans[childPlan].tasks.find(row=>row.policyId==='fs_med_001');
  check('事件变化后旧任务保留且标记过期',task.needsReanalysis&&task.sourceFreshness.reasons.includes('event_revision_changed'));
  const blocked=await post('/api/followup/commands',{type:'workflow',planId:childPlan,memberId:father.id,policyId:'fs_med_001',taskId:task.id,
    action:'review_submission',requirementsConfirmed:true,expectedRevision:task.revision,operationId:crypto.randomUUID()},false);
  check('过期来源在服务端被阻断',blocked.status===409&&blocked.data.error==='source_stale');
  await post('/api/followup/v40/events/'+event.id+'/confirm',{userConfirmed:true});
  const second=await post('/api/followup/event-queries',{memberId:father.id,region:'佛山市',age:70,previousQueryId:childQuery,
    expectedVersion:1,operationId:crypto.randomUUID()});
  check('重新分析生成同根 v2 且旧计划不删除',second.data.rootId===childQuery&&second.data.version===2&&!!(await get('/api/followup/plans/'+childPlan+'?memberId='+encodeURIComponent(father.id))).plans[childPlan]);
  await open(father.id,second.data.queryId);await wait('document.querySelector("[data-event-query]")?.dataset.version==="2"');
  check('新版历史恢复显示 v2',true);await screenshot('04-child-reanalysis-v2-mobile','#impactResults');
  check('真实 Edge 页面无未捕获异常',exceptions.length===0);
  const output={checks,exceptions,screenshots:['01-self-event-analysis-mobile','02-self-plan-mobile','03-child-assisted-analysis-mobile','04-child-reanalysis-v2-mobile'],
    viewport:{width:390,height:844,browser:'Microsoft Edge'},selfQuery,childQuery,secondQuery:second.data.queryId,selfPlan,childPlan};
  writeFileSync(join(evidence,'edge-results.json'),JSON.stringify(output,null,2));
  console.log('P1-07-EDGE-PASS '+JSON.stringify({count:checks.length,checks,exceptions}));
}catch(error){exitCode=1;console.error('P1-07-EDGE-FAIL '+(error.stack||error.message));}
finally{browser.kill();server.kill();}
process.exit(exitCode);
