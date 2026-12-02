# V4.0 部署指南

## 本地开发预览（含 V4.0 全部能力）

```powershell
# 1. 初始化隔离数据库（首次）
$env:PF_V40_INSTANCE = 'local-demo'
python -B -X utf8 -c "import os, sys; sys.path.insert(0, 'backend'); import followup_db; followup_db.initialize('data/private-migration/v40-' + os.environ['PF_V40_INSTANCE'] + '/acceptance.db')"

# 2. 启动服务（SQLite 后续服务必须回环监听）
$env:PF_FOLLOWUP_SQLITE = '1'
$env:PF_FOLLOWUP_DB = 'data/private-migration/v40-local-demo/acceptance.db'
$env:PF_FOLLOWUP_ACCESS_TOKEN = '<至少32字符的私有令牌>'
$env:HOST = '127.0.0.1'
$env:PORT = '28799'
python -B -X utf8 -u backend/server.py
```

打开 http://127.0.0.1:28799/life-events.html 。首次进入需要解锁预览（「我的」页或直接访问会引导签发会话）。

**数据库迁移**：对已有 V3.4 库直接启动会自动备份后迁移到 v7（`initialize_preview` 生成 `*.before-v7-*.db` 备份）。生产库先 `python backend/followup_db.py check --db <路径>` 验证完整性。

## AI 能力（可选）

- DeepSeek：进程环境配置 `DEEPSEEK_API_KEY`；AI 分析端点需 `AI_ANALYSIS_ENABLED=1`。
- **V4.0 事件驱动发现在无 AI Key 时完整可用**（规则引擎驱动）。
- 联网搜索默认模拟模式；真实搜索有独立启用与凭据配置（cleversee）。

## 生产部署（PythonAnywhere WSGI）

1. `POLICY_ENV=production` + `PF_FOLLOWUP_SQLITE=1` + 显式 `PF_FOLLOWUP_DB`（生产库路径）。
2. 必须配置身份网关：`PF_FOLLOWUP_IDENTITY_MODE=gateway` + `PF_IDENTITY_GATEWAY_KEY`（≥32 字节）+ `PF_IDENTITY_ISSUER`（https）+ `PF_IDENTITY_AUDIENCE`。
3. WSGI 配置 import `backend/server.py` 的 `application`。生产模式下 E2E 调试通道与目录列表自动关闭。
4. 上线前运行完整性检查：`python backend/followup_db.py check --db $env:PF_FOLLOWUP_DB`。

## 安全清单

- SQLite 只允许回环监听；WAL 禁用（回滚日志模式）。
- 数据库文件必须位于仓库目录或系统临时目录内且后缀 .db/.sqlite。
- API Key 只放进程环境，不入 Git（仓库 .gitignore 已覆盖）。
- 前端写请求携带 `X-PF-Local` + 同源 Origin 校验；跨站请求一律 403。

## 赛场演示（离线保底）

用 `local-demo` 实例 + 合成数据演示全流程，无需外网与 AI Key；演示数据见 V40-DEMO-SCRIPT.md。
