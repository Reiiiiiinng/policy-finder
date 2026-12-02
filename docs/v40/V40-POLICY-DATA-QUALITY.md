# V4.0 政策数据质量说明

## 字段规范现状

政策 JSON 字段以 V3.4 实际模型为准，V4.0 未破坏性改名。核心字段：`policy_id`、`policy_name`、`category`、`region.scope`、`conditions`（age_min/age_max/*_required/qualify/thresholds）、`source`（department/document/document_no/official_url/publish_date）、`verification`（status/checked_at）、`match.scene_signals`、`life_scenes`、`materials`。

与提示词字段对照：`official_url` 在 `source.official_url`；`verification_status` 在 `verification.status`；`last_verified_at` 对应 `verification.checked_at`。语义层（`semantic_discovery._official_url`）仅接受 `*.gov.cn` 域名作为官方链接，普通网页不会被自动标记为官方政策。

## 现有政策库质量审计结论

- 广州养老 V1.1（10 条）：来源部门与文号齐备，官方链接为 gov.cn 域名；时效由 `derive_validity` 派生，缺失依据时保守返回待核验语义。
- 佛山医疗救助 V1.0（7 条）：README 已注明「街渠道与部分养老待遇待补齐官方依据」；推荐卡对 `verification.status != verified` 的政策强制显示「来源待核验」。

## 核验记录与更新流程（V4.0 新增）

- `policy_verification_log`（迁移 v7）：只追加日志，记录 policy_id、region、previous_status → new_status、evidence_url、note、时间。
- API：`/api/followup/v40/policy-verification`（POST 追加 / GET 查询，仅限本用户记录）。
- 流程约定：核验者访问官方原文 → 记录可访问性与状态变化 → 附证据链接；系统不自动改写政策 JSON，状态迁移由维护流程人工确认。
- **本轮未批量改写任何现有政策内容**（符合保守原则）。

## 地区扩展

现有结构（per-region JSON + REGIONS 注册表 + scene 映射表）支持新增城市：新库只需具备相同字段与 `region.scope`，`EVENT_TYPES` 增加/复用场景映射，`semantic_discovery.REGIONS` 注册即可。**本轮不编造任何其他城市的政策数据。**

## 已知待改进

1. 佛山区街办理渠道部分缺官方依据（继承自 V3.4，已在 V33-ISSUE-STATUS 记录）。
2. 核验记录 UI（政策详情页展示历史）待接；API 已可用。
3. 政策有效期字段（effective/expiry_date）目前以发布日期与派生时效为主，结构化有效期字段尚未全覆盖。
