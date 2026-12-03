# V4.0 架构审计报告（V3.4 现状盘点）

> 现场核实时间：2026-12-01。基线：分支 `feature/v3.4-policy-actionability`，HEAD `01a56f630eb5200599a5f52fd2abd7a8dae3fa8a`（远端最新核实结果，与提示词一致）。V4.0 工作区：`policy-finder-v4`（worktree），分支 `feature/v4.0-national-competition`。

## 1. 技术栈与总体架构

- **后端**：纯 Python 标准库（无第三方依赖）。`backend/server.py` 基于 `http.server.ThreadingHTTPServer`，同时托管 `frontend/` 静态页面；提供 WSGI 适配层（`application()`）用于 PythonAnywhere 等平台。
- **数据库**：SQLite（回滚日志模式，显式禁用 WAL）。`backend/followup_db.py` 管理版本化迁移（V3.4 基线为 6，V4.0 升至 7），带 `application_id = PFFU` 校验、完整性检查、升级前自动备份（`initialize_preview`）。
- **AI**：`deepseek_client.py` 封装 DeepSeek Chat（`chat_json`，超时/限长控制）。AI 只做理解与解释，硬性资格结论全部由规则引擎给出。
- **前端**：静态 HTML + 原生 JS/CSS 资产（`frontend/assets/` 共 58 个文件），无构建步骤。共享层：`app.js`（画像/查询主逻辑）、`followup-client.js`（同源业务 API，带幂等 operationId）、`navigation-policy.js`（全局导航与返回链）、`pf-service-*.js`（身份/状态/存储/激活）。

## 2. 后端模块与数据流

| 模块 | 行数 | 职责 |
|---|---|---|
| server.py | 826 | 路由、鉴权门禁（Origin/Host 校验、AI 开关）、静态托管、E2E 日志通道、WSGI 适配 |
| policy_engine.py | 1276 | 画像构建、场景识别（SCENE_KEYWORDS）、三层硬条件检查、分层（强相关/可能相关/待确认）、时效派生、**证据链构建（build_evidence_chain，已有！）**、推荐评分 |
| followup_api.py | 1733 | SQLite 后续服务主 API（members/queries/cases/plans/favorites/consultations/preparations/overview），幂等写（operations 表），域内触发器约束 |
| household_analysis.py | 914 | V3.2 家庭成员分析流水线（understand→needs→retrieve→verify→judge→chatting），独立表 household_analyses(+versions)，路由 `/api/followup/v32/` |
| policy_assessment.py | 361 | 规则+语义合并核对（assess），核对快照不可变（query_assessments 触发器） |
| semantic_discovery.py | 274 | 证据锚定的语义发现（`/api/ai/discover`）：先由本地规则筛出候选与证据链，AI 只能在既有 links 内选择，不能生成新政策 |
| action_plan.py | 188 | 办理计划生成（材料、渠道、依赖排序） |
| life_analysis.py | 147 | DeepSeek 生活情况理解（六字段受控输出、引用原句、否定不推断） |
| followup_db.py | 465 | SQLite 迁移、完整性、备份/恢复 CLI |
| followup_identity.py / followup_auth.py | 79/47 | 本地身份（LOCAL 常量、principal contextvar、scope 隔离）与预览会话 |
| cleversee.py | 286 | 联网搜索服务（受 Origin 门禁保护） |

## 3. 主要 API 面

- 公开（本机预览）：`/api/health`、`/api/policies`、`/api/policy/<id>`、`/api/scenes`、`/api/tiers`、`/api/profile`、`/api/match`、`/api/explain`。
- AI（需 `AI_ANALYSIS_ENABLED=1` + 回环 + Origin 校验）：`/api/ai/analyze|discover|assess|action-plan`、`/api/action-plan/evidence`、`/api/search/web`。
- 后续服务（`PF_FOLLOWUP_SQLITE=1`）：`/api/followup/*`（queries/cases/plans/members/favorites/overview/session 等）＋ `/api/followup/v32/*`（household_analysis.dispatch）。

## 4. 数据库表（V3.4 迁移至 v6；V4.0 新增迁移 v7）

users、members（唯一 self 约束）、queries（self/family 模式约束）、policy_records、cases（verify/later/notmatch 意图 + 7 状态）、case_sources、plans（paused_at/pause_reason）、plan_tasks（status 列）、case_events、consultations、preparations、operations（幂等）、favorites、query_history/query_archives/query_snapshots/query_assessments（不可变触发器）、query_plan_sources（域约束触发器）、household_drafts、household_analyses(+versions，由 household_analysis.initialize 动态建表)。

**V4.0 迁移 v7 新增四张表**：`life_events`（事件类型 CHECK 白名单、来源 CHECK、`(member_id,user_id)` 复合外键强制成员域隔离）、`member_materials`（按成员归属）、`task_materials`（任务↔材料引用，成员一致性在 API 层校验 409）、`policy_verification_log`（只追加核验审计日志）。独立核查结果：空库创建/重复初始化/v6→v7 升级/旧数据保留/跨成员 FK 拒绝/CHECK 白名单，全部通过。

**隔离机制**：所有表以 `(user_id, member_id)` 域约束；触发器拦截跨域写入；请求级 `scope(identity)` contextvar。

## 5. 政策数据

- `data/guangzhou_elderly_policy_v1.1.json`（10 条）、`foshan_medical_assistance_v1.json`（7 条）、旧版 v1 存档。
- 政策字段：policy_id、policy_name、category、region.scope、conditions（age_min/max、*_required、qualify、thresholds）、source（department/document/document_no/official_url）、verification.status、match.scene_signals、life_scenes 等。
- 场景信号：广州 13 种（年龄增长/独居/行动不便/需要照护/经济压力/吃饭困难/医疗护理压力/记忆下降/跌倒风险/长期卧床/身体能力下降/子女无法陪伴/不了解政策）；佛山 11 种（住院自付高/大病医疗支出/家庭经济困难/收入偏低/长期服药/门诊特定病种/长期卧床/需要长期照护/照护压力/洗澡不便/突发生活困难）。

## 6. 前端页面盘点

首页 index（home-hifi 绿色视觉）、search/find/discovery-c（搜索与目录）、analysis（AI 分析）、self/family/discover（本人/家庭查询流）、policy（政策详情）、consult（咨询）、services（我的：事项/计划/记录/家庭/收藏/会话）、follow-up（后续办理视图）、verify-list/records/plan/query-history（旧路由已 302 迁移）、mine/original-home（兼容层）。

## 7. 基线测试结果（原始记录）

| 套件 | 结果 |
|---|---|
| `unittest discover -s tests`（50 个：v32、matching P0、migration、cleversee、preview 回归等） | **全部通过** |
| `backend/test_deepseek_client.py`（7 个） | **全部通过** |
| `tests/check_v33_draft.py`（1 个） | **通过** |
| Edge E2E（需 Node 22+ + Microsoft Edge，见 tests/edge_*.mjs） | 本环境未运行（依赖浏览器二进制），已在测试报告标注 |

无失败用例，无需分类修复。

## 8. 能力边界与已知限制

1. **生活事件是"查询时一次性识别"**：`life_analysis`/`semantic_discovery` 均从单次描述文本提取，没有持久化的"家庭生活事件"实体，事件不能跨会话累积、确认、撤销。
2. **权益发现无主动入口**：`/api/ai/discover` 依赖用户手填描述；没有"基于已记录事件 + 画像"的免描述发现路径。
3. **推荐解释已有证据链雏形**（`build_evidence_chain`），但推荐卡片与生活事件的关联（命中了哪个事件）未显式表达。
4. **多权益集中办理已有 plans/cases 骨架**，但材料复用（按成员+材料实体）缺失，材料仅作为任务 evidence_key 勾选。
5. **无简明模式**；适老化未系统化（字号/触控目标未做统一约束）。
6. **政策核验状态**字段存在（verification.status），但无核验记录/更新历史。
7. 低碳/服务量化指标无数据来源。

## 9. V4.0 可复用模块（P0 直接依赖）

- 规则引擎全套：`build_profile / match_policies / build_evidence_chain / assign_tier / derive_validity` —— 事件驱动发现的**结论生成器**，不需要 AI 即可出结果。
- `followup_db` 迁移框架 + 域约束触发器模式 —— 生活事件表沿用同一模式（V4.0 新迁移 v7）。
- `followup_api` 的幂等写、scope 隔离 —— 新事件 API 直接复用 `follow._uuid / _require / _text`、`principal()`。
- 前端 `followup-client.js`、`navigation-policy.js`、ui-foundation 样式 —— 新页面直接挂接。
- 计划系统 plans/plan_tasks/case_events —— 多权益集中办理与材料复用在其上增强，不重建。

## 10. V4.0 需要新增的模块

| 模块 | 位置 | 说明 |
|---|---|---|
| 生活事件数据模型 | backend 迁移 v7 + `backend/life_events.py` | life_events 表（成员域约束、来源区分 user_stated/system_inferred/official、确认/撤销状态） |
| 事件→场景映射 | `backend/life_events.py` | 事件类型到两地区 scene_signals 的显式映射表（保守映射，不做 AI 猜测） |
| 事件驱动权益发现 | `backend/life_events.py` + server 路由 `/api/followup/v40/events*` | 基于已确认事件 + 画像事实，走规则引擎出推荐与证据链；AI 仅做可选的解释润色 |
| 生活事件前端页 | `frontend/life-events.html` + assets | 事件台账（录入/确认/修改/撤销）→ 一键影响分析 → 推荐卡（含命中事件与证据）→ 进入办理计划 |
| 推荐解释增强 | 结果卡 | 显式展示「命中事件 / 命中条件 / 待确认条件 / 来源与时效」 |
| 材料复用目录 | 迁移 v7 + `family_materials.py` | member_materials 表，按成员引用，跨任务复用 |
| 服务指标（低碳） | 记录推导 | 仅基于真实操作记录统计，不做碳排放换算 |

## 11. 安全现状（V4.0 必须继承）

- 回环监听 + Host/Origin/Sec-Fetch-Site 三重校验；生产模式（POLICY_ENV=production + PF_FOLLOWUP_SQLITE）关闭 E2E 通道与目录列表。
- AI/后续接口有身份 resolve + scope；JSON 大小/类型校验；错误信息不外泄细节（受保护运行时只记类型）。
- SQLite 路径白名单（仓库或临时目录内 .db/.sqlite）；WAL 禁用；升级前备份。
- 未发现 API Key、真实用户数据入库或入 Git。
