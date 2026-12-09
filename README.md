# 盐碱地诊断与精准改良 Agent

土壤污染控制工程课程创新挑战赛 · 第五组

以西北某灌区的 5 块盐碱化玉米田为案例，把地块数据、灌溉用水、物料和预算放在一起，回答三个问题。**每块地优先解决什么、哪些路线在当前约束下可行、两年内怎么实施和复核。**

## 工作台能做什么

| 入口 | 功能 |
| --- | --- |
| 诊断工作台 `/` | 检查输入，诊断地块限制，比较 A 化学主导、B 有机主导、C 排水主导和 D 综合路线。展示水盐核算、材料费用、分地块建议和两年监测。 |
| Agent 工作台 `/agent.html` | 针对当前情景追问，查看模型返回的推理摘要、工具输入和结果。支持连续对话、查看诊断记录和生成报告。 |
| 离线核算 | 在浏览器直接打开 [soil-agent.html](soil-agent.html)，使用同一套计算器核算和比选。 |

首页初始显示基准分析。输入改变时，水盐与费用表会即时重算。点击「重新分析」后，默认模型根据提交时的参数流式输出解释，校验通过后才更新分析并保存记录。把参数全部改回基准值，页面会立即恢复基准分析。

## 两种诊断模式

| 模式 | 数据与结果口径 |
| --- | --- |
| 严格诊断 | 使用题目提供的数据及已补录的实测值。关键指标缺失时提示补测，暂停依赖这些指标的精确核算。 |
| 情景模拟 | 可使用标注为学生模拟的参数，比较不同灌溉、排水和预算条件下的两年预测结果。 |

水盐设计达标要求预测的 **ECe（土壤饱和浸提液电导率）达到目标**，同时**供水上限满足完整淋洗需水**。施工条件和田间效果仍需通过补测、工程核实与后续监测确认。原始输入、模拟参数和路线依据见组内材料。 [数据单说明](agent-workspace/data/group-data.md) · [技术报告](agent-workspace/data/group-report.md)

## 快速启动

**Windows 预装版**适用于 x64 电脑。下载并解压 `soil-agent-windows-x64.zip`，在解压后的项目目录运行下方对应的启动命令。压缩包包含 Python、Node.js、应用依赖和已构建的前端。 [GitHub Releases](https://github.com/2776709994/soil-health-agent/releases)

**从源码安装**时，建议使用 **Python 3.12** 和 **Node.js 24**。先在项目根目录执行以下准备命令。Windows PowerShell 5.1 中可以直接执行 `npm.cmd`。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r server/requirements.txt -r engine/requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
npm.cmd --prefix frontend ci
npm.cmd --prefix deploy/dsh-runtime ci --ignore-scripts
npm.cmd --prefix frontend run build -- --emptyOutDir=false
```

**Windows PowerShell 5.1**

```powershell
powershell.exe -ExecutionPolicy Bypass -File .\deploy\start-local.ps1
```

**PowerShell 7 或更高版本**

```powershell
pwsh -ExecutionPolicy Bypass -File .\deploy\start-local.ps1
```

- 打开 [本机诊断工作台](http://127.0.0.1:8080/) 或 [本机 Agent 工作台](http://127.0.0.1:8080/agent.html)。网页默认使用 `8080`，MCP 默认使用本机 `8100`。
- 在本机 Agent 工作台的「设置」中填入自己的密钥。默认模型为讯飞星火 `spark-x2.6`，可新增 OpenAI 兼容 Provider。百度搜索可单独配置百度千帆 API Key。
- 同网设备需要访问时，加 `-Lan` 启动。使用 Cloudflare Tunnel 做公网演示时，加 `-TunnelHostname <你的域名>` 并运行对应的连接器，源站指向 `http://localhost:8080`。端口参数、内网和公网共用模式见部署文档。 [部署说明](deploy/README.md)

## 答辩演示

1. 在首页说明基准数据和四条路线，切换严格诊断，展示缺项提示。
2. 切回情景模拟，点「减水 30」，观察水盐设计达标和路线约束的变化。
3. 点「重新分析」，查看星火如何根据新条件解释各条路线，随后打开诊断记录或导出调整建议。
4. 在 Agent 工作台输入「请调用 `soil_analyze_case` 分析当前情景，说明 S04 的主要限制和优先补测项」。展开工具结果，再追问为什么要先核实排水。
5. 回到诊断首页，点「恢复基准」，回看原来的四段分析。

## 实现与存储

诊断工作台由 Vue、Vite 和 Pinia 构建。前端计算器负责可复算的数字，FastAPI 接收情景快照并请求模型解释。Agent 工作台通过 DSH 运行多轮对话，通过 MCP 调用土壤诊断、路线比较、报告生成和百度搜索工具。

| 位置 | 职责 |
| --- | --- |
| [frontend/](frontend/) | 双工作台界面、流式事件展示、会话交互 |
| [engine/](engine/) | 水盐核算、诊断规则、基准分析、MCP 工具与报告生成 |
| [server/](server/) | API、模型配置、诊断记录与对话历史 |
| [agent-workspace/data/](agent-workspace/data/) | 第五组数据、报告与参考资料 |
| [deploy/](deploy/) | Windows 启动脚本、部署说明和锁定的 DSH 运行时 |
| [tests/](tests/) | 质控、核算、模型事件、会话与接口测试 |

诊断记录使用 SQLite，Agent 对话历史使用服务器端 JSON。内网和公网演示按浏览器访客隔离历史，同一浏览器更换访问域名也会进入不同的访客空间。旧三路线原型的兼容接口为 `/api/analysis`。

## 开发验证

```powershell
.\.venv\Scripts\python.exe -m pytest -q
npm --prefix frontend run build -- --emptyOutDir=false
```
