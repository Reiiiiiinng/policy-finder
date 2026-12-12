# V4.1 第三阶段 P1-09 导航与入口专项审查报告（只读）

> 文档性质：实施前专项审查（只读）。本轮**未修改任何源码、数据库、政策数据或测试文件**，未 commit/push/merge。
> 审查对象：导航与入口体验优化（P1-09）。优先级 P1-09 → P1-08，本报告仅覆盖 P1-09。

## 1. 基线与范围

| 项 | 值 |
|---|---|
| 分支 | `feature/national-competition-kimi` |
| HEAD | `170937a97b91e99e3c8dfa23febbc5306381fdce`（2026-12-05，`feat: 完成 V4.1 P1-07 事件查询办理闭环`） |
| 工作区 | 干净（`git status --short` 无输出） |
| 已完成 | 第一阶段 P1-01～P1-06（`05fb27a`→`0c9830f`）、第二阶段 P1-07（`0c9830f`→`170937a`） |
| 本轮范围 | 仅 P1-09 审查+方案；P1-08 见另一份报告 |

基线核实结论：实际 HEAD、分支与任务给定基线完全一致，无未提交改动，可安全基于此基线评估。

## 2. 原始问题（来源：V4.0 全面产品体验审查报告）

原始问题定义见 `evidence/v40-full-product-review-20261205/政策找人-V4.0-全面产品体验审查报告.md`：

- **P1-09（§8.2，L506-515）**：核心生活事件功能入口隐蔽，页面自身无返回或全局导航。可见主入口只在「我的」服务列表；`navigation-policy` 未给事件页分配 section，事件页没有返回链接；实测事件页 `nav=0、links=0`。修改建议：在首页或 AI 发现增加「记录家庭变化」任务入口；事件页接入统一返回和五项导航，并标记所属「我的」或「AI发现」之一，避免两套高亮。预计风险低～中。
- 关联条目：
  - §2.3（L138-151）：重复/并存入口——`search.html` 与 `discovery-c.html` 两套政策目录；`original-home` 仍可用；家庭生活事件主要入口仅在「我的 → 我的服务」，首页与 AI 发现无直接入口，事件页本身无返回链接或全局导航；简明模式仅在事件页可见。
  - §2.4（L153-155）：不需要推翻导航。最合理小改是保留五项主导航，把「家庭生活事件」提升为首页/AI发现明确任务入口，事件页接入统一返回和导航；逐步收敛两个政策目录与两类历史名称。
  - §5.2（L280）：生活事件页「无返回和全局导航」。
  - §9.2 D / §11.1（L641、L702）：D 工作包含入口与事件页导航；顺序第 5 位，优先级高，改动较小。
  - §11.2 验收门槛（L720、L725）：用户 1 次点击进入；8 视口无导航遮挡。

本报告按任务给定的 6 项检查重点逐项核对（见第 4 节）。

## 3. 现状代码证据（真实 HEAD）

| 关注点 | 代码位置 | 事实 |
|---|---|---|
| 事件页是否有全局导航 | `frontend/assets/navigation-policy.js` L7-34、L63-71 | `route()` 的 `destinations` 只含 index/search/find/consult/services；`life-events.html` 不在其中，`family/self/discover/secondary/policy` 各分支均不匹配 → `section=null`、`type='unknown'`、`showBottomNav=false`。`mount()` 在 `showBottomNav=false` 时直接移除 `.pf-global-nav` 并返回，故事件页**不渲染五项导航**。 |
| 事件页是否调用底部导航挂载 | `frontend/life-events.html` L1、L114-117；`tcb-ui.js` L260 | 事件页只加载 `pf-service-v3-activation.js`、`pf-simple-mode.js`、`navigation-policy.js`、`pf-ns.js`、`app.js`、`followup-client.js`、`life-events.js`。**未加载 `tcb-ui.js`**，`mountBottomNav()`（定义于 `tcb-ui.js` L260）在事件页既未加载也未被调用；首页/`policy.html`/`plan.html` 则显式 `mountBottomNav()`。**两条导航通路都无法覆盖事件页**。 |
| 事件页是否有返回按钮 | `frontend/life-events.html` 全文（117 行） | 无任何 `[data-back]` 元素、无返回链接、无 topbar。用户进入后除浏览器后退外无页面内出路。 |
| 是否有生活事件直接入口（首页） | `frontend/index.html` L233-235、L239-240、L261-263、L77-109 | 首页「发现动态」卡文案「从生活变化出发，发现可能相关的政策」，点击跳 `find.html`（非事件台账）；「发现相关政策」宫格 → `find.html`；「我的权益」→ `services.html`。**首页无任何指向 `life-events.html` 的链接**（全文 `life-events` 命中 0 次）。 |
| 是否有生活事件直接入口（AI 发现） | `frontend/find.html` L39-42 | 落地页次级入口仅「查询历史」「政策目录」；无「记录家庭变化/生活事件」。`life-events` 命中 0 次。 |
| 唯一可见入口 | `frontend/assets/mine-business.js` L53、L107 | 「我的」服务列 `mineLifeEvents`「家庭生活事件」卡，`href = scoped('life-events.html')`。即目前唯一主入口，且埋在「我的」→「我的服务」中（与 6 个服务卡并列）。 |
| 事件→政策详情上下文 | `frontend/assets/life-events.js` L212-218 | `eventPolicyLink()` 生成 `policy.html?id&query&member&from=life-events.html?...`，**已携带 query/member/from**（P1-07 成果）。 |
| 政策→反回事件页 | `frontend/assets/navigation-policy.js` L84-102；L5 | `from=life-events.html?...` 在 `allowed` 白名单内，`backFromSecondary()` 走 `location.replace(target)` 回到事件页；事件页 `restoreEventQuery()`（`life-events.js` L375-393）可恢复分析。 |
| 成员/query 上下文保留 | `frontend/assets/life-events.js` L45-47、L605-610 | 进入读取 `?member`；切成员时 `searchParams.set('member')` 并 `delete('query')`，避免串成员。 |
| 本人/子女协助区分 | `frontend/life-events.html` L12-16；`life-events.js` L45-46 | 仅有「为哪位成员记录？」下拉，无「本人 / 子女协助」模式自述或来源标注；事件页不接收/不呈现 `mode`。 |

## 4. 六项检查重点逐项结论

1. **能否快速找到生活事件入口** —— **仍存在**。唯一主入口在「我的→我的服务」，首页与 AI 发现均无直达；评委/长辈很难 1 次点击到达。
2. **首页、发现、生活事件、政策详情、办理计划之间导航是否连贯** —— **部分存在**。事件→政策详情→意向→计划链路已由 P1-07 打通；但「首页/发现→生活事件」缺入口、「生活事件→回首页/发现」缺出口，整链在两端断裂。
3. **返回按钮、页面跳转、历史上下文是否正确** —— **仍存在（返回）／已解决（上下文）**。事件页无返回按钮；但事件→政策→返回事件的 `member/query/from` 上下文已保留并可恢复。
4. **本人和子女协助两种路径是否容易理解** —— **部分存在**。成员切换与 `?member` 保留正确，但事件页不表达「本人 / 替父母办理」语境，用户需自行推断当前是谁的记录。
5. **是否存在重复入口、入口隐藏、跳转丢失成员/query** —— **入口隐藏仍存在；跳转丢失已解决；重复入口属 P2-02 暂不处理**。跳转链路 `member/query` 不再丢失（P1-07）；重复的「两套政策目录 / 两类历史」属 P2-02 范围。
6. **能否形成清晰操作路径（记录变化→确认→发现权益→查看政策→保存意向→进入办理计划）** —— **链路可走通但不清晰**。技术上可完成，但入口隐蔽 + 事件页无出口导航，导致路径「进得去、绕不出、找不全」。

## 5. 分类汇总（已解决 / 仍存在 / 建议修改 / 暂不处理）

### 5.1 已解决（勿重复开发）
- 事件分析→政策详情携带 `id/query/member/from`（`life-events.js` L212-218）。
- 政策详情返回事件页的 `from` 白名单已含 `life-events.html`（`navigation-policy.js` L5、L84-102）。
- 切换成员清理旧 query 上下文（`life-events.js` L605-610）；跨成员隔离由后端保障。
- `safeReturn` 允许 `life-events.html` 作为返回目标。

### 5.2 仍存在
- **事件页无五项全局导航**（`showBottomNav=false`，且未加载 `tcb-ui.js`）。
- **事件页无返回按钮**。
- **首页、AI 发现页无「记录家庭变化/生活事件」入口**。
- **首页「发现动态」文案语义错位**：说「从生活变化出发」却跳 `find.html`（AI 发现），与「生活事件台账」心智不符。

### 5.3 建议修改（本阶段 P1-09 实施项）
- `navigation-policy.js`：为 `life-events.html` 分配节 `section='mine'`（保留 `type` 为二级），使事件页渲染五项导航并高亮「我的」；不改 5 个 tab 结构与 `allowed` 语义。
- `life-events.html` / 导航层：提供统一返回入口（复用 `[data-back]` 走既有返回链；默认回到 `entryFrom`，兜底 `index.html`）。
- `index.html`：在「家庭画像」或「服务入口」增加「记录家庭变化」入口，直达 `life-events.html`（携带当前成员）。
- `find.html`：在 `entry-links` 增加「记录家庭变化」入口，直达 `life-events.html`。
- 统一入口归属与高亮，避免与既有「重新评估家庭情况 / 发现相关政策」产生两个并列的「记录变化」心智。

### 5.4 暂不处理（明确排除本阶段）
- 两套政策目录 `search.html` vs `discovery-c.html` 收敛（P2-02）。
- 两类历史「查询历史 / AI 发现记录」命名收敛（P2-02）。
- `original-home.html` 收编。
- 新增任何一级 Tab（违反 §10「五项主导航不变」）。
- 重写导航系统（违反实施边界第 2 条）。

## 6. 修改方案（供实施阶段执行，本轮不实现）

**方案 A（推荐，最小改动、可回退）**
1. 导航层：`navigation-policy.js` 的 `route()` 增加 `if(name==='life-events.html'){type='secondary';section='mine';}`（放在 secondary 判定旁），确保 `showBottomNav=true`。事件页已在 `allowed`，无需再改白名单。
2. 返回入口：`life-events.html` hero 区新增返回链接（`[data-back]` 或 `<a>` 指向 `PFNavigation.context().entryFrom || 'index.html'`），与既有 `backFromSecondary()` 兼容；不引入第二套返回语义。
3. 首页入口：`index.html` 服务宫格新增「记录家庭变化」磁贴（或家庭画像区次级链接）→ `life-events.html?member=<当前成员>`；保留既有「发现相关政策」不变。
4. AI 发现入口：`find.html` `entry-links` 增加「记录家庭变化」→ `life-events.html`。
5. 样式：`navigation.css`/`life-events.css` 保证底部导航不遮挡（`.le-app` 已有 `padding-bottom: calc(88px + safe-area)`，需回归确认）。

**方案 B（备选）**：仅在首页/AI 发现加入口，事件页用顶部返回链接而不挂五项导航。**不推荐**：无法满足「事件页接入统一返回和五项导航」的原始验收门槛，且不解决「绕不出」。

## 7. 验收标准（P1-09）

必须全部满足方可通过：

1. `life-events.html` 渲染五项全局导航，`aria-current` 命中「我的」，且**仅有唯一高亮**。
2. `life-events.html` 存在可用返回入口：点击回到 `entryFrom`（默认 `index.html`）；从政策详情返回事件页不产生「返回再返回」死循环。
3. 首页与 `find.html` 各存在一个「记录家庭变化」入口，**1 次点击**到达 `life-events.html`，并在有当前成员时携带 `member`。
4. 链路上下文保持：事件→政策详情→返回事件保留 `member/query`；事件→意向→计划保留 `plan_id/member`（复用 P1-07，不得回退）。
5. Edge（真实浏览器、390×844 及 320/375/430/768/1024/1366/1440 多视口）：
   - 首页入口点击 1 次进入事件页并高亮「我的」；
   - 事件页返回可用；
   - 8 视口无横向溢出、底部导航不遮挡最后主操作。
6. 回归门禁：`tests/navigation_return.test.mjs`、`tests/edge_phase1.mjs`（导航高亮/不遮挡）、`tests/edge_v41_p107.mjs`（成员/query 上下文）全部保持 PASS。

## 8. 预计风险

- **中低**。入口归属需统一，但不改五栏结构；主要风险是 `navigation-policy.js` 改动波及 `section` 判定或 `safeReturn`，以及新增底部导航后事件页内容被遮挡。均可用既有回归套件覆盖。

## 9. 结论

P1-09 **尚未实施**，原始 4 项缺陷（入口隐蔽、无返回、无全局导航、语义错位）在当前 HEAD 全部仍存在；P1-07 已解决「事件→政策→返回」的上下文丢失。建议按方案 A 以最小改动补齐入口与导航，风险中低，先行实施。
