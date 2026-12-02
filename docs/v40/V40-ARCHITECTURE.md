# V4.0 架构说明

基线与现状盘点见 [V40-ARCHITECTURE-AUDIT.md](V40-ARCHITECTURE-AUDIT.md)。本文说明 V4.0 新增部分。

## 新增模块

```
backend/
  life_events.py        # 生活事件：CRUD/确认/撤销/恢复 + 事件→场景映射 + impact 分析
  family_materials.py   # 材料目录：按成员归属、任务引用、成员一致性校验
  policy_verification.py# 政策核验记录：只追加日志（前状态→新状态+依据链接）
  v40_support.py        # 创建类写入幂等（operations 表按 user_id+operation_id 去重）
  service_metrics.py    # 家庭服务效率指标（绿智共生）：真实记录统计，口径随数据展示
frontend/
  life-events.html      # 生活事件页（事件台账 + 材料清单 + 影响分析 + 简明模式）
  assets/life-events.js/.css
  assets/pf-simple-mode.js/.css   # 简明模式（共享，可挂接任意页面）
tests/
  edge_v40_lifecycle.mjs     # 第二轮：生活事件页浏览器 E2E（20 项）
  edge_v40_full_workflow.mjs # 第三轮：完整家庭办理闭环 E2E（26 项，POLICY_DB=foshan）
  test_v40_isolation.py      # 第三轮：多用户/多成员隔离专项（9 项）
  test_v40_metrics.py        # 第三轮：服务效率指标口径（4 项）
  test_v40_exceptions.py     # 第三轮：异常场景与恢复（8 项）
```

## 服务效率指标口径（GET /api/followup/v40/metrics）

全部来自系统真实记录，按当前用户隔离、可按成员过滤；不含碳排放/金额/出行节省换算。
- `materialsReused`：被 ≥2 个办理事项引用的材料种类数。
- `materialTaskLinks`：任务↔材料引用关系条数。
- `reuseExtra`：引用关系数 − 已被引用材料种类数（同材料每多用于一个事项记一次）。
- `tasksPreparing` / `tasksCompleted` / `tasksPending`：plan_tasks 按现有状态机计数。
- `casesVerify`：intent='verify' 的政策事项数。

## 数据模型（迁移 v7）

- `life_events`：成员域约束（FK members(user_id)）、事件类型 CHECK 白名单、来源 CHECK、确认/撤销状态、修订号。索引 (user_id, member_id, updated_at)。
- `member_materials`：材料按成员归属；`prepared`/`needs_update` 状态。
- `task_materials`：任务↔材料引用（PK 去重；FK plan_tasks、member_materials）。成员一致性在 API 层校验（409 member_conflict）。
- `policy_verification_log`：user_id + policy_id + region + 前后状态 + evidence_url + note；索引支持按政策查询。

## 事件驱动发现数据流

```
用户录入/确认事件（life_events 表）
    ↓ events/impact（scope=confirmed）
life_events._event_scenes()          # 事件类型 → 目标地区政策库真实存在的场景信号（白名单映射）
    ↓
policy_engine.build_profile(text="", age, region) + scenes 合并 + 用户已确认事实
    ↓
policy_engine.match_policies()       # 硬条件检查、分层、评分（AI 不参与结论）
    ↓
每条结果附加 hit_events / hit_event_labels（哪些事件触发）+ evidence（引擎证据链）
```

AI 边界：DeepSeek 仅用于既有 `life_analysis`/`semantic_discovery` 的理解与解释；事件驱动发现的结论完全由规则引擎产生，AI 不可覆盖硬条件结论。

## API 面（V4.0 新增）

| 接口 | 方法 | 说明 |
|---|---|---|
| `/api/followup/v40/events` | GET/POST | 事件列表（含注册表）/ 新建 |
| `/api/followup/v40/events/<id>` | GET/POST | 详情 / 修改 |
| `/api/followup/v40/events/<id>/confirm` | POST | 确认 / 取消确认 |
| `/api/followup/v40/events/<id>/withdraw` | POST | 撤销 / 恢复 |
| `/api/followup/v40/events/impact` | POST | 事件驱动权益影响分析 |
| `/api/followup/v40/materials` | GET/POST | 材料列表 / 新建 |
| `/api/followup/v40/materials/<id>` | GET/POST | 详情 / 更新 |
| `/api/followup/v40/materials/<id>/link-task` | POST | 引用到办理任务（成员一致性校验） |
| `/api/followup/v40/materials/<id>/unlink-task` | POST | 解除引用 |
| `/api/followup/v40/policy-verification` | GET/POST | 核验记录列表 / 追加 |

全部继承 V3.4 安全机制：回环监听、Host/Origin/Sec-Fetch-Site 校验、`X-PF-Local` 写保护、身份 scope（principal）、JSON 大小/类型校验、错误不外泄细节。

## 前端接入

- `mine-business.js`：我的页新增「家庭生活事件」服务卡。
- `navigation-policy.js`：`life-events.html` 加入安全返回白名单。
- 生活事件页四区：事件台账（确认/修改/撤销）→ 材料清单（按成员）→ 权益影响分析（场景芯片 + 推荐卡 + 证据 + 官方来源链接 + 材料一键加入清单 + 进入政策详情）。
- `followup-page.js`（计划）：prepare 视图新增「家庭材料清单（跨事项复用）」面板，引用/取消引用走 v40 link-task API。
- `policy.html`（政策详情）：来源卡后新增「核验历史（只追加，不可覆盖）」区块，读取 v40 policy-verification。
- `followup-client.js`：PFBusiness 补充暴露通用 `request`/`write`（第二轮修复，生活事件页数据流依赖）。
- `pf-simple-mode.js`：单次加载、防重复初始化；`life-events.html` 仅在 head 引入一次。
- 语音：`life-events.js` 能力探测（`speechSynthesis` 朗读推荐 / `SpeechRecognition` 语音输入），不支持时不显示按钮。
