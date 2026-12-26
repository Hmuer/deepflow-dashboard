# AGENTS.md

接手 DeepFlow Dashboard 的 Agent 请先读：

- **`skills/SKILL.md`** —— 项目全景 / 页面清单 / 后端接口与数据口径 / UI 设计规范 / 代码约定 / 踩过的坑 / 测试与部署流程
- `dist/deepflow-dashboard/install_README.md` —— 客户内网安装说明
- `README.md` / `DEPLOY.md` 是早期文档，部分已过时；以 `skills/SKILL.md` 为准

一句话：单文件 Python 标准库后端 + 原生 JS/SVG 静态前端（无构建、无第三方依赖）；本地镜像与服务器 `/opt/DeepFlow-dashboard` 双写，改 server.py 要 `systemctl restart deepflow-dashboard`；所有页面需登录（默认 admin / Yunshan@3302）。
