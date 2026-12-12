/* V4.1 第三阶段 P1-09 导航入口 + P1-08 简明模式 真实 Edge 验收。
   隔离 SQLite、合成家庭成员，不改政策数据；本人 + 子女协助双路径。 */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {existsSync,mkdtempSync,mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {resolve,join} from 'node:path';

const root=resolve(import.meta.dirname,'..');
const evidence=join(root,'evidence','v41-p108-p109');
const shots=join(evidence,'screenshots');mkdirSync(shots,{recursive:true});
const workdir=mkdtempSync(join(evidence,'edge-'));
const port=28828,origin='http://127.0.0.1:'+port;
const token='p108p109-edge-token-0123456789abcdef01234567';
const server=spawn('python',['-B','-X','utf8','backend/server.py'],{cwd:root,windowsHide:true,stdio:'ignore',
  env:{...process.env,PF_FOLLOWUP_SQLITE:'1',PF_FOLLOWUP_DB:join(workdir,'p108p109.db'),
    PF_FOLLOWUP_ACCESS_TOKEN:token,HOST:'127.0.0.1',PORT:String(port)}});
const edgePath=['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
assert(edgePath,'Microsoft Edge 未找到');
const profile=mkdtempSync(join(workdir,'edge-profile-'));
const browser=spawn(edgePath,['--headless=new','--disable-gpu','--remote-debugging-port=0',
  '--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:'ignore'});
const sleep=ms=>new Promise(ok=>setTimeout(ok,ms));
async function until(read,label,attempts=240){for(let i=0;i<attempts;i++){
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
    if(method==='Runtime.exceptionThrown')exceptions.push(params.exceptionDetails?.exception?.description||params.exceptionDetails?.text);
  });
  const send=(method,params={})=>new Promise((ok,fail)=>{const id=++nextId;pending.set(id,{ok,fail});socket.send(JSON.stringify({id,method,params}));});
  const js=async expression=>{const response=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if(response.exceptionDetails)throw Error(response.result?.description||response.exceptionDetails.text);return response.result.value;};
  const wait=expression=>until(()=>js(expression),expression);
  const click=async selector=>{const point=await js(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(!e)return null;e.scrollIntoView({block:'center',behavior:'instant'});const b=e.getBoundingClientRect();return{x:b.x+b.width/2,y:b.y+b.height/2};})()`);
    assert(point,'找不到点击目标 '+selector);for(const type of ['mousePressed','mouseReleased'])await send('Input.dispatchMouseEvent',{type,...point,button:'left',clickCount:1});};
  const field=(selector,value,event='input')=>js(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event(${JSON.stringify(event)},{bubbles:true}));return e.value;})()`);
  const navigate=async path=>{await send('Page.navigate',{url:origin+path});await wait('document.readyState==="complete"');};
  const screenshot=async(name,selector='')=>{await js(selector?`document.querySelector(${JSON.stringify(selector)}).scrollIntoView({block:'start',behavior:'instant'});true`:'scrollTo(0,0);true');await sleep(120);
    const shot=await send('Page.captureScreenshot',{format:'png'});writeFileSync(join(shots,name+'.png'),Buffer.from(shot.data,'base64'));};
  const viewport=async(width,height)=>{await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:true});await sleep(120);};
  const countControls=()=>js("(()=>{const els=[...document.querySelectorAll('button,[href],input,select,textarea,summary')];const vis=e=>{if(e.closest('details:not([open])'))return false;const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none'&&!e.hidden;};return els.filter(vis).length;})()");
  const pageHeight=()=>js('document.documentElement.scrollHeight');
  const hintVisible=()=>js("(()=>{const hs=[...document.querySelectorAll('.le-hint')];if(!hs.length)return false;const unverified=hs.some(h=>h.textContent.includes('未经官方核实'));const reuse=hs.some(h=>h.textContent.includes('复用只代表'));const shown=hs.every(h=>{const r=h.getBoundingClientRect();return r.height>0&&getComputedStyle(h).display!=='none';});return unverified&&reuse&&shown;})()");
  const disclaimerVisible=()=>js("(()=>{const d=document.querySelector('.le-disclaimer');if(!d)return false;const r=d.getBoundingClientRect();return r.height>0&&getComputedStyle(d).display!=='none';})()");
  const navState=()=>js("(()=>{const n=document.querySelector('.pf-global-nav');if(!n)return null;const links=[...n.querySelectorAll('a[data-tab]')];const cur=n.querySelector('[aria-current=\"page\"]');return{count:links.length,current:cur&&cur.dataset.tab,navs:document.querySelectorAll('.pf-global-nav').length};})()");
  const noOverflow=()=>js('document.documentElement.scrollWidth<=window.innerWidth+1');

  await send('Page.enable');await send('Network.enable');await send('Runtime.enable');
  await send('Network.setCookie',{name:cookie.split('=')[0],value:cookie.split('=')[1],url:origin+'/api'});
  await viewport(390,844);

  const open=async(member,query='')=>{await navigate('/life-events.html?member='+encodeURIComponent(member)+(query?'&query='+encodeURIComponent(query):''));
    await wait('document.querySelector("#memberSelect")?.options.length>=2');await wait('document.querySelector("#eventList")?.getAttribute("aria-busy")==="false"');};
  const addAndConfirm=async description=>{await field('#eventType','hospital_expense','change');await field('#eventDesc',description);await field('#eventRegion','佛山市','change');
    await click('#saveEvent');await wait('[...document.querySelectorAll("#eventList .le-event-desc")].some(n=>n.textContent.includes('+JSON.stringify(description)+'))');
    await click('#eventList .le-event:first-child button[data-action="confirm"]');await wait('document.querySelector("#eventList .le-event:first-child .le-badge")?.textContent==="已确认"');};
  const run=async()=>{await field('#impactRegion','佛山市','change');await field('#impactAge','70');await click('#runImpact');await wait('!!document.querySelector("[data-event-query]")');
    await wait('!document.querySelector("#runImpact").disabled');};

  // ===== P1-09：事件页全局导航、高亮、无重复 =====
  await open(self.id);
  const nav=await navState();
  check('P1-09 事件页挂载唯一全局导航',nav&&nav.navs===1);
  check('P1-09 全局导航为五项且高亮「我的」',nav&&nav.count===5&&nav.current==='mine');
  await screenshot('01-life-events-nav-mobile');

  // ===== P1-08：普通 vs 简明 控件数/高度对比 + 信息保真 =====
  await field('#eventType','hospital_expense','change');await field('#eventDesc','本人住院后自付费用较高。');await field('#eventRegion','佛山市','change');
  await click('#saveEvent');await wait('[...document.querySelectorAll("#eventList .le-event-desc")].some(n=>n.textContent.includes("本人住院后自付费用较高"))');
  await wait('!document.querySelector("#eventList").getAttribute("aria-busy")||document.querySelector("#eventList").getAttribute("aria-busy")==="false"');
  const normalControls=await countControls();const normalHeight=await pageHeight();
  await screenshot('02-normal-mode-mobile');
  await click('#simpleModeToggle');await wait('document.documentElement.classList.contains("pf-simple")');await sleep(200);
  const simpleControls=await countControls();const simpleHeight=await pageHeight();
  await screenshot('03-simple-mode-mobile');
  check('P1-08 简明模式控件数量少于普通模式',simpleControls<normalControls);
  check('P1-08 简明模式页面高度低于普通模式(390)',simpleHeight<normalHeight);
  check('P1-08 简明模式未核实与材料复用提示可见',await hintVisible());
  check('P1-08 简明模式免责声明可见',await disclaimerVisible());
  check('P1-08 简明模式材料清单折叠为次级入口',await js('document.getElementById("materialsDetails")&&!document.getElementById("materialsDetails").open'));
  // 375 视口高度对比
  await click('#simpleModeToggle');await wait('!document.documentElement.classList.contains("pf-simple")');
  await viewport(375,812);const n375=await pageHeight();
  await click('#simpleModeToggle');await wait('document.documentElement.classList.contains("pf-simple")');await sleep(150);
  const s375=await pageHeight();
  check('P1-08 简明模式页面高度低于普通模式(375)',s375<n375);
  await screenshot('04-simple-mode-375');

  // ===== P1-08：简明模式下仍可编辑事件描述 =====
  await click('#eventList .le-event:first-child button[data-action="edit"]');
  await wait('(()=>{const t=document.querySelector("#eventList .le-event:first-child textarea");if(!t)return false;const r=t.getBoundingClientRect();return r.width>0&&r.height>0&&getComputedStyle(t).display!=="none";})()');
  check('P1-08 简明模式可展开编辑框',true);
  await field('#eventList .le-event:first-child textarea','本人住院自付费用已更新。','input');
  await click('#eventList .le-event:first-child button[data-action="save-edit"]');
  await wait('[...document.querySelectorAll("#eventList .le-event-desc")].some(n=>n.textContent.includes("本人住院自付费用已更新"))');
  check('P1-08 简明模式可保存编辑',true);
  await click('#simpleModeToggle');await wait('!document.documentElement.classList.contains("pf-simple")');
  await viewport(390,844);

  // ===== P1-09：事件→政策详情→返回 上下文(member/query/from) 保留 =====
  await click('#eventList .le-event:first-child button[data-action="confirm"]').catch(()=>{});
  await wait('document.querySelector("#eventList .le-event:first-child .le-badge")?.textContent==="已确认"').catch(()=>{});
  await run();
  const queryId=await js('document.querySelector("[data-event-query]").dataset.eventQuery');
  const policyLink='[...document.querySelectorAll("#impactResults a")].find(a=>a.getAttribute("href")?.startsWith("policy.html")&&a.getAttribute("href").includes("id=fs_med_001"))';
  await wait('!!'+policyLink);
  const link=await js(policyLink+'.href');const url=new URL(link);
  check('P1-09 详情链接携带 id/query/member/from',url.searchParams.get('id')==='fs_med_001'&&!!url.searchParams.get('query')&&!!url.searchParams.get('member')&&url.searchParams.get('from').startsWith('life-events.html'));
  await js('(()=>{const a='+policyLink+';a.click();return true})()');
  await wait('document.querySelector("[data-policy-action=verify]")&&!document.querySelector("[data-policy-action=verify]").disabled');
  await screenshot('05-policy-from-event-mobile');
  await click('[data-back]');
  await wait('location.pathname.endsWith("life-events.html")&&document.querySelector("[data-event-query]")?.dataset.eventQuery==='+JSON.stringify(queryId));
  check('P1-09 政策返回事件页恢复查询上下文',await js('!!new URLSearchParams(location.search).get("member")&&!!new URLSearchParams(location.search).get("query")'));

  // ===== P1-09：首页入口 1 次点击进入 + 返回 =====
  await navigate('/');await wait('!!document.getElementById("lifeEventsEntry")');
  check('P1-09 首页存在「记录家庭变化」入口',await js('!!document.getElementById("lifeEventsEntry")'));
  await screenshot('00-home-entry-mobile');
  await click('#lifeEventsEntry');
  await wait('location.pathname.endsWith("life-events.html")');
  check('P1-09 首页 1 次点击进入事件页并带 from=index.html',await js('location.pathname.endsWith("life-events.html")&&new URLSearchParams(location.search).get("from")==="index.html"'));
  await wait('document.querySelector("#memberSelect")?.options.length>=1');
  await screenshot('06-home-to-life-events-mobile');
  await click('.le-back');await wait('location.pathname.endsWith("index.html")||location.pathname==="/"');
  check('P1-09 事件页返回回到首页',true);

  // ===== P1-09：发现页入口 1 次点击进入 =====
  await navigate('/find.html');await wait('!!document.querySelector(\'a[href^="life-events.html"]\')');
  check('P1-09 发现页存在生活事件入口',await js('!!document.querySelector(\'a[href^="life-events.html"]\')'));
  await click('a[href^="life-events.html"]');
  await wait('location.pathname.endsWith("life-events.html")');
  check('P1-09 发现页 1 次点击进入事件页并带 from=find.html',await js('new URLSearchParams(location.search).get("from")==="find.html"'));
  await screenshot('07-find-to-life-events-mobile');

  // ===== 多视口：无横向溢出 + 底部导航存在 =====
  for(const [w,h] of [[320,720],[375,812],[390,844],[430,932],[768,1024],[1366,768]]){
    await viewport(w,h);
    const noOf=await noOverflow();
    check('多视口无横向溢出 '+w+'px',noOf);
    if(w<768){
      const pad=await js("parseFloat(getComputedStyle(document.querySelector('.le-app')).paddingBottom)");
      check('移动视口底部留出导航空间 '+w+'px',pad>=50);
    }
  }
  await viewport(390,844);

  // ===== 子女协助：切成员清上下文 + 事件分析身份 =====
  await open(self.id);await addAndConfirm('父亲住院后自付费用较高（协助场景占位）。');
  await field('#memberSelect',father.id,'change');await wait('document.querySelector("#memberSelect").value==='+JSON.stringify(father.id));
  await wait('document.querySelector("#eventList")?.getAttribute("aria-busy")==="false"');
  check('P1-09 子女协助切成员清除旧 query',await js('!new URLSearchParams(location.search).has("query")'));

  check('P1-08/P1-09 真实 Edge 页面无未捕获异常',exceptions.length===0);
  const output={checks,exceptions,controls:{normal:normalControls,simple:simpleControls},
    height:{normal390:normalHeight,simple390:simpleHeight,normal375:n375,simple375:s375},
    screenshots:['01-life-events-nav-mobile','02-normal-mode-mobile','03-simple-mode-mobile','04-simple-mode-375','05-policy-from-event-mobile','06-home-to-life-events-mobile','07-find-to-life-events-mobile'],
    viewport:{width:390,height:844,browser:'Microsoft Edge'}};
  writeFileSync(join(evidence,'edge-results.json'),JSON.stringify(output,null,2));
  console.log('P108P109-EDGE-PASS '+JSON.stringify({count:checks.length,controls:output.controls,height:output.height,exceptions}));
}catch(error){exitCode=1;console.error('P108P109-EDGE-FAIL '+(error.stack||error.message));}
finally{browser.kill();server.kill();}
process.exit(exitCode);
