# V4.1 第三阶段（P1-09 + P1-08）交付与统一验收报告

> 范围：P1-09 导航与入口体验优化、P1-08 简明模式体验优化。实施顺序 P1-09 → P1-08 → 统一验收。
> 本轮授权开发 P1-09/P1-08；未推送远程、未合并 main、未部署、未修改政策数据/规则引擎/数据库/P1-07 闭环。
> 基线：分支 `feature/national-competition-kimi`，HEAD `170937a97b91e99e3c8dfa23febbc5306381fdce`。

## 1. 开发前检查

| 项 | 结果 |
|---|---|
| 分支 | `feature/national-competition-kimi` ✅ |
| HEAD | `170937a97b91e99e3c8dfa23febbc5306381fdce`（P1-07 最终提交）✅ |
| 工作区（开工前） | 仅 3 份审查文档未跟踪，无源码改动 ✅ |
| 依据 | `docs/v41/P1-09-NAV-REVIEW.md`、`docs/v41/P1-08-SIMPLE-MODE-REVIEW.md`、`docs/v41/PHASE3-IMPLEMENTATION-PLAN.md` ✅ |

## 2. P1-09 实际修改清单（导航与入口）

| 文件 | 修改 |
|---|---|
| `frontend/assets/navigation-policy.js` | `route()` 将 `life-events.html` 纳入 `secondary + section='mine'`，事件页渲染五项全局导航并高亮「我的」；`policy.html` 的 `from` 映射新增 `life-events.html → mine`，事件→政策详情时高亮一致。 |
| `frontend/life-events.html` | Hero 顶部新增 `<a class="le-back" data-back>` 返回入口（复用导航层 `[data-back]`→`backFromSecondary`，回到进入来源 `from`/入口，默认 `services.html`）。 |
| `frontend/index.html` | 首屏主面板「查政策」下新增可见入口「记录家庭变化 · 从家里的变化发现权益」→ `life-events.html?from=index.html`（携带当前查询成员）；修正「发现动态」文案（原「从生活变化出发…」与实际跳 `find.html` 不一致）为「通过 AI 权益发现，查看可能相关的新政策」。 |
| `frontend/find.html` | `entry-links` 新增「记录家庭变化」入口 → `life-events.html?from=find.html`。 |
| `frontend/assets/life-events.css` | 新增 `.le-back` 返回入口样式（≥44px 触控）。 |

**关键点**：首页入口放在首屏可见面板（原 B~E 模块位于默认收起的「家庭画像与已有查询」details 内，不构成可见入口）；`member/query/from` 全链路保留（复用 P1-07）；不改五项主导航结构、不重建导航系统、不新增 Tab。

## 3. P1-08 实际修改清单（简明模式）

| 文件 | 修改 |
|---|---|
| `frontend/assets/pf-simple-mode.css` | **移除** 对 `.le-hint` 与 `.le-edit-row` 的 `display:none`；风险说明与编辑区在简明模式下保持可见。改为「当前任务突出 + 按钮放大（54px）+ 次要折叠」的降负策略，正文保持 16px 易读基线，避免整体放大反把页面拉长。 |
| `frontend/assets/pf-simple-mode.js` | `apply()` 增加：简明模式下自动收起「家庭材料登记」折叠区（`#materialsDetails.open=!enabled`），普通模式默认展开。 |
| `frontend/life-events.html` | 主任务加步骤编号（① 记录事件 / ② 已记录的事件 / ③ 权益影响分析）；「家庭材料清单」改为：标题与复用限制说明常驻可见，登记表单/列表放入可折叠 `<details>`（作为次级入口）。 |
| `frontend/assets/life-events.js` | 从推荐卡「+材料」添加时自动展开材料折叠区，保证状态提示可见。 |
| `frontend/assets/life-events.css` | 新增 `.le-step` 步骤徽标与 `.le-secondary`/材料折叠样式。 |

**信息保真红线**：未核实提示、政策来源/依据、待核条件、材料复用限制、规则引擎/主管部门说明、免责声明——普通与简明模式均可见；严禁 `display:none` 隐藏。编辑/确认/撤销恢复能力全部保留。

## 4. 修改前后 UI 对比截图

**修改后（真实 Edge 390×844，本次采集）** — `evidence/v41-p108-p109/screenshots/`：
- `00-home-entry-mobile.png`：首页「记录家庭变化」入口（首屏可见、不重叠）。
- `01-life-events-nav-mobile.png`：事件页五项全局导航，高亮「我的」。
- `02-normal-mode-mobile.png` / `03-simple-mode-mobile.png`：普通 vs 简明对比（简明收起材料表单、保留风险提示与步骤、按钮更大）。
- `04-simple-mode-375.png`：375px 简明。
- `05-policy-from-event-mobile.png`：事件→政策详情（携带 query/member/from）。
- `06-home-to-life-events-mobile.png` / `07-find-to-life-events-mobile.png`：首页/发现页 1 次点击进入事件页。

**修改前（V4.0 原始审查证据，基线）** — `evidence/v40-full-product-review-20261205/screenshots/`：
- `responsive-life-events-390x844.png`、`responsive-life-events-simple-390x844.png`、`responsive-life-events-simple-320x720.png`：原简单放大、控件不减、页面更长的简明模式。
- `visual-v2-mine-services-native-390.png`：原唯一入口在「我的-我的服务」。

## 5. 控件数量与页面高度对比（真实 Edge 实测）

| 指标 | 普通模式 | 简明模式 | 结论 |
|---|---:|---:|---|
| 可见可交互控件（390×844） | 26 | 22 | 简明减少 4（材料登记表单 3 + 折叠） |
| 页面高度（390×844，px） | 2591 | 2394 | 简明 −197px |
| 页面高度（375×812，px） | 2616 | 2468 | 简明 −148px |

> 简明模式不再「越简化越长」；控件数与页面长度均下降，同时风险信息可见（由 Edge 断言 `hintVisible`/`disclaimerVisible` 证明）。

## 6. 自动化测试完整结果

| 门禁 | 结果 |
|---|---|
| Python `unittest discover tests "test_*.py"` 全量 | **123/123 PASS**（含 DeepSeek 客户端 7 项） |
| 政策数据检查 `check_policy_data_ci.py` | **96/96 PASS**（广州 10 + 佛山 7 未改） |
| 独立政策 Oracle `v41_oracle_runner.py` | **21 场景 / 0 失败**，Oracle SHA-256 `a8051032d01ed7cdcbc0c0685ff8622adff2578772b2cad745957a2898a39c6c`（与基线一致） |
| V4.1 第一阶段 Edge `edge_v41_p1_credibility.mjs`（P1-01~06） | **31/31 PASS**，0 异常 |
| V4.0 Edge 生命周期 `edge_v40_lifecycle.mjs` | **23/23 PASS**，0 异常，6 视口无横向溢出 |
| V4.0 Edge 完整办理 `edge_v40_full_workflow.mjs` | **26/26 PASS**，0 异常 |
| P1-07 Edge `edge_v41_p107.mjs` | **14/14 PASS**，0 异常 |
| 新增 P1-08/P1-09 Edge `edge_v41_p108_p109.mjs` | **29/29 PASS**，0 异常 |
| 导航单元测试 `navigation_return.test.mjs` | **6/6 PASS**（含新增事件页 section/返回/政策高亮断言） |
| `git diff --check` | PASS |

新增 Edge 覆盖：事件页五项导航唯一高亮；首页/发现入口 1 次点击并带 `from`；事件页返回；事件→政策详情→返回 `member/query` 上下文；简明控件/高度下降；未核实与材料复用提示、免责声明可见；材料折叠；简明下编辑并保存；多视口（320/375/390/430/768/1366）无横向溢出与移动端底部占位；子女协助切成员清上下文。

## 7. Git 分支、HEAD、工作区状态

| 项 | 值 |
|---|---|
| 分支 | `feature/national-competition-kimi`（未切换） |
| HEAD | `170937a97b91e99e3c8dfa23febbc5306381fdce`（**未新增提交**） |
| 已修改源/测试文件 | `frontend/assets/life-events.css`、`frontend/assets/life-events.js`、`frontend/assets/navigation-policy.js`、`frontend/assets/pf-simple-mode.css`、`frontend/assets/pf-simple-mode.js`、`frontend/find.html`、`frontend/index.html`、`frontend/life-events.html`、`tests/navigation_return.test.mjs`（共 9 个） |
| 新增未跟踪文件 | `tests/edge_v41_p108_p109.mjs`、`docs/v41/P1-08-SIMPLE-MODE-REVIEW.md`、`docs/v41/P1-09-NAV-REVIEW.md`、`docs/v41/PHASE3-IMPLEMENTATION-PLAN.md`（+本报告） |
| 被回归测试自动改写 | `evidence/v41-p107/*`（运行 P1-07 Edge 时重新生成的截图与结果，属测试产物，非源码） |
| 未推送/未合并/未部署 | 是（按要求） |

说明：`**/evidence/` 被 `.gitignore` 忽略；本次新增 `evidence/v41-p108-p109/` 证据在磁盘可用但不纳入版本控制。

## 8. 未解决问题与风险

1. **简明模式的字体策略权衡**：为保证「页面变短」硬验收，简明模式正文保持 16px 基线（不整体放大），降负依赖折叠 + 54px 大按钮 + 步骤化；若后续要求更强字体放大，需在「高度下降」与「放大」间重新取舍（可对文字重排后再评估）。
2. **未运行 `edge_phase1.mjs`**：该脚本非自包含，需预置 `evidence/phase2a-browser.stdout.log` 与 8148 端口 phase2a 预览服务/专用数据库；不在本次必需回归清单内，且与本次改动无关。导航相关回归已由 `navigation_return.test.mjs`、`edge_v41_p1_credibility`、`edge_v40_lifecycle`、新 Edge 覆盖。
3. **证据产物变化**：运行 P1-07 Edge 会重写 `evidence/v41-p107/` 截图与 `edge-results.json`（时间戳/像素级差异），属正常测试产物。
4. **环境边界**：沿用既有边界——未做真机、屏幕阅读器、非 Edge 浏览器、Windows 高对比验证；手机证据为真实 Edge 设备模拟（390×844 等）。
5. 未新增后端/数据库/政策数据改动；如未来需服务端支撑新的任务分步，需另行评估（本阶段不需要）。

## 9. 验收结论

### P1-09 导航与入口 —— **PASS**
- 首页首屏、发现页各有 1 次点击可达的生活事件入口并携带 `from`；
- 生活事件页挂载唯一五项全局导航并高亮「我的」，可返回进入来源；
- 事件→政策详情→返回保留 `member/query/from`；本人/子女协助路径正常；切换成员清理旧上下文；
- 多视口无横向溢出、移动端底部导航不遮挡；未破坏 P1-07 历史与办理闭环（P1-07 Edge 14/14、lifecycle/full 全过）。

### P1-08 简明模式 —— **PASS**
- 控件数 26→22、页面高度 390：−197px / 375：−148px，真正减负；
- 未核实提示、政策来源/依据、待核条件、材料复用限制、规则引擎/主管部门说明、免责声明在简明模式均可见（无 `display:none` 隐藏）；
- 生活事件编辑、确认、撤销恢复、材料折叠均可正常使用；
- 主任务步骤化（①②③），当前任务突出，说明性次级内容合理折叠。

### 第三阶段整体 —— **PASS**
指定验收项（导航、简明、设备多视口、全部回归门禁）均已执行并通过；未删除测试、未放宽断言、未隐藏问题。等待项目负责人验收。

（本阶段仅授权 P1-09/P1-08 开发；未推送远程、未合并 main、未部署。完成后停止，等待验收。）
