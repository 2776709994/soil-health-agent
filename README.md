# 盐碱地诊断与精准改良 Agent

第五组课程项目。诊断工作台提供输入质控、地块诊断、四路线比选、水盐和费用核算及两年监测模拟。Agent 工作台可以解读当前情景、查询组内资料和导出方案。

- [在本机启动工作台](deploy/README.md)
- `soil-agent.html` 是离线核算入口，与诊断首页共用计算器。
- `web/` 和 `/api/analysis` 对应旧三路线原型和兼容接口。
- `答辩学习指南.html` 是可直接打开的答辩学习页。

```powershell
python -m pytest -q
npm --prefix frontend run build -- --emptyOutDir=false
```
