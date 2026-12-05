# V4.1 第二阶段 P1-07 交付与统一验收报告

## 1. 验收结论与基线

- 范围：仅 P1-07 A 类；未实施 B 类优化及 P1-08/P1-09。
- 分支：`feature/national-competition-kimi`。
- 批准基线：`0c9830f80c85e47fee248718657e166249ec464a`。
- 开始前状态：分支、HEAD 均精确匹配，工作区干净。
- 最终提交 SHA：由本次交付的最终 Git 提交记录和交付回复提供。
- 结论：**PASS（指定 P1-07 验收项均已执行并通过；环境边界见第 10 节）**。

未修改 `main`、其他分支、广州 10 条/佛山 7 条政策 JSON、独立 Oracle fixture，也未引入实时 AI、外部核验或政府申请接口。

## 2. 完整代码修改清单

### 后端

| 文件 | 修改 |
|---|---|
| `backend/followup_db.py` | 新增 v9 增量迁移；事件引用、目录快照、快照 DELETE 防护、材料双域约束；v9 完整性检查；受控隐私清理及维护审计。 |
| `backend/followup_api.py` | 新增 `POST /api/followup/event-queries`；复用 `_make_query`；持久化事件引用和目录元数据；同根新版本；来源复用、陈旧标记及提交前服务端复核。 |
| `backend/life_events.py` | 抽出无副作用 `_analyze_impact`；旧 impact 保持即时只读；事件 revision 变化后标记旧来源。 |
| `backend/policy_catalogue.py` | 新增固定 `policy-catalogue-canonical-json-v1` 规范化、SHA-256、只追加目录内容快照。 |
| `backend/event_freshness.py` | 新增统一事件 ID/revision、确认/撤销、来源门禁、审计、目录及最新查询版本检查。 |

### 前端

| 文件 | 修改 |
|---|---|
| `frontend/assets/life-events.js` | 事件分析切换到正式幂等入口；详情携带 query/member/from；同根重新分析；历史恢复；切成员清理旧上下文。 |
| `frontend/life-events.html` | 增加历史查询入口。 |
| `frontend/assets/policy-actions.js` | 复用真实查询意向和现有计划入口，保留 verify/later/notmatch 语义。 |
| `frontend/assets/followup-page.js` | 计划直达现有办理页并保留 `plan_id` 兼容参数；展示陈旧来源；切成员清理 query/plan 等旧参数。 |
| `frontend/assets/query-history-page.js` | 事件历史标识、版本展示和快照恢复入口。 |

### 测试

- 新增 `tests/test_v41_p107.py`：10 个专项测试方法，含子场景和独立进程哈希。
- 新增 `tests/edge_v41_p107.mjs`：14 项真实 Edge 手机视口闭环。
- `tests/test_v33_migration.py`、`tests/test_v41_migration.py`：仅把最新目标版本从 8 更新为 9，并保留/补强原有数据、审计、回滚及缺触发器断言；未删除、跳过或降低断言。

## 3. v9 迁移、备份、回滚和恢复报告

实现要求及结果：

- 迁移前备份：`initialize_preview` 对已有旧库调用在线 SQLite backup，目标必须是不存在的新文件。
- 事务：迁移统一在 `BEGIN IMMEDIATE` 中执行；异常回滚表结构、元数据和 `user_version`。
- 恢复：只恢复到新路径，不覆盖源库或备份。
- v9 检查：`integrity_check`、`foreign_key_check`、应用 ID、版本、v8 审计触发器、v9 表/列/触发器、事件引用审计一致性、材料用户/成员域均纳入。
- 迁移兼容：修复增列后旧 `query_plan_source_register` 的无列名插入；v9 迁移临时移除旧 UPDATE 触发器以补写“目录不可恢复”说明，随后在同一事务恢复触发器。

实测：

| 项目 | 结果 |
|---|---|
| v6 → v9 | PASS；旧查询和快照保留，目录标记不可恢复。 |
| v7 → v9 | PASS；旧事件和第一阶段审计保留。 |
| v8 → v9 | PASS；结构、外键和审计引用完整。 |
| v9 故障注入 | PASS；注入异常后仍为 v8，`query_event_refs` 不存在。 |
| 备份恢复到新文件 | PASS；源库和备份均未覆盖。 |
| 重复初始化 | PASS；不重复写审计、不增加 revision、不重复备份。 |
| 当前本地库 | 原文件不存在，故新建 v9；没有虚构“旧库备份”。随后恢复到 `evidence/v41-p107/local-v9-restored-*.db`，完整性通过。 |

## 4. 查询快照与目录版本验证报告

- `query_snapshots` 普通 UPDATE/DELETE 均被数据库阻止；`query_assessments` 同样受保护。
- `query_event_refs` 保存 `query_id + event_id + event_revision + audit_id`；普通 UPDATE/DELETE 均被阻止。
- 插入引用时同时校验：事件与查询同用户同成员、事件当前 revision、审计属于同事件/用户且 `to_revision` 一致、查询类型为 `life_event`。
- 快照新增 `analysis_kind/catalogue_version/catalogue_sha256/catalogue_recoverable/catalogue_note`；新增快照的类型和已保存目录内容由触发器校验。
- 旧版本无目录内容时明确显示“无法恢复”；不以当前目录反填或伪造。
- `policy_catalogue_snapshots` 以 `(region, catalogue_sha256)` 内容寻址，只追加；同版本号但内容不同会保留两条，不覆盖历史。

固定算法：JSON 对象键排序、UTF-8、无 BOM、无多余空白、禁止非有限数值，`ensure_ascii=False` 和固定分隔符。固定测试向量在 `PYTHONHASHSEED=0/1/random` 三个独立进程中均得到：

`0d123de42ea8481b681794931d2f02df54db63278363a26c94fdd7478cf1f100`

当前政策目录（只读计算）：

| 地区 | 目录版本 | SHA-256 |
|---|---|---|
| 广州市 | V1.1 | `ec8abbd35bf0bc125c83283e7ee5aba5b348512dd8f853969cbc679e4074d296` |
| 佛山市 | V1.0 | `b644a766e228ca4348f3ba120845ce65eb1c2adcd8a973ca526962b45ab249dd` |

### 受控隐私维护

- 普通业务 HTTP 路由没有隐私维护入口，直接调用返回 404。
- 离线维护必须提供用户/对象 ID、审批人、理由和精确确认语句。
- 临时许可、维护审计、删除在同一写事务中；失败整体回滚，许可不遗留。
- 可清除查询私有结果快照，或清除事件及其关联快照和含原文的事件审计；维护审计只保存审批和计数，不保存被清理原文。
- 日常业务仍不能修改/删除快照、事件引用或事件审计。

## 5. 事件并发一致性报告

- 两个线程对同一事件携带相同 `expectedRevision=2` 并发修改。
- 实际结果：一个成功，另一个 `revision_conflict`；最终 revision 为 3。
- 事件查询以 `BEGIN IMMEDIATE` 将事件读取、纯分析、queries/query_history/query_snapshots、目录注册和 query_event_refs 放在同一事务。
- 同 operationId 重放返回首次完整响应，不新增查询；同编号不同内容返回 `idempotency_conflict`。
- 同根新版本要求 `expectedVersion` 等于当前 head；旧版本并发创建被拒绝。

## 6. 政策意向与办理计划链路报告

已贯通：

`members → life_events（已确认）→ event-queries → queries/query_history/query_snapshots → policy?id&query&member&from → cases/case_sources → plans/query_plan_sources → plan_tasks → member_materials/task_materials → consultations/case_events → 提交/补件/暂停/恢复/结果更正`。

- 本人：`mode=self`，成员与 actor 均为本人。
- 子女协助：`mode=family`，member 为父母，actor 为当前本人账户。
- verify/later/notmatch 继续使用原 `_intent`；official、效力、公共权益和硬条件门禁未放宽。
- 意向仅表示用户处理选择，不是资格认定。
- 重复创建返回原计划；同根重新分析复用原 case/plan/task，不新增平行计划或状态枚举。
- 家庭材料只登记一次，可关联同成员多个任务；数据库同时阻止跨成员和跨用户直接插入。
- 材料 `prepared` 不写入政策任务的材料满足状态；咨询保留 `official_reply_recorded/personal_note/ai_organized` 来源分类。

## 7. 事件变化后的重新核验

统一检查覆盖：事件 ID/revision、确认、撤销、provenance 门禁、审计引用、查询归档/快照、目录版本+内容哈希、最新查询版本。

实测流程：

1. 创建事件查询、verify 意向和计划。
2. 修改事件：旧快照文本保持不变，旧计划/任务保持，旧 case/query-plan 来源标记 `needs_reanalysis=1`。
3. 旧任务出现 `event_revision_changed/event_unconfirmed`。
4. `review_submission` 或 `confirm_submission` 被服务端以 409 `source_stale` 阻断。
5. 用户重新确认并分析：生成同根 v2；新来源关联原计划，旧来源陈旧标记不被抹掉。
6. 服务端核验 v2 后才允许提交前核对。历史咨询和办理记录仍可读取。

## 8. 本人及子女协助 Edge 与截图

执行：`node tests/edge_v41_p107.mjs`。

14/14 通过，浏览器未捕获异常为 0。覆盖本人独立路径、子女协助路径、真实 queryId、政策详情上下文、意向、计划直达、历史恢复、切成员清理、过期提交阻断和同根 v2。

真实 Microsoft Edge，移动设备模拟视口 390×844；截图为原生视口而非缩放整页图：

- `evidence/v41-p107/screenshots/01-self-event-analysis-mobile.png`：本人、版本 1、目录 V1.0、佛山市医疗救助实施办法。
- `evidence/v41-p107/screenshots/02-self-plan-mobile.png`：本人计划及佛山市医疗救助任务。
- `evidence/v41-p107/screenshots/03-child-assisted-analysis-mobile.png`：子女协助父亲的分析上下文。
- `evidence/v41-p107/screenshots/04-child-reanalysis-v2-mobile.png`：协助父亲、版本 2、目录 V1.0。

机器可读结果：`evidence/v41-p107/edge-results.json`。

## 9. 所有原有及新增测试结果

最终代码一次性执行结果：

| 门禁 | 结果 |
|---|---|
| Python `tests/test_*.py` 全量 | **123/123 PASS**，含 P1-07 10 项及独立 Oracle 测试。 |
| DeepSeek 客户端 | **7/7 PASS**；未调用实时 AI。 |
| 政策数据质量 | **96/96 PASS**；广州 10、佛山 7 未修改。 |
| 独立 Oracle 执行器 | **21 个场景、17 条政策、0 失败**；Oracle SHA-256 `a8051032d01ed7cdcbc0c0685ff8622adff2578772b2cad745957a2898a39c6c`。 |
| V4.0 Edge 完整办理 | **26/26 PASS**。 |
| V4.0 Edge 生命周期 | **23/23 PASS**。 |
| V4.1 第一阶段 Edge | **31/31 PASS**。 |
| 新增 P1-07 Edge | **14/14 PASS**。 |
| JS/Python 语法及 `git diff --check` | PASS。 |

Oracle 明细：`evidence/v41-p107/oracle-results.json`。测试期间出现的迁移占位符、旧触发器和 DOM 顺序问题均修复后重跑；没有删除、跳过测试或修改政策数据制造全绿。

## 10. 剩余风险和未验证事项

1. 当前 Windows 环境有 WSL 但没有 Linux `python3`，故未声称在真实 Linux 主机运行。跨平台哈希通过固定算法、固定测试向量和不同 hash seed 独立进程验证；建议发布环境再以同一向量复核。
2. 手机证据来自真实 Edge 的 390×844 设备模拟，不是物理手机或运营商网络测试；V4.0 既有 320～1366px 多视口及横向溢出检查已通过。
3. 当前本地库原先不存在；真实旧个人数据升级通过合成 v6/v7/v8 数据验证，未声称迁移过未知生产数据。
4. 隐私维护函数是明确的 scoped erasure：保留必要的查询/办理关系和维护审计；如未来要求账户级全部数据清除，需单独审批并扩展数据保留清单。
5. 按范围未进行真实政府提交、真实外部官方在线核验或实时 DeepSeek 调用；这些均不是 P1-07 允许新增的能力。
