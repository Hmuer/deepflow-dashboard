# DeepFlow 业务健康看板（独立大屏）

> **给接手的 Agent / 开发者**：先读 [`skills/SKILL.md`](skills/SKILL.md) —— 项目全景、页面与 API 清单、数据口径、UI 设计规范、代码约定、踩过的坑、测试与部署方法。  
> Linux 安装见 [`install.sh`](install.sh) + [`install_README.md`](install_README.md)；0.346 起 `install.sh` 支持非 root 普通用户**免 sudo 安装**（默认 `$HOME/DeepFlow-dashboard`，用户级 systemd / 后台运行，见 `install_README.md` §2.1）。\
> Windows 安装说明见 [`windows/INSTALL_WINDOWS.md`](windows/INSTALL_WINDOWS.md)，安装器与便携版可在 Windows 原生用 `windows/build_windows.ps1` 或在 Linux/WSL2 用 `windows/build_windows.sh` 构建（构建产物不进 Git，发布时作为 Release 附件）；Windows 版含桌面图标、托盘助手和页面内服务管理。
> 下面这份 README 是早期版本的正文，部分内容已过时（项目后来新增了登录、功能首页、业务全景状态、服务墙、平台使用统计、当前平台使用统计（0.417 起：首页「当前访问（人）」右侧入口与弹窗，展示 16 个模块点击、邮件推送、巡检与拨测；0.419 起入口只显示文案、不显示数字；数据存 `usage_stats.json`）、平台运行状态、资源资产清单、平台运维工具六个独立功能页（分发策略、云资源、采集器升级 / 安装、平台容量分析（Server / ClickHouse / MySQL 容量与慢查询分析）、密钥解密）、开源组件监控、帮助手册、邮件推送/报表推送等）。当前功能清单、接口与口径以 [`skills/SKILL.md`](skills/SKILL.md) 与 [`static/help-content.html`](static/help-content.html) 为准。
> **安装 / 升级 / 回滚 / 备份 / 安全**见 [`install_README.md`](install_README.md)：Linux 安装脚本自 0.344 起默认只监听 `127.0.0.1:18573`（内网直接访问须显式 `HOST=0.0.0.0`，推荐 nginx 反代 + HTTPS + 防火墙）；安装脚本不再打印默认明文口令，默认账号 `admin`（初始密码见 `install_README.md` §4.1），**首次登录后请立即修改**；升级前必须备份运行时数据（含 0.417 起的 `usage_stats.json`）与旧安装包、保留 / 核对 systemd unit，不要直接无准备重跑 `install.sh`。
> 可访问本系统的 Linux 节点可在产品介绍页「部署与下载」或功能首页「下载安装包」菜单复制在线安装 / 升级命令：`curl -fsSL http://<本系统地址>/install.sh | sudo bash`（普通用户去掉 `sudo`）。首次执行调用安装包内 `install.sh`；已安装时自动停服务、备份运行时数据 / 旧代码 / unit、只替换代码后重启，不改写 unit / nginx / 防火墙。详见 `install_README.md` §2.2。
> 版本号见根目录 `VERSION`（当前 0.420，格式 0.<序号>；每次修改末尾 +1 并重新打包上传，详见 `skills/SKILL.md` §0）。

## 开发与构建（从仓库克隆）

```bash
git clone git@github.com:Hmuer/deepflow-dashboard.git
cd deepflow-dashboard
python3 server.py   # http://127.0.0.1:8787；首次运行会在本地生成 settings.json / environments.json
```

构建 Windows 安装器 / 便携版。Windows 原生（PowerShell 5.1+，安装 NSIS 3.x 并确保 `makensis.exe` 在 PATH 或通过 `-MakeNSIS` 指定）：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File windows\build_windows.ps1
```

Linux 或 WSL2：

```bash
# 依赖：bash、python3、curl、unzip、makensis（Ubuntu: sudo apt-get install -y nsis）
bash windows/build_windows.sh
```

产物在 `dist/`（不进 Git）：`DeepFlowDashboard-Setup-<VERSION>.exe`、`DeepFlowDashboard-Portable-<VERSION>.exe`、`deepflow-dashboard-<VERSION>-windows.zip`。仓库已附带 `windows/.cache/` 中的 Python 3.12.8 embeddable 与 WinSW 2.15.0，脚本每次使用前仍会校验 SHA256，缺失或校验失败时自动重新下载。Linux 上只能完成构建，安装 / 服务 / 托盘 / 卸载行为仍须在 64 位 Windows 上实测；Windows 原生可运行 `python windows\tests\test_portable_launcher.py` 与 `python windows\tests\smoke_windows_packages.py`（可用包内自带 Python）。运行时数据、真实凭据和 `dist/` 下的构建产物均由 `.gitignore` 排除。详见 `skills/SKILL.md` §10。


一个不依赖 DeepFlow 前端的独立 dashboard：直连 `flow_metrics`，自算基线与异常，一屏回答「现在有没有问题、问题在哪」。

## 启动

```powershell
python server.py
# 打开 http://127.0.0.1:8787，右上角 ⚙ 配置环境
```

或直接双击同目录的 `start.bat`：它会运行 `python server.py` 并自动打开浏览器，关闭窗口 / Ctrl+C 即停止。Windows 便携版（`DeepFlowDashboard-Portable.exe`）与便携包 zip 通过 `windows\portable_launcher.py` 启动：健康检查通过后自动打开浏览器，再次双击打开已有页面；端口被其他程序占用时给出明确提示，不会误当成已运行实例。
后台方式启动后要停掉：

```powershell
Get-NetTCPConnection -LocalPort 8787 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess }
```

直接执行 `python server.py` 时只监听 `127.0.0.1`；Linux 安装脚本自 0.344 起默认也只监听 `127.0.0.1`（仅本机），需要直接内网访问时显式传 `sudo HOST=0.0.0.0 PORT=18573 bash install.sh`，并优先改用 nginx 反代 + HTTPS + 防火墙（见 `install_README.md` 第 5、8 节）。没有第三方依赖，只需要 Python 3 标准库（兼容 3.6+，建议 3.10+；本机 `python` 3.11 可用）。

首次启动会从 `DF_BASE` / `DF_USER` / `DF_PASS` 环境变量生成第一个环境（默认是 Demo），
之后的连接信息都保存在同目录的 `environments.json` 里，**页面上即可新增/切换，不用再改环境变量**。
可选环境变量：`PORT`（默认 8787）。

## 多环境

右上角有环境下拉框 + ⚙ 管理按钮：

- **添加环境**：填名称、协议（https/http）、主机/域名/IP、端口（可空）、认证方式与凭据，
  点「保存并测试」，服务端会立刻尝试一次连接并返回结果（如 `✓ 连接成功（420 ms）`）。
- **切换环境**：下拉框选择即可，当前选择记在浏览器 `localStorage`，同时写回服务端 `active`；
  刷新后仍停留在上次的环境。
- **测试 / 删除**：环境列表每一项都有。
- 主机字段可以直接粘贴完整 URL（`https://x.x.x.x:30443`），会自动拆出协议/主机/端口。

认证方式两种：

| 方式 | 请求 | 说明 |
|---|---|---|
| 账号密码 | `POST /api/fauths/login` → JWT，之后 `Authorization: Bearer <token>` | **当前 Demo 用的就是这种**（`x@yunshan.net.cn` + 密码）。token 缓存 30 分钟，401 自动重登 |
| API Key | 每个请求带 `API-KEY: <key>`（同时带 `X-API-Key` 兼容旧部署） | DeepFlow 6.5+ 在控制台「API Keys」页面创建，Key 绑定当前用户和当前组织；API 请求不经过网页登录，**启用邮箱验证码双因子的环境也能接入**。返回 `OPT_STATUS: REDIRECT` 通常是 Key 未绑定组织或无权限 |

> 如果目标环境启用了邮箱验证码双因子认证，不要在 dashboard 里填账号密码：后台每 30 分钟需要自动重新登录，验证码无法自动完成；请改用该环境的 API Key（需要能登录控制台的人在 API Keys 页面创建）。

> **多组织环境**：组织在 V6 / V7 中都有。使用 API Key 认证时一个 Key 只对应一个组织，多组织请为每个组织分别添加环境（一个环境对应一个组织 / API Key），使用时在页面顶部切换；用户名密码登录一般无需按组织拆分。

> 安全提示：`environments.json` 以明文保存密码/Key（只为本地调用），**不要提交到版本库**；
> 页面列表里只显示用户名或掩码后的 Key（`009bf0…6165`），不会回显密码。

只用 Python 标准库，无第三方依赖。页面每 30 秒自动刷新，右上角可切 15 分钟 / 1 小时 / 6 小时。

## 一屏有什么

| 区域 | 内容 | 解决什么问题 |
|---|---|---|
| 顶部健康分 | 0–100 分 + 优秀/良好/需关注/风险 | 一眼判断「今天要不要管」 |
| 6 个 KPI | 请求量、错误率、P95、超时、吞吐、TCP 重传率，带环比和迷你走势 | 5 秒看清全局水位与变化方向 |
| 请求量与错误率（双 Y 轴） | 每分钟请求数面积图 + 错误率折线，虚线是错误率基线 | 看错误率是否随请求量变化 |
| 当前问题 | 按严重程度排序的问题（含异常点与基线对比） | 直接给出结论，不用自己看图找 |
| P95 时延 | 长尾时延 + 基线参考线 | 用户体感是否变差 |
| 网络质量 | TCP 重传率、零窗口比例 | 定界是网络还是应用 |
| 服务健康 Top | 按请求排序，错误率条、时延、超时、30 分钟请求量走势（requests/min） | 直接点名问题服务 |
| 应用协议构成 | 环图（中心为总请求/分）+ 每协议明细：占比、请求/分、错误率、时延、近 30 分钟请求量走势 | 了解业务请求结构，直接看出哪个协议在出错/变慢（如 Demo 里 DNS 错误率 66%） |

## 检测逻辑（可调）

检测会**扫描所选时间窗口内的每一个点**（不是只看最后一个点）：把连续超阈值的点合并成一段
「异常事件」，给出时间段、峰值、基线和状态（`持续中` / `已恢复`）——已经恢复的尖峰也会保留。
基线为该指标在窗口内的中位数（median），配 MAD 做稳健判定：

- **错误率异常**：点值 > 中位数×1.5，稳健 z（median/MAD）> 3.5，且比基线高 ≥ 0.5 个百分点 → critical
- **P95 劣化**：点值 > 中位数×1.6，且峰值 ≥ 100 ms、比基线高 ≥ 50 ms → warning
- **请求量骤降/突增**：中位数 ≥ 1000/min 时才判断；点值 < 0.5× 或 > 1.6× 中位数 → warning
- **超时激增**：点值 > 2.2× 中位数，且峰值 ≥ 10/min、比基线高 ≥ 10/min → critical
- **重传升高**：点值 > 1.8× 中位数且峰值 > 0.5% → warning
- **服务级问题**：请求量占全局 >2%，且错误率 > max(50%, 全局错误率×1.8)，取最差 3 个（当前快照）

健康分：100 − 各指标（取最严重的一起事件）严重 22 / 警告 10 / 提示 3，下限 0。
所以窗口内发生过异常但已恢复时，事件仍会列出、健康分会下降，摘要条标注「均已恢复」；
只有最后一个点仍在异常时才标「持续中 / N 个进行中」。

> Demo 环境的 DNS 超时导致全局错误率长期在 33% 左右，所以绝对阈值（比如「错误率 >5%」）在这里会一直误报；因此采用相对基线 + 稳健 z 分数。

## 技术说明

- `server.py`：登录 `fauths` 换 token（内存缓存、401 自动重登），调用
  `/api/statistics/v1/stats/querier/Top`（多指标时间序列）和 `/List`（服务表）。
- 一次 Top 请求同时取 6 个应用指标、4 个网络指标，减少往返。
- **未完成时间桶的处理**：DeepFlow 的最后一个桶可能还在写入。实测同一桶
  `request` 26 秒内从 10,133 修正到 46,056、`error_ratio` 从 2.57% 修正到 0.62%。
  服务端若发现最后一桶的 `request` < 前 10 桶中位数的 75%，就判定它未完成并丢弃，
  所有曲线/KPI 一致回退到上一个完整分钟，避免「最后一个点总是偏高」。
- **7.1.9 的 null 尾桶**：cloud（v7.1.9）的协议查询 `HISTORY` 末尾会多一个 `toi` 有值、
  但 `p_req/p_err/p_rtt` 全为 `null` 的桶；demo（v6.6.9）没有。之前取 `hist[-1]` 会拿到这个
  null 桶，导致协议表全部变成 0、前端过滤后显示「暂无数据」。现在按 `toi` 排序并过滤掉
  null 指标后再取最后一个非空点（服务 sparkline 同样过滤 `None`）。
- DeepFlow 的 `HISTORY` 是**新→旧**顺序，服务端统一按 `toi` 升序后再用
  （也修正了服务/协议 sparkline 的方向与协议表取到旧桶的问题）。
- 前端零依赖：SVG 手绘面积图/折线/环形图/迷你走势，遥测仪表台风格（Telemetry Console），双 Y 轴，悬停显示该时刻数值；滚动条隐藏但鼠标滚轮仍可滚动。

## 已知限制

1. 只用了 `flow_metrics` 的 application/network 两张表；没有接入 tracing / profiling / 告警事件。
2. Demo 的 `Uniq` 多参数、视图导入导出等问题不影响本大屏（走的是同一套 `/agg` 接口）。
3. 大屏是只读的，不提供下钻跳转；需要的话可以加「点击服务 → 打开 DeepFlow 请求日志」的链接。

## 文件

- `server.py` — 采集 + 异常检测 + HTTP 服务
- `static/index.html` / `static/style.css` / `static/app.js` — 页面
- `preview.png` — 当前 Demo 数据渲染效果
- `cdp_test.mjs` — 无头 Chrome + CDP 自测脚本（控制台报错、KPI、hover、切范围、窄屏）

## 自测（headless Chrome + CDP）

```bash
node cdp_test.mjs
```

会启动一个临时 profile 的 headless Chrome，通过 DevTools Protocol：抓 `Runtime.exceptionThrown` /
`consoleAPICalled`、读 DOM 里的 KPI 与服务行、在请求量图上派发 `mouseMoved` 验 tooltip、
点「15 分钟」再验数据、最后把视口缩到 1100px 检查横向溢出，并保存截图。

本轮修掉的问题：

1. **Y 轴被尖峰撑爆**：请求量瞬间到 59K 时轴上限被拉到 59K，正常 3K 的波动被压成一条线。
   现在按 P95×1.25 截断（超出的点钳到顶部），左右轴都做同样处理。
2. **零窗口/重传比例出现 240% 的轴**：同上，稳健上限后轴回到 0–35% 的合理范围。
3. **hover tooltip 把预测值配到历史时间点**：（预测/趋势外推已整体移除，相关代码不再渲染）
4. **tooltip 定位到卡片顶部遮住标题**：`.chart-wrap` 加 `position: relative`，气泡落在图内。
5. **KPI 迷你走势被同一个尖峰压平**：sparkline 也按 P95 截断。
6. 另加了顶部一句话摘要条（`summary-strip`）和标题渐变，问题很少时不再是一屏空卡片。

自测结果：`exceptions: 0`、无 `NaN/undefined`、点击 15 分钟后面板刷新、1100px 无横向溢出。

## 设计依据（调研过的项目与规范）

- **Grafana 官方 dashboard best practices**
  https://grafana.com/docs/grafana/latest/visualizations/dashboards/build-dashboards/best-practices/
  借鉴：RED / USE / Four Golden Signals 选指标；「一个 dashboard 讲一个故事」→ 顶部一句话摘要；
  「减少认知负荷」→ 数字优先、问题直接点名；「有意义的颜色 + 阈值」→ 红/黄/绿状态色、基线参考线；
  「模板变量复用」→ 环境切换 + 多环境；「drill-down / 文档化」→ 指标口径折叠说明。
- **Perses**（CNCF dashboard-as-code）https://perses.dev/
  借鉴：dashboard 配置即数据（`environments.json`）、可按环境复用同一套面板定义、插件化图表。
- **Tremor**（开源 dashboard 组件库）https://github.com/tremorlabs/tremor
  借鉴：KPI 卡片 = 大数字 + 环比 + sparkline 的固定组合；低饱和暗色 + 少量强调色。

本轮新增（对应上面）：

1. **基线参考线**：错误率 / P95 / 重传率图上画虚线 `基线 = 窗口中位数`，并在右侧标注数值；
2. **异常点标注**：稳健 z 分数 > 3.5 的历史点画红色空心圈（错误率图），和「当前问题」对应；
3. **指标口径**：页脚 `<details>` 折叠说明每个指标的计算式、基线算法与 z 分数；
4. 颜色语义固定：蓝=请求、粉=错误、紫=时延、黄=重传、青=零窗口，红/黄/绿只用于状态。

## 视觉重构（frontend-design skill）

按 Anthropic 的 [frontend-design](https://github.com/anthropics/skills/tree/main/skills/frontend-design)
skill 重做（1.3M 安装 / 209K stars）。该 skill 的核心要求是**拒绝 AI 默认审美**——不要玻璃拟态、
大圆角卡片墙、紫蓝渐变、Inter 字体、到处都是的柔光阴影——先定一个有立场的视觉方向再落地。

本次方向：**Telemetry Console（遥测仪表台）**

- 石墨黑底 `#05080c` + 极淡的冷灰工程网格（44px 方格，仅顶部可见）+ 一条顶部冰蓝细线
- 唯一强调色是冰蓝 `#7cc4ff`（选中、活跃、图表主色）；绿色 `#6fe39a` 只留给「正常/健康/通过」状态；琥珀 `#ffb45c` = 警告，红 `#ff6470` = 严重
- 直角、1px 细线：KPI 是 1px 间距的六格「仪表带」，不是六张圆角卡；卡片角上有 9px 的小角标
- 字体：`Bahnschrift`（数字/标题，DIN 系）+ `Cascadia Mono`（标签、数据、图表轴）；
  中文回落到 `Microsoft YaHei UI`
- 数据系列色重定：蓝 `#6ab8ff` 请求、珊瑚红 `#ff6470` 错误、紫 `#b8a1ff` P95、
  琥珀 `#ffb45c` 重传、青 `#52d6e0` 零窗口（健康服务的走势线也用蓝，不用绿）
- 动效只保留两处：页面载入一次 0.28s 淡入、实时指示点按 2.2s 呼吸；
  `prefers-reduced-motion` 下全部关闭
- 手动刷新：右上角 **↻** 按钮，点击立即请求；请求期间按钮旋转并显示「刷新中…」，
  完成后重置 30s 倒计时（CDP 验证：`刷新中…` → `29s 后刷新`，footer 时间更新）

截图见 `preview.png`。

## 按业务系统筛选（cloud · v7.1.9）

cloud 环境的头部多了一个「业务」下拉框（demo 6.6.9 没有该接口，下拉框自动隐藏）。

- **列表来源**：`GET /api/deepflow-server/v1/biz-systems`（就是
  `/universal-map/biz-system/system` 页面用的接口）→ 9 个业务系统；页面上的 `/api/biz-systems?env=…`
  是本地服务端的代理，接口不存在时返回 `supported:false`，前端直接隐藏下拉框。只列出**有成员业务服务**的业务系统（按 biz-services 的 SYSTEM_ID 实际计数：当前 9 个里过滤掉 0 个服务的手机银行 / test / 电商系统，剩 6 个），避免选了没有数据的业务。
- **映射方式**：业务系统本身不是 `flow_metrics` 的标签（试过 `biz_system` 字段，querier 报
  Unknown identifier）。实际做法是：
  1. `GET /api/deepflow-server/v1/biz-services` 拿到全部 72 条「业务服务」；
  2. 用 `SYSTEM_ID == 业务系统.ID` 取该系统的成员服务，收集它们的 `NAME` 和 `RESOURCES_NAMES`
     （如支付系统 → `超网交易入口(D61381216)` … 共 10 个）；
  3. 拼成 `WHERE auto_service IN ('…','…')`，应用到所有查询：application 的 Top（主序列、上一周期、
     服务走势、l7 协议）、List（服务表）以及 network 表（网络吞吐/重传也能按 auto_service 过滤）。
- **页面行为**：默认「全部业务」（等价于原来看法）；选某个业务后，所有面板（KPI、曲线、异常事件、
  服务表、协议、网络质量）都只统计该业务的 `auto_service`；页头显示「业务：支付系统」。
  切环境会重置为「全部业务」；demo 环境下下拉框隐藏。
- **验证**：cloud → 支付系统（10 个服务）→ 请求量从 47K/min 变为 841/min，服务表列出 10 个
  `支付…/超网…/大小额…` 服务，协议只剩 HTTP 与 WebSphereMQ，网络吞吐变为 33 KB/s；
  选回「全部业务」恢复 47K/min。
- 该映射依赖「业务服务名/资源名 == auto_service 名」；若某条业务服务定义的名字与流量里的
  auto_service 对不上，该服务不会被统计到（可在页面上直接看出成员表是否齐全）。


左上角使用 DeepFlow 官方 logo（`static/deepflow-logo.svg`，取自 demo `/help/assets/img/logo.c08f7b6f.svg`）；服务端静态文件补了 `.svg → image/svg+xml` 的 MIME，否则浏览器把 SVG 当二进制而显示裂图。


## 异常时段高亮

异常事件（`issues` 里的 start/end，毫秒）会按指标映射回对应的曲线，在其时间区间上画半透明竖向阴影带 + 顶部 2px 色线：
错误率 / 请求量 → 请求量与错误率图，P95 → 时延图，TCP 重传率 → 网络质量图；严重=红、警告=琥珀、提示=蓝。
阴影范围比事件本身略宽：t0 = start − 0.5×interval，t1 = end + 1.5×interval（即前后各多出半个桶，1 小时图约 ±30 秒，覆盖完整桶又留有余量）。鼠标悬停在阴影内时，tooltip 会多出「▌异常：错误率异常升高」这样的行。
没有单独曲线的指标（超时）仍只出现在异常事件列表/KPI 中。三个图的 hint 都写着「阴影为异常事件时段」。


## 时间范围与对比

- 顶部「当前时间」：本地时间 `YYYY-MM-DD HH:mm:ss`，每秒刷新。
- 预设：15 分钟 / 1 小时 / 6 小时（原逻辑不变）。
- **自定义范围**：时间条右侧两个 `datetime-local` 输入框（开始 / 结束）+ 应用 / 清除。
  校验：必填、开始 < 结束、跨度 ≤ 7 天；跨度 ≤ 2 小时用 60s 桶，否则用 300s 桶。
  接口：`/api/overview?start=<unix 秒>&end=<unix 秒>`（分钟数由跨度自动推导；毫秒时间戳也兼容）。
  清除会回到 1 小时默认范围。
- **一键对比**：三个按钮 不对比 / 前一天 / 上周同一天。
  - `cmp=day` → 窗口整体后移 24h；`cmp=week` → 后移 7×24h（周一对比上周一，周二对比上周二）。
  - 后端对平移窗口再查一次 Top，把 requests / error_ratio / p95 / retrans 四组序列的
    **时间戳平移回当前窗口** 后放进 `compare.series`，前端以同色虚线叠加；图例增加「虚线·对比(昨天)」。
  - 对比序列**不参与异常检测**：issues 的检测只用当前窗口的序列（实测开/关 cmp 的 issues 列表完全一致）。
  - cloud 环境流量数据只保留约 2 天（实测 2 天前有数据、3 天前没有）→ 点「上周同一天」时页面会提示
    「对比（上周同一天）无数据（可能超出该环境的数据保留期）」，不会报错。
- 时钟/自定义/对比的 CDP 测试在 `cdp_time_test.mjs`：时钟每秒变化、切对比图例出现「虚线·对比(昨天)」、
  自定义范围后 envLine 与 KPI 更新、清除后回到 1 小时。


## 布局调整（头部）

- **右上角时钟**：`当前时间 2026-12-20 19:15:44 周日`（本地时间 + 星期几），每秒刷新，位于 header-right 最右端。
- **对比 / 自定义范围** 已从独立的时间条挪到「异常/问题 通知栏」同一行右侧（`status-row` → `summary-strip` + `status-actions`，右对齐）；
  窗口窄时自动换行。
- 为了让头部放得下，envLine 只显示 `环境名 · 范围 · 业务`（不再是 `环境名 · base URL · 范围`，base URL 可在环境管理里看）。
- **字号整体放大**：body 13→14、KPI 值 31→34px、KPI 标签 10→11px、卡片标题 12.5→14px、提示 10→11px、
  表格 12→13px、坐标轴 10→11px、健康分 18→20px、摘要 12.5→13.5px 等。


## 时间范围按钮与刷新（也挪到下面）

- 15 分钟 / 1 小时 / 6 小时的 `#rangeBtns` 和刷新倒计时/刷新按钮 `#refreshBtn` 从 header 挪进 `status-actions`，
  和「异常事件通知条」同一行、靠右；顺序：15分钟/1小时/6小时 → 刷新倒计时/↻ → 对比 → 自定义范围。
- header 只剩：logo/title、环境、业务、⚙、健康分、时钟——不再有控件挤在右上。
- 所有旧 id 未变，事件监听/倒计时/刷新逻辑照常（CDP 测试通过，exceptions 0）。


- **倒计时文字固定宽度**：`#refreshText { display:inline-block; width:68px; font-variant-numeric:tabular-nums }`，
  `30s 后刷新` / `9s 后刷新` / `刷新中…` 切换时宽度不变，左侧按钮不再跟着抖动；用 `cdp_refreshwidth_test.mjs` 验证了四种文案下 `rangeBtns.x` 恒为 508、无溢出。


### 绝对量级下限（避免低流量噪声）

低流量业务里 1ms→8ms 的 P95、280→53/min 的请求波动，相对倍数很大但绝对值根本不算问题。
所以相对阈值之外还要求绝对量级：

| 指标 | 相对条件 | 绝对条件 |
|---|---|---|
| 错误率 | > 中位数×1.5 且 z>3.5 | 比基线高 ≥ 0.5 个百分点 |
| P95 | > 中位数×1.6 | 峰值 ≥ 100 ms 且比基线高 ≥ 50 ms |
| 请求量 | <0.5× 或 >1.6× | 中位数（基线）≥ 1000/min 才判断 |
| 超时 | > 中位数×2.2 | 峰值 ≥ 10/min 且比基线高 ≥ 10/min |
| 重传率 | > 中位数×1.8 | 峰值 > 0.5% |

这些常量在 `server.py` 顶部（`MIN_REQ_BASELINE / MIN_P95_MS / MIN_P95_DELTA_MS / MIN_ERR_DELTA_PP / MIN_TIMEOUT_PEAK / MIN_TIMEOUT_DELTA`）。
错误率图上的红圈也加了 `peak - 中位数 ≥ 0.5pp` 的绝对条件。

实测（cloud）：`test-111`（265/min，基线 P95 1ms）原本 22 条噪声事件 → 现在 **0 条、健康分 100**；
但真正的异常仍在：`支付系统` P95 峰值 107s、`系统默认` 错误率 3.24%、`cloud 全局` 5 条事件、`demo` 21 条事件。
「中位基线」在该窗口的典型水平，不是容差上限，也不代表最大值。


## 可配置阈值 + 布局（系统设置）

- **系统设置**：右上角「系统设置」按钮打开弹窗（原「环境管理」），上半部分是「异常阈值设置」，
  下半部分还是环境管理。
- 14 个阈值都可在页面改，保存到 `settings.json`（`GET /api/settings` 返回 thresholds + defaults，
  `POST /api/settings {"thresholds": {...}}` 保存并立刻生效；值必须是非负数字，比例/倍数 > 0）。

  | 分组 | 字段 |
  |---|---|
  | 错误率 | `err_ratio`(1.5) `err_z`(3.5) `err_delta_pp`(0.5) |
  | P95 | `p95_ratio`(1.6) `p95_min_ms`(100) `p95_delta_ms`(50) |
  | 请求量 | `req_min_base`(1000) `req_low`(0.5) `req_high`(1.6) |
  | 超时 | `tout_ratio`(2.2) `tout_min`(10) `tout_delta`(10) |
  | 重传率 | `retr_ratio`(1.8) `retr_min_pct`(0.5) |

  点「恢复默认」会把输入框填回默认值并保存。`build_report` 每次读取当前阈值；错误率图上的
  红圈也改用报告里返回的 `thresholds`。验证：把 `p95_min_ms` 改成 9999 后 `test-111` 立刻
  从 0 条变 15 条 P95 事件，恢复默认后又回到 0 条。
- **布局**：header 改成三栏 grid（1fr auto 1fr）——左边 logo+标题；**中间健康度 + 时钟**
  （`.header-center`，实测中心点 792 = 窗口中心 792）；最右是环境下拉、业务下拉、「系统设置」。
- `cdp_settings_test.mjs` 验证：居中位置、系统设置弹窗 14 个阈值输入框、改值保存、
  恢复默认，`exceptions 0`。


## 未选业务按业务分组、选业务后按服务分组

- 云环境（v7）未选择业务时，服务健康表变成「**业务健康 Top**」：按业务系统聚合，行 = `未归属业务 / 系统默认 / 支付系统 / test-111 / …`，名称旁显示成员服务数；
  错误率、时延按请求量加权，超时求和，走势 = 成员服务走势逐点求和。
- 选择某个业务后，表头变回「**服务健康 Top**」，行 = 该业务下的服务（现有行为）。
- 聚合依赖 biz-services 的 NAME / RESOURCES_NAMES 映射到 auto_service；对不上的归「未归属业务」。
  列表查询扩到全量 300 行（cloud 约 248 个服务），走势查询 Top 150，避免小业务漏算（支付系统现在 10 个成员全在内）。
- 服务级异常标题会带上所属业务，如「服务 kafka（未归属业务）错误率 52%」，返回字段增加了 `business` / `service`。
- demo 6.6.9 没有业务系统接口 → 自动保持原来的按服务分组（`group_mode: "service"`）。
- 验证：cloud 无业务时 `group_mode=business`、7 行、支付系统 10 个成员；选支付系统后 `group_mode=service`、10 行；demo `group_mode=service`、12 行；CDP 切业务后表头/列名/行都正确，exceptions 0。


## 异常事件按业务归属（未选业务时）

- 之前在「全部业务」下的异常事件是基于全局汇总序列检测的，看不出是哪个业务；现在改为**按业务逐条检测**：
  - 未选业务且是 v7（有 biz-services 映射）→ 对每个业务组（含「未归属业务」）单独拉取
    `request / error_ratio / p95 / timeout / retrans` 序列（`WHERE auto_service IN (...)`，
    ThreadPoolExecutor 8 并发），用同一套阈值分别检测，每条事件带 `business` 字段；
  - 选了业务 → 仍检测该业务过滤后的序列（事件 business = 该业务名）；
  - demo 6.6.9（无业务映射）→ 保持全局检测。
- 前端「异常事件」标题前显示业务标签（`.biz-tag`，如 `系统默认` `未归属业务` `支付系统`），
  顶部摘要的前 3 条也带上 `业务·` 前缀；服务级异常标题已含 `（业务）`，不重复显示。
- 健康分计分键改为 `business|metric`，不同业务的同类异常分别计分（只对同一业务的同一指标取最重）。
- 实测（cloud 全部业务，1 小时）：11 条事件分别为 系统默认 5 / 未归属业务 3 / 支付系统 2 / 个人测试 1；
  整次 `/api/overview` 3.3s（原来 2.8s）。选支付系统 1.3s、2 条；demo 1.6s、22 条无业务标签。
- `cdp_test.mjs` 回归 `exceptions 0`。


- 阴影带悬停标签也带上业务名：`▌异常：系统默认 · 错误率异常升高`（此前只显示标题，多个业务同时异常时看起来像重复 bug）。


## 主题切换：深色 / 浅色 / 自适应

- 「页面颜色」已挪到「系统设置」弹窗里（头部不再有主题下拉框）：单选 自动（默认，跟随系统 `prefers-color-scheme`）/ 浅色 / 深色，点「保存颜色」才生效并存 `localStorage.df_theme`；重新打开弹窗时选中项回显当前已保存的选择。
- `<head>` 里有一段内联脚本在样式加载前先把 `data-theme` 写到 `<html>` 上，避免首屏闪一下错的颜色。
- 全部颜色走 CSS 变量：`html[data-theme="light"]` 覆盖 `--bg/--panel/--text/--accent/--line/...`，并加了
  `--on-accent / --grid-bg / --soft-fill / --accent-soft / --bar-bg / --input-bg / --shadow / --modal-mask ...` 等特殊色；
  `color-scheme` 也随主题切换（select / datetime-local 的弹层跟着变浅）。
- 图表颜色也在 JS 里做了一套 `PALETTES.dark / PALETTES.light`（request / error / p95 / retrans / zero / 轴 / tooltip / 阈值线 / 异常阴影 / 协议色板），
  `applyTheme()` 切换后会用 `state.data` 重新渲染所有面板；窗口 `matchMedia` 变化时若当前是「自动」会跟着系统实时切换。
- 浅色配色：底 `#f2f5f9`、面板 `#fff`、正文 `#142030`、蓝 `#0a63c9`、绿 `#15803d`、红 `#c62828`；
  浅色主题下 DeepFlow logo 用 `deepflow-logo-light.svg`（字标由白改深色 `#142030`，否则在白底上看不见）。
- CDP 测试 `cdp_theme_test.mjs`：dark→light→dark→auto 无异常；模拟系统浅色 + 自动 → data-theme=light、logo-light 显示；
  刷新后保留选择；`exceptions 0`。浅色效果见 `preview-light.png`。


## 健康 Top 表：指标内嵌迷你走势（KPI 卡风格）

- 「业务健康 Top / 服务健康 Top」去掉了单独的「请求走势」列；四个指标列（请求/分、错误率、时延、超时）
  每格都变成「数值大字 + 下方近 30 分钟迷你走势」，颜色跟主图一致（请求蓝、错误率红、时延紫、超时琥珀）。
- 后端 `svc_series_rows` 的 Top 查询从 1 个指标扩成 4 个：`Sum(request)→s_req / Avg(error_ratio)→s_err /
  Avg(rrt)→s_rrt / Sum(timeout)→s_tout`（仍按 auto_service 分组、top 150）；用主序列最后 30 个 toi 对齐，
  每行返回 `spark / spark_err / spark_rrt / spark_tout` 四个数组。
- 按业务聚合时的走势：请求量、超时逐点求和；错误率、时延按当点请求量加权平均。
- sparkline 修正：当 P95 为 0 时（多数点为 0 的稀疏指标）原先 capV=0 会把尖峰抹平，现在 capV 为 0 时退回用最大值。
- 验证：cloud 全部业务 7 行、选支付系统 10 行、demo 12 行，每行四个 spark 都各 30 点；
  layout 见 `preview.png`（深色），CDP 回归 `exceptions 0`。


> 已回退指标内嵌走势（2026-12-21）：该版看上去更乱、反而看不出异常，现恢复上一版——四个数值列 + 单独一列「请求走势」；
> 后端 `svc_series_rows` 也回到只查 `Sum(request)`，业务聚合的 spark 仍是请求量逐点求和。


## 从业务异常追踪到服务异常（选中业务 → 按服务检测）

- 之前选中业务时只检测「该业务的汇总序列」，事件只有业务级；现在改为**按该业务下的每个服务逐一检测**：
  用 `svc_series_rows`（application Top 按 auto_service 分组、4 指标：req/err/rrt/tout）拿到各服务序列，
  再抓一次 network 表按 auto_service 的 `retrans_ratio` 序列，对每个服务调用同一套 `detect()`；
  事件同时带 `business` + `service` 字段。
- 「全部业务」不变：按业务系统检测（事件带 `business`，无 `service`）。
- 前端标签随视图切换：`issueGroup(i) = i.service || i.business` —— 全业务视图显示业务标签，
  选中业务后显示服务标签；曲线异常阴影带的 hover tooltip 也用同样规则（`业务/服务 · 事件标题`）；
  顶部摘要的前 3 条同样带该前缀。
- 全业务视图下点击异常事件的**业务标签**可直接下钻：把业务下拉框切到该业务并重新加载（如 `系统默认` → 50 个服务）。
- 实测（cloud）：选 `支付系统` 只剩 2 条 P95 事件，分别归属于 `大小额通道前置服务(D71471223)`、`超网接入前置(D71471233)`；
  选 `系统默认` 得到 14 条按服务归属的事件；`demo` 仍全局检测（2 条带 service 的是服务级 error_ratio 快照事件）。


## 选中业务后的阴影带对齐 + 服务下钻（2026-12-21）

- 问题：选中业务后曲线是「业务汇总」（`WHERE auto_service IN (...)`），但事件是「按服务」检测的，
  单个服务的尖峰不一定出现在汇总曲线上 → 阴影带看起来对不上。
- 修复：选中业务时同时跑**业务汇总级检测**（事件 `service=None`，`business=业务名`），
  曲线上只画汇总级事件的阴影带；服务级事件仍列在「异常事件」里（带服务标签），但不画在汇总图上。
- 新增**服务筛选**：选中业务后头部出现「服务」下拉（`GET /api/overview?...&biz=<id>&service=<服务名>`），
  服务列表来自响应新字段 `service_options`（按请求量排序去重）。
  选某个服务后，服务端把主查询的 WHERE 换成 `auto_service = 'xxx'`（KPI/曲线/对比/协议/检测全部同口径），
  检测直接跑在该服务的主序列上（事件 `service=服务名`），阴影带与曲线完全对齐。
  留空 =「全部服务（汇总）」= 业务汇总视图。
- 点击异常事件的服务标签（`data-svc`）同样进入该服务视图；全业务视图点业务标签 `data-biz` 仍可下钻到业务。
  `envLine` 会显示 `业务：X · 服务：Y`。
- 业务视图里的服务级检测沿用分组 Top 序列（`svc_series`：auto_service 分组的 Sum(request)/Avg(error_ratio)/
  Avg(rrt)/Sum(timeout) + network retrans）。试过改成按服务 `WHERE auto_service=` 逐个查，但同名多实例
  （svc-item/svc-stock 等）会放出 160+ 条边界噪声事件，遂保留分组数据（约 13~15 条服务事件）。
- 顺手修了 `load()` 的竞态：加载中再次切换筛选，原来 `if (state.loading) return` 会把请求丢掉 → 界面停在旧数据；
  现在置 `state.queued`，本次加载结束后补一次。
- 头部挤爆修复：`header` 改 `minmax(0,1fr) auto minmax(0,1fr)`、envLine 单行 ellipsis、下拉最小宽 108px、
  服务下拉 max 150px、系统设置按钮 `white-space: nowrap`。
- 验证（cdp_svc_test.mjs）：业务视图 20~25 条事件（其中 7 条汇总级），hover 阴影带 → `系统默认 · 错误率异常升高`；
  点服务标签 → envLine `…业务：系统默认 · 服务：svc-stock`，事件 15 条，hover → `svc-stock · 请求量骤降`；
  清空服务回去；`exceptions 0`。cdp_biz_test / cdp_test 回归通过。


## 自动刷新设置（系统设置，默认 300s）

- 「系统设置」弹窗新增「自动刷新」区：开启 / 关闭 单选 + 间隔（秒，5–3600 整数）+「保存刷新设置」按钮。
  配置存 `localStorage.df_refresh = {"on": true, "sec": 300, "ver": 2}`；没存过时默认 **开启 + 300 秒**。
- 保存后立即生效：重置倒计时并刷新 `#refreshText`；关闭时显示「自动刷新已关」，`tick()` 不再倒计时/触发 `load()`；
  加载中 `tick()` 跳过（避免倒计时继续跑、加载结束后又被排队触发一次）。打开设置弹窗会回显当前开启状态与秒数。
- 校验：间隔不是 5–3600 的整数时提示「间隔需为 5–3600 秒的整数」且不保存。
- `#refreshText` 宽度 68px → 78px 以容纳「自动刷新已关」；`dashboard.html` 初始文案改为 `300s 后刷新`。
- CDP `cdp_refresh_test.mjs`：默认文案 60s、弹窗 on/60；输入 3 被拒；关闭保存后 9 秒内 0 次 overview 请求；
  开 7s 保存后约 7 秒触发 1 次；刷新页面后回显 on/7；`exceptions 0`。`cdp_test` 回归通过。


### 业务视图异常事件只列服务级（band_issues 分离）

- 选「指定业务 + 全部服务（汇总）」时：`issues` 里只保留服务级事件（`service` 非空）；
  业务汇总级检测结果从 `issues` 移出，放到新字段 `band_issues`，**仅用于给业务汇总曲线画阴影带**。
- 前端 `bandFor`：`(d.issues || []).concat(d.band_issues || [])` 再按视图过滤 ——
  有 `state.service` → 只看该 service 的事件；`state.biz` 且无 service → 只看 `service` 为空（汇总级）；
  全部业务 → 用 `d.issues` 原有业务级事件。
- 因此健康度计数（`health.issues_now/ongoing`）、摘要前 3 条、异常事件列表都只统计服务级；
  hover 阴影带仍是汇总级标签（`系统默认 · 错误率异常升高`），保证与业务汇总曲线对齐。
- 全业务 / demo 的 `band_issues` 为空，行为不变。


## 阈值在曲线图中生效 + 每个阈值项的 ? 说明（2026-12-21）

- 曲线图上的错误率异常标记（红圈）原来用另一套算法：`median(vals[:-1])` 基線、前缀 z 分数、跳过前 6 点与最后一点；
  后端 `episodes()` 用全序列 median/MAD、连续段判定、段峰值 delta 门槛 → 两者可能不一致（改了阈值事件变了、红圈没变）。
  现已与后端同口径：`errBase = median(全部)`，`errMad = mad(全部)`，逐点 ratio+z 命中，连续段峰值满足 err_delta_pp 才标记。
- `lineChart` 新增 `cfg.thresholds`（多条阈值虚线），图上新增：
  - 错误率：`max(errBase×err_ratio, errBase+err_delta_pp)` → 红色虚线「错误率阈值 x%」
  - P95：`max(p95Base×p95_ratio, p95Base+p95_delta_ms×1000, p95_min_ms×1000)` → 紫色虚线「P95 阈值 …」
  - 重传率：`max(retrBase×retr_ratio, retr_min_pct/100)` → 琥珀色虚线「重传阈值 …」
  - 三条基线也改为整段 median（与后端一致）；各图 hint 里写明当前阈值（含请求量 骤降/突增 阈值）。
- 「系统设置」里每个异常阈值设置项 label 后加 `?`（`.th-help`，14 项）：hover / focus 显示气泡说明（data-tip），
  同时带 title 属性兜底；说明文字覆盖每个条件（ratio / z / delta / min / 比例 等）的含义与示例。
- CDP `cdp_help_test.mjs`：14 个 ?、hover 气泡 visible；`cdp_threshold_test.mjs`：err_ratio 2.5→20 后
  hint 「错误率 ≥ 2.0%」→「≥ 16.4%」、issues 10→9、bands 10→9，`exceptions 0`；随后阈值已恢复为 2.5。
