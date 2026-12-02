# V4.0 测试报告（第一轮）

## 1. 基线（V3.4 原始结果）

| 套件 | 结果 |
|---|---|
| `unittest discover -s tests`（V3.4 全量 50 项） | 全部通过 |
| `backend/test_deepseek_client.py`（7 项） | 全部通过 |
| `tests/check_v33_draft.py`（1 项） | 通过 |

无失败用例；未删除或降低任何有效断言。

## 2. V4.0 新增测试

| 文件 | 项数 | 覆盖 |
|---|---|---|
| `tests/test_v40_life_events.py` | 14 | 事件 CRUD、非法输入、确认/撤销/恢复状态机、跨用户隔离（principal 变更不可见/不可写）、事件→场景映射防漂移（映射必须在政策库中真实存在）、地区过滤、撤销事件不参与分析、确认驱动推荐、hit_events+evidence 存在性、硬条件阻断、impact 参数校验 |
| `tests/test_v40_materials.py` | 6 | 材料 CRUD、名称必填、跨用户隔离、任务引用/解除、**甲成员材料不能挂乙成员事项（member_conflict 409）**、核验记录追加/查询/过滤、核验非法输入 |
| `tests/test_v33_migration.py`（更新） | 2 | v6→v7 迁移数据保全、新库版本=7、新表存在 |

**说明（旧断言更新原因）**：`test_v33_migration.py` 原断言 schema 版本为 6。V4.0 新增迁移 v7 后版本号为 7，属"旧断言过时"（B 类），按实际产品行为同步更新为 6→7，并增加新表存在性断言，未降低任何检查强度。

## 2.1 统一测试清单（可逐项追溯）

| 来源 | 文件 | 项数 | 运行命令 | 结果 |
|---|---|---|---|---|
| V3.4 保留 | tests/test_cleversee.py | 9 | `python -m unittest discover -s tests` | 全部通过 |
| V3.4 保留 | tests/test_matching_p0.py | 9 | 同上 | 全部通过 |
| V3.4 保留 | tests/test_v32.py | 30 | 同上 | 全部通过 |
| V3.4 保留（已更新） | tests/test_v33_migration.py | 2 | 同上 | 全部通过 |
| V4.0 新增 | tests/test_v40_life_events.py | 14 | 同上 | 全部通过 |
| V4.0 新增 | tests/test_v40_materials.py | 6 | 同上 | 全部通过 |
| V4.0 第三轮新增 | tests/test_v40_isolation.py | 9 | 同上 | 全部通过 |
| V4.0 第三轮新增 | tests/test_v40_metrics.py | 4 | 同上 | 全部通过 |
| V4.0 第三轮新增 | tests/test_v40_exceptions.py | 8 | 同上 | 全部通过 |
| V3.4 保留 | backend/test_deepseek_client.py | 7 | `python -m unittest discover -s backend -p test_deepseek_client.py` | 全部通过 |
| V3.4 保留 | tests/check_v33_draft.py | 1 | `python tests/check_v33_draft.py` | 通过 |
| V3.4 保留（未运行） | tests/edge_*.mjs（8 个） | — | 需 Node 22+ 与 Microsoft Edge | 见第 6 节披露 |

**合计（第三轮最终）**：unittest 91（V3.4 保留 50 + V4.0 新增 41）＋ DeepSeek 7 ＋ 独立检查 1 = **99 项，全部通过**。V3.4 原有测试无一删除；唯一修改为迁移版本断言（见上）。

## 2.2 迁移行为独立核查（第二轮补充，全部 PASS）

空库创建→version=7；重复初始化安全；真实 v6 结构→v7 升级成功；旧数据保留；四张新表存在；`life_events`/`member_materials` 复合外键 `(member_id,user_id)` 拒绝跨成员插入（FOREIGN KEY constraint failed）；事件类型 CHECK 白名单拒绝非法类型。

## 3. 回归结果（第三轮最终）

```
python -m unittest discover -s tests        → Ran 91 tests ... OK
python -m unittest discover -s backend -p test_deepseek_client.py → Ran 7 tests ... OK
python tests/check_v33_draft.py             → OK
node tests/edge_v40_lifecycle.mjs           → V40-E2E-PASS（20 项检查）
node tests/edge_v40_full_workflow.mjs       → V40-FULL-E2E-PASS（26 项检查，POLICY_DB=foshan）
```

**91 + 7 + 1 = 99 项 Python/JS 测试全部通过 + 浏览器 E2E 两套共 46 项检查通过。**

## 4. 端到端冒烟（真实服务进程，隔离 SQLite）

启动：`PF_FOLLOWUP_SQLITE=1 PF_FOLLOWUP_DB=<temp> PF_FOLLOWUP_ACCESS_TOKEN=<32+字符> HOST=127.0.0.1`

- 会话签发 → members 列表 ✅
- 事件创建 → 确认 → impact 分析：正确映射佛山场景「住院自付高/大病医疗支出」，返回带证据链推荐 ✅
- 材料创建/列表 ✅；核验记录追加/查询 ✅
- 静态资源：life-events.html / life-events.js / life-events.css / mine-business.js / navigation-policy.js 均 200 ✅
- JS 语法：`node --check` 全部改动 JS 通过 ✅

## 4.1 浏览器 E2E（第二轮新增，真实通过）

`node tests/edge_v40_lifecycle.mjs`（Node 22 原生 CDP + Microsoft Edge headless，隔离服务与隔离 SQLite），**20 项检查全部通过，零未捕获异常**：

| 环节 | 结果 |
|---|---|
| 生活事件页加载、事件类型注册表（13 类） | ✅ |
| 事件保存（用户陈述标记）→ 默认待确认 → 用户确认 → 已确认徽标 | ✅ |
| 权益影响分析：场景芯片、关联生活事件标注、条件核对清单（含状态徽标）、官方原文链接、下一步建议、推荐对象标注 | ✅ |
| 推荐卡材料一键加入成员清单 | ✅ |
| 浏览器刷新后事件状态与材料清单保持 | ✅ |
| 简明模式生效且免责声明仍可见 | ✅ |
| 多视口 320/375/390/430/768/1366 无横向溢出（附截图 evidence/v40-*.png，不入 Git） | ✅ |
| 政策详情页核验历史：无记录保守说明 → 追加记录后展示「首次记录」与依据链接 | ✅ |
| 安全：跨站来源写请求 403；无会话 Cookie 写请求拒绝；SQL 注入样例被参数化 | ✅ |
| 安全（第四轮补充）：API 直连提交 `javascript:` 依据链接被 400 拒绝（服务端协议白名单）；核验历史渲染后不存在危险协议 href（仅 http/https 可点击） | ✅ |

> 第四轮统计核实补充：本节 lifecycle E2E 因补充 evidenceUrl 协议白名单两条断言，由第三轮记录的 20 项增至 **22 项**（保留历史阶段记录，不回改旧数字）。

**E2E 抓出并修复的第一轮缺陷**（A 类，浏览器真实数据流断裂）：
1. `followup-client.js` 返回对象未暴露 `request`/`write` → 生活事件页所有前后端交互在真实浏览器中失效（API 冒烟用直连 fetch 故未发现）。已修复并 E2E 回归。
2. 推荐卡证据明细键名错误（`hit_condition/missing/condition_gap` → 实际为 `profile_basis/policy_conditions/citation`）→ 证据明细从未渲染。已修复。
3. 材料字段取 `item.name`（实际为 `item.item`）→ 材料按钮渲染空标签。已修复。
4. `pf-simple-mode.js` 在 head 与页尾重复引入 → 已改为单次加载 + 防重复初始化（保留防闪烁能力）。

**覆盖边界（诚实披露）**：计划任务页（follow-up prepare 视图）材料引用 UI 已实现并接入 link-task API（后端单测覆盖），但完整计划流程（创建查询→创建计划→prepare 视图）的浏览器 E2E 未覆盖，列入下一轮。

## 4.2 完整家庭办理闭环 E2E（第三轮新增，真实通过）

`node tests/edge_v40_full_workflow.mjs`（隔离服务 + 隔离 SQLite + `POLICY_DB=foshan`），**26 项检查全部通过，零未捕获异常**。全部走真实页面 UI：家庭查询向导（family.html 三步）→ 查询结果 → 政策详情「打算去核实」→ 待核实清单勾选「创建少跑腿计划」→ 计划总览 → 任务详情「继续准备材料」→ 材料准备视图引用家庭材料 → 刷新持久化 → 计划状态一致 → 家庭服务效率指标 → 多成员隔离 → 无未捕获异常。

**第三轮 E2E 抓出并修复的缺陷**：
1. **A 类·严重**：`followup-page.js` 材料引用按钮用 `Boolean(button.dataset.materialLink)` 判断方向，无值属性返回空串 → 点击「引用到本事项」实际执行**取消引用**，材料引用 UI 从未真正可用。改用 `hasAttribute` 修复。
2. **A 类**：v40 创建类接口（事件/材料）服务端无幂等去重，网络重试会产生重复记录 → 新增 `v40_support.idempotent_write`（operations 表按 `(user_id, operation_id)` 去重，重放返回首次响应，不同内容 409），前后端均回归。
3. **A 类**：v40 事件更新无乐观并发控制 → `_update` 支持 `expectedRevision`，过期版本 409；前端 save-edit 携带版本号。

## 4.3 多用户 / 多成员隔离专项（第三轮新增，全部 PASS）

`tests/test_v40_isolation.py`（9 项）：双用户（A/B）直接构造越权 API——事件/材料/计划/任务的读取与修改一律 404，不泄露对方数据；同用户甲乙成员——甲材料挂乙任务 409 member_conflict、事件列表互不可见；核验记录按用户隔离；operations 幂等键按用户区分（同编号跨用户互不影响、同用户不同内容 409）；数据库层 FK 拒绝跨用户成员引用、CHECK 白名单拒绝非法事件类型。

## 4.4 异常场景与恢复测试（第三轮新增，全部 PASS）

`tests/test_v40_exceptions.py`（8 项）：非法输入一律 400 且不落库；过期版本并发修改被 409 拒绝且数据不覆盖；撤销事件不参与分析；无已确认事件时返回空结果且不虚构；AI Key 完全缺失时规则引擎闭环完整可用；会话签名/过期校验拒绝伪造 Cookie；同一 operationId 重放不产生重复记录。

## 5. 失败分类记录（开发过程中）

| 阶段 | 现象 | 分类 | 处理 | 复测 |
|---|---|---|---|---|
| 事件测试 | `transaction(readonly=True)` 不存在 | C 测试脚本缺陷 | 改为标准只读事务 | 通过 |
| 事件测试 | 共享库跨测试事件泄漏 | C 测试脚本缺陷 | 每测试独立成员 + 按成员过滤 | 通过 |
| impact 路由 | `events/impact` 被误判为事件 ID | A 产品缺陷 | dispatch 增加 impact 特判 | 通过 |
| 材料校验 | create 未传 prepared 被误拒 | A 产品缺陷 | `_validate` 允许缺省 | 通过 |
| 材料列表 | 连接关闭后查询 | A 产品缺陷 | return 移入事务作用域 | 通过 |
| 迁移测试 | 版本号断言过时 | B 旧断言 | 同步更新至 v7 并加强断言 | 通过 |
| 第三轮 E2E | 材料引用按钮方向判断错误（空 dataset 属性） | A 产品缺陷 | 改用 `hasAttribute` | 通过 |
| 第三轮 E2E | 创建类接口无服务端幂等 | A 产品缺陷 | `v40_support.idempotent_write`（operations 去重） | 通过 |
| 第三轮异常测试 | 事件更新无乐观并发 | A 产品缺陷 | `expectedRevision` 校验 + 前端携带 | 通过 |
| 第三轮全量回归 | 新测试模块缺 tearDownModule 致 bind 冲突 | C 测试脚本缺陷 | 补齐 `_preview_database` 重置 | 通过 |
| 服务指标 | dispatch 路径判断与实际路由不符 | A 产品缺陷 | 兼容 `metrics` 与空路径 | 通过 |

## 6. 未覆盖项（诚实披露，第三轮更新）

1. ~~完整计划流程浏览器 E2E~~ → **第三轮已补齐**（edge_v40_full_workflow.mjs，26 项）。
2. ~~多成员浏览器端隔离~~ → **第三轮已补齐**（页面级 + API 级双重验证）。
3. ~~V3.4 原有 edge_*.mjs（13 个）~~ → **发布前验收轮已全部执行**：13 个旧 E2E 套件在隔离实例上全部通过，**第四轮统计核实后确定总数为 452 项检查（17 个运行变体）**，无断言弱化；逐项明细见 6.1 节。
4. **平板视口（768px）在 follow-up 页**：生活事件页已覆盖 6 视口；follow-up 页新面板仅 390px 移动端 + 桌面自适应样式，逐视口截图待补。
5. **真实用户测试**：方案与模板已备（V40-USER-TEST-PLAN.md），待实际邀请用户执行。
6. **定期提醒 / 真实后台任务**：未实现（V4.0 分析在用户进入/更新事件时触发，已在文档明确）。

### 6.1 旧 E2E 统计口径核实（第四轮，逐项 evidence JSON 在案）

第四轮对 13 套旧 E2E 的统计做了逐项核实，以各变体运行输出的 evidence JSON（`evidence/*.json`，Git 忽略）的 checks 数组长度为准：

| 脚本 | 变体 | 检查数 | evidence 文件 |
|---|---|---:|---|
| edge_acceptance | ×1 | 12 | edge-acceptance.json |
| edge_v32 | ×1 | 21 | edge-v32.json |
| edge_restore | ×1 | 8 | edge-restore.json |
| edge_two_issues | ×1 | 17 | edge-two-issues.json |
| edge_special | 主模式 + `--readback` | 22 + 4 | edge-special.json / edge-special-readback.json |
| edge_ux | ×1 | 24 | edge-ux.json |
| edge_ux0506 | failure / before / after | 5 + 15 + 26 | ux0506-edge-{failure,before,after}.json |
| edge_recommendation_cards | before / after | 6 + 18 | card-ux-edge-{before,after}.json |
| edge_ui_main | 在线 / 离线 | 54 + 4 | edge-ui-main.json / edge-ui-main-offline.json |
| edge_discovery_ux | ×1 | 49 | ux-20261113-edge-after.json |
| edge_phase1 | ×1 | 59（含 V4.0 新增 1 项「追问返回官方依据式答复」） | edge-phase2a.json |
| edge_trip | after（trip-before 基线对照变体未在本轮执行） | 46 | edge-trip-after.json |
| edge_remediation | ×1 | 62 | edge-remediation.json |
| **合计** | **13 脚本 / 17 变体** | **452** | |

**统计口径澄清**：
- **452** = 第四轮实测汇总（17 个运行变体的 checks 数组长度之和，逐项 JSON 可复核）。
- **440** = 旧验收轮（第三轮末）的人工汇总数，其逐项分解已不可考（evidence JSON 被后续运行覆盖）。差异 12 项 = edge_special readback 4 项 + edge_recommendation_cards before 6 项（两项均为脚本既有检查，旧汇总口径未计入）+ edge_trip 的 2 项。
- **edge_trip 44 vs 46**：git diff 证明该脚本本轮只改了目录计数文案（16→17 条），check 结构未增减；对同一脚本版本实测重跑得 **46 项 checks、0 失败**。44 无对应运行证据，判定为旧汇总的人工统计错误（具体漏计项不可考，不作推测）。
- **覆盖率无减少**：全部测试适配均为文案/选择器/时序适配，未删除或弱化任何断言；本轮另新增断言（phase1 UX-04 1 项、lifecycle 2 项、test_v40_materials 协议白名单 1 项）。

### 6.2 核验历史 evidenceUrl 协议安全结论（第四轮，PASS）

完整数据链核查：前端 policy.html 仅有 GET 读取（无提交入口）→ 唯一写入口为 `POST /api/followup/v40/policy-verification` → `policy_verification._append` 以 `^https?://[^\s]+$` 白名单 + ≤500 长度做权威校验（全库仅此一处 INSERT，无导入旁路）→ SQLite 存储按 user_id 隔离（test_v40_isolation 已覆盖）→ 渲染时 `escapeHtml` 转义进 href。渲染层 HTML 属性转义只防属性逃逸、不防协议——本例协议安全由服务端白名单在唯一写入点强制，任何 `javascript:`/`data:`/`vbscript:`/`file:`/相对路径/协议相对（`//host`）输入均被 400 拒绝，不可能入库。测试覆盖：`test_v40_materials.VerificationLog.test_evidence_url_protocol_whitelist`（16 个拒绝样例含 API 直连绕过 + 3 个接受样例）+ lifecycle E2E 两条渲染层断言。**该项由"低风险观察项"升级为 PASS**。

## 7. 异常行为保障

- AI/分析请求失败 → 明确错误文案，不显示虚假成功（继承 `_internal_error` 与 FollowupError 通道）。
- 事件/材料写入失败 → 前端保留用户输入（表单不清空，仅成功时重置）。
- 重复提交 → PFBusiness.write 幂等 operationId 机制（继承 V3.4）。
