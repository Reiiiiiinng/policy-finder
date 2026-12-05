/* V4.1 P1-01～P1-06 真实 Edge + HTTP 专项验收。使用隔离 SQLite 和合成用户数据。 */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {existsSync, mkdtempSync, mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {resolve, join} from 'node:path';

const root = resolve(import.meta.dirname, '..');
const evidence = join(root, 'evidence', 'v41-p1');
const shots = join(evidence, 'screenshots');
mkdirSync(shots, {recursive: true});
const workdir = mkdtempSync(join(root, 'evidence', 'v41-p1', 'edge-'));
const port = 28817;
const origin = 'http://127.0.0.1:' + port;
const token = 'v41-p1-e2e-token-0123456789abcdef0123456789abcdef';
const server = spawn('python', ['-B', '-X', 'utf8', 'backend/server.py'], {
  cwd: root, windowsHide: true, stdio: 'ignore',
  env: {...process.env, PF_FOLLOWUP_SQLITE:'1', PF_FOLLOWUP_DB:join(workdir,'v41.db'),
    PF_FOLLOWUP_ACCESS_TOKEN:token, HOST:'127.0.0.1', PORT:String(port)},
});
const edgePath = ['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
assert(edgePath, 'Microsoft Edge 未找到');
const profile = mkdtempSync(join(workdir, 'edge-profile-'));
const browser = spawn(edgePath, ['--headless=new','--disable-gpu','--remote-debugging-port=0',
  '--user-data-dir='+profile,'about:blank'], {windowsHide:true,stdio:'ignore'});
const sleep = ms => new Promise(ok => setTimeout(ok,ms));
async function until(read,label,attempts=180) {
  for (let i=0;i<attempts;i++) {
    try { const value=await read(); if (value) return value; } catch {}
    await sleep(150);
  }
  throw Error('等待超时：'+label);
}
const checks=[];
const check=(label,value)=>{assert(value,label);checks.push(label);};
let exitCode=0;
try {
  await until(async()=>{try{return (await (await fetch(origin+'/api/health')).json()).ok===true;}catch{return false;}},'隔离服务');
  const session=await fetch(origin+'/api/followup/session',{method:'POST',headers:{'Content-Type':'application/json','X-PF-Local':'1',Origin:origin},body:JSON.stringify({accessToken:token})});
  const cookie=(session.headers.get('set-cookie')||'').split(';')[0];
  assert(cookie.startsWith('pf_preview_'));
  const authed={'Content-Type':'application/json','X-PF-Local':'1',Origin:origin,Cookie:cookie};
  const post=async(path,body)=>{
    const response=await fetch(origin+path,{method:'POST',headers:authed,body:JSON.stringify(body)});
    const data=await response.json();
    assert(response.ok,path+' → '+(data.detail||response.status));
    return data;
  };
  const member=async name=>(await post('/api/followup/members',{name,relation:'父亲',operationId:crypto.randomUUID()})).member;
  const members={
    empty:await member('空事件成员'), negative:await member('否定退休成员'), lifecycle:await member('撤销恢复成员'),
    inference:await member('推断确认成员'), care:await member('照护待核成员'), health:await member('健康待核成员'),
    source:await member('来源门禁成员'),
  };
  await until(()=>existsSync(join(profile,'DevToolsActivePort')),'Edge 调试端口');
  const debugPort=Number(readFileSync(join(profile,'DevToolsActivePort'),'utf8').split('\n')[0]);
  const tabs=await (await fetch('http://127.0.0.1:'+debugPort+'/json/list')).json();
  const socket=new WebSocket(tabs.find(tab=>tab.type==='page').webSocketDebuggerUrl);
  await new Promise((ok,fail)=>{socket.addEventListener('open',ok,{once:true});socket.addEventListener('error',fail,{once:true});});
  const pending=new Map();let nextId=0;const exceptions=[];
  socket.addEventListener('message',({data})=>{
    const {id,result,error,method,params}=JSON.parse(data);
    if(id){const request=pending.get(id);pending.delete(id);if(error)request.fail(Error(error.message));else request.ok(result);}
    if(method==='Runtime.exceptionThrown')exceptions.push(params.exceptionDetails?.exception?.description||params.exceptionDetails?.text);
  });
  const send=(method,params={})=>new Promise((ok,fail)=>{const id=++nextId;pending.set(id,{ok,fail});socket.send(JSON.stringify({id,method,params}));});
  const js=async expression=>{
    const response=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});
    if(response.exceptionDetails)throw Error(response.result.description||response.exceptionDetails.text);
    return response.result.value;
  };
  const wait=expression=>until(()=>js(expression),expression);
  const click=async selector=>{
    const point=await js(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});e.scrollIntoView({block:'center',behavior:'instant'});const b=e.getBoundingClientRect();return{x:b.x+b.width/2,y:b.y+b.height/2};})()`);
    for(const type of ['mousePressed','mouseReleased'])await send('Input.dispatchMouseEvent',{type,...point,button:'left',clickCount:1});
  };
  const field=(selector,value,event='input')=>js(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});e.value=${JSON.stringify(value)};e.dispatchEvent(new Event(${JSON.stringify(event)},{bubbles:true}));return e.value;})()`);
  const screenshot=async name=>{
    const shot=await send('Page.captureScreenshot',{format:'png'});
    writeFileSync(join(shots,name+'.png'),Buffer.from(shot.data,'base64'));
  };
  const elementScreenshot=async(selector,name)=>{
    const clip=await js(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});const r=e.getBoundingClientRect();return{x:r.left+scrollX,y:r.top+scrollY,width:r.width,height:r.height};})()`);
    const shot=await send('Page.captureScreenshot',{format:'png',clip:{...clip,scale:1},captureBeyondViewport:true});
    writeFileSync(join(shots,name+'.png'),Buffer.from(shot.data,'base64'));
  };
  await send('Page.enable');await send('Network.enable');await send('Runtime.enable');
  await send('Network.setCookie',{name:cookie.split('=')[0],value:cookie.split('=')[1],url:origin+'/api'});
  await send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});
  const open=async current=>{
    await send('Page.navigate',{url:origin+'/life-events.html?member='+encodeURIComponent(current.id)});
    await wait('document.querySelector("#memberSelect")?.options.length >= 7');
    await wait('document.querySelector("#eventList")?.getAttribute("aria-busy") === "false"');
  };
  const add=async(type,description,region)=>{
    await field('#eventType',type,'change');await field('#eventDesc',description);await field('#eventRegion',region,'change');
    await click('#saveEvent');await wait('[...document.querySelectorAll("#eventList .le-event-desc")].some(n=>n.textContent.includes('+JSON.stringify(description.slice(0,8))+'))');
  };
  const run=async(region,age)=>{
    await field('#impactRegion',region,'change');await field('#impactAge',String(age));
    await click('#runImpact');
    await wait('!document.querySelector("#runImpact").disabled && !document.querySelector("#impactStatus").textContent.includes("正在")');
  };
  const confirm=async()=>{await click('#eventList .le-event:first-child button[data-action="confirm"]');await wait('document.querySelector("#eventList .le-event:first-child .le-badge")?.textContent === "已确认"');};

  // P1-01：空事件和纯年龄；随后仅待确认事件仍为空。
  await open(members.empty);await run('广州市',70);
  check('空事件纯年龄没有事件推荐',await js('document.querySelectorAll("#impactResults .le-result").length === 0'));
  check('空事件警告分析后保留',await js('document.querySelector("#impactStatus").textContent.includes("还没有已确认")'));
  await screenshot('01-empty-event-age70');
  await add('retirement','老人已经退休。','广州市');await run('广州市',70);
  check('只有待确认事件仍无推荐',await js('document.querySelectorAll("#impactResults .le-result").length === 0'));

  // P1-02：否定退休不得产生相反场景。
  await open(members.negative);await add('retirement','已经退休，没有经济困难，也没有收入下降。','佛山市');await confirm();await run('佛山市',68);
  check('否定退休没有事件推荐',await js('document.querySelectorAll("#impactResults .le-result").length === 0'));
  const negativeText=await js('document.querySelector("#impactScenes").textContent');
  check('否定场景明确保留为已排除',negativeText.includes('已排除：家庭经济困难')&&negativeText.includes('已排除：收入偏低'));
  check('页面无相反画像事实',await js('![...document.querySelectorAll(".le-evidence")].some(n=>n.textContent.includes("家庭经济困难"))'));
  await screenshot('02-negative-retirement');

  // P1-03 + P1-04：编辑重置、撤销刷新恢复、重新确认后合理推荐。
  await open(members.lifecycle);await add('meal_difficulty','老人吃饭困难。','广州市');await confirm();
  await click('#eventList button[data-action="edit"]');await field('#eventList textarea','老人吃饭困难，需要助餐。');
  await click('#eventList button[data-action="save-edit"]');
  await wait('document.querySelector("#eventList .le-badge")?.textContent === "待确认"');
  check('实质编辑显示重新确认提示',await js('document.querySelector("#formStatus").textContent.includes("内容已变化，请重新确认")'));
  await screenshot('03-edit-requires-reconfirm');
  await run('广州市',65);
  check('编辑后未重确认不参与分析',await js('document.querySelectorAll("#impactResults .le-result").length === 0'));
  await click('#eventList button[data-action="withdraw"]');await wait('document.querySelectorAll("#eventList .le-event").length === 0');
  await open(members.lifecycle);
  check('刷新后已撤销记录可读取',await js('document.querySelectorAll("#withdrawnList .le-event").length === 1'));
  await click('#withdrawnBox summary');
  check('撤销折叠区有恢复按钮',await js('document.querySelector("#withdrawnBox").open && !!document.querySelector("#withdrawnList button[data-action=restore]")'));
  await screenshot('04-withdrawn-restore-entry');
  await click('#simpleModeToggle');await wait('document.documentElement.classList.contains("pf-simple")');
  check('简明模式不隐藏撤销恢复区',await js('!document.querySelector("#withdrawnBox").hidden && getComputedStyle(document.querySelector("#withdrawnBox")).display !== "none"'));
  await click('#simpleModeToggle');
  await click('#withdrawnList button[data-action="restore"]');
  await wait('document.querySelector("#eventList .le-badge")?.textContent === "待确认"');
  check('恢复后保持待确认',true);
  await confirm();await run('广州市',65);
  check('重新确认后合理助餐推荐恢复',await js('document.querySelectorAll("#impactResults .le-result").length > 0'));

  // P1-02：系统推断逐项确认后才参与。
  await open(members.inference);await add('income_drop','家庭收入下降。','佛山市');await confirm();await run('佛山市',45);
  check('收入下降未确认前无推荐',await js('document.querySelectorAll("#impactResults .le-result").length === 0'));
  check('收入偏低显示为待确认系统推断',await js('document.querySelector(".le-inference[data-scene=收入偏低]")?.textContent.includes("系统推断")'));
  await click('.le-inference[data-scene=收入偏低] button[data-scene-decision=confirmed]');
  await wait('document.querySelectorAll("#impactResults .le-result").length > 0');
  check('逐项确认后恢复合理收入政策推荐',await js('!!document.querySelector("[data-policy-id=fs_med_002]")'));
  check('确认持久化且只启用所选场景',await js('document.querySelector("#impactScenes").textContent.includes("收入偏低") && !document.querySelector("#impactScenes").textContent.includes("家庭经济困难")'));
  await js('document.querySelector("[data-policy-id=fs_med_002]").scrollIntoView({block:"center",behavior:"instant"})');
  await screenshot('05-inference-confirmed');

  // P1-05：conditions.other 全量进入政策资格待核，不能强相关或均已满足。
  await open(members.care);await add('long_term_care','老人需要长期照护，没有长期卧床，也不需要助浴。','佛山市');await confirm();await run('佛山市',80);
  const care=await js(`(()=>{const card=document.querySelector('[data-policy-id=fs_care_001]');return card?{tier:card.querySelector('.le-tier').textContent,conditions:card.querySelectorAll('.le-condition-pending li').length,next:card.querySelector('.le-next').textContent,text:card.textContent}:null;})()`);
  check('照护政策保留合理推荐',Boolean(care));
  check('三项其他资格条件全部待核',care.conditions===3);
  check('关键条件未知不显示强相关',care.tier!=='强相关');
  check('下一步不显示条件均已满足',!care.next.includes('条件均已满足')&&care.next.includes('3 项政策资格条件'));
  check('照护否定场景未混入命中',!care.text.includes('命中的生活场景：长期卧床')&&!care.text.includes('洗澡不便'));
  await js('document.querySelector("[data-policy-id=fs_care_001]").scrollIntoView({block:"start",behavior:"instant"})');
  await elementScreenshot('[data-policy-id=fs_care_001]','06-care-three-pending');

  await open(members.health);await add('age_stage','老人已年满70岁，需要健康检查。','广州市');await confirm();await run('广州市',70);
  const health=await js(`(()=>{const card=document.querySelector('[data-policy-id=gz_elderly_007]');return card?{user:card.querySelectorAll('.le-user-pending li').length,next:card.querySelector('.le-next').textContent}:null;})()`);
  check('健康管理三项用户信息完整展示',health.user===3);
  check('健康管理下一步与待核一致',!health.next.includes('条件均已满足')&&health.next.includes('用户信息'));
  check('下一步同时覆盖官方效力待核',health.next.includes('官方来源')&&health.next.includes('效力信息'));
  await js('document.querySelector("[data-policy-id=gz_elderly_007]").scrollIntoView({block:"start",behavior:"instant"})');
  await elementScreenshot('[data-policy-id=gz_elderly_007]','07-health-pending');
  await click('[data-policy-id=gz_elderly_007] a[href^="policy.html"]');
  await wait('document.querySelector("#q5")?.textContent.includes("需要您补充或确认")');
  check('详情页保持三类待核和保守表达',await js('document.querySelector("#q5").textContent.includes("是否已建立健康档案") && !document.body.textContent.includes("所示条件均已满足")'));
  await js('document.querySelector("#q5").scrollIntoView({block:"start",behavior:"instant"})');
  await screenshot('08-policy-detail-pending');

  // P1-06：真实浏览器同源伪造仍拒绝；正常用户陈述成功。
  await open(members.source);
  const spoof=await js(`(async()=>{const out={};for(const source of ['official','system_inferred']){const r=await fetch('/api/followup/v40/events',{method:'POST',headers:{'Content-Type':'application/json','X-PF-Local':'1'},body:JSON.stringify({memberId:${JSON.stringify(members.source.id)},eventType:'retirement',description:'伪造来源',source,allowedDomains:['evil.example'],evidence:{evidenceKind:'policy_source'}})});out[source]={status:r.status,body:await r.json()};}return out;})()`);
  check('浏览器伪造 official 被拒绝',spoof.official.status===403&&spoof.official.body.error==='untrusted_event_source');
  check('浏览器伪造 system_inferred 被拒绝',spoof.system_inferred.status===403);
  await add('retirement','这是正常用户陈述。','佛山市');
  check('正常用户陈述标签准确',await js('document.querySelector("#eventList .le-event-meta").textContent.includes("用户陈述（未经核实）")'));
  check('合成验收没有官方材料核实标签',await js('!document.querySelector("#eventList").textContent.includes("官方材料核实")'));
  await js('document.querySelector("#eventList").scrollIntoView({block:"center",behavior:"instant"})');
  await screenshot('09-source-user-stated');

  check('页面无未捕获异常',exceptions.length===0);
  const output={checks,exceptions,screenshots:[
    '01-empty-event-age70','02-negative-retirement','03-edit-requires-reconfirm','04-withdrawn-restore-entry',
    '05-inference-confirmed','06-care-three-pending','07-health-pending','08-policy-detail-pending','09-source-user-stated'],
    officialRealEvidence:'未执行：没有真实家庭事实证据，不生成合成 official 成功记录'};
  writeFileSync(join(evidence,'edge-results.json'),JSON.stringify(output,null,2));
  console.log('V41-P1-E2E-PASS '+JSON.stringify({count:checks.length,checks,exceptions}));
} catch(error) {
  exitCode=1;console.error('V41-P1-E2E-FAIL '+(error.stack||error.message));
} finally {browser.kill();server.kill();}
process.exit(exitCode);
