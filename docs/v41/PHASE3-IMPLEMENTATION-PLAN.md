# V4.1 第三阶段 P1-08 / P1-09 实施计划（方案阶段，未开发）

> 文档性质：实施前方案。本轮**仅授权专项审查与方案制定，不授权开发**；未修改源码/数据库/政策数据/测试文件，未 commit/push/merge。
> 基线：`feature/national-competition-kimi`，HEAD `170937a`，工作区干净。
> 前置：第一阶段 P1-01～06（`0c9830f`）、第二阶段 P1-07（`170937a`）已完成。
> 详细审查证据见：`docs/v41/P1-09-NAV-REVIEW.md`、`docs/v41/P1-08-SIMPLE-MODE-REVIEW.md`。

## 1. 目标、边界与约束

**目标（来自路线图 Now 工作包 D，`roadmap-v41.md` L13、L641、L720）**
- 首页 / AI 发现可进入生活事件；事件页有返回和全局导航；简明模式减少主任务层级且保留风险说明。
- 验收：用户 1 次点击进入；简明路径更短且信息保真。

**实施边界（逐条遵守）**
1. 保留现有 V4.1 业务架构；2. 不重建导航系统；3. 不新增无必要 AI 功能；4. 不修改政策数据与规则引擎；5. 不改变 P1-07 已完成的办理闭环；6. 不提前实施其他未授权功能；7. 视觉优化必须有明确交互收益。

**红线（不可触碰）**
- 不隐藏政策来源、核验状态、待核条件、材料复用限制、免责声明。
- 不改五项主导航结构（§10「不增加一级 Tab」）。
- 不为「减负」压缩字号或删功能；减负靠折叠非当前任务。
- 入口与返回不得丢失 `member/query/plan_id/from` 上下文（P1-07 成果）。

## 2. 实施策略与顺序

优先级 **P1-09 → P1-08**（任务指定，且与 roadmap §11.1 第 5、6 位一致：先让链路可被发现，再在稳定入口上重排事件页 UI，避免重复改 UI）。

- 步骤 A：P1-09 导航与入口（低～中风险，改动小，先做）。
- 步骤 B：P1-08 简明模式任务重组（中风险，依赖 A 的页面结构稳定）。
- 步骤 C：测试补齐 + 8 视口回归 + 证据留存 + 交付报告。

## 3. 工作分解（WBS）

| 编号 | 工作项 | 负责层 | 依赖 | 产出 |
|---|---|---|---|---|
| A1 | `navigation-policy.js` 为 `life-events.html` 分配 `section='mine'`，开启底部导航 | 前端导航 | — | 事件页五项导航、唯一高亮 |
| A2 | 事件页返回入口（复用 `[data-back]`/`entryFrom`） | 前端导航/页面 | A1 | 返回可用 |
| A3 | 首页「记录家庭变化」入口 | 前端首页 | — | index→life-events 1 次点击 |
| A4 | AI 发现页「记录家庭变化」入口 | 前端发现 | — | find→life-events 1 次点击 |
| A5 | 导航样式与底部占位回归（`navigation.css`/`life-events.css`） | 前端样式 | A1-A4 | 8 视口无遮挡 |
| B1 | 简明模式移除 `.le-hint` 隐藏，保留风险信息 | 前端 CSS | A | 信息保真 |
| B2 | 事件录入/确认/分析主任务步骤化或分区；材料改次级 `<details>` | 前端页面/JS/CSS | A | 主任务聚焦 |
| B3 | 简明模式控件数/页面高度下降（折叠而非压字） | 前端 CSS/JS | B2 | 量化下降 |
| B4 | 简明模式仍可内联编辑描述（不隐藏 `.le-edit-row`） | 前端 CSS/JS | B2 | 纠错可用 |
| C1 | 新增/改造自动化测试与 Edge 断言 | 测试 | A/B | 见第 6 节 |
| C2 | 8 视口回归 + 截图证据 + 交付报告 | 测试/文档 | A/B/C1 | 验收材料 |

## 4. 页面与交互调整清单

| 页面/组件 | 调整 | 交互收益 | 对应 |
|---|---|---|---|
| `frontend/assets/navigation-policy.js` | `route()` 增加 `life-events.html → section:'mine', type:'secondary'`；不改 `allowed` 与 5 tab | 事件页出现统一导航并可返回 | A1/A2 |
| `frontend/life-events.html` | 顶部新增返回入口；材料区块改 `<details>`；主任务分区/步骤标记；`.le-hint`/`.le-disclaimer` 常驻 | 可进出、主任务聚焦、信息保真 | A2/B2 |
| `frontend/index.html` | 「家庭画像」或「服务入口」新增「记录家庭变化」磁贴/链接 → `life-events.html?member=` | 首页 1 次点击进入事件台账 | A3 |
| `frontend/find.html` | `entry-links` 新增「记录家庭变化」→ `life-events.html` | AI 发现页可转事件台账 | A4 |
| `frontend/assets/pf-simple-mode.css` | 移除 `.le-hint` 隐藏；折叠次级区块；保留放大 | 简明真正减负且保真 | B1/B3 |
| `frontend/assets/pf-simple-mode.js` | 最小 class 切换（简明下默认收起材料 details），不做重排 | 减负、可退出恢复 | B2/B3 |
| `frontend/assets/life-events.js` | 保证简明下内联编辑可用；材料 details 事件不影响数据流 | 纠错可用 | B4 |
| `frontend/assets/life-events.css` / `navigation.css` | 材料 details、主任务分区、底部导航占位 | 布局稳定、无遮挡 | A5/B2 |

> 交互路径目标（对应任务检查点 6）：`记录生活变化 → 确认事件 → 发现权益 → 查看政策 → 保存意向 → 进入办理计划`，要求从首页/发现均能 1 次点击进入事件页，事件页可原路返回，且事件→政策→意向→计划保留上下文。

## 5. 修改文件预测清单

| 文件 | 预期改动 | 改动类型 | 风险 |
|---|---|---|---|
| `frontend/assets/navigation-policy.js` | 新增 life-events 的 section 判定 | 小 | 中（影响高亮/返回，需回归） |
| `frontend/life-events.html` | 返回入口、材料 `<details>`、主任务分区 | 中 | 中 |
| `frontend/index.html` | 新增 1 个入口链接/磁贴 | 小 | 低 |
| `frontend/find.html` | `entry-links` 新增 1 项 | 小 | 低 |
| `frontend/assets/pf-simple-mode.css` | 移除 `.le-hint` 隐藏、折叠规则 | 中 | 中（保真红线） |
| `frontend/assets/pf-simple-mode.js` | 简明下材料 details 默认收起/恢复 | 小 | 低～中 |
| `frontend/assets/life-events.js` | 编辑可用性、details 事件 | 小 | 低 |
| `frontend/assets/life-events.css` | details/分区/底部占位样式 | 中 | 低 |
| `frontend/assets/navigation.css` | 事件页底栏兼容微调 | 小 | 低 |
| `tests/navigation_return.test.mjs` | 增加 life-events route/section 断言 | 小 | 低 |
| `tests/edge_v40_lifecycle.mjs` | 扩充简明模式断言（hint 可见/控件下降/高度下降） | 中 | 中 |
| 新增 `tests/edge_v41_p108_p109.mjs`（建议） | 真实 Edge：入口 1 点击、事件页导航/返回、简明保真与减负 | 新增 | 中 |
| 不改动 | 后端、迁移、政策 JSON、规则引擎、`tests/test_*.py` 既有断言（除版本号若有） | — | — |

**明确不改**：`backend/**`、`data/**` 政策数据、`backend/policy_engine*`、P1-07 决策闭环逻辑、`main` 分支。

## 6. 自动化测试及 Edge 验收方案

### 6.1 单元/静态测试
- `tests/navigation_return.test.mjs`：新增断言——`route('life-events.html')` → `{section:'mine', showBottomNav:true}`；`allowed` 含 life-events；`safeReturn('life-events.html?member=x&query=y')` 保留 `member/query`。
- 保留既有：`find.html` 返回 search 目标断言、`returnTarget` 空值断言。

### 6.2 真实 Edge E2E（新增 `tests/edge_v41_p108_p109.mjs`，390×844 为主，多视口补充）
**P1-09 断言**
1. 首页存在「记录家庭变化」入口，点击 1 次后 `location` 为 `life-events.html` 且 `?member=` 存在（若有当前成员）。
2. `find.html` 存在「记录家庭变化」入口，点击 1 次到达 `life-events.html`。
3. 打开 `life-events.html`：`.pf-global-nav` 存在，5 个 tab，`[data-tab=mine][aria-current=page]` 唯一高亮。
4. 事件页返回按钮可用：点击回到 `entryFrom`（默认 `index.html`）。
5. 事件 → 政策详情 → 返回事件：URL 保留 `member/query/from`；`restoreEventQuery` 成功恢复（复用 P1-07 能力，断言不回退）。
6. 多视口（320/375/390/430/768/1024/1366/1440）：无横向溢出；`.pf-global-nav` 不遮挡最后主操作（沿用 `edge_phase1.mjs` 的 nav 定位断言思路）。

**P1-08 断言**
7. 切简明模式后：`.le-hint` 全部可见（至少断言页面存在可见的「未经官方核实」「复用…不代表…接受」文本节点且 `offsetParent` 非空）；`.le-disclaimer` 可见。
8. 控件数下降：统计可见可交互控件（`button, a[href], input, select, textarea, summary` 过滤可见），断言 `简明 < 普通`（目标 ≤18，实测记录）。
9. 页面高度下降：`document.documentElement.scrollHeight` 简明 `<` 普通（320×720、375×812、390×844）。
10. 简明模式下点「修改描述」→ 文本域可见且可输入 → 保存成功。
11. 退出简明模式后恢复普通呈现，材料 details 可达。

### 6.3 回归门禁（必须全绿）
- Python `tests/test_*.py` 全量（沿用当前基线通过数）。
- `tests/edge_v41_p107.mjs`（P1-07 闭环不回退）。
- `tests/edge_v40_lifecycle.mjs`（生活事件主流程+简明）。
- `tests/edge_phase1.mjs`（导航高亮/不遮挡）。
- `tests/navigation_return.test.mjs`。
- `git diff --check`、JS/Python 语法检查。

### 6.4 验收证据留存
- 截图：首页入口、find 入口、事件页导航高亮、事件页返回、简明模式（保真+减负前后对比）各原生视口图。
- 机器结果：新增 Edge 结果 JSON；简明模式控件数/高度前后对比表。
- 交付报告：按 P1-07-DELIVERY 格式撰写第三阶段交付/验收报告。

## 7. 潜在回归风险

| 风险 | 诱因 | 影响 | 缓解 |
|---|---|---|---|
| 导航高亮错误/多高亮 | `navigation-policy.js` section 判定改动 | 事件页高亮到错误 tab；其他页 section 受影响 | 仅新增 life-events 分支；跑 `edge_phase1`/`navigation_return` |
| 底部导航遮挡内容 | 事件页新增固定导航 | 最后主按钮被挡 | 复核 `.le-app` 底部 padding；8 视口断言 |
| 返回链死循环/丢上下文 | 新增返回 + 既有 `from` 语义冲突 | 返回错页/上下文丢失 | 复用既有 `[data-back]`；断言 member/query 保留 |
| 简明模式再次隐藏风险信息 | 误用 `display:none` | 触碰 P1-08 红线，信任受损 | 明确禁止隐藏 `.le-hint`；测试断言可见 |
| 减负不达标（仍更长/控件不减） | 只改 CSS 不折叠 | 验收不通过 | 以「折叠非当前任务」实现减负；量化断言 |
| 折叠材料导致功能不可达 | 材料 details 默认收起 | 用户找不到材料登记 | details 标题清晰、普通模式可展开、仍可操作 |
| 首页/发现入口打乱既有布局 | 新增磁贴 | 2×2 宫格/entry-links 版式错位 | 8 视口回归首页与发现页 |
| P1-07 闭环回退 | 改事件页/政策链接 | 事件→意向→计划断链 | `edge_v41_p107` 必跑，不改 `from/query/member` 契约 |
| 测试断言过宽掩盖问题 | 沿用旧简明断言 | 缺陷漏检 | 扩充为保真+减负+编辑三类断言 |

## 8. 工作量与实施顺序建议

| 阶段 | 工作 | 预估工作量 | 风险 |
|---|---|---|---|
| A. P1-09 入口与导航 | A1-A5 | 约 0.5～1 人日 | 低～中 |
| B. P1-08 简明模式重组 | B1-B4 | 约 1～1.5 人日 | 中 |
| C. 测试与证据 | C1-C2 | 约 0.5～1 人日 | 中 |
| 合计 | — | **约 2～3.5 人日** | 中 |

**建议顺序**：A1→A2→A3/A4→A5（先导航再入口，入口依赖页面可返回）→ B1→B2→B3→B4 → C1→C2。
**合并建议**：P1-09 单独一次提交（导航与入口），P1-08 单独一次提交（简明模式），测试随各自提交；最终一份第三阶段交付报告。

## 9. 交付门禁与停止条件

**门禁（全部满足才可交付）**
- P1-09：事件页五项导航且唯一高亮；事件页可返回；首页与 find 各 1 次点击进入；上下文不回退；8 视口无遮挡。
- P1-08：简明模式风险信息全保真；控件数与页面高度下降；主任务清晰、材料次级；编辑可用；可退出可返回。
- 回归：Python 全量 + 4 套 Edge + navigation_return 全绿；`git diff --check` 通过；无政策数据/后端改动。

**停止条件**：本轮审查与方案在此停止，等待项目负责人确认后再进入开发阶段；确认后方可修改源码并执行第 3 节 WBS。

## 10. 结论

- P1-09、P1-08 在当前 HEAD 均**尚未实施**，原始缺陷绝大多数仍存在（详见两份专项报告的分类表）。
- 两者可在现有架构内以最小改动完成，不重建导航、不改后端与政策数据、不回退 P1-07。
- 建议先 P1-09（低～中风险）后 P1-08（中风险），总工作量约 2～3.5 人日。待负责人确认后进入开发。
