# 本机局域网部署（Windows + Nginx）

面向组内验收的临时部署方式：前端静态文件由 Nginx 托管，后端与领域引擎跑在本机回环地址，通过 Nginx 反向代理对外提供。

## 本机验收启动

仓库根目录准备依赖后，可在本机启动网页、API 和 MCP。已有构建时可直接运行 `python -B -m deploy.demo`，默认读取 `frontend/dist`。

```powershell
python -m pip install -r server/requirements.txt -r engine/requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
Set-Location frontend
npm install
$soilDemoDist = Join-Path ([IO.Path]::GetTempPath()) ("soil-demo-" + [guid]::NewGuid().ToString("N"))
npm run build -- --outDir $soilDemoDist --emptyOutDir=false
Set-Location ..
python -B -m deploy.demo --dist $soilDemoDist
```

打开 `http://127.0.0.1:8080/` 进入 Vue 诊断工作台。需要离线核算时，可在项目目录中双击 `soil-agent.html`。Agent 对话入口为 `http://127.0.0.1:8080/agent.html`。默认模型为讯飞星火（`spark-x2.6`）。通过 Agent 工作台的「设置」可填写本机 API Key、新增 OpenAI 兼容 Provider 或更换默认项。需要 Agent 对话时请确认 DSH 运行时已安装。页面水盐表支持独立计算，「重新分析」用默认 Provider 生成本次方案说明。

百度搜索使用千帆 API Key，可在本机「Agent 工作台 → 设置 → 百度搜索」保存，也可在启动前设置环境变量 BAIDU_API_KEY。Agent 需要外部资料时调用 baidu_search，返回来源链接和摘要。

按 `Ctrl+C` 停止本次启动的网页、API 和 MCP。脚本只监听回环地址，发现端口已占用时会退出。局域网部署见下文。

## 结构

```text
浏览器 ──> nginx :8080 ──┬─> /            dist 静态文件（frontend/dist）
                          └─> /api/       ──> uvicorn :8000 (server/main.py)
                                                  └─> dsh Agent（默认 Provider）
                                             ──> engine :8100 (MCP 工具，由 API 调用)
```

- 仅 8080 对外监听（`0.0.0.0`），8000 / 8100 只绑定 `127.0.0.1`。
- 运行时目录：`D:\develop\soil-web`（dist 副本、日志、pid）。

## 前置条件

| 项目 | 要求 |
| --- | --- |
| Python | 3.11+，已安装 `requirements.txt` 依赖 |
| Node.js | 20+，仅构建前端时需要 |
| Nginx | `D:\develop\nginx-1.28.3\nginx.exe`（路径见 `deploy/start-local.ps1` 顶部变量） |
| dsh 运行时 | `D:\develop\dsh-runtime\node_modules\@deepseek-ai\dsh\lib\bin.js` |
| 模型密钥 | 在本机的 Agent 工作台「设置」中填写，或通过环境变量 `SPARK_API_KEY` 提供默认星火密钥 |

## 启动

```powershell
# 构建前端（首次或前端改动后）
cd frontend
npm install
npm run build

# 启动后可通过本机页面配置模型
cd ..
powershell -ExecutionPolicy Bypass -File deploy\start-local.ps1
```

脚本会依次：停掉占用 8000/8100 的旧进程与旧 Nginx → 复制 `frontend/dist` 到运行时目录 → 启动 MCP 引擎（8100）→ 启动 API（8000）→ 等待健康检查 → 启动 Nginx（8080）→ 打印本机与局域网地址。

## 停止

```powershell
powershell -ExecutionPolicy Bypass -File deploy\stop-local.ps1
```

## 局域网放行

Windows 防火墙默认拒绝入站连接。首次部署需以管理员身份执行一次：

```powershell
powershell -ExecutionPolicy Bypass -File deploy\open-firewall.ps1
```

放行 TCP 8080 后，组员在同一局域网访问 `http://<本机内网IP>:8080/`。

## 验证

```powershell
curl http://127.0.0.1:8080/                # 200，返回前端页面
curl http://127.0.0.1:8080/api/health      # {"ok":true,...}
```

## 日志与排查

| 文件 | 内容 |
| --- | --- |
| `D:\develop\soil-web\api.err.log` | FastAPI 启动与异常 |
| `D:\develop\soil-web\mcp.err.log` | 领域引擎异常 |
| `D:\develop\soil-web\nginx.logs\error.log` | Nginx 错误 |
| `D:\develop\soil-web\nginx.out.log` | Nginx 启动输出 |

常见问题：

- 启动脚本停在“API 未启动”：看 `api.err.log`，检查运行依赖和端口状态。
- 页面能打开但局域网其他机器打不开：先确认防火墙已放行 8080；再看 `netstat -ano | findstr :8080` 是否监听在 `0.0.0.0`。
- Agent 一直“执行中”无输出：看 `api.err.log` 中 dsh 子进程的退出信息；单次任务上限 240 秒。

## 说明

- 该方式用于课程验收演示，不是生产部署；Docker 版本待整体功能稳定后再补。
- 前端 `frontend/dist` 未纳入版本库，克隆后需自行 `npm run build`。
- 会话记录保存在 `server/data/agent_sessions.json`，产出文件保存在 `agent-workspace/outputs/`，两者均不纳入版本库。
