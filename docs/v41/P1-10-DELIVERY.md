# P1-10 分析条件与推荐结果一致性修复

2026-12-14 · feature/national-competition-kimi · 基线 f6c9a69f2327d49dd355a1208ca7902fe24e1294

[最终提交 SHA（本机验收记录）](../../evidence/v41-p110/FINAL-SHA.txt) 可通过 `git log -1 --format=%H --diff-filter=A -- docs/v41/P1-10-DELIVERY.md` 复核。代码、测试、证据及本文在同一提交，提交后生成本机 SHA 文件，避免提交哈希自引用。

## 复现及结果

在已启用本地后续服务的隔离 SQLite 中，给本人登记并确认佛山住院自付费用事件。选择佛山市、70 岁，点击分析。每次从这组条件开始，分别改为广州 70 岁、佛山 35 岁、广州 35 岁，停留在页面，不点分析。

基线在三个宽度共 9 次保留原 queryId、4 条提示和旧场景。修复后立即显示“分析条件已变更，请重新分析”，移除结果、推断、场景和 URL 查询参数，旧链接失去目标。改回原值仍需重新分析。9 次旧意向请求均返回 HTTP 409 source_stale。广州 35 岁重新分析取得新编号，这组仅在佛山发生的事件在广州没有匹配项。回到佛山 70 岁重新分析可正常保存意向和建计划。

| Edge 视口 | 修改前 | 只改地区 | 只改年龄 | 两项修改 | 重新分析 | 重试 |
|---|---|---|---|---|---|---|
| 390×844 | [截图](../../evidence/v41-p110/screenshots/390-before-both.png) | [截图](../../evidence/v41-p110/screenshots/390-after-region.png) | [截图](../../evidence/v41-p110/screenshots/390-after-age.png) | [截图](../../evidence/v41-p110/screenshots/390-after-both.png) | [截图](../../evidence/v41-p110/screenshots/390-new.png) | [截图](../../evidence/v41-p110/screenshots/390-retry.png) |
| 375×812 | [截图](../../evidence/v41-p110/screenshots/375-before-both.png) | [截图](../../evidence/v41-p110/screenshots/375-after-region.png) | [截图](../../evidence/v41-p110/screenshots/375-after-age.png) | [截图](../../evidence/v41-p110/screenshots/375-after-both.png) | [截图](../../evidence/v41-p110/screenshots/375-new.png) | [截图](../../evidence/v41-p110/screenshots/375-retry.png) |
| 320×720 | [截图](../../evidence/v41-p110/screenshots/320-before-both.png) | [截图](../../evidence/v41-p110/screenshots/320-after-region.png) | [截图](../../evidence/v41-p110/screenshots/320-after-age.png) | [截图](../../evidence/v41-p110/screenshots/320-after-both.png) | [截图](../../evidence/v41-p110/screenshots/320-new.png) | [截图](../../evidence/v41-p110/screenshots/320-retry.png) |

![320 像素修改前](../../evidence/v41-p110/screenshots/320-before-both.png)
![320 像素修改后](../../evidence/v41-p110/screenshots/320-after-both.png)

## 根因与改动

- frontend/assets/life-events.js 原先仅在分析、事件操作或切换成员时更新请求序号，未监听条件字段。现在监听 input 和 change，拆分有效结果、进行中请求和历史版本。保存 memberId、region、age、queryId、queryVersion、rootId 及事件 revision 引用。校验输入、响应身份、版本和服务器来源，失败或旧序号均不能激活结果。并发点击合并，成员切换和输入变化淘汰在途请求。历史按指定版本恢复，失效版本只读展示条件与推荐名称。
- frontend/assets/followup-client.js 对失效通知启用 keepalive。frontend/assets/policy-actions.js 禁用失效详情的意向操作。
- backend/followup_api.py、backend/event_freshness.py 复用 operations 独立键，按用户、成员和预分配查询编号登记失效，支持通知先于分析落库。所有意向检查来源。建计划、提交前核对、确认实际提交沿用 P1-07 同一来源门禁。guided 跳过事件失效判定。历史快照不变，未改表结构、规则引擎、政策 JSON、Oracle 或 AI 调用。
- 新增 tests/test_v41_p110.py 和 tests/edge_v41_p110.mjs。其余新增文件为本文及 evidence/v41-p110 下的截图、日志。

## 实测

Windows，Python 3.12.14，Node 24.21.0，Microsoft Edge 158.0.4370.61 headless。使用同基线的隔离副本，避免覆盖已有证据。以下命令均从仓库根目录运行。Python 设置 PYTHONUTF8=1。专项计数与全量有重叠。

| 命令 | 状态 | 日志 |
|---|---|---|
| `python -m unittest discover -s tests -v` | PASS 125 | [输出](../../evidence/v41-p110/all.txt) |
| `python -m unittest discover -s tests -p test_v41_p110.py -v` | PASS 2 | [输出](../../evidence/v41-p110/p110.txt) |
| `python -m unittest discover -s tests -p test_v41_p107.py -v` | PASS 10 | [输出](../../evidence/v41-p110/p107.txt) |
| `python -m unittest discover -s backend -p test_deepseek_client.py -v` | PASS 7 | [输出](../../evidence/v41-p110/deepseek.txt) |
| `python -X utf8 tests/check_policy_data_ci.py` | PASS 96/96 | [输出](../../evidence/v41-p110/data.txt) |
| `python -X utf8 tests/v41_oracle_runner.py --output evidence/v41-p110/oracle.json` | PASS 17 条政策，21 例，0 失败 | [输出](../../evidence/v41-p110/oracle.txt) |
| `node tests/edge_v41_p110.mjs --baseline` | PASS 基线副本复现 9/9 | [输出](../../evidence/v41-p110/baseline2.txt) |
| `node tests/edge_v41_p110.mjs` | PASS 三个视口全流程 | [输出](../../evidence/v41-p110/v41_p110.txt) |
| `node tests/edge_v40_lifecycle.mjs` | PASS 22 | [输出](../../evidence/v41-p110/v40_lifecycle.txt) |
| `node tests/edge_v40_full_workflow.mjs` | PASS 26 | [输出](../../evidence/v41-p110/v40_full_workflow.txt) |
| `node tests/edge_v41_p1_credibility.mjs` | PASS 31 | [输出](../../evidence/v41-p110/v41_p1_credibility.txt) |
| `node tests/edge_v41_p107.mjs` | PASS 14 | [输出](../../evidence/v41-p110/v41_p107.txt) |
| `node tests/edge_v41_p108_p109.mjs` | PASS 29 | [输出](../../evidence/v41-p110/v41_p108_p109.txt) |

专项覆盖旧推荐点击、恢复原值、详情返回与旧链接重开、历史版本只读、失败后重试、双击、请求中改地区或年龄、成员切换再返回。Edge 在真实写入后延迟交付响应，先完成下一次分析再释放旧响应，逐次检查页面编号及服务器失效状态。失败分支通过浏览器模拟写入拒绝。其余走本地 HTTP。Python 另测提前失效、幂等、三种意向、建计划、快照不变、新版解锁核对和失效后拒绝确认提交。

静态检查使用 node --check、git diff、git diff --check 和暂存范围检查。政策数据和独立预期无变化。截图抽查三个宽度的提示、换行和底栏，未见关键操作遮挡。未通过项为零。

## 边界

页面立即停用，服务端从失效通知事务提交起拒绝旧编号。无法撤回此前已提交的操作。断网时页面提示未同步，再分析前重试，关闭页面前仍未送达的通知无法保证跨设备生效。中断中的版本写入结果未知时，下次分析另建查询，保留旧历史。未测试生产环境、跨设备断网和真实政务提交。未推送、合并或部署。
