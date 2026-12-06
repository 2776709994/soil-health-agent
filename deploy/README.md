# 本机验收启动

在项目根目录准备依赖并启动 Vue 工作台、API 和 MCP。直接打开诊断工作台预览，也可进入 Agent 工作台使用同一份四路线情景。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r server/requirements.txt -r engine/requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
npm --prefix frontend ci
npm --prefix deploy/dsh-runtime ci --ignore-scripts
npm --prefix frontend run build -- --emptyOutDir=false
powershell -ExecutionPolicy Bypass -File deploy\start-local.ps1
```

- 诊断工作台为 http://127.0.0.1:8080/，Agent 工作台为 http://127.0.0.1:8080/agent.html。
- 使用 `--port 8180 --mcp-port 8182` 可更换网页与 MCP 端口。发现端口占用时，启动会退出并提示端口号。
- 在启动终端按 Ctrl+C 停止本次网页和 MCP。Windows 也可用 `deploy/start-local.ps1` 启动。
- 软件只监听回环地址，无需更改防火墙。模型、资料、会话及导出接口从同一台电脑访问。

## 内网演示

前端已构建时，在项目根目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File deploy\start-local.ps1 -Lan
```

终端会显示内网地址。其他设备能连到这台电脑时，直接在浏览器打开，无需登录。校园 Wi-Fi 的设备隔离可能阻断直连，这种情况下用下面的公网域名。

- 如果电脑有多个网卡，可用 `-LanAddress` 指定本机内网 IPv4 地址。网页默认 `8080`，可用 `-Port` 修改。MCP 默认 `8100`，用 `-McpPort` 修改，并始终只监听本机。
- 内网模式下使用本机配置的模型与搜索服务。修改 Provider 或搜索密钥时用本机模式。
- Windows 防火墙需要允许网页端口入站，已有适用规则时可直接使用。不要为 MCP 端口开入站规则。

## Cloudflare Tunnel 演示

将公开域名指向本机 `http://localhost:8080`。前端已构建时，先在项目根目录启动对应的源站，再运行配置好的 Cloudflare 连接器：

```powershell
powershell -ExecutionPolicy Bypass -File deploy\start-local.ps1 -TunnelHostname soil.thesamael.dpdns.org -McpPort 8192
```

访客打开域名即可使用诊断和 Agent 工作台，无需登录、无需指定来源网络。公网访客的会话和报告按浏览器分开保存。本机工作台用于管理模型和搜索设置。

内网和公网可以共用同一套工作台。需要两个入口时，运行下面这一条工作台命令，然后照常启动 Cloudflare 连接器：

```powershell
pwsh -ExecutionPolicy Bypass -File .\deploy\start-local.ps1 -Lan -TunnelHostname soil.thesamael.dpdns.org
```

两个网址共用网页端口 `8080` 和本机工具端口 `8100`。终端会显示两个网址。机器休眠、源站停止或连接器断开后，公网地址会停止服务。

## 入口和数据口径

Vue 诊断首页用 `engine/group-calculator.js` 即时核算。`/api/home-analysis` 根据当前四路线情景生成说明，分析记录和 Agent 的工具调用使用相同情景。双击项目目录中的 `soil-agent.html` 可离线核算，也使用同一计算器。

`/api/analysis` 与 `web/` 为旧三路线兼容入口。旧存档可以查阅。提供当前四路线情景时，Agent 的核算与导出以当前情景为准。

## 模型和搜索

默认模型为讯飞星火（`spark-x2.6`）。可在本机「Agent 工作台 → 设置」配置 API Key、新增 OpenAI 兼容 Provider 或切换默认项。Agent 对话优先使用项目内 `deploy/dsh-runtime` 安装的锁定版本，也可用 `DSH_BIN` 指定。百度搜索密钥可在设置页保存，也可通过启动环境变量 `BAIDU_API_KEY` 提供。

运行数据位于 `server/data/`，报告产物位于 `agent-workspace/outputs/`。
