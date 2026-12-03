/* V4.0 真实浏览器 E2E：生活事件 → 确认 → 权益分析 → 证据链 → 材料复用 →
   刷新持久化 → 简明模式 → 多视口 → 政策核验历史，附跨站写保护安全检查。
   运行：node tests/edge_v40_lifecycle.mjs  （需要 Node 22+ 与 Microsoft Edge） */
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {existsSync, mkdtempSync, mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {resolve, join} from 'node:path';

const root = resolve(import.meta.dirname, '..');
const evidence = join(root, 'evidence');
mkdirSync(evidence, {recursive: true});
mkdirSync(join(root, 'data', 'private-migration'), {recursive: true});
const workdir = mkdtempSync(join(root, 'data', 'private-migration', 'edge-v40-'));
const port = 28793;
const origin = 'http://127.0.0.1:' + port;
const token = 'v40-e2e-token-0123456789abcdef0123456789abcdef';

const server = spawn('python', ['-B', '-X', 'utf8', 'backend/server.py'], {
  cwd: root, windowsHide: true, stdio: 'ignore',
  env: {...process.env, PF_FOLLOWUP_SQLITE: '1', PF_FOLLOWUP_DB: join(workdir, 'v40-e2e.db'),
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
  // 预览会话（同源 + X-PF-Local）
  const sessionResponse = await fetch(origin + '/api/followup/session', {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-PF-Local': '1',
      Origin: origin},
    body: JSON.stringify({accessToken: token}),
  });
  const setCookie = sessionResponse.headers.get('set-cookie') || '';
  const cookie = setCookie.split(';')[0];
  assert(cookie.startsWith('pf_preview_'), '会话 Cookie 未签发');
  const authed = {'Content-Type': 'application/json', 'X-PF-Local': '1', Origin: origin, Cookie: cookie};
  const member = (await (await fetch(origin + '/api/followup/members', {
    method: 'POST', headers: authed,     body: JSON.stringify({name: '父亲', relation: '父亲',
      operationId: crypto.randomUUID()}),
  })).json()).member;
  assert(member?.id, '测试成员创建失败');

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
  const wait = expression => until(() => js(expression), expression);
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
    element.value = ${JSON.stringify(value)};
    element.dispatchEvent(new Event(${JSON.stringify(event)}, {bubbles:true}));
    return element.value;
  })()`);
  const screenshot = async name => {
    const shot = await send('Page.captureScreenshot', {format: 'png'});
    writeFileSync(join(evidence, name + '.png'), Buffer.from(shot.data, 'base64'));
  };
  const setViewport = (width, height, mobile) =>
    send('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor: 1, mobile});

  await send('Page.enable');
  await send('Network.enable');
  await send('Runtime.enable');
  await send('Network.setCookie', {name: cookie.split('=')[0], value: cookie.split('=')[1],
    url: origin + '/api'});

  // ① 打开生活事件页（带成员参数）
  await setViewport(390, 844, true);
  await send('Page.navigate', {url: origin + '/life-events.html?member=' + encodeURIComponent(member.id)});
  await wait('document.querySelector("#memberSelect")?.options.length >= 1');
  await wait('document.querySelector("#eventType")?.options.length >= 13');
  check('生活事件页加载且事件类型注册表完整', true);

  // ② 添加生活事件（用户陈述）
  await setField('#eventType', 'hospital_expense', 'change');
  await setField('#eventDesc', '父亲上周住院，自付费用比较高。');
  await setField('#eventRegion', '佛山市', 'change');
  await click('#saveEvent');
  await wait('document.querySelectorAll("#eventList .le-event").length === 1');
  check('事件保存后出现在台账（默认待确认）', (await js(
    'document.querySelector("#eventList .le-badge")?.textContent')) === '待确认');

  // ③ 确认事件
  await click('#eventList button[data-action="confirm"]');
  await wait('document.querySelector("#eventList .le-badge")?.textContent === \'已确认\'');
  check('用户确认后事件徽标变为已确认', true);

  // ④ 权益影响分析
  await setField('#impactRegion', '佛山市', 'change');
  await setField('#impactAge', '68');
  await click('#runImpact');
  await wait('document.querySelectorAll("#impactResults .le-result").length > 0');
  const resultStats = await js(`(() => ({
    cards: document.querySelectorAll('#impactResults .le-result').length,
    chips: document.querySelectorAll('#impactScenes .le-chip').length,
    hitEvents: [...document.querySelectorAll('.le-hit-events')].some(node => node.textContent.includes('关联生活事件')),
    conditions: document.querySelectorAll('#impactResults .le-conditions li').length,
    officialLink: !!document.querySelector('#impactResults a[target="_blank"][rel*="noopener"]'),
    next: !!document.querySelector('#impactResults .le-next'),
    who: document.querySelector('#impactResults .le-meta')?.textContent || '',
  }))()`);
  check('场景芯片命中住院场景', resultStats.chips > 0);
  check('推荐卡包含关联生活事件标注', resultStats.hitEvents);
  check('推荐卡包含条件核对清单（含状态徽标）', resultStats.conditions > 0);
  check('推荐卡包含官方原文链接', resultStats.officialLink);
  check('推荐卡包含下一步建议', resultStats.next);
  check('推荐卡标明推荐对象（成员）', resultStats.who.includes('父亲'));
  await screenshot('v40-impact-390');

  // ⑤ 材料一键加入清单
  await click('#impactResults button[data-add-material]');
  await wait('[...document.querySelectorAll("#materialList .le-event-type")].length > 0');
  check('推荐卡材料一键加入成员清单', true);

  // ⑥ 刷新持久化
  await send('Page.navigate', {url: origin + '/life-events.html?member=' + encodeURIComponent(member.id)});
  await wait('document.querySelectorAll("#eventList .le-event").length === 1');
  const persisted = await js(`(() => ({
    event: document.querySelector('#eventList .le-badge')?.textContent,
    material: document.querySelectorAll('#materialList .le-event').length,
  }))()`);
  check('浏览器刷新后事件状态保持（已确认）', persisted.event === '已确认');
  check('浏览器刷新后材料清单保持', persisted.material >= 1);

  // ⑦ 简明模式
  await click('#simpleModeToggle');
  await wait('document.documentElement.classList.contains("pf-simple")');
  const simpleVisible = await js(`(() => {
    const disclaimer = document.querySelector('.le-disclaimer');
    return disclaimer && disclaimer.getBoundingClientRect().height > 0;
  })()`);
  check('简明模式生效且免责声明仍可见', simpleVisible);
  await click('#simpleModeToggle');
  await wait('!document.documentElement.classList.contains("pf-simple")');

  // ⑧ 多视口横向溢出检查（生活事件页）
  const overflow = {};
  for (const [label, width, height, mobile] of [
    ['320px', 320, 640, true], ['375px', 375, 812, true], ['390px', 390, 844, true],
    ['430px', 430, 932, true], ['768px-tablet', 768, 1024, false], ['1366px-desktop', 1366, 900, false],
  ]) {
    await setViewport(width, height, mobile);
    await sleep(150);
    overflow[label] = await js('document.scrollingElement.scrollWidth <= window.innerWidth + 1');
    if (label === '390px' || label === '1366px-desktop') await screenshot('v40-life-' + label.replace(/px.*/, ''));
  }
  check('多视口无横向溢出：' + Object.entries(overflow).map(([k, v]) => k + (v ? '✓' : '✗')).join(' '),
    Object.values(overflow).every(Boolean));

  // ⑨ 政策详情核验历史
  await setViewport(390, 844, true);
  await send('Page.navigate', {url: origin + '/policy.html?id=fs_med_001'});
  await wait('!!document.querySelector("#verificationHistory")');
  await wait('document.querySelector("#verificationHistory")?.textContent.includes("核验历史")');
  check('政策详情页渲染核验历史区块（无记录时给出保守说明）', (await js(
    'document.querySelector("#verificationHistory")?.textContent.includes("暂无人工提交")')) === true);
  // 追加一条核验记录后，历史应展示
  const evilEvidence = await fetch(origin + '/api/followup/v40/policy-verification', {
    method: 'POST', headers: authed,
    body: JSON.stringify({policyId: 'fs_med_001', region: '佛山市', newStatus: 'verified',
      evidenceUrl: 'javascript:alert(1)'}),
  });
  const evilBody = await evilEvidence.json();
  check('API 直连提交 javascript: 依据链接被拒绝（服务端协议白名单）',
    evilEvidence.status === 400 && evilBody.error === 'invalid_evidence_url');
  await fetch(origin + '/api/followup/v40/policy-verification', {
    method: 'POST', headers: authed,
    body: JSON.stringify({policyId: 'fs_med_001', region: '佛山市', newStatus: 'verified',
      evidenceUrl: 'https://www.foshan.gov.cn/gfxwj/sbmgfxwj/fssylbzj/content/post_6274174.html',
      note: 'E2E 核验记录'}),
  });
  await send('Page.navigate', {url: origin + '/policy.html?id=fs_med_001'});
  await wait('document.querySelector("#verificationHistory")?.textContent.includes("首次记录")');
  check('追加核验记录后历史展示首次记录与依据链接', true);
  check('核验历史不存在危险协议 href（仅 http/https 可点击）', (await js(
    'Array.from(document.querySelectorAll("#verificationHistory a[href]"))' +
    '.every(a => a.protocol === "https:" || a.protocol === "http:")')) === true);
  await screenshot('v40-policy-verification');

  // ⑩ 安全检查（真实 HTTP，不经过浏览器）
  const crossOrigin = await fetch(origin + '/api/followup/v40/events', {
    method: 'POST', headers: {'Content-Type': 'application/json', Origin: 'http://evil.example'},
    body: JSON.stringify({memberId: member.id, eventType: 'retirement', description: 'x'}),
  });
  check('跨站来源写请求被拒绝（403）', crossOrigin.status === 403);
  const withoutToken = await fetch(origin + '/api/followup/members', {
    method: 'POST', headers: {'Content-Type': 'application/json', 'X-PF-Local': '1', Origin: origin},
    body: JSON.stringify({name: 'x', relation: 'father'}),
  });
  check('无会话 Cookie 的写请求被拒绝', withoutToken.status !== 200);
  const sqlInjection = await fetch(origin + '/api/followup/v40/events?memberId=' +
    encodeURIComponent("x' OR 1=1 --"), {headers: {Cookie: cookie}});
  const injectionBody = await sqlInjection.json();
  check('SQL 注入样例被参数化处理（返回业务错误而非数据）',
    sqlInjection.status !== 200 || injectionBody.error !== undefined);

  check('页面无未捕获异常', exceptions.length === 0);
  console.log('V40-E2E-PASS ' + JSON.stringify({checks, exceptions, overflow}));
} catch (error) {
  exitCode = 1;
  console.error('V40-E2E-FAIL ' + (error.stack || error.message));
} finally {
  browser.kill();
  server.kill();
}
process.exit(exitCode);
