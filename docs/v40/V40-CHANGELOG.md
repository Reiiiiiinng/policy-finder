# V4.0 变更日志（第一轮开发）

基线：`feature/v3.4-policy-actionability` @ `01a56f630eb5200599a5f52fd2abd7a8dae3fa8a`
分支：`feature/v4.0-national-competition`（独立 worktree `policy-finder-v4`）
**本轮未 commit / 未 push（等待用户授权）。**

## 新增

- **生活事件数据模型**：迁移 v7 新增 `life_events` / `member_materials` / `task_materials` / `policy_verification_log` 四张表（成员域约束、CHECK 白名单、修订号）。
- **生活事件 API**（`backend/life_events.py` + server v40 路由）：13 类事件；创建/修改/确认/取消确认/撤销/恢复；事件来源三级（user_stated/system_inferred/official）。
- **事件驱动权益发现**：`events/impact`——已确认事件 → 显式场景映射（含"映射必须在政策库真实存在"防漂移测试）→ 规则引擎匹配 → 每条推荐附加 `hit_events` 触发事件标注 + 既有证据链。无 AI Key 完整可用。
- **材料目录与复用**（`backend/family_materials.py`）：按成员归属、跨事项引用（link/unlink-task）、甲成员材料禁挂乙成员事项（409 member_conflict）、prepared/needs_update 状态。
- **政策核验记录**（`backend/policy_verification.py`）：只追加审计日志（前后状态 + evidence_url），不自动改写政策内容。
- **生活事件前端页**：`frontend/life-events.html` + `assets/life-events.js/.css`——事件台账、材料清单、影响分析（场景芯片/推荐卡/证据/官方原文链接/材料一键加入）。
- **简明模式**：`assets/pf-simple-mode.js/.css`，放大字号按钮、收起次要内容；不隐藏政策依据、核验状态、待确认提示与免责声明。
- **入口接线**：我的页新增「家庭生活事件」服务卡（mine-business.js）；`life-events.html` 加入导航安全返回白名单。
- **测试**：`tests/test_v40_life_events.py`（14 项）、`tests/test_v40_materials.py`（6 项）。
- **文档**：docs/v40/ 下 9 份国赛交付文档。

## 修改

- `backend/followup_db.py`：新增迁移 v7（SCHEMA_VERSION 6→7；升级前自动备份机制原样生效）。
- `backend/server.py`：`/api/followup/v40/*` 路由分发（life_events / family_materials / policy_verification）。
- `tests/test_v33_migration.py`：版本断言 6→7 并增强（旧断言过时，B 类更新）。
- `frontend/assets/mine-business.js`、`frontend/assets/navigation-policy.js`：入口与白名单各一处增量。

## 继承未改动

V3.4 全部既有页面、匹配引擎、后续计划/咨询/进度、身份与安全机制、政策数据 JSON（本轮未批量改写任何政策内容）。

## 已知待办（P2 / 下一轮）

1. follow-up.html 计划任务页的材料引用 UI（后端 link-task 已就绪）。
2. 政策详情页展示核验记录历史（API 已就绪）。
3. 新页面浏览器 E2E 与逐视口截图验证。
4. 语音输入/朗读（P2，浏览器能力探测后渐进增强）。
5. 用户测试按 V40-USER-TEST-PLAN 执行。

---

# 第二轮（2026-12-01 下午）集中完善

## 修复（均为真实缺陷）

- **A 类·严重**：`followup-client.js` 未暴露 `request`/`write` → 生活事件页前端数据流在真实浏览器中全部失效（第一轮仅 API 冒烟未发现）。已修复并由浏览器 E2E 回归证明。
- **A 类**：推荐卡证据明细键名与引擎实际返回不符（`profile_basis/policy_conditions/citation`），证据从未渲染。已修复，现展示画像依据、条件核对清单（已满足/不满足/待确认徽标 + 条款引用）。
- **A 类**：材料字段取 `item.name`（实际 `item.item`），材料按钮渲染空标签。已修复。
- **B 类**：`pf-simple-mode.js` head 与页尾重复引入。改为单次加载 + `window.PFSimpleMode` 防重复初始化 + 按钮防重复绑定。
- **文档不一致**：审计文档 `SCHEMA_VERSION = 5`/"迁移 v6" 与代码不符（实际 V3.4=6、V4.0 新表在 v7）；`life_events.py` 注释同错。均已按代码修正。

## 新增

- **计划任务材料引用 UI**：follow-up prepare 视图新增「家庭材料清单（跨事项复用）」面板——查看/引用/取消引用/引用计数/需要更新提醒，复用 v40 link-task API 与幂等写。
- **政策详情核验历史**：policy.html 来源卡后新增「核验历史（只追加，不可覆盖）」区块，区分首次记录与后续核验，附核验依据链接。
- **推荐卡增强**：推荐对象（成员）标注、有效状态（effective/expires）、条款引用、下一步建议（区分"存在不满足条件/先确认 N 项/可进入办理准备"）。
- **语音渐进增强**：能力探测后才显示——Edge/Chrome 支持 `speechSynthesis` 朗读推荐（可停止）、`SpeechRecognition` 语音转文字（结果仍标记为用户陈述）；不支持则保留普通输入与阅读。
- **浏览器 E2E**：`tests/edge_v40_lifecycle.mjs`（原生 CDP + Edge headless，无需第三方依赖），20 项检查全通过，截图存 evidence/（.gitignore 已忽略）。
- **迁移行为独立核查**：空库创建/重复初始化/v6→v7 升级/旧数据保留/跨成员 FK 拒绝/CHECK 白名单，全部 PASS。

## 第二轮回归

70（unittest）+ 7（DeepSeek）+ 1（独立检查）= 78 项全通过；浏览器 E2E 20 项全通过。**本轮仍未 commit / 未 push。**

## 仍待办（第三轮候选）

1. 完整计划流程（创建查询→计划→prepare 材料引用面板）的浏览器 E2E。 → 第三轮已完成
2. 绿智共生服务指标 UI（数据源已具备：task_materials 引用数、operations 记录；展示层待接）。 → 第三轮已完成
3. 跨成员联动事件、定期提醒（保留待决策项不变）。
4. 真实用户测试执行、赛事规则适配。

---

# 第三轮（2026-12-01 晚）核心闭环、绿智共生与最终验收

## 新增

- **完整家庭办理闭环浏览器 E2E**：`tests/edge_v40_full_workflow.mjs`（26 项检查，`POLICY_DB=foshan`），全部走真实页面 UI——家庭查询向导三步 → 政策详情「打算去核实」→ 待核实清单「创建少跑腿计划」→ 任务详情「继续准备材料」（状态机 start_preparation）→ 材料引用/取消/刷新持久化 → 计划状态一致 → 家庭服务效率指标 → 多成员隔离（页面级 + API 级）→ 零未捕获异常。
- **绿智共生·家庭服务效率指标中心**：`backend/service_metrics.py` + `GET /api/followup/v40/metrics` + follow-up 计划总览页指标区（`.fu-metrics` 数字卡）。口径明确区分：材料种类数（被 ≥2 事项引用）、材料↔任务引用关系数、复用次数（引用关系数−种类数）、任务状态计数（准备中/已办结/待办理）、待核实事项数。全部来自系统真实记录，按用户/成员隔离，来源标注"系统真实操作记录"，不含碳排放/金额/出行节省换算。
- **多用户/多成员隔离专项**：`tests/test_v40_isolation.py`（9 项）——双用户越权读取/修改一律 404；甲材料挂乙任务 409 member_conflict；核验记录按用户隔离；operations 幂等键按用户区分；数据库层 FK/CHECK 实测。
- **异常场景与恢复测试**：`tests/test_v40_exceptions.py`（8 项）——非法输入不落库、过期版本 409 不覆盖、撤销事件不参与分析、AI Key 缺失闭环可用、会话伪造拒绝、幂等重放。
- **服务端幂等**：`backend/v40_support.py` `idempotent_write`——v40 事件/材料创建按 `(user_id, operation_id)` 去重（重放返回首次响应，不同内容 409）。
- **事件更新乐观并发**：`life_events._update` 支持 `expectedRevision`（过期版本 409 revision_conflict）；前端 save-edit 携带版本号、事件卡标注 data-revision。

## 修复（E2E/异常测试抓出的真实缺陷）

- **A 类·严重**：follow-up 材料引用按钮用 `Boolean(button.dataset.materialLink)` 判断方向，无值属性恒为 false → 「引用到本事项」实际执行取消引用，材料引用 UI 从未可用。改用 `hasAttribute` 修复。
- **A 类**：v40 创建接口无服务端幂等，网络重试产生重复记录 → idempotent_write 修复。
- **A 类**：事件更新无并发控制 → expectedRevision 修复。
- **A 类**：`service_metrics` dispatch 路径判断与实际路由不符 → 兼容修复。
- **C 类**：三个新测试模块缺 tearDownModule 的 `_preview_database` 重置 → 补齐。

## 第三轮回归（最终）

91（unittest）+ 7（DeepSeek）+ 1（独立检查）= **99 项全通过**；浏览器 E2E 两套共 **46 项检查全通过**（lifecycle 20 + full workflow 26）。**本轮仍未 commit / 未 push（等待用户授权）。**

## 仍待办（诚实披露）

1. V3.4 原有 edge_*.mjs（8 个）未执行（旧流程脚本，V3.4 流程未被结构性修改）。
2. follow-up 新面板逐视口截图（生活事件页 6 视口已覆盖）。
3. 真实用户测试执行、赛事规则适配、定期提醒（待决策）。
