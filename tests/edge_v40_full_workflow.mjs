/* V4.0 完整家庭办理闭环 E2E（第三轮）——全部走真实页面 UI：
   家庭查询向导（family.html 三步）→ 查询结果 → 政策详情保存「打算去核实」→
   待核实清单勾选并「创建少跑腿计划」→ 计划总览 → 任务详情「继续准备材料」→
   材料准备视图引用家庭材料 → 刷新持久化 → 计划状态一致 → 多成员隔离 → 无未捕获异常。
   生活事件、材料登记、权益分析、政策核验历史同样通过页面真实交互完成。
   运行：node tests/edge_v40_full_workflow.mjs （需要 Node 22+ 与 Microsoft Edge）。 */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {existsSync, mkdtempSync, mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {resolve, join} from 'node:path';

const root = resolve(import.meta.dirname, '..');
const evidence = join(root, 'evidence');
mkdirSync(evidence, {recursive: true});
mkdirSync(join(root, 'data', 'private-migration'), {recursive: true});
const workdir = mkdtempSync(join(root, 'data', 'private-migration', 'edge-v40-full-'));
const port = 28795;
const origin = 'http://127.0.0.1:' + port;
const token = 'v40-full-e2e-token-0123456789abcdef0123456789abcdef';

const server = spawn('python', ['-B', '-X', 'utf8', 'backend/server.py'], {
  cwd: root, windowsHide: true, stdio: 'ignore',
  env: {...process.env, POLICY_DB: 'foshan', PF_FOLLOWUP_SQLITE: '1',
    PF_FOLLOWUP_DB: join(workdir, 'v40-full.db'),
    PF_FOLLOWUP_ACCESS_TOKEN: token, HOST: '127.0.0.1', PORT: String(port)},
});
const edgePath = ['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
assert(edgePath, 'Microsoft Edge 未找到');
const profile = mkdtempSync(join(workdir, 'edge-'));
const browser = spawn(edgePath, ['--headless=new', '--disable-gpu', '--remote-debugging-port=0',
  '--user-data-dir=' + profile, 'about:blank'], {windowsHide: true, stdio: 'ignore'});

const sleep = ms => new Promise(ok => setTimeout(ok, ms));
async function until(read, label, attempts = 160) {
  for (let attempt = 0; attempt < attempts; attempt++) {
    try { const value = await read(); if (value) return value; } catch { /* 重试 */ }
    await sleep(150);
  }
  throw Error('等待超时：' + label);
}

let exitCode = 0;
const checks = [];
const check = (label, value) => { assert(value, label); checks.push(label); };
try {
  await until(async () => {
    try { return (await (await fetch(origin + '/api/health')).json()).ok === true; } catch { return false; }
  }, '隔离服务启动');
  const sessionResponse = await fetch(origin + '/api/followup/session', {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-PF-Local': '1', Origin: origin},
    body: JSON.stringify({accessToken: token}),
  });
  const cookie = (sessionResponse.headers.get('set-cookie') || '').split(';')[0];
  assert(cookie.startsWith('pf_preview_'), '会话 Cookie 未签发');
  const authed = {'Content-Type': 'application/json', 'X-PF-Local': '1', Origin: origin, Cookie: cookie};

  // 成员通过真实成员接口创建（与 family.html「添加成员」同一 API）
  const post = async (path, body) => {
    const response = await fetch(origin + path, {method: 'POST', headers: authed, body: JSON.stringify(body)});
    const result = await response.json();
    assert(response.ok, path + ' → ' + (result.detail || response.status));
    return result;
  };
  const father = (await post('/api/followup/members',
    {name: '父亲', relation: '父亲', operationId: crypto.randomUUID()})).member;
  const mother = (await post('/api/followup/members',
    {name: '母亲', relation: '母亲', operationId: crypto.randomUUID()})).member;
  assert(father?.id && mother?.id, '测试成员创建失败');
  // 母亲预置一条事件（隔离对照）
  await post('/api/followup/v40/events', {memberId: mother.id, eventType: 'retirement',
    description: '母亲前年已经退休。', region: '佛山市', operationId: crypto.randomUUID()});

  // 写入幂等（P0 质量要求）：同一 operationId 重试不产生重复记录
  const opId = crypto.randomUUID();
  const firstWrite = await post('/api/followup/v40/events', {memberId: father.id, eventType: 'income_drop',
    description: '家庭收入比之前少了一些。', region: '佛山市', operationId: opId});
  const replay = await post('/api/followup/v40/events', {memberId: father.id, eventType: 'income_drop',
    description: '家庭收入比之前少了一些。', region: '佛山市', operationId: opId});
  check('同一 operationId 重试返回首次记录（服务端幂等）', firstWrite.event.id === replay.event.id);
  const conflict = await fetch(origin + '/api/followup/v40/events', {method: 'POST', headers: authed,
    body: JSON.stringify({memberId: father.id, eventType: 'retirement', description: 'x', operationId: opId})});
  check('同一 operationId 携带不同内容被拒绝（409）', conflict.status === 409);

  // Edge + CDP
  await until(() => existsSync(join(profile, 'DevToolsActivePort')), 'Edge 调试端口');
  const debugPort = Number(readFileSync(join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0]);
  const tabs = await (await fetch('http://127.0.0.1:' + debugPort + '/json/list')).json();
  const socket = new WebSocket(tabs.find(tab => tab.type === 'page').webSocketDebuggerUrl);
  await new Promise((ok, fail) => {
    socket.addEventListener('open', ok, {once: true});
    socket.addEventListener('error', fail, {once: true});
  });
  const pending = new Map();
  let nextId = 0;
  const exceptions = [];
  socket.addEventListener('message', ({data}) => {
    const {id, result, error, method, params} = JSON.parse(data);
    if (id) {
      const request = pending.get(id);
      pending.delete(id);
      if (error) request.fail(Error(error.message));
      else request.ok(result);
    }
    if (method === 'Runtime.exceptionThrown') {
      exceptions.push(params.exceptionDetails?.exception?.description || params.exceptionDetails?.text);
    }
  });
  const send = (method, params = {}) => new Promise((ok, fail) => {
    const id = ++nextId;
    pending.set(id, {ok, fail});
    socket.send(JSON.stringify({id, method, params}));
  });
  const js = async expression => {
    const response = await send('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
    if (response.exceptionDetails) throw Error(response.result.description || response.exceptionDetails.text);
    return response.result.value;
  };
  const wait = (expression, attempts) => until(() => js(expression), expression, attempts);
  // 元素级真实 click（触发页面自身监听器）。用于点击后会原地重渲染的按钮，
  // 避免 CDP press/release 之间 DOM 重渲染导致 release 落在新按钮上。
  const clickJs = selector => js(`document.querySelector(${JSON.stringify(selector)}).click()`);
  const click = async selector => {
    const point = await js(`(() => {
      const element = document.querySelector(${JSON.stringify(selector)});
      element.scrollIntoView({block:'center',behavior:'instant'});
      const box = element.getBoundingClientRect();
      return {x:box.x+box.width/2, y:box.y+box.height/2};
    })()`);
    for (const type of ['mousePressed', 'mouseReleased']) {
      await send('Input.dispatchMouseEvent', {type, ...point, button: 'left', clickCount: 1});
    }
  };
  const setField = (selector, value, event='input') => js(`(() => {
    const element = document.querySelector(${JSON.stringify(selector)});
    if (!element) return false;
    element.value = ${JSON.stringify(value)};
    element.dispatchEvent(new Event(${JSON.stringify(event)}, {bubbles:true}));
    return true;
  })()`);
  const screenshot = async name => {
    const shot = await send('Page.captureScreenshot', {format: 'png'});
    writeFileSync(join(evidence, name + '.png'), Buffer.from(shot.data, 'base64'));
  };
  await send('Page.enable');
  await send('Network.enable');
  await send('Runtime.enable');
  await send('Network.setCookie', {name: cookie.split('=')[0], value: cookie.split('=')[1],
    url: origin + '/api'});
  const mobile = () => send('Emulation.setDeviceMetricsOverride',
    {width: 390, height: 844, deviceScaleFactor: 1, mobile: true});

  /* ① 生活事件页（父亲）：录入 → 确认 */
  await mobile();
  await send('Page.navigate', {url: origin + '/life-events.html?member=' + encodeURIComponent(father.id)});
  await wait('document.querySelector("#memberSelect")?.options.length >= 1');
  await setField('#eventType', 'hospital_expense', 'change');
  await setField('#eventDesc', '父亲上周住院，自付费用比较高。');
  await setField('#eventRegion', '佛山市', 'change');
  await click('#saveEvent');
  await wait('document.querySelectorAll("#eventList .le-event").length === 2');
  await click('#eventList .le-event:first-child button[data-action="confirm"]');
  await sleep(500);
  check('生活事件保存并确认（含幂等重试预留的一条）',
    (await js('[...document.querySelectorAll("#eventList .le-badge")].some(node => node.textContent === "已确认")')) === true);

  /* ② 家庭材料清单：登记父亲材料（页面表单） */
  await setField('#materialName', '父亲的住院结算单');
  await setField('#materialPurpose', '医疗救助申请');
  await click('#saveMaterial');
  await wait('document.querySelectorAll("#materialList .le-event").length === 1');
  check('家庭材料清单登记成功', true);

  /* ③ 权益影响分析 → 证据展示 */
  await setField('#impactRegion', '佛山市', 'change');
  await setField('#impactAge', '68');
  await click('#runImpact');
  await wait('document.querySelectorAll("#impactResults .le-result").length > 0');
  const evidenceStats = await js(`(() => ({
    cards: document.querySelectorAll('#impactResults .le-result').length,
    conditions: document.querySelectorAll('#impactResults .le-conditions li').length,
    who: document.querySelector('#impactResults .le-meta')?.textContent || '',
    next: !!document.querySelector('#impactResults .le-next'),
    official: !!document.querySelector('#impactResults a[target="_blank"]'),
  }))()`);
  check('权益分析返回命中政策并展示条件证据', evidenceStats.cards > 0 && evidenceStats.conditions > 0);
  check('推荐卡标明推荐对象与下一步', evidenceStats.who.includes('父亲') && evidenceStats.next);
  check('推荐卡包含官方原文链接', evidenceStats.official);
  await screenshot('v40-full-impact');

  /* ④ 政策详情 + 核验历史 */
  await send('Page.navigate', {url: origin + '/policy.html?id=fs_med_001&member=' +
    encodeURIComponent(father.id)});
  await wait('document.querySelector("#verificationHistory")?.textContent.includes("核验历史")');
  check('政策详情页展示核验历史区块', true);

  /* ⑤ 家庭查询向导（真实三步 UI）→ 创建查询 */
  await send('Page.navigate', {url: origin + '/family.html?member=' + encodeURIComponent(father.id)});
  await wait('!!document.querySelector("#qMember")'); // businessMode 就绪且成员已自动选中
  check('查询向导自动选中目标成员',
    (await js('document.querySelector("#qMember")?.value')) === father.id);
  await setField('#qOperator', '女儿', 'change'); // 操作人（帮忙查询的家人）
  await click('#qNext'); // 第 1 步 → 第 2 步
  await wait('!!document.querySelector("#qAge")');
  await wait('!!document.querySelector(\'#qCity option[value="佛山市"]\')');
  await setField('#qAge', '68');
  await setField('#qCity', '佛山市', 'change');
  // 勾选生活变化「住院自付高」（若场景库可用）
  const sceneChecked = await js(`(() => {
    const box = document.querySelector('[data-scene-name][value="住院自付高"]');
    if (!box) return false;
    box.checked = true;
    box.dispatchEvent(new Event('change', {bubbles:true}));
    return true;
  })()`);
  check('查询向导可选生活变化场景（住院自付高）', sceneChecked);
  await click('#qNext'); // 第 2 步 → 第 3 步核对
  await wait('!!document.querySelector("#qEdit")');
  await click('#qNext'); // 确认并查找政策 → 提交查询
  await wait('location.search.includes("query=")', 320);
  const queryId = new URLSearchParams(await js('location.search')).get('query');
  assert(queryId, '查询提交后未返回查询编号');
  check('家庭查询向导真实提交并创建查询（返回 queryId）', Boolean(queryId));

  /* ⑥ 政策详情保存「打算去核实」（真实意向写入） */
  await send('Page.navigate', {url: origin + '/policy.html?id=fs_med_001&member=' +
    encodeURIComponent(father.id) + '&query=' + encodeURIComponent(queryId)});
  await wait('!!document.querySelector(\'[data-policy-action="verify"]\')');
  await wait('!document.querySelector(\'[data-policy-action="verify"]\').disabled');
  await click('[data-policy-action="verify"]');
  await wait('document.querySelector("#policyActionStatus")?.textContent.includes("已加入待核实清单")');
  check('政策详情页「打算去核实」真实保存处理意向', true);

  /* ⑦ 待核实清单 → 勾选 → 创建少跑腿计划 */
  await send('Page.navigate', {url: origin + '/follow-up.html?view=list&query=' +
    encodeURIComponent(queryId) + '&member=' + encodeURIComponent(father.id)});
  await wait('!!document.querySelector("input[data-select]")');
  // 勾选「纳入本次计划」（派发原生 change 事件，走页面真实监听器）
  await js(`(() => {
    const box = document.querySelector('input[data-select]');
    box.checked = true;
    box.dispatchEvent(new Event('change', {bubbles: true}));
    return box.checked;
  })()`);
  await wait('!document.querySelector("#createPlan").disabled');
  await click('#createPlan');
  await wait('location.search.includes("plan=")', 320);
  const planId = new URLSearchParams(await js('location.search')).get('plan') ||
    new URLSearchParams(await js('location.search')).get('plan_id');
  assert(planId, '创建计划后未返回计划编号');
  check('「创建少跑腿计划」真实创建计划（返回 planId）', Boolean(planId));

  /* ⑧ 计划总览：任务可见 */
  await send('Page.navigate', {url: origin + '/follow-up.html?view=plan&plan=' + planId +
    '&member=' + encodeURIComponent(father.id)});
  await wait('document.querySelector("#followupView")?.textContent.includes("医疗救助")');
  check('计划总览展示计划任务（医疗救助）', true);

  /* ⑨ 任务详情 → 页面点击「继续准备材料」（start_preparation） */
  await send('Page.navigate', {url: origin + '/follow-up.html?view=conditions&plan=' + planId +
    '&pid=fs_med_001&member=' + encodeURIComponent(father.id) + '&query=' + queryId});
  await wait('!!document.querySelector("#executionForm button[type=submit]")', 320);
  await screenshot('v40-full-task-detail');
  await click('#executionForm button[type=submit]');
  await wait('location.pathname.includes("follow-up") && location.search.includes("view=prepare")', 320);
  check('「继续准备材料」真实触发状态机并进入材料准备视图', true);

  /* ⑩ 家庭材料引用 → 刷新持久化 → 取消/重新引用 */
  await wait('!!document.querySelector("#familyMaterialsPanel")');
  await wait('document.querySelector("#familyMaterialsPanel")?.textContent.includes("家庭材料清单")');
  await wait('!!document.querySelector("#familyMaterialsPanel button[data-material-link]")', 320);
  await clickJs('#familyMaterialsPanel button[data-material-link]');
  try {
    await wait('!!document.querySelector("#familyMaterialsPanel button[data-material-unlink]")', 60);
  } catch (error) {
    console.error('LINK-DEBUG notice:', await js('document.querySelector("#followupStatus")?.textContent')
      .catch(() => 'n/a'), '| panel:', await js('document.querySelector("#familyMaterialsPanel")?.textContent')
      .catch(() => 'n/a'),
      '| server:', await js(`fetch('/api/followup/v40/materials?memberId=${father.id}')
        .then(r => r.json()).then(d => JSON.stringify(d.materials.map(m => [m.name, m.taskIds])))
        .catch(e => 'fetch-fail:' + e.message)`).catch(() => 'js-fail'));
    throw error;
  }
  const linkLabel = await js('document.querySelector("#familyMaterialsPanel")?.textContent');
  check('家庭材料成功引用到办理任务（引用计数=1）', /已被 1 个事项引用/.test(linkLabel || ''));  await send('Page.navigate', {url: origin + '/follow-up.html?view=prepare&plan=' + planId +
    '&pid=fs_med_001&member=' + encodeURIComponent(father.id) + '&query=' + queryId});
  await wait('!!document.querySelector("#familyMaterialsPanel button[data-material-unlink]")', 320);
  check('页面刷新后材料引用仍然存在（持久化）', true);
  await screenshot('v40-full-material-link');
  await clickJs('#familyMaterialsPanel button[data-material-unlink]');
  await wait('!!document.querySelector("#familyMaterialsPanel button[data-material-link]")');
  check('取消引用可用', true);
  await clickJs('#familyMaterialsPanel button[data-material-link]');
  await wait('!!document.querySelector("#familyMaterialsPanel button[data-material-unlink]")');

  /* ⑪ 计划总览状态一致性（准备中） */
  await send('Page.navigate', {url: origin + '/follow-up.html?view=plan&plan=' + planId +
    '&member=' + encodeURIComponent(father.id)});
  await wait('document.querySelector("#followupView")?.textContent.includes("医疗救助")');
  const overviewText = await js('document.querySelector("#followupView")?.textContent || ""');
  check('计划总览任务状态与状态机一致（准备材料中）', overviewText.includes('准备材料中'));

  /* ⑪b 家庭服务效率指标（绿智共生，真实记录统计） */
  await send('Page.navigate', {url: origin + '/follow-up.html?view=plans&member=' + encodeURIComponent(father.id)});
  await wait('document.querySelector("#familyMetricsPanel")?.textContent.includes("家庭服务效率")');
  await wait('!!document.querySelector("#familyMetricsPanel .fu-metric")', 100).catch(async error => {
    console.error('METRICS-DEBUG panel:', await js('document.querySelector("#familyMetricsPanel")?.textContent')
      .catch(() => 'n/a'), '| businessMode:', await js('typeof businessMode !== "undefined" ? String(businessMode) : "n/a"'));
    throw error;
  });
  const metricsView = await js(`(() => ({
    text: document.querySelector('#familyMetricsPanel')?.textContent || '',
    cards: [...document.querySelectorAll('#familyMetricsPanel .fu-metric')].map(node => node.textContent),
  }))()`);
  check('家庭服务效率指标区展示真实数字卡', metricsView.cards.length >= 5);
  check('指标口径明确标注来源（系统真实记录，无节省量换算）',
    metricsView.text.includes('系统真实操作记录') && metricsView.text.includes('口径'));
  await screenshot('v40-full-metrics');

  /* ⑫ 多成员隔离（页面级）：母亲看不到父亲的事件与材料 */
  await send('Page.navigate', {url: origin + '/life-events.html?member=' + encodeURIComponent(mother.id)});
  await wait('document.querySelector("#memberSelect")?.options.length >= 2');
  await wait('document.querySelector("#eventList")?.getAttribute("aria-busy") === "false"');
  const motherView = await js(`(() => ({
    events: [...document.querySelectorAll('#eventList .le-event')].map(node => node.textContent),
    materials: document.querySelectorAll('#materialList .le-event').length,
  }))()`);
  check('母亲的事件列表只显示母亲的事件（不含父亲住院事件）',
    motherView.events.some(text => text.includes('母亲前年')) &&
    !motherView.events.some(text => text.includes('父亲上周住院')));
  check('母亲名下没有父亲登记的材料', motherView.materials === 0);
  await send('Page.navigate', {url: origin + '/life-events.html?member=' + encodeURIComponent(father.id)});
  await wait('document.querySelector("#eventList")?.getAttribute("aria-busy") === "false"');
  const fatherView = await js(`(() => ({
    events: [...document.querySelectorAll('#eventList .le-event')].map(node => node.textContent),
    materials: document.querySelectorAll('#materialList .le-event').length,
  }))()`);
  check('切回父亲后事件与材料完整（切换成员正确刷新）',
    fatherView.events.some(text => text.includes('父亲上周住院')) && fatherView.materials === 1);
  await screenshot('v40-full-members');

  /* ⑬ 多成员隔离（API 级）：母亲的材料引用到父亲的计划任务必须被拒绝 */
  const planContext = await (await fetch(origin + '/api/followup/plans/' + planId +
    '?memberId=' + father.id, {headers: {Cookie: cookie}})).json();
  const fatherTask = (planContext.plans?.[planId]?.tasks || planContext.tasks || [])[0];
  assert(fatherTask?.id, '未能读取计划任务编号');
  const motherMaterial = (await post('/api/followup/v40/materials', {memberId: mother.id,
    name: '母亲的社保卡复印件', purpose: '隔离对照', operationId: crypto.randomUUID()})).material;
  const motherTaskAttempt = await fetch(origin + '/api/followup/v40/materials/' +
    encodeURIComponent(motherMaterial.id) + '/link-task', {
    method: 'POST', headers: authed,
    body: JSON.stringify({memberId: mother.id, taskId: fatherTask.id, operationId: crypto.randomUUID()}),
  });
  const motherTaskBody = await motherTaskAttempt.json().catch(() => ({}));
  check('甲成员材料引用到乙成员任务被后端拒绝（member_conflict 409）',
    motherTaskAttempt.status === 409 && motherTaskBody.error === 'member_conflict');

  /* ⑭ 无未捕获异常 */
  check('页面无未捕获异常', exceptions.length === 0);
  console.log('V40-FULL-E2E-PASS ' + JSON.stringify({checks, exceptions, queryId, planId}));
} catch (error) {
  exitCode = 1;
  console.error('V40-FULL-E2E-FAIL ' + (error.stack || error.message));
} finally {
  browser.kill();
  server.kill();
}
process.exit(exitCode);
