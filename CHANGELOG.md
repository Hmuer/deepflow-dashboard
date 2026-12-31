## 0.413 (2026-12-31 08:12)
- **精简自动定时巡检项：移除 6 个低价值检查，巡检由 34 项调整为 28 项**：按反馈移除截图中的「网络观测」「应用观测」「流量分发」「使用统计数据源」「数据输出（Exporter / 队列）」「eBPF 与内核版本」。
  - **移除范围**：`INSPECTION_CHECK_ITEMS` 由 34 项减为 28 项（系统 9 / web 9 / 监控 10）；`_build_env_inspection` 内部不再生成网络观测 / 应用观测 / 流量分发 License 能力项与 eBPF 内核版本项（内部 28→24 项）；`_run_platform_checks` 不再执行使用统计数据源、数据输出（Exporter / 队列）检查（扩展 6→4 项，保留流量分发策略健康、ClickHouse 容量与保留、开源组件运行状态、Server 队列与查询延迟）；删除对应 2 个平台检查函数与 2 个旧测试；`cap_check` 不再生成独立行。
  - **保留的覆盖**：网络观测 / 应用观测 / 流量分发能力仍参与「授权」检查的 License 能力校验与失败标签；内核版本熔断（8388608）仍包含在「熔断阈值命中」的 `_AGENT_CB_CODES` 中，不会漏报；仅不再单独展示内核版本分布与未上报提醒。
  - **兼容与影响**：新巡检 28 项，摘要计数、健康度、报告、巡检项执行设置（28 行）均随当前清单；历史记录（0.409–0.412 的 34 项、更早 23 项）仍按原记录完整展示，不回溯删除；前端结果页默认全部 / 状态切换 / 紧凑行 / 执行证据折叠无需改动。Demo 环境同步：checkSettings 中已移除项自动忽略（`_inspection_check_settings` 仅遍历当前清单）。
- **文档 / 测试 / 验证**：帮助手册（巡检项清单、扩展说明、0.413 精简说明、报告与设置计数）、`skills/SKILL.md`、首页卡片与 `landing.html` 同步 28 项并移除对应描述；`tests/test_inspection_optimization.py` 更新为 80 项（删除 2 个已移除检查的专项用例，新增「移除项不在当前清单 / 平台任务为 4 项」断言）；全量 595 项测试通过；Demo 主机 Python 3.6.8 同 80 项通过。Demo 实测（0.413）：一次巡检 28 项约 9.4 秒，结果 16 正常 / 7 异常 / 5 提醒 / 0 不适用（无网络观测 / 应用观测 / 流量分发 / 使用统计数据源 / 数据输出 / eBPF 与内核版本行），摘要显示「发现 7 项异常，5 项提醒」、健康度 66 需关注、需处理 12 项；历史 34 项旧记录仍可完整查看（「全部 34」），设置页巡检项 28 行，报告 28 项且脚注同步；执行证据与详情展开正常；600px 无横向溢出；Playwright 无控制台错误。

## 0.412 (2026-12-31 07:26)
- **自动定时巡检结果默认显示全部检查项，并在状态切换区增加可见提示**：此前结果页默认只显示需处理项（`state.insFilter="issues"`），用户打开后看到隐藏的正常项，且不清楚顶部状态数字可点击切换。现调整：① 打开 / 切换记录时默认 `state.insFilter="all"`，明细直接显示全部检查项（34 项；旧记录按当时项数），「全部」高亮；② 在「巡检结论」摘要的状态数字区域增加醒目提示「**点击状态数字切换下方明细 ↓**」，并保留原有「需处理 / 异常 / 提醒 / 无法检查 / 需确认 / 正常 / 不适用」一键筛选；③ 明细工具栏提示同步改为「默认显示全部；点击上方状态数字筛选，点击右侧「详情」展开证据与建议」；④ 无筛选结果空态与重置逻辑保持，点击「查看全部」恢复全部。仅前端筛选默认值与提示文案变化，后端 API、检查口径、历史记录与报告不变。
- **文档 / 测试 / 验证**：帮助手册与 `skills/SKILL.md` 同步默认全部 + 切换提示；`tests/test_inspection_optimization.py` 增至 81 项（新增默认全部 / 提示文案 / 旧默认 issues 逻辑移除断言）；全量 596 项测试通过；Demo 主机 Python 3.6.8 同 81 项通过。Demo 实测（0.412）：打开结果页默认显示全部 34 项（20 正常 / 5 异常 / 8 提醒 / 1 不适用），「全部」高亮，状态数字旁显示「点击状态数字切换下方明细 ↓」提示；点击「需处理」显示 13 项、点击「异常」显示 5 项、点击「全部」恢复 34 项；点击「详情」展开证据与建议，执行证据默认折叠（服务器 2 台通过、本机检查正常）；600px 视口无横向溢出；Playwright 无控制台错误。

## 0.411 (2026-12-31 00:58)
- **自动定时巡检结果页 P0 信息层级改版**：针对“同一组状态数字重复出现、健康度抢占注意力、明细行过长、执行证据与检查结果混在一起”的问题重排结果页；继续使用原生 JS/CSS、无新增依赖，后端 API、检查项与判定口径不变。
  - **单条巡检结论摘要**：顶部原 5 张 KPI 卡合并为一条结论：一句话结论（如「发现 8 项异常，5 项提醒」）、优先处理项（前 3 个异常 / 提醒检查项）、可点击的状态数字（全部 / 需处理 / 异常 / 提醒 / 无法检查 / 需确认 / 正常 / 不适用）；健康度与定时计划收为右侧辅助小卡；巡检次数移入元信息行。
  - **问题优先的紧凑明细**：默认仍只显示需处理项；每行由 4~5 行文字压缩为单行（状态徽标 + 检查项 + 一句话结果 + 检查方式 + 「详情」按钮），完整证据与处理建议点击「详情」展开；分组按最严重程度排序；搜索、状态筛选、分组折叠保持可用。
  - **执行证据下沉折叠**：服务器命令巡检 / 本机检查 / SSH 输出改为明细底部「执行证据」折叠区（`<details id="insServerCard">`），正常通过默认收起；存在失败主机或本机检查异常时自动展开；折叠摘要显示服务器命令与 MySQL 本机检查状态。
  - **文案减法**：移除明细内重复的结论条与重复计数；缩短顶部、明细、执行证据说明文案；原有页面 ID、历史查看 / 导出、立即巡检、巡检设置、报告与筛选逻辑保持不变。
- **文档 / 测试 / 验证**：帮助手册与 `skills/SKILL.md` 同步 0.411 结果页结构；`tests/test_inspection_optimization.py` 增至 80 项（新增摘要条 / 紧凑行 / 执行证据折叠断言）；全量 595 项测试通过；Demo 主机 Python 3.6.8 同 80 项通过。Demo 实测（0.411）：34 项约 8.4 秒；摘要条显示「发现 8 项异常，4 项提醒」与优先处理项，34 项 / 需处理 12 项切换正常；明细默认 12 项紧凑显示、点击「详情」展开证据与建议；执行证据正常时默认折叠（摘要「服务器命令：2 台通过 · 本机检查：正常」）；600px 视口无横向溢出；Playwright 无控制台错误。

## 0.410 (2026-12-31 00:52)
- **版本发布时间精确到分钟**：`CHANGELOG.md` 版本标题由 `YYYY-MM-DD` 扩展为 `YYYY-MM-DD HH:MM`（本地时间）；帮助手册「版本更新说明」每个版本的发布时间与目录页「最新更新」直接显示到分钟（如 `v0.409 2026-12-31 00:31`），说明文案与空状态统一称为「发布时间」。历史条目只有日期时继续只显示日期，不补造时间；0.409 实际打包提交时间为 00:31，已按真实时间回填。
- **测试 / 文档**：`tests/test_help_manual.py` 要求最新 CHANGELOG 条目带 `YYYY-MM-DD HH:MM`，历史条目兼容仅日期与带时间两种格式，新增 `_parse_help_changelog` 两位格式解析用例与「发布时间（本地时间，精确到分钟）」文案断言；`AGENTS.md` / `skills/SKILL.md` / `install_README.md` 同步发版标题格式。

## 0.409 (2026-12-31 00:31)
- **自动定时巡检扩展为 34 项，覆盖整个 DeepFlow 平台运行环境**：在原有 23 项基础上新增 11 项，数据源覆盖平台使用统计、平台运行状态、资源资产清单、流量分发分析、平台容量分析、开源组件监控，并补充主机 / 采集器 / 服务队列等运行环境项。
  - **平台运行状态与主机资源（零新增 TS 查询）**：新增「主机可用内存」（复用 `servers[].host_mem_avail_pct`，≤10% 异常、≤20% 提醒，无同机 agent 数据标无法检查）；「采集器主机资源」（`free_disk_pct` ≤10/20%、`load15_ratio` ≥1.0/0.5、`sys_avail_pct` ≤10/20%）；「采集器监控覆盖」（运行中 `v1/vtaps` 与 `agent_monitor` 按主机名 / IP 匹配，未覆盖或陈旧监控提醒）；「采集器异常状态」（非熔断异常位提醒；熔断 / 内核类仍由既有项覆盖）。
  - **平台使用统计**：新增「使用统计数据源」（`data-sources` 中 `deepflow_admin` 是否可用，缺失标无法检查并提示切换组织 / 环境）；新增「数据输出（Exporter / 队列）」（2 条 `deepflow_admin` 查询，复用 `_build_export_monitor`；无导出上报标不适用，丢弃 / 失败批次 / 队列覆盖 / 上报偏少提醒，队列 pending ≥5000 提醒、≥20000 异常；OTel `drop_count` 语义不误判为批次失败率）。统计类 API 调用 / 活跃用户等用量指标不作为健康判定。
  - **资源资产清单**：新增「资源采集覆盖」（在巡检内额外查询 `v2/vms`、`v2/hosts`、`v2/pods`，复用已有 `v2/pod-nodes` 与 `v1/vtaps`；统计云主机 / KVM 宿主机 / Pod / 容器节点覆盖率、运行 / 失联 / 禁用 / 未注册 / 未部署；已部署采集器失联 / 禁用 / 未注册、Pod 覆盖率 <80%、某类零覆盖判提醒；资源接口失败标无法检查；无资源标不适用；未部署不等于故障）。仅 `include_checks=True` 的巡检路径查询上述 3 个接口，不影响平台运行状态页。
  - **流量分发分析**：新增「流量分发策略健康」（调用 `build_npb_overview` 复用总览口径；启用策略配置无效 / 分发点缺失判异常；流量掉 0、持续无流量、未知策略流量、有匹配流量但无活跃采集器 / 分发发送为 0 判提醒；无策略不适用；查询失败无法检查；不做逐策略 `build_npb_check`，深度诊断引导到流量分发分析页）。
  - **平台容量分析**：新增「ClickHouse 容量与保留」（只读 `_opt_ck_view` 最近快照，不执行 `clickhouse-client` / 不触发采集；磁盘 ≥80% 提醒、≥90% 异常；预计用满 <30 天提醒、<7 天异常；TTL 到期未清理 / 早于保留期 / 无 TTL ≥1GiB / 节点部分失败 / 配置变更 / 快照超过 24h 未更新提醒；未配置不适用；未采集或采集失败无法检查）；新增「Server 队列与查询延迟」（`deepflow_server_ingester_queue` / `deepflow_server_queue` pending 与 overwritten、`deepflow_server_querier_querier_count` 查询 / API 延迟，纳秒换算毫秒；队列 overwritten 异常，pending ≥5000 提醒 / ≥20000 异常，查询均值 ≥1000/3000ms、最大 ≥5000/15000ms 提醒 / 异常，阈值与平台容量分析 Server 口径一致）。MySQL 容量 / 连接 / 复制延迟由「开源组件运行状态」复用组件监控结果覆盖；完整 MySQL 库表排行仍按需在平台容量分析页执行。
  - **开源组件监控**：新增「开源组件运行状态」（只读 `_cm_view(..., refresh=False)` 的最近采集结果与组件依赖识别，不执行 SSH / kubectl / 采集命令；Pod 或内部指标异常 / 提醒对应异常 / 提醒；采集命令失败标无法检查，不把命令失败当组件异常；已发现未采集标需人工确认；无组件不适用；明细仅显示组件名 / 状态 / 摘要，不回显配置、命令或原始输出）。
  - **执行与展示**：新增 `_run_platform_checks`，在巡检主查询结束后与 SSH / kube 并行执行，扩展项按项捕获异常并隔离为无法检查；检查结果统一按 `INSPECTION_CHECK_ITEMS` 排序，设置页与明细顺序一致；全部检查项不适用时结论不再误报「运行正常」；旧巡检记录仍保留当时的 23 项。
- **文档 / 测试 / 验证**：帮助手册、首页、产品介绍页、报告脚注与 `skills/SKILL.md` 同步 34 项及新增规则；`tests/test_inspection_optimization.py` 增至 79 项（新增主机内存 / 采集器主机资源 / 监控覆盖 / 异常位 / 资源覆盖 / 使用统计数据源 / 数据输出 / 流量分发策略 / ClickHouse / 开源组件 / Server 队列 / 平台检查隔离与排序断言）；全量 593 项测试通过；Demo 主机 Python 3.6.8 同 79 项通过。Demo 实测（2026-12-31，0.409）：34 项检查约 9.6 秒；主机可用内存 ok（最低 33.7%）、采集器主机资源 warn（load15/核 0.8）、资源采集覆盖 warn（云主机 10/107、失联 2；Pod 168/187=89.8%；容器节点 8/23）、流量分发策略健康 bad（2 条启用策略无效 + 持续无流量 / 未知流量提醒）、使用统计数据源 ok、数据输出 na（未配置导出）、ClickHouse 容量与保留 warn（47 表早于保留期、1 表无 TTL，磁盘 78.5%）、开源组件 ok（5 项正常）、采集器监控覆盖 ok（8 个运行中均匹配）、采集器异常状态 warn（策略数过多）、Server 队列与查询延迟 bad（overwritten 3；查询平均 41ms / 最大 1680ms）；服务器命令 2 台通过、kube 正常；合计 20 正常 / 5 提醒 / 8 异常 / 1 不适用。

## 0.408 (2026-12-31)
- **功能首页 02 运营观测 / 03 运维工具的顺序调整**：按用户指定顺序重排首页两排卡片与功能页标题下拉（`feature-nav.js`）。运营观测：流量分发分析 → 资源资产清单 → 平台容量分析 → 平台使用统计 → 平台运行状态 → 开源组件监控 → 自动定时巡检；运维工具：分发策略导入导出 → 云资源录入 → 云平台密钥解密 → 采集器安装 → 采集器批量升级 → 版本变更比对。功能数量仍为运营观测 7 项、运维工具 6 项；帮助手册的首页卡片清单与功能切换清单同步为新顺序，并新增静态测试锁定两排卡片与下拉菜单顺序。
- **功能改名**：容量分析 → **平台容量分析**（`/ops-storage.html` 标题、面包屑标题、页脚、首页卡片、功能菜单、帮助手册章节与 landing 卡片；页面内部 Server / ClickHouse / MySQL 三类子模式名称保持不变）；平台运营分析 → **平台使用统计**（`/operations.html` 标题、页脚、报表弹窗、报表邮件与 HTML/PNG 报表标题）；系统状态巡检 → **自动定时巡检**（`/inspection.html` 标题、页脚、巡检报告标题、首页卡片、功能菜单、帮助手册与组件监控 / 连接管理中的引用文案）。帮助手册、`skills/SKILL.md`、README、页面内交叉引用同步；旧功能名在历史 CHANGELOG 条目中保留。
- **验证**：`python3 -m unittest discover -s tests -p "test_*.py"` 全量 578 项通过（含新增 `test_home_and_nav_follow_configured_feature_order`）。首页两排卡片的 `<h4>` 顺序、`feature-nav.js` 两组 `FEATURES` 顺序、帮助手册两处清单顺序均已用测试锁定。

## 0.407 (2026-12-31)
- **Excel 模板取消预填：流量标签不再整列显示 0**：用户反馈打开模板看到「流量标签」整列都是 0。原先后端在六个类型 Sheet 第 2–101 行预填 `流量标签=0`；现取消全部预填，类型 Sheet 只保留表头与数据验证（行 2–500），第 2 行起为空；`流量标签` 留空时导入按默认 0 处理。`说明` Sheet 改为「从第 2 行开始填写；流量标签留空=0」，同步移除页面、帮助手册、SKILL 中「前 100 行预填 流量标签=0」表述。其余 0.406 契约不变（9 个 Sheet、无对端列/无高级设置、旧 0.404 模板拒绝、Excel 基础字段导出、CSV 38 列完整兼容）。
- **分发策略导入导出页面大幅精简文案**：用户反馈页面文字太多看不过来。`ops-npb.html` / `ops-tools.html` 的 NPB 区改为短说明：顶部仅 1–2 行总述，导入/导出两张卡各保留 1 句短描述 + 2–3 行短提示；移除页面上大段 38 列字段逐项说明、旧版 42 列 / 0.399 / 旧四列对照和详细填写步骤（完整说明保留在帮助手册与模板内「说明」Sheet）。页面仍保留关键信息与操作：Excel 简表（9 个 Sheet、基础字段、不支持对端过滤/高级设置）、CSV 完整字段、旧版 0.404 模板上传会被拒绝并请重新下载、模板内「说明」Sheet、Excel/CSV 模板与导出按钮、当前策略数、演练与同名跳过提示。首页 / 产品介绍页 NPB 卡片与帮助手册同步精简/去除预填表述。
- **文档 / 测试 / 验证**：页面（ops-npb / ops-tools）、帮助手册、首页 / 介绍页、`skills/SKILL.md`（0.407）同步；NPB pane 可见文字从约 2500 字 / 60+ 行压到约 520~540 字 / 19~20 行（约 -78%），卡片高度 500px → 241px；`说明` Sheet 改为“从第 2 行填写、流量标签留空=0”。更新 `tests/test_npb_xlsx.py`（23 项）与 `tests/test_npb_xlsx_human.py`（24 项，含无预填、数据验证覆盖 500 行、页面文字/行数上限、极简文案关键词、导出丢弃对端/高级、旧模板拒绝、安全限制、路由、CSV 兼容）；全量 **577 项** unittest 通过；Python 3.6.8 容器 NPB **117 项**通过（全量仅既有 `test_online_install` 测试代码使用 3.7+ `ThreadingHTTPServer` 的无关兼容问题）；`node --check static/ops-tools.js` 通过。openpyxl 独立验证：类型 Sheet `max_row=1` 无预填、DV 覆盖 2~500；openpyxl 写行（VNI 留空）导入 VNI=0、默认值生效，公式被拒。Demo 只读：env 模板 24,273 bytes（9 Sheet、隐藏候选项 719 值仅 9 类源资源）；基础字段导出 25,659 bytes、10 条策略解析 10/10、resolve 10/10，默认值生效、无 DST；CSV 完整导出仍 38 列、resolve 9/10（唯一失败 `ID:1773`）。线上 HTTP 验证：版本 0.407、模板 / 导出 / 演练导入 / 旧高级设置工作簿拒绝与安装包 SHA 均正常。重建 Linux / Windows 0.407 包并重启；未在真实 Windows Excel / WPS 打开验证，Windows 仅构建、未实机 smoke。

## 0.406 (2026-12-30)
- **简化分发策略 Excel 模板：批量创建不支持对端过滤、删除高级设置**：按用户反馈把 0.404 的 Excel 工作簿收敛为“简单批量创建”：
  - **不再支持对端过滤**：删除类型 Sheet 的 `对端类型`、`对端资源`、`对端端口` 列与 xlsx 对端解析；Excel 创建的策略对端为「不限制」。需要设置对端过滤、对端端口等，请使用 CSV 宽表导入或创建后在 DeepFlow 页面修改。
  - **删除 `高级设置` Sheet**：流量方向、流量处理、状态、采集器类型/采集器/采集器组、Payload截断、网络位置、团队ID、业务ID 均不再出现在 Excel 模板；导入时使用默认值：对端不限制、流量方向=双方向、流量处理=分发、状态=启用、采集器=全部、网络位置=云网络、团队ID=1、业务ID=1、Payload=完整。需要这些字段请使用 CSV 宽表导入或创建后在 DeepFlow 页面调整。
  - **工作簿结构**：9 个 Sheet：`说明`、`工作负载`、`云主机`、`IP地址`、`子网`、`容器服务`、`容器POD`、`示例`、隐藏 `候选项`。类型 Sheet 表头固定：工作负载 `策略名称,容器集群,命名空间,工作负载,协议,端口,分发点,流量标签`；云主机 `策略名称,VPC,云主机,协议,端口,分发点,流量标签`；IP地址 `策略名称,IP,协议,端口,分发点,流量标签`；子网 `策略名称,VPC,子网,协议,端口,分发点,流量标签`；容器服务 `策略名称,容器集群,命名空间,容器服务,协议,端口,分发点,流量标签`；容器POD `策略名称,容器集群,命名空间,Pod,协议,端口,分发点,流量标签`。
  - **预填与下拉**：类型 Sheet 前 100 行只预填 `流量标签=0`；数据验证覆盖前 500 行；下拉保留当前环境源资源（容器集群、命名空间、工作负载、VPC、云主机、子网、容器服务、Pod）、分发点与协议（固定枚举；静态模板无环境时仅协议下拉 + 手填）；隐藏 `候选项` 仅这些列表。`说明`/`示例` 重写，默认值与限制写清。
  - **旧 0.404 模板拒绝**：上传含对端列或 `高级设置` Sheet 的旧工作簿时，报错分别包含「对端」「高级设置」，提示重新下载简化模板（或改用 CSV 设置对端/高级项），不会静默丢弃用户填写。
  - **Excel 导出改为「基础字段」**：保留 `导出 Excel（基础字段）`（`GET /api/ops-tools/npb/export?env=<env>&format=xlsx`），仅导出策略名称、采集点资源、协议、端口、分发点、流量标签；不含对端与高级设置；工作簿 `说明` 与页面/帮助明确提示“仅基础字段，完整导出请用 CSV”。CSV 导出仍为完整 38 列。
  - **CSV 完整保留**：CSV 38 列宽表模板/导入/导出（含对端、方向、处理、状态、采集器、Payload、网络位置、团队/业务ID）、旧 42 列、旧四列规则、旧列名兼容均不变；页面/帮助/SKILL 清楚区分 Excel 简表与 CSV 完整字段。
  - **文档 / 测试 / 验证**：页面（ops-npb / ops-tools）、帮助手册、首页 / 介绍页、`skills/SKILL.md`（0.406）同步；`tests/test_npb_xlsx.py` 重写为 23 项（模板/导入/基础字段导出/旧模板拒绝/worker/路由/CSV 兼容），`tests/test_npb_xlsx_human.py` 重写为 24 项独立黑盒验收（含旧 0.404 对端列与高级设置 Sheet 拒绝、公式/宏/DTD/zip-slip/超限、导出丢弃对端与高级字段、路由、页面/JS/help 静态断言、CSV 38 列与旧格式）；全量 **577 项** unittest 通过；Python 3.6.8 容器内 NPB **117 项**通过（全量中仅既有 `test_online_install` 使用 3.7+ `ThreadingHTTPServer` 的无关失败与 ClickHouse 容器 UTC 日期用例）；`node --check static/ops-tools.js` 通过。Linux 用 openpyxl 3.1.5 独立打开静态 / env 模板与基础字段导出，校验 9 Sheet、无高级设置、候选项隐藏、表头、仅 VNI=0 预填、下拉，并验证 openpyxl 编辑模板保存后导入、公式单元格被拒绝；Demo 只读验证：env 模板 9 Sheet、隐藏候选项 719 值（无采集器 / 网络位置）；基础字段导出 10 条，解析 10/10、按 Demo 资源 resolve 10/10（已丢弃采集器 `ID:1773` 与对端 / 高级字段）；CSV 完整导出仍 10 条、解析 9/10（唯一失败为 `ID:1773`），CSV 模板仍 38 列。未在真实 Windows Excel / WPS 打开验证；Windows 0.406 仅重建安装包、未在 Windows 实机跑 smoke。

## 0.405 (2026-12-30)
- **修正巡检页时间范围语义：顶部时间范围只用于查看，立即巡检改用巡检数据窗口**：用户反馈顶部「最近 7 天」应是查看巡检结果用，而巡检设置里的「巡检数据窗口」（Demo 为 1 小时）才是巡检窗口。此前代码把顶部时间范围直接作为「立即巡检」的 `minutes`（默认 10080），导致手动立即巡检实际跑 7 天窗口；设置里的 1 小时只作用于定时巡检。现改为：①「立即巡检」与定时巡检统一使用 `settings.inspection.window_minutes`（巡检设置 → 定时巡检 → 巡检数据窗口，标签改为「巡检数据窗口（定时 / 立即巡检共用）」）；② 顶部时间范围只按巡检生成时间（`generated_at`）筛选查看巡检历史与当前展示记录（默认最近 7 天，快捷范围与自定义范围均只影响查看；切范围后自动选范围内最新记录，范围内无记录时结果区 / 历史表显示空态和调整提示）；③ 历史表显示「共 N 条 · 范围内 M 条」，KPI 巡检次数仍显示历史总数并补充范围内条数与最近时间；④ 立即巡检若生成的新记录不在当前查看范围（如自定义了过去时间），自动切回最近 7 天显示新记录；运行提示显示实际数据窗口。后端 `/api/env-inspection/run` 仍接受显式 `minutes / start / end` 以兼容脚本调用，页面立即巡检不再传顶部范围或自定义时间。
- **文档 / 测试 / 验证**：巡检页按钮 / 时间选择器提示、设置说明、帮助手册「系统状态巡检」与 `skills/SKILL.md` 同步；`tests/test_inspection_optimization.py` 增至 64 项（新增立即巡检取 `window_minutes`、顶部范围只筛选历史 / 空态 / 自定义范围等断言），`tests/test_p1_static.py` 适配 `selectRun` 新签名；全量 579 项测试通过；Demo 主机 Python 3.6.8 同 64 项通过。Demo 实测：设置窗口 60 分钟时页面「立即巡检」发送 `minutes=60`，新记录数据窗口为 1 小时；顶部最近 7 天 / 1 小时 / 自定义范围筛选历史与无记录空态正常（Playwright 实测）。

## 0.404 (2026-12-30)
- **分发策略新增 Excel 工作簿（方案 B）：一个 .xlsx 按资源类型分 Sheet**：用户反馈旧格式按类型拆 CSV / 脚本太麻烦、每类又要重复填类型字段。现新增 `.xlsx` 模板与直接上传导入：工作簿含 `说明`、六个采集点类型 Sheet（`工作负载`、`云主机`、`IP地址`、`子网`、`容器服务`、`容器POD`）、`高级设置`、`示例` 与隐藏 `候选项`。类型 Sheet 名本身隐含采集点类型，不再填类型 / 子类型列；只保留该类型核心列：`策略名称` + 对应资源列（工作负载：容器集群、命名空间、工作负载；云主机：VPC、云主机；IP地址：IP；子网：VPC、子网；容器服务：容器集群、命名空间、容器服务；容器POD：容器集群、命名空间、Pod）+ `对端类型`、`对端资源`、`协议`、`端口`、`对端端口`、`分发点`、`流量标签`。`对端类型` 下拉 不限 / 云主机 / IP地址 / 子网 / 工作负载 / 容器服务 / 容器POD；`对端资源` 手填 IP 列表或带括号上下文的资源（如 `web (集群=prod / 命名空间=default)`、`vm1 (VPC=vpc1 / 可用区=az1)`，多个用 `;`），留空或 `不限` = 不限制对端。
- **高级设置 Sheet 与默认值**：流量方向、流量处理、状态、采集器类型 / 采集器 / 采集器组、Payload截断(字节)、网络位置、团队ID、业务ID 统一放在 `高级设置` Sheet，按策略名称与类型 Sheet 合并；不需要改默认值时不填。类型 Sheet 前 100 行预填 `对端类型=不限、流量标签=0`；高级设置前 100 行预填 `双方向 / 分发 / 启用 / 云网络 / 团队ID=1 / 业务ID=1`（采集器留空或填「全部」=全部；采集器组填名称则按组，采集器类型留空自动推断）。数据验证下拉覆盖前 500 行。
- **当前环境下拉与填写辅助**：Excel 模板按 `env` 生成当前环境候选快照：容器集群、命名空间、工作负载、VPC、云主机、子网、容器服务、Pod、分发点、采集器、采集器组、网络位置；固定枚举（对端类型、协议、流量方向、流量处理、状态、采集器类型）与输入提示、隐藏 `候选项` + 命名区域下拉；资源下拉允许手填；`示例` Sheet 给出 6 类策略与高级设置示例；`说明` 写明必填、默认值、上下文写法与限制。不带 `env` 时生成静态模板（固定枚举 + 手填）。
- **直接上传 .xlsx 导入**：`POST /api/ops-tools/npb/import` 支持 `{env, data_base64, file_name, dry_run, delay_seconds}`；服务端用标准库 `zipfile` + `ElementTree` 读取 `.xlsx`（inlineStr / sharedStrings / 数字 / 公式缓存值、隐藏 Sheet、列别名），拒绝宏（.xlsm / vbaProject.bin）、公式单元格（不按缓存值导入）、DTD/实体、异常路径与超限文件（10MB / 解压 30MB / 部件数 / 行数），`.xls` / `.xlsm` 提示另存 `.xlsx`。每个类型 Sheet 行映射到现有校验管线（复用 `_opt_npb_csv_row_item`），逐行错误带 `工作表「X」第 N 行` 不阻断同批其他行；空白 / 仅默认值行跳过；策略名称重复、未知高级设置、表头缺失 / 未知列、未知 Sheet 给出明确错误；对端资源带上下文自动补全同侧集群 / 命名空间 / VPC。仍保留 CSV 宽表、旧 42 列、0.399 旧列名、旧四列规则和 `#` 注释导入，默认模板 / 导出仍是 CSV。
- **Excel 导出与路由**：`GET /api/ops-tools/npb/template?format=xlsx&env=<env>` 返回 Excel 模板（默认仍是 CSV 模板）；`GET /api/ops-tools/npb/export?env=<env>&format=xlsx` 返回按类型分 Sheet + 高级设置 + 说明 / 示例的 Excel 导出（默认仍是 CSV 导出）；导出保留对端上下文、采集器 / 采集器组、Payload、网络位置、团队 / 业务 ID，可修改后再导入（同名策略会跳过、不会覆盖）。页面新增「Excel 模板」「导出 Excel」按钮，上传控件接受 `.csv,.xlsx`；JS 按扩展名分支读取 base64 / 文本，xls / xlsm 直接提示；链接随当前环境带 `env`。
- **文档 / 测试 / 验证**：页面（ops-npb / ops-tools）、帮助手册、首页 / 产品介绍页、`skills/SKILL.md` 同步。新增 `tests/test_npb_xlsx.py`（24 项：模板/下拉/预填、六类 Sheet 与对端导入、高级设置合并、逐行错误、公式/宏/DTD/超限拒绝、导出往返、worker、HTTP 路由）与 `tests/test_npb_xlsx_human.py`（25 项独立黑盒验收，纯标准库解析 xlsx，含导出往返、路由、页面/JS/help 静态断言与 CSV 兼容）；全量 **578 项** unittest 通过；Python 3.6.8 容器内 `py_compile` 与分发策略/静态/帮助 **146 项**测试通过；`node --check static/ops-tools.js` 通过。Linux 用 openpyxl 3.1.5 独立打开静态模板、env 模板与导出工作簿，校验 Sheet/隐藏状态/表头/默认值/数据验证/输入提示/隐藏候选项/命名区域；验证 openpyxl 编辑模板保存后可导入、写入公式 `=1+1` 被服务端拒绝。Demo 只读验证（不创建策略）：env 模板 10 个 Sheet、隐藏候选项 746 条；导出 10 条策略，解析 10/10 成功、按 Demo 资源 resolve 9/10（唯一失败仍为源环境已不存在的采集器 `ID:1773`，定位 `工作表「IP地址」第 3 行`）；CSV 模板/导出仍正常。未在真实 Windows Excel / WPS 打开验证（Linux 侧结构与独立库校验通过），Windows 侧本次仅重建安装包、未在 Windows 实机运行 smoke。

## 0.403 (2026-12-30)
- **服务器命令巡检移除系统负载检查，避免巡检自身查询造成误报**：7 天窗口巡检会并发执行大量 DeepFlow / ClickHouse 查询；Demo 实测运行期间两台节点 load1 一度升至 69.98/8、26.23/8，而服务器命令巡检在查询结束后再采样瞬时 `/proc/loadavg`，导致默认「系统负载」命令因阈值超限反复显示「命令失败」，与巡检明细「系统负载」项（窗口均值，1.38，正常）矛盾。现从默认服务器命令移除「系统负载」，系统负载统一由巡检明细的「系统负载」项按窗口指标（≥0.5/核提醒、≥1.0/核异常）判定；旧配置中完全一致的旧默认系统负载命令在读取时自动移除，用户自定义的负载命令保留。同时把服务器命令非 0 结果的 UI / 报告文案由「命令失败」「失败」改为「检查未通过」「未通过」（退出码与命令输出仍保留），避免把阈值超限误读为命令执行错误。
- **MySQL 备份本机检查结果显示在服务器命令巡检卡片**：MySQL 备份仍按「Dashboard 运行节点本机检查、每日备份保留最近 7 天、每份 >1MB」执行，不走 SSH；为便于查看，巡检页「服务器命令巡检」卡片在 SSH 主机结果前新增「本机检查（Dashboard 运行节点，不走 SSH）」区，展示 MySQL 备份检查结果，HTML 报告「服务器命令巡检」章节同步；卡片说明与帮助手册明确提示 MySQL 不在 SSH 命令列表、而是在本机检查区与上方巡检明细中，系统负载 / 磁盘使用率以窗口指标项为准。
- **文档 / 测试**：帮助手册、报告脚注、巡检页说明与 `skills/SKILL.md` 同步；`tests/test_inspection_optimization.py` 增至 63 项（新增旧默认系统负载命令迁移移除、自定义负载命令保留、本机检查区 / 检查未通过文案与报告断言）；全量 529 项测试通过；Demo 主机 Python 3.6.8 同 63 项测试通过；版本号 0.403。

## 0.402 (2026-12-30)
- **采集器内存增长检查：新增近 3 小时连续增长判定（异常）**：以最近完整整点为界，取最近 3 个完整小时每小时的 `Max(memory)`，要求 h1 < h2 < h3 严格上升，且 `h3 - h1 >= max(10MiB, 起点值的 1%)`，逐采集器判定并命中即判异常；3 小时内缺有效小时或 `Max(create_time) >= end_h - 3h`（重启）的采集器不参与短时判断，明细列出，全部采集器都无法短时判断且无其他命中时该项为无法检查。每小时取 Max，并过滤当前未完成小时桶，避免缺样本被 fill:0 平均拉低。
- **保留 24h 日环比作为慢增长提醒**：最近 24h 均值较前 24h 均值（固定 48h 完整小时窗口，两段各至少 12 桶）增长 ≥20% 且 ≥100MiB 仍为提醒；内存配额 ≥80% / ≥100% 仍分别为提醒 / 异常。环境页采集器表的「内存增长」列仍是 24h 日环比，不受本次短时判定影响。
- **接口 / 字段**：新增 `amem_short` 查询（`[end_h-3h, end_h]`、`Max(memory)`、1h 桶）与 `_ev_mem_short_compare`；采集器对象新增 `mem_short_ready / mem_short_grow / mem_short_delta_gb / mem_short_pct / mem_restarted_3h`。巡检 detail 写出命中采集器、短时未知数量与原因；24h 日环比既有的 `mem_recent_avg_gb / mem_prev_avg_gb / mem_restarted_48h` 不变。
- **文档 / 测试 / 验证**：帮助手册、报告脚注、产品介绍页与 `skills/SKILL.md` 同步；`tests/test_inspection_optimization.py` 增至 62 项（3 小时连续/双门槛/大内存基线/缺小时/端点桶、3h 内重启抑制、全量短时未知、部分缺样说明），全量 528 项 unittest 通过。Demo 只读验证：8 台采集器 `short_ready=true`；V113 近 3 小时连续增长（+0.06GB / +7.7%）使巡检项判异常，其 24h 日环比仍保留（重启后为 -29.4%）。重建 Linux / Windows 0.402 包并重启服务。

# 更新记录

## 0.401 (2026-12-30)
- **ClickHouse 容量分析显示每个表的配置 / 实际保存时长**：库表排行的第 5 列由「TTL 老化策略」改为「保存时长（配置 / 实际）」，每行同时显示：① **配置保存时长**——表 DDL 中 `TTL` 的 DELETE 规则换算（如 `time + toIntervalHour(168)` 显示「配置 7 天」；无 TTL 显示「未配置 TTL」；仅有冷存迁移显示「仅迁移冷存」；未读到 DDL 或规则无法换算为固定保留时长显示「TTL 未知」）；② **实际保存时长** = 本次采集时间 − 最早数据时间（来自 `system.parts` active part）；③ **数据跨度** = 最晚数据时间 − 最早数据时间（显示在「分区 / 数据时间范围」列，第二行同时保留分区数）。未配置 TTL 的表仍显示实际保存时长；没有数据时间时显示「实际保存 —」。
- **与配置比较、排序与分区弹窗**：配置与实际都存在时，实际超出配置 2 天以上（差值 > +48 小时）显示「较配置 +X」并标「超出保留期」（与 `ttl_status=stale` 同阈值）；实际短于配置 1 天以上（差值 < -24 小时）显示「较配置 -X」；其余显示「与配置基本一致」。预计删除时间已过 6 小时仍未清理时显示「TTL 清理滞后」，可与「超出保留期」同时出现。排序下拉新增「按实际保存时长降序」（无实际值的表排最后），原「按 TTL 保留天数升序」改为「按配置保存时长升序」（无配置的表排最后）；「仅看无 TTL / TTL 异常」筛选保持不变。分区弹窗同步显示配置保存时长、实际保存时长与数据跨度（时间范围后追加「（数据跨度 X 天）」，原始 TTL 表达式保留在说明行与悬停提示中）。表下说明与空态文案同步写清口径。
- **接口与兼容**：`latest.tables[]` 每表新增 `configured_retention_hours / configured_retention_days`、`actual_retention_hours / actual_retention_days`、`data_span_hours / data_span_days`、`retention_diff_hours / retention_diff_days`、`retention_compare`（`""` 无法比较 / `below` / `within` / `exceeds`）；旧字段 `retention_days` 保留（= 配置保存天数）、`data_age_days` 保留（= 实际保存天数，有最早数据时间即写入）；时长数字四舍五入 2 位小数，比较阈值用未四舍五入差值判断。多节点 / 多分片汇总时最早数据取各节点最小、最晚数据取各节点最大后再计算。旧版已落盘 latest 没有这些字段时，`GET /api/ops-tools/clickhouse` 读取时按 `generated_at` 自动补齐（无需重新采集，不随后续查看时间漂移）；`GET /api/ops-tools/clickhouse/partitions` 的 `table_meta` 同步补齐。`summary / history / growth` 与快照结构不变。
- **文档 / 测试 / 验证**：`static/ops-storage.html`、`static/ops-tools.js`、`static/ops-tools.css`、帮助手册「容量分析」章节、首页 / 产品介绍页文案与 `skills/SKILL.md` 同步；新增 18 个离线测试（`tests/test_clickhouse_capacity.py` 39 项、`tests/test_ops_tools_static.py` 18 项，覆盖字段与阈值边界、无 TTL / 未知 / 仅迁移 / 无数据时间、负数钳 0、多节点最早最晚合并、旧 latest 读取补齐与幂等、partitions table_meta、页面 / 排序 / 分区弹窗 / 样式），全量 520 项 unittest 通过。本地 ClickHouse 24.8 容器构造 7 天 TTL 满 7 天 / 仅 2 天 / 超保留期 / 清理滞后、30 天 TTL、无 TTL、仅迁移冷存、`RECOMPRESS`、未知 DDL 等表：API 578 项检查 0 失败；Playwright 1440px 与 600px 明暗主题 565 项检查 0 失败（徽标、实际保存行、差值、排序 `actual` / `ttl`、筛选、分区弹窗、旧 latest 补齐、未知 DDL 显示、600px 无整页横向溢出且表格容器内部可横向滚动、0 console error）。本次仅改页面 / 后端代码，无按环境配置变更；未在客户真实 k8s ClickHouse 集群验证。重建 Linux / Windows 0.401 包并重启服务。

## 0.400 (2026-12-30)
- **分发策略 CSV 术语纠正为「采集点过滤 / 对端过滤」**：按 DeepFlow 新建分发策略页的「采集点过滤」「对端过滤」，38 列表头中所有侧列由 0.399 的「本端 / 对端」改为「采集点过滤 / 对端过滤」（采集点过滤类型 / 子类型 / IP / VPC / 云主机 / 子网 / 容器集群 / 命名空间 / 工作负载 / 服务 / Pod / 端口，对端过滤同名，列顺序不变）；流量方向值由「本端→对端」改为「采集点→对端」；模板顶栏说明、38 格 `#填写说明` 逐列提示、3 条示例、导出顶部注释与错误提示同步。采集点过滤 = 部署采集器的云内服务（DeepFlow 页面中的采集点），对端过滤 = 匹配的通信对端，留空 = 不限制对端。
- **兼容性**：导入同时接受新表头、0.399 的「本端* / 对端*」、更早的「源* / 目的*」，以及省略「过滤」的简写「采集点* / 对端*」；旧数字枚举、旧 42 列宽表、旧四列规则、旧名称列（含 `采集点过滤工作负载名称` / `对端过滤服务名称` 新别名）继续可导入；`ID:<id>` 占位解析阶段逐条报错、自定义网络位置延迟解析、Excel 编码识别等 0.399 行为不变。
- **文档 / 测试**：页面、帮助手册、产品介绍页、首页卡片与 `skills/SKILL.md` 同步「采集点过滤 / 对端过滤」；`tests/test_npb_csv.py` 更新为 36 项（新增 0.399 旧表头与简写兼容用例），`tests/test_npb_csv_human.py` 更新为 34 项（新增旧表头、38 列简写、方向别名、错误术语断言）；全量 502 项 unittest 通过；Demo 只读新导出 10 条仍 9 条可解析（唯一失败为源环境已不存在的采集器 ID:1773），模拟 0.399 旧导出同样 9/10；重建 Linux / Windows 0.400 包并重启服务。

## 0.399 (2026-12-30)
- **分发策略 CSV 模板 / 导出 / 导入改为人工友好格式**：CSV 从 42 列精简为 **38 列**，表头统一使用「本端 / 对端」（本端 = 部署采集器的云内服务 / DeepFlow 的采集点，对端 = 匹配的通信对端，留空 = 不限制）；不再导出冗余的「源 / 目的工作负载名称」「源 / 目的服务名称」4 列（旧文件仍识别，导入按名称解析结果回填）。类型 / 子类型 / 协议 / 流量方向 / 流量处理 / 采集器类型 / 状态 / 网络位置等枚举全部导出为中文名称：计算资源 / 网络资源 / 容器资源；云主机 / 子网 / IP地址 / 容器服务 / 工作负载 / 容器POD；TCP / UDP / ICMP / GRE 等（留空 = 任意）；双方向 / 本端→对端；分发 / 丢弃；采集器 / 采集器组；启用 / 禁用；云网络或网络位置名称。导入同时兼容旧数字枚举与旧版 42 列（源 / 目的列名 + 数字枚举）；旧版四列 `名称,采集点过滤规则,分发点,流量标签` 仍兼容。源环境找不到名称的引用仍导出为 `ID:<id>`，但改为逐条失败并给出明确原因，不再因一条失效引用阻断整批导入。
- **CSV 注释与模板填写说明**：以 `#` 开头的整行是注释，导入时自动忽略且可出现在文件任意位置；模板顶部新增环境 / 本端对端 / 必填 / 默认值 / 上下文 / 端口 / 枚举 / Excel 编码等 `#` 填写说明，表头下新增一行与 38 列表头逐列对齐的 `#填写说明` 逐列提示（首格兼作注释标记与策略名称提示），并含 3 条示例（工作负载分发、云主机 + 对端 IP、IP 丢弃；注释提示示例行请改成实际资源或删除）。导出文件顶部也带 4 条简短 `#` 注释（环境 / 时间 / 条数 / 本端对端与注释说明）。前端读取上传 CSV 时自动识别 BOM / UTF-8 / GBK / UTF-16（Excel 中文环境默认另存的 CSV 可直接导入）。
- **填写与校验更友好**：只填本端子类型或资源列时自动推导本端类型（对端同理）；容器集群 / 命名空间 / VPC 列自动作为同侧工作负载 / 服务 / Pod / 云主机 / 子网的上下文，导出时省略与这些列相同的括号上下文；容器资源缺集群 / 命名空间、云主机缺 VPC（可由 VPC 列或云主机括号上下文提供）、类型 / 子类型 / 资源不匹配、同时填多种资源、采集器与采集器组冲突、未知枚举、端口 / VNI / Payload 截断越界等均给出具体中文错误。默认值：流量方向 = 双方向、流量处理 = 分发、状态 = 启用、采集器类型 = 采集器、网络位置 = 云网络、流量标签 = 0、团队ID = 1、业务ID = 1；协议留空 = 任意、采集器留空或「全部」= 全部采集器、Payload 截断留空 = 完整 Payload。端口支持单个 / 逗号或空格分隔 / `8000-8080` 范围；资源引用同时支持全角括号、中文逗号与全角斜杠上下文；旧版只填「源工作负载名称 / 源服务名称」也可按名称解析；自定义网络位置名称在解析阶段按目标环境网络位置列表校验并映射为数字值。
- **文档与页面**：`/ops-npb.html`、旧 `/ops-tools.html` NPB 页签、帮助手册「分发策略导入导出」章节、产品介绍页、首页卡片与 `skills/SKILL.md` 同步 38 列、本端 / 对端、中文枚举、`#` 注释、默认值、上下文自动补全、云主机 VPC 要求与旧 CSV 兼容说明。
- **测试与验证**：`tests/test_npb_csv.py` 重写并扩充为 34 项（含模板注释 / 逐列提示对齐 / 3 条示例、`#` 注释任意位置、中文枚举与协议全表往返、默认值、类型推导、上下文自动补全与冲突、采集器全部 / 指定 / 采集器组、端口范围、旧 42 列与旧四列兼容、旧名称列解析、`ID:<id>` 逐条失败、自定义网络位置、导入 worker 演练、Excel 编码读取等）；新增独立黑盒验收测试 `tests/test_npb_csv_human.py` 30 项（覆盖同一套用户合同：表头 / 注释 / 中文枚举 / 默认值 / 类型与上下文推导 / 校验 / 采集器 / 旧 CSV / 导出往返 / 自定义网络位置等）；全量 496 项 unittest 通过。只读验证 Demo 新导出 → 新导入（9/10 可解析，唯一失败为「深信服测试-腾讯云-勿删」引用的采集器 ID:1773 在源环境已不存在）与旧版 0.398 导出 → 新导入（同样 9/10 可解析、结果一致）；未在 Demo 创建策略。

## 0.398 (2026-12-30)
- **分发链路诊断适配云主机 / IP 采集器定位（虚拟机内与 KVM 宿主机）**：策略采集点为云主机（`SRC_VM_ID`）或源 IP（`SRC_IP`，按单 IP / CIDR / IP 范围映射到云主机）时，不再把策略的「全部采集器」展开成团队全部采集器，也不再用业务流量里任意一侧的 agent 判定。解析路径：源云主机 / 源 IP → 运行中云主机 → **同时收集该云主机的全部可信采集器**：虚拟机内采集器（`VTAP_ID` / `VTAP_NAME`、`VTAP_TYPE=3/5` 的 VM ID 关联、云主机 IP）与 KVM / ESXi / Hyper-V 宿主机采集器（`HOST_ID` / `HOST_NAME` / `LAUNCH_SERVER`）。两种采集器可能同时存在：策略是显式采集器 / 采集器组时取交集，由策略范围挑出实际在用的那个；策略是「全部」时保留全部候选，避免漏掉宿主机采集器或虚拟机内采集器。云主机未关联采集器、关联采集器未找到、采集器不在策略范围或未运行都会进入资源问题，不会回退到团队全部采集器；云主机资源 API 失败时同样不回退。对端云主机只做资源核对和业务流量查询，不用于缩小采集器范围；`0.0.0.0/0` 等任意 IP 也不缩小范围。源 IP 未映射到云主机时才回退到业务流量 agent 推导，未映射 IP 在 `resources.ip_unmatched` 列出。
- **接口与页面**：`/api/npb-check` 的 `resources` 新增 `vm_mapping`（云主机 / 源 IP → 采集器，含 `agent_via` = 虚拟机内 / KVM 宿主机 / 宿主机、`via`、`side`、`in_scope`）、`vm_mapping_total / vm_mapping_truncated`、`source_vms`、`vm_scope`、`vm_no_agent / vm_unknown_agent / vm_unselected_agent / vm_agent_not_running / vm_missing_ip`、`ip_unmatched / ip_unrestricted`；诊断页新增「云主机 / IP 采集器定位」表，策略过滤区与采集器范围文案同步，IP 策略的采集器范围不再误显示为按全部采集器或业务流量任意 agent。帮助手册与 `skills/SKILL.md` 同步。
- **测试**：新增 `tests/test_npb_vm_agent.py` 14 项（虚拟机内采集器、KVM 宿主机采集器、同一云主机同时有虚拟机内 / 宿主机采集器时按策略显式范围选中宿主机采集器、策略全部时保留两种候选、云主机无采集器 / API 失败不回退全部、源 IP / CIDR 映射、未映射主机的 IP 回退业务流量、0.0.0.0/0、目的侧云主机不缩范围、显式采集器范围交集、IP 匹配辅助函数、页面静态字段）；相关 NPB / 工具页 / 环境引导测试通过；Demo 实测策略 174（云主机无采集器）不再选中团队全部 10 个采集器，而是标为云主机未关联采集器。

## 0.397 (2026-12-30)
- **MySQL 备份检查按默认策略校验（>1MB + 每日备份保留最近 7 天）**：阈值由大于 1KB 提高为每份主库备份 **大于 1MB**；检查改为验证默认备份策略——优先识别主库备份 `backup-deepflow-*`（避免 `backup-0002_deepflow-*` 等分库备份掩盖主库缺失），最近 7 个日历日每天至少 1 份 >1MB 主库备份（今日备份未完成时 02:00 前按前 7 个完整日检查），最新有效备份距检查不超过 26 小时；缺少日期、最新备份过期、目录缺失 / 不可读判异常。同时存在 >1MB 主库备份与 ≤1MB 文件（如空库导出的 20 字节 gzip）时判正常，并在结果中提示小文件与早于保留窗口的历史备份。Demo 实测：最近 7 天（2026-12-24 ~ 2026-12-30）每日均有 439MB 级主库备份，检查通过；同时提示 7 个 20 字节分库文件及 2 个早于保留窗口的历史主库备份。
- **服务器命令巡检改为检查 K8S 基础服务与集群健康**：不再只检查 DeepFlow 命名空间 Pod；默认命令拆为两项——**K8S 基础服务**（每个节点检查 `kubelet` active、容器运行时 `containerd / docker / crio` 至少一个 active，以及节点上已安装的 systemd 控制面服务 `kube-apiserver / kube-controller-manager / kube-scheduler / etcd / kube-proxy` 是否 active）和 **K8S 集群健康**（`kubectl get --raw=/readyz` 返回 ok、所有节点 Ready、`componentstatuses` 中 etcd / scheduler / controller-manager 均 Healthy；旧/托管集群无 componentstatuses 时标 skipped）。K8S 节点与 Pod 明细仍由巡检项「K8S集群状态」「所有POD状态」覆盖。旧默认命令（`systemctl is-active deepflow-server` 与 0.393 的 DeepFlow K8s Pod 命令）读取时自动展开升级为这两项并去重，自定义命令保持不变。Demo 两台节点实测：`K8S 基础服务` 均输出 `OK: kubelet=active runtime=containerd`，`K8S 集群健康` 均输出 `OK: apiserver readyz=ok; nodes=2/2 Ready; componentstatuses=healthy`。
- **文档 / 测试 / 发布**：`tests/test_inspection_optimization.py` 增至 54 项（新增 K8S 基础服务 / 集群健康假工具覆盖、MySQL 每日 7 天覆盖 / 1MB 边界 / 凌晨宽限 / 过期 / 主库优先 / 小文件与历史文件提示等）；全量 428 项测试通过；Demo 主机 Python 3.6.8 上同 54 项测试通过；帮助手册、巡检页、产品介绍页与 `skills/SKILL.md` 同步更新；版本号 0.397。

## 0.396 (2026-12-30)
- **容量分析队列丢弃口径澄清**：`Ingester 队列（Top 20）` / `Server 队列（Top 20）` 的「覆盖 overwritten」列改为「丢弃（覆盖）overwritten」，列头悬停说明 overwritten 是队列满时覆盖旧数据、即队列级丢弃；DeepFlow 队列指标只上报 `in / out / overwritten / pending`，没有单独的 `drop` 字段。队列摘要、Server 资源表的队列列与顶部 chip 同步改为「丢弃（覆盖）」，页内提示补充解码 / 解包 / 接收丢弃只在「数据管道与查询」表按主机展示，不能拆到具体队列。仅改文案与 tooltip，不改变接口、队列数据与排序。
- **测试 / 文档**：`tests/test_ops_tools_static.py` 断言两个队列表的列头、`title` 与提示文案；帮助手册与 `skills/SKILL.md` 同步；`node --check static/ops-tools.js` 与全量单测通过。

## 0.395 (2026-12-30)
- **功能首页分组调整**：把 **流量分发分析、容量分析、系统状态巡检、开源组件监控** 从「运维工具」移到「运营观测」。调整后运营观测 7 项（平台运营分析、平台运行状态、资源资产清单、流量分发分析、容量分析、系统状态巡检、开源组件监控），运维工具 6 项（版本变更比对、分发策略导入导出、云资源录入、采集器批量升级、采集器安装、云平台密钥解密）；首页每排的「N 项」数量、功能页标题下拉菜单（`feature-nav.js`）与帮助手册同步更新，功能总数仍为 16 项。
- **测试 / 文档**：`tests/test_ops_tools_static.py` 新增首页与功能菜单分组断言；`skills/SKILL.md` 与帮助手册的分类清单、数量与布局说明同步；全量测试通过。

## 0.394 (2026-12-30)
- **容量分析默认打开 Server 模式**：从首页 / 功能菜单进入 `/ops-storage.html`（无 hash 或非法 hash）时默认激活 Server 容量分析并自动加载 Server 监控聚合结果，不再默认 ClickHouse；`#server` / `#mysql` / `#clickhouse` / `#overview` / `#tables` / `#config` 书签直达与浏览器前进 / 后退保持不变，清空 hash 时回到 Server。初始按钮 / 面板状态、`CAP_DEFAULT_MODE`、初始化与 `hashchange` 兜底、帮助手册与 `skills/SKILL.md` 同步更新。
- **测试 / 验证**：`tests/test_ops_tools_static.py` 增加默认 Server 模式断言；`node --check static/ops-tools.js` 通过；全量单测通过；Playwright 验证无 hash 打开默认请求 `/api/ops-tools/capacity/server` 并显示 Server 结果、`#clickhouse` 直达、清空 hash 回 Server、`#overview` 仍进入 ClickHouse 容量总览。

## 0.393 (2026-12-30)
- **MySQL 数据库备份巡检改本机检查**：不再默认「人工确认」或由全局 MySQL 服务器命令映射，改为在 Dashboard 运行节点本机检查 `/usr/local/deepflow/mysql/`：目录第一层存在最近 7 天内大于 1KB 的备份文件判正常；目录缺失、不可读、最近 7 天无文件、或近期文件全部不大于 1KB 判异常；同时存在有效备份与不大于 1KB 的文件时判正常并在结果中提示疑似空库 / 备份失败（Demo 的 `backup-0002_deepflow-*.sql.gz` 20 字节文件即属此类）。检查方式显示「本机检查」；Windows 运行节点标「无法检查」并提示改用逐项 SSH。逐项巡检执行设置仍可把该项改为 SSH 或人工确认。
- **时间同步检查兼容修复（Demo 验证）**：DeepFlow Demo 的 CentOS 7 节点 systemd 219 不支持 `timedatectl show -p`，旧默认命令固定失败（`timedatectl: invalid option -- 'p'`）。新默认命令按 `timedatectl show` → `timedatectl status`（`LC_ALL=C`，兼容 `NTP synchronized` / `System clock synchronized`）→ `chronyc tracking`（Leap status Normal）→ `ntpstat` → `ntpq -pn` 顺序探测，任一确认已同步即通过，退出码 0 / 1 并输出所用方式与诊断；在 10.1.21.69、10.1.21.70（CentOS 7）与 zxx（Ubuntu 22.04）实测通过。已保存的旧默认命令在读取配置时自动升级，用户自定义命令保持不变。
- **服务器命令巡检「DeepFlow 服务」改为 DeepFlow K8s 服务**：DeepFlow 在 K8s 上以 Pod 部署，不存在 `deepflow-server` systemd 服务；默认命令改为 `kubectl -n deepflow get pods --no-headers --request-timeout=10s` 检查 DeepFlow 命名空间内 Pod 是否全部 Running / 容器 Ready（忽略 Completed / Succeeded Job Pod；无活跃 Pod、kubectl 不可用、kubeconfig 不可读或存在异常 / 未就绪 Pod 时返回非 0，并列出异常 Pod）。不误报其他命名空间（如 Demo 的 ecadeepflow）。旧默认命令读取时自动升级。
- **数据丢包、告警指标改为提醒级别**：巡检清单「数据丢包」「告警指标」非零状态由异常改为提醒（warn）；环境页瓶颈提示中告警指标、数据丢包由风险改为提醒；采集丢包仍为异常 / 风险级别。健康度、报告与筛选按提醒级别统计。
- **采集器内存增长改为「最近一天 vs 前一天」日环比**：不再跟随巡检数据窗口首末点（旧口径下 Demo 调度 60 分钟几乎看不出趋势、巡检页默认 7 天又会被累计抬升放大）；现固定按完整小时桶计算最近 24h 均值较前 24h 均值（截至所选范围结束时间前的最近完整小时，两段各至少 12 桶），锚定最近完整小时避免未完成小时桶被 fill:0 稀释；写回 `mem_delta_gb / mem_delta_pct / mem_recent_avg_gb / mem_prev_avg_gb`，并在 `agent_health.memory` 增加 `recent_avg_gb / prev_avg_gb / comparison`（含 `ready`、两段起止、采样点数、`agents_compared / agents_partial`）；总内存日环比只统计两段都达标的共同采集器；样本不足标「无法检查」而非正常；48 小时内重启的采集器在结果中提示均值可能被拉低。环境页「内存增长」列、帮助手册、报告脚注同步说明。
- **测试 / 文档 / Demo**：新增 `tests/test_inspection_optimization.py` 34 项（默认命令与旧命令迁移、假 kubectl / 假时间工具各分支、MySQL 本机检查边界与 Windows、severity、warn findings、完整小时桶日环比 / 端点桶 / 样本不足 / 重启提示、报告渲染）；全量 405 项测试通过；`skills/SKILL.md`、帮助手册、产品介绍页与巡检页提示同步。Demo 主机部署 0.393 后触发巡检：时间同步（2 台）与 DeepFlow K8s 服务（45/45 Pod）通过，MySQL 本机检查通过并提示 20 字节空文件，数据丢包 / 告警指标为提醒级别，内存增长日环比启用。

## 0.392 (2026-12-30)
- **帮助手册改为「目录页 + 单章页面」**：打开帮助手册先显示按主题分组的目录（章节编号、分组、章节数，目录页顶部显示当前版本的最新更新时间入口），点击章节进入单独页面，只显示该章；章节页提供「← 目录」、上一章 / 下一章，左侧目录仍可跳转，移动端目录抽屉不变。搜索改为全局搜索结果页（章节 + 命中次数 + 摘要），点击结果进入对应章节并定位第一个命中，支持跨章节「下一处」、返回结果与清除。原先一次把所有章节堆在同一滚动页的实现已移除。
- **新增「版本更新说明」章节**：帮助手册末尾新增按版本倒序的更新记录，显示每个版本更新了什么与更新时间，支持按版本折叠 / 展开、展开全部 / 收起全部；直接读取仓库 `CHANGELOG.md`（`GET /api/help-changelog`，公开、按文件 mtime 缓存），后续只需在 `CHANGELOG.md` 顶部追加条目即可自动出现在帮助手册，不在帮助手册里重复维护。已回填 `CHANGELOG.md` 现有的 0.180–0.392 记录与 v1 基线；更早的逐版本记录未留存，页内明确标注未补录，不编造日期。
- **发布纪律与测试**：`AGENTS.md` / `skills/SKILL.md` 明确每次版本更新必须在 `CHANGELOG.md` 顶部写 `## <版本> (YYYY-MM-DD)` 及更新内容，否则 `tests/test_help_manual.py` 会校验失败；Windows 打包脚本补入 `CHANGELOG.md`，避免安装后版本更新说明缺失。新增 9 项测试（目录 / 单章视图、搜索结果、CSS、路由与 CHANGELOG 解析、Markdown 转义）；全量 371 项测试通过；`node --check static/help.js` 通过。Playwright 验证 1440 / 600px：目录 → 单章 → 返回目录、搜索 → 结果 → 跨章下一处 → 清除、版本更新展开 / 收起、搜索自动展开折叠版本、移动端目录抽屉、无 console error 与无整页横向溢出。

## 0.391 (2026-12-30)
- **Kubernetes kubeconfig 默认路径改为 `/root/.kube/config`**：新增 `_default_kubeconfig_path()`；Linux 执行节点上环境未填写 kubeconfig 路径时，`_inspection_kube_config`、`public_env`、连接管理视图、`_kube_env_fields` 和 `_inspection_kube_command` 均使用该绝对路径，并显式传 `--kubeconfig`。Windows 仍保留 kubectl 默认解析，不改用 `/root`；非 root 执行节点应在连接管理中填写实际绝对路径。
- **UI / 提示 / 文档**：连接管理、组件监控只读摘要、巡检设置说明与帮助手册统一改为「Linux 留空=/root/.kube/config；Windows 留空按 kubectl 默认解析」；kubectl 找不到 kubeconfig 的错误提示也改为指向该默认路径与连接管理修复入口。
- **测试**：新增空 kubeconfig 显式默认、视图默认与命令拼装断言；`tests/test_local_execution.py` 10 项、`tests/test_env_connections.py` 12 项，全量 362 项通过；版本号 0.391。

## 0.390 (2026-12-29)
- **开源组件监控总览布局重做**：放弃 0.376–0.388 的卡片网格（3+2 / 2+2+1），改为**每个组件一个全宽列表模块**，由上到下排列；模块内左侧为组件名称 / 摘要 / 整体状态，中间为 4 项当前指标，右侧为 Pod / 内部状态、最近采样时间与详情入口。宽屏单行排布，中屏（≤1199px）头部与状态在首行、4 项指标换到第二行，窄屏（≤759px）纵向堆叠、指标 2×2。
- **异常提示收进组件模块**：移除模块外的总览告警列表 `#cmOverviewAlerts` 及其 DOM / CSS；后端 `alerts` 按 `key` 分组后直接渲染进对应组件模块的 `.cm-comp-alerts` 区域（显示级别、组件名与异常文本），不再在组件模块外出现异常条目；模块仍整行可点击进入组件标签页。
- **测试 / 文档**：更新 `tests/test_component_metrics_static.py` 断言全宽列表模块、模块内告警与旧网格 / 外部告警列表已移除；全量 360 项测试通过；帮助手册与 `skills/SKILL.md` 同步；版本号 0.390。Playwright 验证 1440 / 1280 / 1200 / 1100 / 1024 / 900 / 760 / 600px 无溢出、指标值 / 摘要无截断、异常只出现在模块内、0 console error。

## 0.389 (2026-12-29)
- **systemd 无 HOME 时 kubectl 默认 kubeconfig 失效修复**：服务启动时若当前运行用户未设置 `HOME`（systemd unit 不自动注入），使用 `/etc/passwd` 中该用户的主目录补全 `HOME`。这修复了 Demo 工作台 root 服务下 `kubeconfig 路径` 留空时 kubectl 退到 `localhost:8080`、导致 MySQL 容量分析和 ClickHouse 容量分析同时报 `The connection to the server localhost:8080 was refused` 的问题；`/root/.kube/config` 现在可通过默认路径被读取，其他本地子进程（SSH 密钥等）也获得正确 HOME。
- **错误提示**：`_cm_execute` 对 kubectl / kubectl_exec 的 `localhost:8080` 错误追加可操作提示，说明需要在连接管理 → Kubernetes 填 kubeconfig 绝对路径或保证 KUBECONFIG / ~/.kube/config 存在。
- **测试 / 文档**：新增 HOME 补全与错误提示测试各 1 项，`tests/test_local_execution.py` 增至 9 项；全量 360 项通过。帮助手册与 `skills/SKILL.md` 同步；版本号 0.389。

## 0.388 (2026-12-29)
- **开源组件监控总览卡片重排**：0.387 中 5 个组件仍沿用 3+2 宽卡方案（首行 3 张、第二行 2 张约 1.5 倍宽且指标 4 列横排），导致两行卡片宽度、指标密度和卡片高度不一致。0.388 改为所有卡片等宽、每卡指标统一 2×2：≥1100px 为 3+2 且第二行两张居中，760–1099px 为 2+2+1 且最后一张居中，<760px 单列；`data-count=5` 下不再出现宽卡或 4 列指标。1440 / 1280 / 1100 / 1024 / 900 / 760 / 600px 下卡片等宽、无指标值 / 摘要截断。
- **验证 / 文档**：更新 `tests/test_component_metrics_static.py` 断言 5 组件等宽居中排布、卡片不再使用宽卡规则、第二行不再使用 4 列指标；全量 358 项测试通过；帮助手册与 `skills/SKILL.md` 同步；版本号 0.388。Playwright 验证宽屏 / 中屏 / 窄屏与明暗主题排布、0 console error、无整页横向溢出。

## 0.387 (2026-12-29)
- **开源组件监控 UI 回归平台统一风格**：移除 0.373 引入的 `<style id="cm-redesign">` 独立圆角皮肤，替换为 `<style id="cm-unified">` 并复用既有 `.cm-*` 基础样式：直角 1px 细线卡片、等宽标签 / 元信息、共享 `.df-tabbar` 标签栏与方形 `.cm-btn` 按钮，去除圆角 9–16px、毛玻璃 sticky 标签栏、渐变背景、发光状态点和 sans 覆盖；页面标题、页脚、配置表、弹窗与其他功能页保持一致。
- **保留功能与当前布局**：总览紧凑状态条、每组件 4 项当前指标卡片（5 组件 3+2 排布）、告警列表、组件标签页（当前指标 + Grafana 风格图表 + 采集状态与容量）、配置页只读连接摘要与组件配置弹窗全部保留；组件页 / 配置页 / 弹窗转为方正风格，图表配色改用主题变量。
- **测试 / 文档**：更新 `tests/test_component_metrics_static.py`，断言 `<style id="cm-unified">` 与直角样式存在，且 `cm-redesign` / `backdrop-filter` / `radial-gradient` / `--cm-radius` / `--sans` 覆盖已移除；全量 358 项测试通过。帮助手册与 `skills/SKILL.md` 同步；版本号 0.387。Playwright 验证 1440 / 600px、明暗主题、总览 / 组件页 / 配置页、指标面板、无控制台错误与无整页横向溢出。

## 0.386 (2026-12-29)
- **功能页连接表单收口**：开源组件监控页移除 Kubernetes / Prometheus / 组件监控远程执行主机的重复编辑表单，改为只读摘要 +「去连接管理修改」链接；保留 K8s、Prometheus 的「测试当前已保存连接」按钮。MySQL / Redis / ClickHouse 配置弹窗隐藏执行方式、Namespace / Pod / Container、SSH override 与连接参数，只读展示并跳转连接管理，仅保留采集命令、启用状态、自动刷新 / 刷新间隔；RabbitMQ / Kafka / ZooKeeper 等其他组件仍可编辑连接参数。
- **系统状态巡检页**：移除 SSH（启用 / 用户 / 端口 / 额外主机）和 DeepFlow 集群 kubeconfig 的重复编辑字段，改为只读摘要 + 连接管理链接；保留 kubeconfig 测试。保存巡检设置只提交定时、巡检命令和巡检项，不再提交 SSH / Kubernetes 连接。
- **首页深链**：新增 `/?settings=conn&env=<环境id>&conn=<ssh|kube|mysql|redis|clickhouse|prometheus>`，直接打开系统设置「连接管理」并选中环境 / 标签页；各功能页链接自动带上当前环境。组件保存与后台采集保存只提交 feature 字段（命令 / 启用 / 刷新 / 指标来源 / 自动采集），服务端合并保留现有连接字段；测试接口使用已保存连接。
- **测试 / 文档**：`tests/test_env_connections.py` 增至 11 项（新增功能页只读摘要与移除断言），`tests/test_component_monitor.py` 38 项（新增局部保存保留连接字段），全量 358 项通过。帮助手册与 `skills/SKILL.md` 同步；版本号 0.386。Playwright 验证组件监控 / 巡检只读摘要、MySQL 弹窗隐藏连接字段、RabbitMQ 弹窗保留字段、首页深链与 0 console error。

## 0.385 (2026-12-29)
- **ClickHouse 容量分析复用组件监控连接**：移除连接管理中的「ClickHouse · 容量分析」独立节点 / 用户名 / 密码 / HTTPS 配置块，也移除容量页的连接表单；容量分析现在复用「开源组件监控 → ClickHouse」的连接（kubectl exec / SSH），密码只看 `component_monitor.json`。容量页只保留 `include_system`、定时采集、历史保留和结果快照。旧版 `clickhouse_capacity.json` 中的 HTTP 节点配置仍保留内部兼容读取，新配置不再写入连接凭据；下次保存 / 立即采集会以 cluster 模式覆盖。
- **cluster() 分片查询**：通过 `system.clusters` 自动发现集群与分片（单个 cluster 或由入口 Pod / 连接主机匹配），在 `cluster()` 结果上用 `shardNum()` 过滤逐分片读取 `system.parts / system.tables / system.disks / system.columns / system.macros / system.clusters`；每个分片只取一个副本。组件监控连接方式需为 `kubectl_exec` 或 `ssh`；`kubectl_exec` 需要启用 Kubernetes 并发现 ClickHouse Pod。不再需要 HTTP 8123、NodePort、Ingress、port-forward 或 Pod hostNetwork；单个入口 Pod/SSH 节点即可读取全集群分片。结果节点键为 `cluster:<集群>:shard:N`，`cluster()` 已去重副本，不再生成副本重复计数警告。
- **配置 / API / 页面**：`clickhouse_capacity.json` 的 `access_mode=cluster` 为默认；`_ck_public_config` 不再暴露 capacity 连接字段；`GET /api/ops-tools/clickhouse` 增加 `access_mode` / `connection`，`POST /save` 只接受采集设置；`/api/env-connections` 移除 `clickhouse_capacity` 视图与保存 section；`/test` 和 `/partitions` 同样按分片走组件连接。容量页新增连接来源提示 `#ckConnNote`，移除 `#ckUser/#ckPass/#ckInsecure/#ckNodes/#ckAddNodeBtn` 等控件；节点/测试结果中 cluster 方案显示为「分片」并展示集群分片主机。
- **测试 / 文档**：新增 `tests/test_clickhouse_capacity.py` 7 项 cluster 用例（SQL 改写与路由、配置收口、分片发现、收集 / 测试 / 分区接口、视图复用组件连接），容量测试共 25 项；全量 356 项通过。`tests/test_env_connections.py` 更新连接 section 移除断言。更新帮助手册与 `skills/SKILL.md`；版本号 0.385。已在 Demo 的真实 ClickHouse 集群（`df_cluster`，2 分片）上用临时上下文验证 `cluster()` 逐分片查询成功。

## 0.384 (2026-12-29)
- **写清 kubeconfig 默认**：连接管理、开源组件监控页、系统状态巡检页统一改为「kubeconfig 路径（留空=KUBECONFIG / ~/.kube/config）」，并补充说明：执行节点上的 kubectl 先读环境变量 `KUBECONFIG`，未设置则使用运行用户的 `~/.kube/config`（Windows 为 `%USERPROFILE%\.kube\config`）。仅文案与提示变更，解析/执行逻辑不变。
- **测试 / 文档**：补充静态断言；全量 349 项通过。帮助手册与 `skills/SKILL.md` 同步；版本号 0.384。

## 0.383 (2026-12-29)
- **执行方式 / 远程字段命名收口**：`mysql`、`clickhouse`、`redis` 的「访问方式」统一改称「执行方式」；模式标签改为本机/远程含义：`kubectl exec（本机或远程 K8s 执行节点，进入 Pod）`、`kubectl（本机或远程 K8s 执行节点，执行参数）`、`Shell 命令（本机执行；填写远程执行主机时通过 SSH）`。连接管理的自动选项明确为「Pod → kubectl exec，否则 Shell」。
- **K8s 与 Shell 主机字段**：连接管理、开源组件监控页、系统状态巡检页的「执行节点」统一改为「远程执行节点（可选；留空=本机）」；组件级 SSH 覆盖字段改为「远程执行主机 / 远程 SSH 用户 / 远程 SSH 端口」，强调留空继承、默认本机。仅改文案和字段名显示，执行逻辑不变。
- **测试 / 文档**：补充模式标签与连接管理字段静态断言；全量 349 项通过。帮助手册与 `skills/SKILL.md` 同步；版本号 0.383。

## 0.382 (2026-12-29)
- **迁移旧版组件监控全局 SSH 执行主机**：首次启动时把 `component_monitor.json` 中旧版本自动保存的 `access.ssh_host / ssh_user / ssh_port` 迁移到当前使用 SSH 模式（含 mode 为空）的组件覆盖里，然后清空全局字段；已有组件级覆盖保持不变。迁移只执行一次（记录在 `component_monitor.json` 的 `migrations.ssh_host_local`），之后用户显式设置的全局执行主机不会再被重启覆盖。
- **效果**：SSH 页签的「组件监控执行主机」对历史环境默认显示为空 = 本机执行，不再残留旧版自动继承的 `kubeHost`；原有 SSH 组件通过组件覆盖保留远程执行。线上 Demo 当前组件均为 `kubectl_exec`，没有生成组件级覆盖，SSH 主机清空未改变其 K8s 采集路径。K8s 执行节点 / kubeconfig 路径没有组件级对应字段，本次不自动清空。
- **测试 / 文档**：`tests/test_local_execution.py` 增至 7 项（新增迁移用例、一次性标记与二次不覆盖）；全量 349 项通过。更新帮助手册与 `skills/SKILL.md`；版本号 0.382。

## 0.381 (2026-12-29)
- **默认本机执行**：组件监控执行主机留空时在 Dashboard 进程所在节点直接执行，无需 SSH；Kubernetes 执行节点留空时直接使用本机 `kubectl`，`kubeconfig` 路径留空时使用 `kubectl` 默认配置（`KUBECONFIG` / `~/.kube/config`）。填写执行节点后才通过 SSH 执行。`0.381` 起组件监控 access 的 `ssh_host` 默认不再回退到 kubeHost / 额外主机。
- **后端本地执行路径**：新增 `_local_exec`；组件监控命令、组件监控 kubectl 采样、Pod phase 校正、K8s 指标采集、巡检 K8s 检查与 `/api/env-inspection/kube/test` 在执行节点为空时走本机；`_kube_env_fields` 允许 `kubeHost` 与 `kubeconfigPath` 为空，非空 kubeconfig 仍校验绝对路径；`public_env` / 连接视图的 kubeconfig 默认值改为空。
- **页面**：连接管理的组件监控执行主机、K8s 执行节点与 kubeconfig 提示改为「留空=本机执行 / 留空使用默认」；开源组件监控页、系统状态巡检页同步。旧的独立 SSH 用户名 / 端口与显式保存的远程主机 / kubeconfig 路径保留，不会被自动清空。
- **测试 / 文档 / 部署**：新增 `tests/test_local_execution.py` 6 项（K8s 字段允许本机、access 默认本机、SSH/kubectl 模式本机执行、本机 K8s 测试与巡检、`_cm_kube_exec` 本机）；全量 348 项通过。更新帮助手册与 `skills/SKILL.md`；版本号 0.381。Playwright 验证本机/远程字段提示与页面无 console error。

## 0.380 (2026-12-29)
- **SSH 合并为一套身份**：连接管理的 SSH 页签不再分「服务器 SSH」和「组件监控 SSH 直连」两套用户名 / 端口，合并成一个表单：环境用户名 / 端口用于服务器巡检、kubectl 执行和组件监控 SSH 方式；额外保留「组件监控执行主机（可选）」，留空继承 Kubernetes 执行节点或额外主机。旧的组件监控独立 SSH 用户名 / 端口如果与环境不同，页面会显示提示，保存后统一为环境身份；单个组件仍可在对应组件页签的 SSH 覆盖中设置独立主机 / 账号。
- **组件监控页同步收口**：开源组件监控配置页的 SSH 区域去掉用户名 / 端口输入，只保留 SSH 直连主机与后台采集开关；保存时会清空旧的独立 SSH 用户名 / 端口，统一使用环境 SSH。后端继续兼容旧字段，组件级 SSH 覆盖不变。
- **测试 / 文档 / 部署**：`tests/test_env_connections.py` 更新静态断言（单 SSH 表单、组件监控不再单独维护 SSH 身份）；全量 342 项通过。Playwright 验证旧独立 SSH 身份提示、保存后统一、单个表单一个保存按钮，连接管理页签/环境切换/移动端与生产只读均无 console error。更新帮助手册与 `skills/SKILL.md`；版本号 0.380。

## 0.379 (2026-12-29)
- **系统设置新增「连接管理」标签页**：位于「环境管理」右侧，顶部先选择环境，再按 SSH / Kubernetes / MySQL / Redis / ClickHouse / Prometheus 配置该环境的连接与访问方式。原 0.378 的独立连接弹窗移除；环境行的「连接」按钮保留为快捷方式，点击会切到「连接管理」并选中对应环境。切换页签内环境只影响本页签的配置对象，不改变全站当前环境。
- **布局与交互**：首页设置弹窗在「连接管理」页加宽到 900px（窄屏自适应）；保留 0.378 的全部连接字段、密码只写不读、清除语义、SSH 端口继承与保存时保留其他页签未保存输入的逻辑；统一连接 API 与底层存储不变。
- **测试 / 文档**：`tests/test_env_connections.py` 10 项更新（连接管理页签位置、环境选择器、快捷入口、无旧弹窗 DOM、样式）；全量 342 项通过。Playwright 验证生产环境：页签顺序、环境下拉 3 个选项、切换环境、环境行快捷入口、900px 弹窗、390px 无横向溢出、0 console error。更新帮助手册与 `skills/SKILL.md`；版本号 0.379。

## 0.378 (2026-12-29)
- **首页环境管理新增统一连接入口**：环境列表每行新增「连接」按钮，打开 `#envConnModal`，按 SSH / Kubernetes / MySQL / Redis / ClickHouse / Prometheus 六个页签集中维护连接与访问方式；添加环境仍保持原有流程，保存后可选配置。连接配置不搬动各功能行为：采集命令、启用状态、刷新周期、阈值、巡检项、定时计划与结果仍在开源组件监控 / 容量分析 / 系统状态巡检页。
- **连接统一读取与保存**：新增 `GET /api/env-connections?env=` 汇总 environments.json（SSH / Kube）、component_monitor.json（组件监控 access / MySQL / Redis / ClickHouse / Prometheus）与 clickhouse_capacity.json（ClickHouse 容量直连）的现有配置，**不暴露密码 / Token**（只返回 `password_set` / `token_set`）；新增 `POST /api/env-connections`，按 `section=ssh|kube|component|clickhouse_capacity|prometheus` 保存。SSH 页签同时编辑服务器 SSH 与组件监控 SSH 直连；MySQL / Redis / ClickHouse 页签编辑访问方式、Pod / Namespace / SSH 覆盖和连接参数；ClickHouse 另含容量分析直连节点；Prometheus 页签编辑地址 / 账号 / Token。统一入口保存只允许连接字段，不会覆盖 command / enabled / auto_refresh / refresh_interval 等功能配置。
- **SSH 端口继承与密钥处理**：组件监控 access 的 `ssh_port` 支持显式留空存 `None`，读取时回退环境 SSH 端口；SSH 直连仍使用本机密钥免密登录，不保存 SSH 密码。密码 / Token 只写不读，留空保持原值，勾选清除才清空；保存后保留其他页签未保存的输入，密码输入框清空。
- **测试 / 文档 / 部署**：新增 `tests/test_env_connections.py` 10 项（视图聚合与密钥不泄漏、SSH 双存储与端口继承、组件保存保留功能字段、ClickHouse 容量保存保留计划、Kube / Prometheus 校验合并、非法 section / 组件、静态 UI / API / 样式断言）；全量 342 项测试通过；`node --check static/home-settings.js`、首页 HTML 解析通过。更新 `skills/SKILL.md`（§3.17）、帮助手册与版本号。Playwright 在临时数据上验证登录 → 系统设置 → 环境管理 → 连接：六页签、SSH / ClickHouse 页面、MySQL 保存回读、无控制台错误，390px 无横向溢出。

## 0.377 (2026-12-29)
- **「ClickHouse 容量分析」更名为「容量分析」**：首页卡片、feature-nav、landing、帮助手册、页面标题 / 面包屑 / 页脚统一为「容量分析」；仍使用 `/ops-storage.html` 与 `window.OPS_PAGE_TOOL="storage"`，旧链接不变。页面顶部新增三类分析模式：**Server 容量分析**、**ClickHouse 容量分析**、**MySQL 容量分析**；默认保持 ClickHouse 模式（原三标签页与交互不变），`#server` / `#mysql` 可直达。
- **新增 Server 容量分析**：基于现有监控指标（`deepflow_server_monitor` / `monitor_disk` / `ingester_queue` / `server_queue` / `decoder` / `ckwriter` / `unmarshaller` / `recviver` / `querier_querier_count` / `ingester_pool` / `agent_monitor`）聚合最近 1 小时 / 6 小时 / 24 小时 / 7 天的进程 CPU、load/核、内存 RSS、主机可用内存、磁盘、Ingester / Server 队列与数据管道，输出瓶颈判断（需处理 / 需关注 / 接近阈值 / 正常）和扩容 / 处理建议。队列按全量返回，页面默认 Top 20 且支持数字列头排序；CPU 峰值、load 峰值、磁盘接近阈值、overwritten、查询延迟与解码 / 写入 / 接收错误均有明确阈值与依据。接口 `GET /api/ops-tools/capacity/server?env=&minutes=`。
- **新增 MySQL 容量分析**：复用「开源组件监控」的 MySQL 连接与 kubectl_exec / SSH 访问方式，后台只读查询 `information_schema.tables`，展示业务库数据总量、数据库汇总与表明细（Top 1000、搜索、按库筛选、排序）；数据量 = 数据 + 索引，行数为信息模式估算值；不返回密码 / 命令、不落盘、不写库。未配置时给出跳转「开源组件监控 → MySQL 配置」入口。接口 `POST /api/ops-tools/capacity/mysql/run`。
- **页面排序与无障碍**：Server 资源、队列、管道、MySQL 数据库 / 表明细支持点击数字列头排序（首次降序、再次升序，▲ / ▼ 与 `aria-sort`，Enter / 空格可触发，排序不重新请求接口；Top 20 队列先按全量排序再截取）；MySQL 表保留排序下拉并与列头同步。
- **测试 / 文档 / 部署**：新增 `tests/test_capacity_analysis.py` 7 项（Server 判断、风险、全量队列、MySQL 解析 / 截断 / 回退、复用配置不泄漏密码、失败路径）；全量 332 项测试通过；`node --check static/ops-tools.js` 通过。帮助手册、`skills/SKILL.md`、首页、landing、feature-nav 同步。Playwright 验证 1440 / 600px、模式与 hash、Server 1h/24h、MySQL 搜索筛选排序、全量 Top20 排序、无 console error 与无整页横向溢出。本地与 Demo 升级到 0.377；真实 Demo 验证 Server 返回 2 台 server / 455 个队列，MySQL 返回 4 个业务库 / 520 张表 / 1.65 GB，ClickHouse 模式保持原三标签与采集配置。

## 0.376 (2026-12-29)
- **5 组件总览排布适配**：Grafana / Kube State Metrics 退出后默认只剩 5 个组件，原 4 列网格会形成 4+1 单卡悬空。总览容器 `#cmOverviewCards` 写入 `data-count`；`data-count=5` 且 ≥1100px 时改为 6 轨 3+2 排布：第一行 Kubernetes / MySQL / Redis 三张等宽卡（各 span 2），第二行 ClickHouse / RabbitMQ 两张宽卡（各 span 3）填满整行，≥1340px 时第二行宽卡的 4 项当前指标横向排开；<1100px 仍走 2/1 列自适应。1500 / 1440 / 1366px 均能一屏展示 5 个组件。
- **测试 / 文档**：静态断言补 `[data-count="5"]` 与 `dataset.count`；Playwright 验证 1500 / 1440 / 1366 / 1280 / 1024 / 600px 排布与指标不截断。Demo 与本地均已升级到 0.376。

## 0.375 (2026-12-29)
- **Grafana / Kube State Metrics 退出监控范围**：新增 `_CM_EXCLUDED_COMPONENTS = ("grafana", "kube-state-metrics")`。`_cm_view` 不再生成这两个组件，`_cm_component_configs` / `_cm_collect_env` 过滤显式采集请求，`_cm_collect_kube_metrics` 不再映射 KSM Pod 或采集 Deployment / StatefulSet / DaemonSet / PVC 对象数；页面不再出现它们的标签、卡片、配置行与自动采集队列。旧分析器、Prometheus 行构造和 `_CM_KEY_METRICS` 保留仅供兼容历史数据与单测。`_cm_view` / 指标面板说明同步去掉 KSM 与 Grafana 采样、模板与官方模板中的 KSM 项。
- **Demo 环境采集修复**：登录 Demo 虚拟机（内部 `10.1.21.69`）排查，确认 Redis 返回 `NOAUTH Authentication required.`、ClickHouse `default` 用户认证失败、Grafana 健康检查不可达；为 Demo 补配 Redis / ClickHouse 连接密码并重新采集，两者恢复 `analysis=ok`、当前指标恢复，ClickHouse 在第二次采样后补齐 QPS 速率；运行时清理 Grafana / KSM 的旧结果与历史序列（不提交、不改变其他环境配置）。Demo 升级到 0.375。
- **测试 / 文档**：新增 `test_grafana_and_kube_state_metrics_are_not_monitored`（显式保存/采集也被过滤）、更新外部组件健康判定测试改用 etcd、更新 KSM 指标采样测试为不采集；全量 325 项测试通过。帮助手册与 `skills/SKILL.md` 同步监控范围与 Demo 修复说明。

## 0.374 (2026-12-28)
- **总览重排为「当前指标驾驶舱」**：去掉大块健康 Hero 与单行组件列表，顶部改为紧凑状态条（整体状态、正常 / 需关注 / 异常 / 未完整计数与比例条、指标来源 / 自动刷新 / 当前指标数），下方以 4 列自适应卡片（1500 / 1440 / 1366px 为 4 列，1280px 为 3 列，≤760px 单列）展示 7 个开源组件，每个组件直接显示 4 项关键当前指标与迷你趋势，1500px 宽屏首屏即可看完所有组件；异常 / 关注卡片加左侧状态色条，异常项仍单独置顶。指标来源是 `component_metrics.json` 历史快照的「最后值 + 最近 24 点」，不是额外执行命令。
- **每组件 4 项当前指标**：Kubernetes（节点 CPU / 内存 / 磁盘 / Ready）、MySQL（QPS / 连接 / 慢查询 / 数据盘）、Redis（内存 / 连接 / 命令每秒 / 键数量）、ClickHouse（QPS / 活跃查询 / 内存 / 磁盘）、RabbitMQ（消息 / 队列 / 连接 / 内存）、Grafana（HTTP 请求 / 并发 / 活跃用户 / 仪表盘）、Kube State Metrics（Pod 对象 / Deployment / DaemonSet / PVC）。`_CM_KEY_METRICS` + `_cm_key_metrics_for` 在 `GET /api/component-monitor` 中给每个组件加 `key_metrics` / `key_metrics_updated_at`；`_cm_metrics_view` 调 `_cm_view(include_key_metrics=False)` 避免重复计算。组件页顶部同步渲染同一组指标（`.cm-detail-kms`），KSM 无直接命令结果时显示 `最近指标` + `kubectl 采样`，不再误显示「尚未采集」或卡片「未启用采集」。`fmtNum` 新增 `int`（千分位）与 `rate` 格式。
- **测试 / 文档**：新增 `test_key_metrics_map_builds_glanceable_overview_readings`（rate、ratio、ClickHouse QPS 求和、KSM Deployment/DaemonSet、K8s Ready、view 集成）；静态断言更新为 `.cm-opsbar` / `.cm-comp-card` / `.cm-kms` / `.cm-km-spark` / `keyMetricsHtml` / `miniSparkSvg` 等，并确认旧 `.cm-comp-row` / `.cm-health` / `#cmMetaStrip` 已退出；更新 `help-content.html`、`skills/SKILL.md`。Playwright 验证 1500px（4 列，7 卡全部首屏）、1440px（4 列）、1366px（4 列）、1280px（3 列）、600px（单列）暗 / 浅色总览与 MySQL 组件页，0 console error、指标值无截断。

## 0.373 (2026-12-28)
- **开源组件监控页视觉重做（仅该页，其他页面不变）**：参考 `frontend-design` / `web-design-guidelines` 的设计规范，新增页面独立皮肤 `<style id="cm-redesign">`。总览从 6 张等权 KPI 卡改为「整体健康 Hero + 状态比例条 + 正常 / 需关注 / 异常 / 未完整计数」，组件列表从卡片墙改为单行组件条目（状态色点、缩略标识、摘要、关键指标、Pod / 内部状态、最近采集），标签栏加入总览 / 组件状态色点并固定吸顶；顶部增加指标来源 / 自动刷新 / 启用采集 / 管理范围上下文条。
- **组件页与配置页**：组件页头改为缩略标识 + 名称 + 状态芯片 + 摘要，元信息拆成「最近采集 / 来源 / 耗时 / 退出码 / 自动刷新」；完整采集目标与原始命令只留在「原始输出」弹窗。面板圆角、字号、图例、坐标轴与暗 / 浅色图表调色板统一；统计面板增加 sparkline；「采集状态与容量」改为可折叠 details，并记住各组件展开状态。配置表命令列只显示「默认命令 / 自定义命令」徽标（完整命令在配置弹窗），配置页说明与 Grafana 官方模板说明折叠收纳，组件行加缩略标识；全页 600px 无横向溢出、移动端标签自动换行。
- **验证 / 文档**：新增 `test_page_has_redesigned_console_layout` 静态断言，覆盖健康 Hero、组件行、状态色点、sparkline、上下文条、折叠配置与旧 `cmContext` 不再出现等；更新 `tests/test_more_tabs_static.py` 旧 ID 约束、`static/help-content.html` 与 `skills/SKILL.md`。Playwright 验证暗 / 浅色总览、Kubernetes / MySQL 组件页、配置页、配置弹窗与 600px 视口，0 console error。

## 0.372 (2026-12-28)
- **每个开源组件新增自动刷新设置**：组件配置弹窗新增「自动刷新」（`auto_refresh`）与「刷新间隔（秒）」（`refresh_interval`，30–86400，默认 60）；配置表「自动刷新」列显示「自动 60 秒 / 仅手动 / 未启用」。组件级设置保存在 `component_monitor.json`，旧配置缺省按自动开启、60 秒处理。
- **新环境默认开启自动刷新**：`access.auto_enabled` 默认 `true`、`interval_seconds` 默认 60；新环境第一次保存或首次进入组件监控时自动建立 access 记录（`_cm_ensure_env_record`），并默认给发现的组件启用采集与自动刷新（KSM 因镜像无 shell 默认不直接采集，但其对象数仍由 Kubernetes 自动采样）。后台调度 `_cm_auto_loop` 改为按组件 `refresh_interval` 与最近结果时间判断到期，只采集到期组件；组件禁用采集或关闭自动刷新时跳过。页面顶部显示刷新默认 60 秒；全局「启用后台自动采集（总开关）」和「默认刷新间隔」作为总开关 / 兜底默认值保留。
- **测试 / 文档**：新增默认自动刷新 / 组件级覆盖 / 新环境 record / KSM 默认行为 / 自动刷新 UI 字段断言；`tests/test_component_monitor.py` 更新默认启用发现的组件后 Redis 也自动采集的预期；更新 `static/component-monitor.html`、`static/help-content.html`、`skills/SKILL.md`。真实 Demo 环境补写组件 `auto_refresh=true, refresh_interval=60` 并验证后台调度按 60 秒到期执行。

## 0.371 (2026-12-28)
- **新增设计规范：纯数字列默认支持排序**：`skills/SKILL.md` §4.6 明确表格中纯数字列（计数、包量、流量 / 字节、占比 / 比例、耗时 / 延迟、丢包 / 错误数等，行号 `#` 除外）默认必须支持点击列头排序；包括首次降序 / 再次升序、▲ / ▼ 与 `aria-sort`、键盘 Enter / 空格、排序只重绘不重新请求；TopN 场景必须先排序再截取，后端需给足可排序列候选；多指标 / 占比列需同步当前口径；纯服务端分页表格在接口增加 `sort` / `dir` 后由服务端排序再分页。以流量分发总览的 `.npb-sortable` / `ovSortRows` 实现为参考。
## 0.370 (2026-12-28)
- **总览 TOP 表数字列支持排序**：Top 分发策略、Top 分发点、采集器分发 Top 的包量 / 流量 / 占比 / 发送失败计数列可点击列头排序，再次点击切换升序 / 降序；列头显示 ▲ / ▼ 与 `aria-sort`，支持键盘 Enter / 空格；排序只重绘不重新请求。采集器 Top 的「策略匹配 / 分发发送」切换会同时把排序切换到对应流量列；占比按当前指标（策略匹配 / 分发发送）的流量计算。
- **后端返回可排序的全量候选**：Top 分发策略 / Top 分发点返回按包量、按流量各 Top 50 的并集；采集器 Top 返回按策略匹配包量 / 流量、分发发送包量 / 流量、发送失败计数各 Top 50 的并集，保证按任意列排序后 Top 5 / 10 / 20 / 50 都有完整候选。
- **测试 / 文档**：`tests/test_npb_overview.py` 增加排序表头 / 排序状态静态断言；更新 `static/help-content.html`、`skills/SKILL.md`。
## 0.369 (2026-12-28)
- **开源组件监控默认改为纯命令采集**：`access.metrics_source` 新增 `command`（默认）/ `prometheus`（可选）；命令模式下页面完全不读取、不请求 Prometheus，Kubernetes / KSM / 组件 Pod 资源由 `kubectl` 与 kubelet `/api/v1/nodes/<node>/proxy/stats/summary` 采样，写入 `component_metrics.json` 历史；Prometheus 模式保留原有官方模板面板。配置页新增「指标来源」下拉（`#cmMetricSource`），选择命令采集时隐藏 Prometheus 地址 / 凭据 / 测试区域（`#cmPromFields`），选择 Prometheus 时才显示。
- **命令指标采集器**：`_cm_collect_kube_metrics` 在启用 Kubernetes / KSM 采集时运行：`kubectl get nodes` 紧凑 JSONPath 取节点容量；逐节点取 kubelet summary 的节点 CPU / 内存 / 磁盘 / 网络与 Pod CPU / 内存 / 网络；`_cm_kube_pod_phases` 增加容器重启数；`kubectl get deploy / sts / ds / pvc` 汇总 KSM 对象数；组件 Pod 资源按 Pod 列表映射回 MySQL / Redis / ClickHouse / RabbitMQ / Grafana / Kubernetes。历史新增节点 / Pod 资源面板、KSM 工作负载对象面板和组件「容器资源（kubectl / kubelet summary）」面板；KSM 内部状态在命令模式下按最近 15 分钟采集历史判定。任一命令失败只跳过该项，不影响原有状态采集。
- **测试 / 文档**：`tests/test_component_monitor.py` 新增 `metrics_source` 默认值与校验、命令模式跳过 Prometheus、命令采集器映射（节点 CPU / 内存 / 磁盘 / Pod CPU / 重启 / KSM 对象）、组件资源历史行断言；`tests/test_component_metrics_static.py` 增加命令采集来源 / 配置切换 / 新采集函数检查。Playwright 验证 Kubernetes 命令模式 16 个面板、KSM 8 个面板、MySQL 13 个面板、配置来源切换、0 console error；demo 环境已设为命令模式并采集成功。更新 `static/component-monitor.html`、`static/help-content.html`、`skills/SKILL.md`。

## 0.368 (2026-12-28)
- **总览布局调整**：策略配置问题 / 持续无流量分发数据的策略 / 流量突然掉 0 的分发策略三张卡片放到同一排（`.npb-problem-grid`，桌面 3 列、≤1100 单列），卡片内改为紧凑列表（`.npb-prob-list`），不再用宽表格塞进窄列。
- **所有 TOP 默认 Top 10，可切换 Top 5 / 10 / 20 / 50**：Top 分发策略、Top 分发点和采集器分发 Top 共用顶部「TOP 数量」按钮（`[data-npb-topn]`，默认 10，选择存 `localStorage.df_npb_topn`），切换只重绘不重新请求；后端 Top 分发策略 / Top 分发点各最多返回 50 条，采集器 Top 返回策略匹配与分发发送各 Top 50 的并集。
- **测试 / 文档**：`tests/test_npb_overview.py` 增加布局与 TOP 数量控件静态断言；更新 `static/help-content.html`、`skills/SKILL.md`。
## 0.367 (2026-12-28)
- **流量分发总览改为按分发策略 ID 聚合**：`flow_metrics.traffic_policy` 优先按 `policy_id` 匹配当前策略列表（同名不同 ID 的策略不再合并；旧版本没有 `policy_id` 标签时回退策略名）；列表外的策略 ID / 名称只在 `unknown_traffic` 单独提示，不计入策略统计。分发点流量仍按 `npb_tunnel` 归集，旧版本回退策略配置的 `NPB_TUNNEL_ID`。Top 分发策略行新增策略 ID 与采集点资源范围摘要（容器服务 / 工作负载 / POD / IP 网段范围 / VPC / 云服务器）。`skills/SKILL.md` 补充 NPB 分发策略口径：分发策略不是按业务维度，策略可指定容器服务、工作负载、POD、IP / 网段、子网、IP 范围、云服务器等资源作为采集点，采集器匹配相关流量后发给策略指定的流量消费方（分发点）。
- **采集器 Top 同时展示两套指标并支持切换排序**：新增 `traffic_policy` 按 `agent` 聚合的策略匹配流量（只统计当前策略列表中的策略），与 `deepflow_agent_npb_packet_sender` 的 `metrics.tx / tx_bytes` 分发发送量并列展示；页面按「策略匹配流量 / 分发发送流量」切换排序，占比按当前排序指标计算；KPI「采集器分发流量」同时显示匹配与发送量。总览接口 `summary` 新增 `matched_agent_packets / matched_agent_bytes / matched_agent_active / agent_total / policy_group_source`，`top_agents[]` 新增 `matched_packets / matched_bytes / matched_share` 并与发送侧字段并列；查询失败仍单独返回 `metric_errors.agent`，不把失败当 0。
- **测试 / 文档**：`tests/test_npb_overview.py` 增加同名不同 ID 流量不合并、采集器双指标与排序字段断言；更新 `static/help-content.html`、`skills/SKILL.md` 的策略口径与总览说明。

## 0.366 (2026-12-28)
- **简化 DeepFlow 跳转后的过滤条件**：服务 / 实例链接不再叠加多个条件，搜索栏只保留一个条件。
  - **服务级**：有 `auto_service` 资源 ID 时用 `auto_service = <ID>`（V7、V6 未归属业务 / 未选业务）；V6.6 业务定义服务从 SEARCH_PARAMS 只取一个代表性条件（跳过 `pod_cluster`，优先 `pod_service > pod_group > lb > auto_service > pod`，demo 的 `redis` 服务为 `pod_service : *redis*`）；都没有时用 `auto_service : *<服务名>*` 名称搜索。
  - **实例级**：Pod 实例用 `pod : <pod 名>`（按用户指定的名称搜索口径），其他实例用 `auto_instance : <实例名>`；不再追加服务条件或 `auto_instance` ID。
  - 已在 DeepFlow demo 控制台验证 `pod_service : *redis*`、`pod : ticket-redis-798d58f98d-f6nvq`、`auto_service : *redis*` 均可正常过滤；补充 `tests/test_deepflow_links.py` 的服务 ID → V6 单条件 → 名称搜索优先级及 Pod / 非 Pod 实例条件断言。
  - 更新 `skills/SKILL.md`、`static/help-content.html`；版本 0.366，发布包已重建。
## 0.365 (2026-12-28)
- **修正 0.363 的验证范围说明**：V6 的目标页（服务监控 / 调用链追踪 / 实例条件）已用浏览器打开验证；V7 只验证了页面入口与链接生成，未用控制台账号登录 DeepFlow Cloud 目标页（当前只有 API Key）。实现与帮助口径不变。

## 0.364 (2026-12-28)
- **服务墙异常态隐藏 DeepFlow 入口**：服务墙加载失败（保留 / 不保留上次数据）时隐藏顶部「DeepFlow 分析」并移除 href，避免在切换环境 / 业务失败后仍用旧链接跳转；成功渲染后恢复。

## 0.363 (2026-12-28)
- **业务全景状态 / 服务墙 / 业务健康看板增加 DeepFlow 下钻**：看到某个业务、服务、实例或异常事件后，可直接在新标签页打开 DeepFlow 对应页面继续分析。
  - **业务级**：业务全景状态卡片右上角、服务墙顶部「DeepFlow 分析」、业务健康看板顶部；V6.6 打开 DeepFlow「服务监控」并按业务 LCUUID 选中（`/universal-map/service-list?lcuuid=…`），V7.x 打开「全景拓扑」（`/universal-map/service-map?id=…`）。未归属业务没有 DeepFlow 业务 ID，不显示业务级入口。
  - **服务 / 实例级**：服务墙每张卡片、业务健康看板业务 / 服务 / 实例健康 Top 每行、服务 / 实例级异常事件；打开 DeepFlow「调用链追踪」并预置筛选条件。V7 用 `auto_service` 资源 ID（同名多个 ID 合并），V6.6 业务定义服务按其 SEARCH_PARAMS 条件转换；实例追加 `auto_instance` 资源 ID。异常事件链接按实例 → 服务 → 业务优先级选择对应入口，点击 DeepFlow 链接不会触发事件本身的下钻。
  - **时间窗口**：链接由前端 `static/deepflow-link.js` 补当前环境地址和当前窗口 `timestamp`；时间不参与服务端缓存。DeepFlow 调用链追踪与 V6.6 服务监控按该窗口打开；V7 全景拓扑以 DeepFlow 页面自身时间为准。
  - **实现 / 测试 / 文档**：后端新增 `_df_map_link` / `_df_trace_link` 等生成器，`build_report` 返回业务 / 服务 / 实例 / 异常事件的 `deepflow` 与 `service_deepflow`；业务墙 / 服务墙 / 看板页面接入并保持整卡点击；新增 `tests/test_deepflow_links.py`（10 项）；更新 `skills/SKILL.md`、`static/help-content.html`。Playwright 实测 demo（V6）的业务监控 / 调用链追踪 / 实例条件链接与卡片点击；Cloud Sandbox（V7）验证了业务 / 服务 / 实例 / 异常事件的入口与链接生成（本机只有 V7 API Key，没有控制台账号，未登录打开目标页）。

## 0.362 (2026-12-28)
- **开源组件监控改为 Grafana 风格指标面板**：每个组件标签页先展示时间序列 / 统计值 / 仪表条面板（带图例当前值、坐标轴单位、悬浮提示、12 列栅格、760px 单列），再展示原有「采集状态与容量」；支持最近 15 分钟 / 1 小时 / 6 小时 / 24 小时范围与 30 秒 / 1 分钟 / 5 分钟 / 关闭自动刷新（记 localStorage）。Kubernetes / KSM / 各组件容器资源来自 Prometheus（cAdvisor + kube-state-metrics），MySQL / Redis / ClickHouse / RabbitMQ / Grafana 的命令指标来自采集历史；检测到对应 exporter 时自动追加 Grafana 官方模板面板（MySQL 7362 / Redis 763 / RabbitMQ 10991 / Kubernetes 15757 / KSM 25091），未检测到时只显示容器资源与命令历史并给出提示。
- **Prometheus 指标源配置**：配置页新增 Prometheus 地址、可选 Basic Auth 用户名 / 密码、Bearer Token、TLS 校验与「测试连接」；密码 / Token 只写不读，视图只返回是否已保存。新增 `GET /api/component-monitor/metrics` 与 `POST /api/component-monitor/prometheus/test`。未配置或不可达时页面仍显示命令采集历史，不伪造曲线。
- **命令指标历史**：每次组件采集成功后把可数值化指标写入 `DATA_DIR/component_metrics.json`（0600、`.gitignore` 排除、48 小时滚动 / 每序列最多 2400 点）；MySQL 默认命令增加 `SHOW GLOBAL STATUS` 计数器，ClickHouse 默认查询增加 system.metrics / events / asynchronous_metrics，RabbitMQ 默认命令改用 `--formatter=json` 并兼容旧文本，Grafana 默认命令增加 `/metrics` 抽样；旧默认命令自动升级，自定义命令不动。
- **修复 Kubernetes 采集截断与误报**：默认 `get nodes -o json` 在 40000 字节输出上限下会被截断，导致内部指标一直显示未完整监控；现改为紧凑 JSONPath（节点 / Ready / 容量 / 可分配 / 版本 / 压力），分析器同时兼容旧 JSON 与 `-o wide`。`build_env_dependencies` 在 kubectl 可用时用当前 Pod phase 校正 DeepFlow 清单：删除过期 Pod、忽略 Succeeded、超过 24 小时的 Failed Pod 不再算当前异常，Pending / Unknown 计为未知；KSM 镜像无 shell 时，Prometheus 已采集 `kube_pod_info` / `kube_node_info` 即视为已监控。
- **测试 / 文档**：`tests/test_component_monitor.py` 新增紧凑节点解析 / 历史记录与 QPS 差分 / RabbitMQ JSON / Prometheus 面板序列化 / Prometheus 凭据只写不读等 6 项；新增 `tests/test_component_metrics_static.py`（页面面板 / Prometheus 配置 / 新接口 / `.gitignore` / 文档）；`tests/test_component_monitor.py` 更新 Kubernetes 默认命令断言。更新 `static/component-monitor.html`、`static/help-content.html`、`skills/SKILL.md`、`install_README.md`、`online-install.sh`、`AGENTS.md`。Playwright 验证 Kubernetes 22 面板 / MySQL 12 面板 / KSM 17 面板、范围切换、Prometheus 测试连接、600px 无横向溢出、0 console error。
## 0.361 (2026-12-28)
- **「分发链路诊断」改为「流量分发分析」**：`/npb-check.html` 功能名、首页卡片、产品介绍页、功能切换下拉、帮助手册与运维工具入口同步更名；页面改为两个标签页：**流量分发总览**（默认，hash `#overview`）与**分发链路诊断**（原功能，hash `#diag`）。原页面环境 / 时间选择器保留，时间选择器改动时总览自动重载、诊断不自动执行；进入页面不会自动请求 `/api/npb-check`。
- **新增流量分发总览**：展示分发策略数量（启用 / 有效 / 分发处理）、分发点数量（被启用策略引用 / 未被引用）、策略匹配流量（`flow_metrics.traffic_policy` Sum packet / byte）、采集器分发发送（`deepflow_agent_npb_packet_sender.metrics.tx / tx_bytes`），以及 Top 分发策略、Top 分发点、采集器分发流量 / 包量 Top；列出启用策略配置无效 / 分发点缺失、**持续无流量分发数据的策略**（启用且分发处理，回看最近 7 天；当前窗口更长时取当前窗口）与**流量突然掉 0 的分发策略**（上一等长窗口 >0、当前窗口 0）。Top 分发策略只统计当前策略列表中的策略名，列表外流量名称单独提示；分发点流量优先按 `traffic_policy.npb_tunnel` 标签归集，旧版本回退到策略配置的分发点。`tx_dropped` 只展示为发送失败计数，不等同分发丢包。策略后的「诊断」按钮切到诊断标签页并立即自检该策略。
- **接口 / 测试 / 文档**：新增 `GET /api/npb-overview?env=&minutes=/start=/end=`（登录保护，返回 `summary / top_policies / top_tunnels / top_agents / no_traffic / dropped_to_zero / config_issues / unknown_traffic / metric_errors / resource_errors`）；指标查询失败单独返回错误，页面不把失败当 0。更新 `static/npb-check.html`、`static/index.html`、`static/landing.html`、`static/feature-nav.js`、`static/help-content.html`、`static/ops-npb.html`、`static/ops-tools.html`、`install_README.md`、`skills/SKILL.md`。

## 0.360 (2026-12-28)
- **下载入口提供 Linux 在线安装 / 升级命令**：产品介绍页「部署与下载」新增命令卡，功能首页「下载安装包」菜单末尾显示同样命令并可一键复制（`curl -fsSL <当前访问地址>/install.sh | sudo bash`；非 root 去掉 `sudo`）。新增公开 `GET /install.sh`，返回 `online-install.sh` 引导脚本；脚本从同一实例下载 Linux 包并校验 SHA256，自动判断首次安装（调用包内 `install.sh`）或已有安装（root systemd / 用户 systemd / 后台 PID）并安全升级：停服务 → 备份运行时数据、旧代码、现有 unit 与旧 tar → 只替换代码 → 按原方式重启；不改写 unit / nginx / 防火墙，不覆盖配置和记录；启动失败自动回滚。相同版本默认跳过，`--force` 强制；备份目录可 `DF_BACKUP_DIR` 指定；找不到可管理服务时中止。
- **服务端 Host 校验与公开范围**：引导脚本内嵌地址只接受可验证的 Host，非法 Host 回退 `127.0.0.1:PORT`；`/install.sh` 公开但不暴露配置 / 凭据，其他 API 登录保护不变。`install.sh` 安装时复制 `online-install.sh`，新版本继续提供最新在线引导脚本。
- **测试 / 文档**：新增 `tests/test_online_install.py`（静态检查 + 真实后台安装升级集成测试：备份、保留 settings、替换 VERSION、重启新进程）与 `/install.sh` 未登录访问测试；更新 `install_README.md` §2.2 / §3 / §7、`README.md`、`DEPLOY.md`、`static/help-content.html`、`skills/SKILL.md`。在线安装 / 升级仅支持 Linux，Windows 仍下载安装器 / 便携版。

## 0.359 (2026-12-28)
- **环境同步规则**：在 `AGENTS.md` 与 `skills/SKILL.md` 记录：后续所有涉及按环境保存的改动（巡检项执行设置、SSH / kubeconfig、开源组件监控、ClickHouse 容量采集、探针任务等）必须同时同步到 `id=demo` 的 DeepFlow Demo 环境；纯页面 / 后端代码改动对所有环境生效。本次仅补文档规则，运行行为不变。

## 0.358 (2026-12-28)
- **修复巡检设置页标签 / 输入框排版**：0.354 把巡检设置从弹窗搬进页面标签页时，表单字段仍沿用只作用于 `.modal form` 的样式，导致 `row1 / row2` 中的 label 与 input 挤在同一行、无间距；现改为页面级 `.ev-field` / `.ev-field-grid` 表单体系：label 单独一行、输入框统一 `34px` 高、`2 / 3` 列网格、移动端单列，说明改为独立的 `.ev-settings-note` 说明块，子页签改为下划线式。
- **巡检项执行设置可读性**：23 个检查项按 系统 / Web / 监控 分组展示（组头含数量），每行标题 / 类型标签 / 执行方式下拉对齐，选择 SSH 后节点 / 目录 / 命令字段按 2 列展开；顶部摘要显示「全部使用平台默认 / 已自定义 N / 23 项」。页面保存栏恢复为表单底部常规布局，不再粘在视口底部遮挡内容。
- **验证 / 文档**：`tests/test_more_tabs_static.py` 新增设置表单结构回归断言（禁止设置页再使用 `.modal` 专用 `row1 / row2`，要求 `.ev-field-grid` / `.ev-field.ev-check` / `.ev-settings-lead` / `.ev-settings-note`）；Playwright 验证浅色 / 深色、1600px 桌面与 600px 移动端：四个设置子页签正常、SSH 字段展开、`documentElement.scrollWidth == innerWidth`、0 console error。`skills/SKILL.md` 同步版本号。

## 0.357 (2026-12-28)
- **开源组件监控的 Kubernetes 配置与系统状态巡检共用**：配置页新增「Kubernetes 配置（与系统状态巡检共用）」区域，字段与系统状态巡检的「DeepFlow 集群 kubeconfig」完全一致（启用 DeepFlow 集群 kubectl、执行节点、kubectl 路径、kubeconfig 路径、Context），并提供与巡检相同的「测试 kubeconfig」；保存 / 测试分别复用 `POST /api/env-inspection/kube` 与 `POST /api/env-inspection/kube/test`，直接读写环境配置，两处互相同步。组件监控不再另外保存 `kubectl / kubeconfig / context`，`access` 接口只保留 SSH 直连与后台采集配置。
- **kubectl / kubectl exec 使用共享 K8s 配置**：采集时执行节点、kubectl、kubeconfig、context 来自环境 `kubeEnabled / kubeHost / kubectlPath / kubeconfigPath / kubeContext`，SSH 用户 / 端口复用系统状态巡检的 `sshUser / sshPort`；组件级 SSH 覆盖只影响 SSH 模式。`kubeEnabled=false` 时 kubectl / kubectl exec 直接报「未启用 DeepFlow 集群 kubectl 配置」，不执行命令；SSH 直连不受影响。`GET /api/component-monitor` 新增 `kube` 与 `env_ssh`，便于页面展示共享配置和当前 SSH 身份。
- **测试 / 文档**：`tests/test_component_monitor.py` 新增共享 K8s 配置暴露、kubectl / kubectl exec 使用环境 kubeHost + SSH 用户/端口且忽略组件级 SSH 覆盖、kubeEnabled 关闭时拒绝 kubectl 采集、旧 access K8s 字段被丢弃等断言；`tests/test_more_tabs_static.py` 校验 K8s 共用配置字段 / 保存测试按钮 / 接口与 K8s 配置不再有第二份字段；`static/help-content.html`、`skills/SKILL.md` 同步配置入口、共享语义与启用开关行为。

## 0.356 (2026-12-28)
- **容量趋势图缩小**：ClickHouse 容量趋势折线图的 SVG 高度从 230 改为 150（桌面约 220px 高），并压缩趋势工具行上下间距，减少首屏占用。

## 0.355 (2026-12-28)
- **容量总览精简**：去掉「ClickHouse 数据总量 / 净增长 / TTL 覆盖」KPI 行、诊断详情 / 风险提示和 TTL 覆盖提示；容量构成条图例统一为「ClickHouse 数据总量 / 其他占用 / 剩余」并给图例加 `title` 解释（其他占用 = 磁盘已用 − ClickHouse 数据总量，含 system 库、非活跃 part、日志或其他应用文件）；右侧 chips 只保留节点、未计入磁盘和净增长。
- **定时采集设置扩展**：配置页支持「按间隔 / 每天定时 / 每周定时」三种方式，按方式显示间隔、时间（服务器本地时区）和星期多选；保存字段 `schedule_mode / schedule_time / schedule_weekdays`，后端由 0.354 的 `_ck_schedule_due` 判别到期（interval 满间隔、daily 每天指定时间、weekly 指定星期指定时间）。
- **测试 / 文档**：更新 ClickHouse 静态测试（无 KPI / 诊断元素、新增调度控件与字段）、`tests/test_clickhouse_capacity.py` 增加调度配置与到期用例；帮助手册 / `skills/SKILL.md` 同步。

## 0.354 (2026-12-28)
- **系统状态巡检合并为三标签页**：原「巡检总览 / 巡检明细 / 服务器巡检」合并为「巡检结果」同页（总览 KPI 在上、明细清单居中、服务器命令巡检在明细卡片底部按主机展示；逐项 SSH 结果同时展示在对应检查项和服务器区）；「巡检设置」改为页面标签页，内含定时巡检 / 服务器命令巡检 / DeepFlow 集群 kubeconfig / 巡检项执行四个子页签；移除顶部「定时巡检」「巡检设置」按钮及两个弹窗。URL hash 改为 `#result/#history/#settings`，旧 `#overview/#details/#server` 映射到 `#result`；「立即巡检 / 导出报告」仍常驻标签栏右侧。
- **逐项巡检执行设置**：`environments.json` 新增按环境保存的 `checkSettings`，每个检查项可设为自动 / SSH 命令 / 人工确认；SSH 模式可指定目标节点、检查目录、单行执行命令，命令支持 `{path}` 占位符，命令留空但填写目录时默认检查目录下 24 小时内是否有文件更新（用于 MySQL 备份等按节点 + 目录检查）。新增 `POST /api/env-inspection/checks`，`GET /api/env-inspection` 返回 `check_settings` 与 `check_items`；巡检记录新增 `check_settings / check_results`，SSH 未启用或失败标「无法检查」而不是通过。设置页支持从最近巡检结果回填 server 主机候选。
- **测试 / 文档**：新增 `tests/test_inspection_check_settings.py`（7 项：校验 / 归一化、保留旧设置、目录命令与 `{path}` 替换、manual / SSH 覆盖、目录配置在巡检中的实际生效）；`tests/test_more_tabs_static.py`、`tests/test_p1_static.py` 适配三标签页与逐项设置；`static/help-content.html`、`skills/SKILL.md` 同步页面结构、hash、接口与口径。

## 0.353 (2026-12-28)
- **开源组件监控改为「总览 + 每个组件一个标签页 + 配置」**：标签由组件发现结果动态生成（总览 / MySQL / Redis / ClickHouse / RabbitMQ / Grafana / Kube State Metrics / Kubernetes / 配置），支持 `#overview`、`#c-<组件>`、`#config` 直达；旧 `#status` 映射到总览，非法 hash 归一到 `#overview`。总览给出 6 张 KPI（组件 / 正常 / 需关注 / 异常 / 未完整监控 / 后台采集）、异常与关注项、可点击组件卡片；每个组件标签展示 Pod 与内部状态、运行状态 / 容量 / 高可用等分组、最近采集信息与「立即采集 / 配置 / 原始输出」。未采集内部指标的组件计入「未完整监控」而不是正常。
- **连接参数与命令模板**：每个组件新增 host / port / user / password / db / url / data_dir 连接参数；配置弹窗按组件动态展示，配置页新增逐组件连接与采集配置表。密码只写不读（接口只返回 password_set，留空保留，勾选清除才清空），命令保存含 `{host}` 等占位符的模板，执行前替换；结果文件与界面中的命令先脱敏；MySQL 在 `kubectl exec` 下未填密码时仍回退 Pod 内 `$MYSQL_ROOT_PASSWORD`。旧默认命令自动升级到新的结构化默认命令（MySQL 的 SSH 模式不自动升级，需点「填入当前方式默认命令」确认）。
- **结构化分析与 MySQL 容量 / 高可用**：默认命令改为可解析的 key/value 输出，后端新增 `_CM_ANALYZERS` 和 `_cm_analyze`，解析 MySQL（连接数 / 数据量 / 库容量 Top / 数据盘 / `SHOW REPLICA STATUS` 或 `SHOW SLAVE STATUS` 的 IO·SQL 线程 / 延迟 / 错误 / `SHOW REPLICAS` 或 `SHOW SLAVE HOSTS` 的主节点从节点数）、Redis（内存 / 连接 / 键 / 主从 / 持久化 / 驱逐 / 拒绝连接）、ClickHouse（容量 / 磁盘 / 表 Top / system.replicas 复制队列与延迟 / 只读副本）、RabbitMQ（队列 / 集群节点 / 告警）、Grafana、Kube State Metrics、Kubernetes、etcd、Elasticsearch；自定义命令无法识别时退回退出码与原始输出并标「未完整监控」。阈值固定：连接数 75%/90%、磁盘 80%/90%、MySQL 复制延迟 60s/300s、ClickHouse 复制队列 100/1000；单节点或未配置复制不算异常。
- **接口 / 存储**：`GET /api/component-monitor` 的 components 增加 `analysis / overall_state / config.conn / conn_fields / command_display / command_is_default`，并返回 `overview / alerts`；原 access / save / collect 接口与登录守卫不变。访问配置、组件连接参数（含明文密码，文件 0600）、命令模板与最近结果保存在 `DATA_DIR/component_monitor.json`。
- **测试 / 文档**：`tests/test_component_monitor.py` 新增连接参数校验、密码只写不读 / 脱敏、占位符解析、旧默认命令迁移、MySQL 容量与复制异常 / 主节点从节点 / 只读字段、Redis / ClickHouse / RabbitMQ / Kubernetes 分析、部分解析但命令失败仍标异常、外部实例无 Pod 仍可正常、总览聚合（共 19 项）；`tests/test_more_tabs_static.py` 更新为动态总览 / 组件 / 配置标签与连接配置表断言；`static/help-content.html`、`skills/SKILL.md` 同步新结构、分析口径、阈值与密码处理。Playwright 使用真实页面 + 模拟组件视图验证：9 个标签、总览卡片、MySQL 标签运行状态 / 容量 / 高可用、配置表与弹窗连接字段、`#c-redis` 直达、`#status` 兼容、非法 hash 归一、600px 无横向溢出、0 console error；另用临时 MySQL 8.4.8 / ClickHouse 24.8.14 / Redis 8.6.1 容器实际执行默认采集命令并解析（发现并修复 `@@uptime` / `@@threads_connected` / `system.replication_queue.queue_size` 在真实版本不可用的问题）。

## 0.352 (2026-12-28)
- **ClickHouse 容量总览重新设计**：以一个大号「监控数据磁盘使用率」+ 三段容量构成条作为视觉中心；下方只保留「ClickHouse 数据总量 / 净增长 / TTL 覆盖」3 个指标；节点状态、未计入磁盘、风险数量用 chips 呈现，insights / 风险提示默认折叠到「诊断详情」，点击风险 chips 可展开。节点容量表与趋势、库表、分区弹窗口径不变。文档 / 静态回归断言同步。

## 0.351 (2026-12-28)
- **云平台密钥解密支持多个本机 CA 候选**：此前默认只读 `/run/secrets/kubernetes.io/serviceaccount/ca.crt`，systemd 部署或工作台不在控制器 Pod 内时该路径通常不存在，只能手工上传。现按顺序探测本机候选：`/run/secrets/kubernetes.io/serviceaccount/ca.crt`（控制器权威路径）、`/etc/kubernetes/pki/ca.crt`（kubeadm 节点集群 CA）、k3s / RKE2 的 `server-ca.crt`、k0s 与 MicroK8s 的集群 CA；GET `/api/ops-tools/cloud-key` 返回 `candidates`（路径 / 是否可用 / 大小）与 `default_paths`，默认模式页面列出候选（不可用置灰）并可选择，POST 新增 `ca_candidate`（仅接受 GET 返回的候选索引），响应新增 `ca_path`，PKCS#7 填充失败会显示本次使用的 CA 路径。候选只有在工作台与控制器处于同一集群 / 主机环境时才匹配，跨集群 / 托管集群仍以上传或粘贴控制器实际使用的 `ca.crt` 为准；显式设置 `DF_CLOUD_CA_PATH` 后只检测该路径，不再探测其他候选。
- **测试 / 文档**：`tests/test_cloud_key_decrypt.py` 新增多候选选择、无可用候选、显式路径禁用回退、`ca_path` 回显与页面静态断言（共 13 项）；`static/help-content.html`、`static/ops-key.html`、`static/ops-tools.html` 与 `skills/SKILL.md` 同步候选顺序、匹配前提与选择方式；Playwright 验证默认候选选择、解密成功与切换上传模式后候选控件隐藏。

## 0.350 (2026-12-28)
- **ClickHouse 表明细第一列限宽**：`#ckTable` 的「数据库 / 表」列设置 340px 上限，长表名使用省略号并在单元格 `title` 中保留完整名称；避免第一列占满表格把大小 / 行数 / 分区 / TTL 等列挤到右侧。操作列设置 64px 最小宽度并禁止「分区」按钮换行。静态回归断言同步。

## 0.349 (2026-12-28)
- **修复旧版 OpenSSH 下巡检 / kubectl 测试失败**：本机 ssh 客户端低于 7.6 时不支持 `StrictHostKeyChecking=accept-new`，会直接以退出码 255 报 `unsupported option "accept-new"`，导致「测试 kubeconfig」和服务器命令巡检全部失败。`_inspection_ssh_hostkey_option` 现按 `ssh -V` 结果选择：新客户端继续用 `accept-new`；旧客户端对已记录主机继续严格校验（`yes`），仅对首次连接的主机按 TOFU 用 `no` 接受，兼顾可用性与主机密钥变更检测。`_inspection_ssh_exec`、kubectl 测试与开源组件监控共用该路径。
- **测试 / 文档**：新增 `tests/test_ssh_inspection_compat.py` 覆盖新旧客户端与已记录 / 未知主机四种组合；`static/help-content.html`、`skills/SKILL.md` 同步兼容说明。采集器安装页仍要求 OpenSSH 7.6+（未改变该门槛）。

## 0.348 (2026-12-28)
- **容量磁盘范围改为「监控数据所在磁盘」**：此前若 `/var/lib/clickhouse/` 与 `/var/lib/clickhouse_storage/` 位于不同挂载点，会把两块盘相加；现在按 `system.parts` 各 disk 上的非 system active part 数据量识别实际存放监控数据的磁盘，只统计这些磁盘的容量，只存 system 库 / 测试数据 / 未使用的磁盘不计入（无数据或旧数据结构时回退全部本地磁盘）。同一文件系统上的多个 disk 仍按文件系统去重。新增 `disk_scope / disk_selected_count / disk_excluded_count / disk_data_bytes / disk_active_bytes`，节点表、容量构成、insights 显示纳入 / 未计入的磁盘数量；KPI 改为「监控数据磁盘总量」，容量构成与「其他占用」按容量范围内的数据计算。
- 根因示例：demo 的 default 只存 system 库，监控数据全部在 path_0；两个 disk 恰好共用 /dev/vda1，因此本机容量仍为每节点约 196.7 GB。挂载点分离的环境将只取 path_0 所在挂载点，不再把只存 system 的 default 分区算入。
- **测试 / 文档**：`tests/test_clickhouse_capacity.py` 新增 `disk_usage` 假节点与「监控数据磁盘范围」用例（共 16 项）；`static/help-content.html`、`skills/SKILL.md` 同步新口径。

## 0.347 (2026-12-28)
- **容量总览与节点标签页合并**：ClickHouse 容量分析改为三个标签页（容量总览 / 库表排行 / 采集配置）；原「节点」表并入容量总览，容量总览新增「容量构成」条与 6 个 KPI（本地磁盘总量 / ClickHouse 数据总量 / 磁盘已用 / 剩余可用 / 净增长 / TTL 覆盖），节点表增加数据量占比、磁盘分段条与其他占用，采集失败节点仍在表内显示原因。旧 hash `#nodes` / `#partitions` 自动映射并归一化。
- **库表行「分区」改为弹窗**：在库表排行点击「分区」打开 `#ckPartModal`，弹窗内展示按天 / 按分区柱状图、分区明细表、时间范围、TTL 与节点分布；不切换标签页，支持关闭按钮、点击遮罩与 Esc。原「分区分布」标签页移除。
- **本地磁盘总量虚高根因与修复**：demo 的 ClickHouse 节点把 `default=/var/lib/clickhouse/` 与 `path_0=/var/lib/clickhouse_storage/` 两个 `system.disks` 挂载到同一文件系统（`/dev/vda1`），原实现按磁盘逐个相加，本地磁盘总量被重复计算（demo 显示约 845 GB，实际约 422 GB）。`_ck_parse_disks` 现按 total_space / free_space 识别同一文件系统（标记 `duplicate_of`），`_ck_disk_summary` 只计一次并输出 `disk_count / disk_fs_count / disk_merged_count`；`_opt_ck_view` 对旧 `latest` 幂等重算，升级后无需等待下次采集即显示正确总量（旧快照未保存 disks，无法回补）。页面和 insights 显示去重说明，并区分「ClickHouse 活跃数据」与「其他占用」（system 库、非活跃 part、日志或其他应用文件）。
- **文档 / 测试**：`static/help-content.html`、`skills/SKILL.md` 同步三标签页、总览合并、分区弹窗与磁盘去重口径；`tests/test_clickhouse_capacity.py` 新增同文件系统去重与旧 latest 重算 2 项（共 15 项），`tests/test_more_tabs_static.py` 更新 ClickHouse 标签 / 弹窗断言。验证：真实 demo 节点 `system.disks` 与 `df`（/dev/vda1 197G）核对，接口 / 页面 / 弹窗 / 600px 响应式与全量 unittest。

## 0.346 (2026-12-28)
- **Linux 非 root 安装**：`install.sh` 不再强制 root。普通用户直接 `bash install.sh`（不要加 `sudo`）即可安装，默认目录 `$HOME/DeepFlow-dashboard`；root 默认仍为 `/opt/DeepFlow-dashboard`。非 root 只能监听 ≥1024 端口，脚本会校验并给出明确提示；`sudo` 报「用户 xxx 无权以 root 的身份执行 ...」时可按 `install_README.md` §2.1 免 sudo 安装。
- **非 root 服务托管**：能连接 `systemd --user` 且当前用户已开启 linger 时，写 `~/.config/systemd/user/${SERVICE_NAME}.service` 并 `systemctl --user enable --now`（`WantedBy=default.target`）；连接不到用户级 systemd 或未开启 linger（此时用户级服务会在注销时停止）时用 `nohup` 后台启动，PID / 日志写入 `APP_DIR/deepflow-dashboard.pid` / `deepflow-dashboard.log`，重跑会先校验 PID 对应进程再停旧 PID 启动，避免陈旧 PID 误杀无关进程。需要用户级服务常驻时先 `sudo loginctl enable-linger <user>` 再重跑脚本；root 仍注册系统级 `/etc/systemd/system/` 服务。
- **安装参数校验 / 原地安装**：校验 `PORT`、`HOST`、`SERVICE_NAME` 与 unit 路径字符；`APP_DIR` 等于包目录时跳过复制（避免 `cp` 自己），模板生成不会覆盖已有配置；unit 的 `WorkingDirectory=` 保持无引号（systemd 不会去引号），`ExecStart=` / `Environment=` 加引号以支持带空格路径。
- **文档 / 测试**：`install_README.md` 新增 §2.1 非 root 安装、§7.6 非 root 升级 / 备份 / 回滚 / 卸载；`README.md`、`DEPLOY.md`、`skills/SKILL.md`、`static/help-content.html` 同步；`.gitignore` 忽略 `deepflow-dashboard.pid`；新增 `tests/test_install_nonroot_static.py`，更新版本断言。验证：`bash -n install.sh`；`setpriv` 以 `nobody` 实跑后台模式（PID 存活、健康检查 200、重跑替换旧进程），`systemd-analyze verify` 校验 root / 用户级 unit（含含空格路径），root 模式用桩 `systemctl` 验证生成 unit；全量 unittest 通过。

## 0.345 (2026-12-27)
- **异常事件维度提示**：每条异常事件新增 `dimension`（`business` / `service` / `instance` / `global`）与 `baseline`，页面在标题前显示「业务维度 / 服务维度 / 实例维度 / 全局维度」标签；业务 / 服务标签仍可点击下钻。
- **聚合事件来源归因**：选中业务时业务汇总事件不再只隐藏到 `band_issues`，也进入异常事件列表，并附 `contributors`（相对事件基线增量的前 3 个来源，含占比与峰值）；业务事件主要来源为服务、服务事件主要来源为实例。最大来源占比不足 15% 时不输出，避免把分散流量硬指认成单一对象。
- **服务 → 实例下钻**：选中服务后新增实例级异常检测（`auto_instance`，含实例 P95 与重传率），服务级事件同步列出主要来源实例，事件列表可同时看到服务维度与实例维度。
- **前端 / 文档**：`app.js` 增加 `issueDim` / `issueContributors` 渲染维度标签与来源 chips，业务汇总里的来源服务可点击筛选；汇总阴影带按维度过滤；`dashboard.html` 提示、帮助手册与 `skills/SKILL.md` 同步口径。新增 `tests/test_issue_dimensions_static.py`。
- 验证：`python3 -m unittest tests.test_issue_dimensions_static -v`；真实 `b6e28087` + `biz=__unassigned__`：错误率 2.91% 汇总事件的主要来源按增量显示 mysql / d61381225 等；`service=product-catalog` 同时返回 service / instance 维度事件，demo（V6.6.9）保持 business 维度。

## 0.344 (2026-12-27)
- **P1 前端修复**：
  - 无 DeepFlow 环境时安装包管理可用：`#installPkgModal` z-index 45→48（高于空环境引导层 45、低于确认框 50）；`env-guide.js` 在含 `#installPkgManageBtn` 的页面（`/ops-install.html`）增加「先管理安装包（无需环境）」入口，点击直接打开弹窗，确认框仍叠在最上层。
  - 报表推送接收人：新增「发送给全部启用的接收人」`#rptAllRcpts` 与 `recipient_mode: all|selected`；`selected` 且启用/测试发送时无接收人被前端拦截，`enabled=0` 且不选接收人允许保存关闭；后端 `_report_mail_save` / `_report_mail_targets` 同步区分 all/selected 并兼容旧配置/旧请求（无 mode 时 ids 非空=selected、空=all），显式 selected+启用+无有效接收人返回 400；不再出现“全不选却群发/测试给全部”。
  - 组件监控：复制 stdout 新增 Clipboard → `execCommand("copy")` 降级与失败提示（输出弹窗内 `#cmOutputMsg` + `#cmMsg`，无未捕获 Promise）；切换环境立即清空旧 KPI/表格/提示，加载失败显式错误空态，切回成功清旧错误。
  - 运营分析（已回退单页）：错误态补清 `#searchSummary` / `#searchNotes` / `#apiMeta` / `#userUsageErr`，不残留上一窗口/环境数据。
  - 系统状态巡检：加载失败在标签栏下方显示跨标签可见错误条 `#insLoadError`（`role=alert`），清空 `selectedId`/旧记录并禁用「导出报告」，成功加载隐藏错误条并恢复；`selectRun`/`runInspection` 失败复用错误条。
- **P1 后端安全 / 权限 / 安装默认**：
  - HTTP 加固：`Handler.timeout=15`；`_build_http_server` 限制并发连接 64（`DF_MAX_CONNECTIONS`，超限 503）；JSON 请求体上限 32MB（413「请求体过大」）、拒绝负/非法 `Content-Length`（400）、读 body 超时 408；除 `/api/login`、`/api/logout` 与原始流上传外，未登录 POST 在读取 body 前直接 401。
  - 登录限速：同一来源 10 分钟内连续失败 8 次 → 429 + `Retry-After`（默认锁 5 分钟，成功登录清零；经本机反代时优先 `X-Real-IP`、否则取 XFF 最后一跳，不信任客户端自填第一跳）。
  - CSRF：所有 POST/DELETE（含登录、安装包上传）校验 `Sec-Fetch-Site`（`cross-site`/`same-site` 拒绝）与 `Origin`↔`Host`（host/端口；`null`/非法拒绝），不通过返回 403「跨站请求被拒绝」；无 `Origin`/`Sec-Fetch-Site` 的 CLI/API 调用不受影响。
  - 安全响应头：`X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`、`Referrer-Policy: same-origin`；本机反代 `X-Forwarded-Proto: https` 时登录/访客 Cookie 加 `Secure`。
  - 权限收紧：运行时 JSON（settings/environments/sessions/ops_tools/probe/inspections/changes/upgrade_compare/component_monitor/clickhouse/安装记录/巡检记录）写入前 chmod 0600；启动时 `_harden_data_perms()` 收紧已有敏感文件；`install.sh` 设 `APP_DIR` 0700、配置文件 0600。
  - 默认安装：`install.sh` 默认 `HOST=127.0.0.1`（直接对外须显式 `HOST=0.0.0.0` 并配防火墙/HTTPS/反代），不再打印默认明文口令，只提示默认账号 `admin` 并要求首次登录后立即改密。
  - `.gitignore` 增加 `*.tmp`（原子写临时文件，避免崩溃残留被误提交）。
- **P1 升级 / 备份 / 回滚文档**：`install_README.md` 重写升级、备份、回滚、卸载与安全章节（升级前备份命令/恢复步骤、保留旧 tar、显式 `HOST=127.0.0.1`、保留自定义 unit、回滚步骤、权限核查）；`DEPLOY.md` 更新生产部署事实与操作；`README.md`、`skills/SKILL.md`、帮助手册同步安全默认、登录限速/CSRF、权限、P1 行为口径与常见问题；`SKILL.md` 修正 `server.py` 行数、冒烟版本示例等过时项；`dist` 保留最近 3 个 Windows 版本 + 最新 Linux tar（旧包 0.204–0.340 已清理；0.344 发布后保留 0.342–0.344）。
- **测试**：新增 `tests/test_security_hardening.py`（13 项：CSRF/限速/IP 来源/报表模式/HTTP 头/Cookie Secure/body 上限/负长度/先鉴权/0600/连接上限）与 `tests/test_p1_static.py`（11 项：安全常量、install 默认、`.gitignore`、前端 P1、文档口径）；全量 **228 项通过**；`node --check`（页面内联脚本 + `env-guide.js`/`ops-tools.js`）、`git diff --check`、HTMLParser 校验通过；Playwright 验证浏览器登录（CSRF 放行）、报表 all/selected/空选拦截、运营错误态清理、巡检失败提示/导出禁用、无环境引导层入口与弹窗层级等，0 pageerror / 0 非预期 console error。

## 0.343 (2026-12-27)
- **文档/测试修正**：清理 `skills/SKILL.md` 中 0.341 运营分析五标签页的残留描述（`#opsTabs` / `#opsRefreshBtn` / `#opsPaneReport` / hash `#users...` 等），与 0.342 已回退的单页 + 报表推送弹窗实现保持一致；`tests/test_more_tabs_static.py` 增加反向断言，防止 SKILL / help 再残留运营标签页旧口径。
- 验证：全量 unittest 204 项通过；其他功能与发布物无变化（版本号仅随本次修正递增）。

## 0.342 (2026-12-27)
- **回退平台运营分析标签页**：0.341 的五标签页版本（用户活跃度 / 功能使用 / API Top / 数据输出 / 报表推送）实际使用不如原单页顺手，按反馈将 `static/operations.html` 回退为 0.340 的单页布局 + 顶部「报表推送」弹窗（`#opsSetModal` / `#rptForm` / `showOpsSet`）；环境、时间范围、6 个 KPI 与用户活跃度 / 功能使用 / API 调用 Top / 数据输出监控 / 报表推送恢复同页滚动，`#moduleUserSel` / `#apiUserSel` 局部刷新、错误提示、空态、旧弹窗 Esc/遮罩关闭与原行为不变；不再有 `.df-tabbar` / `data-ops-tab` / `opsPane*` / `opsRefreshBtn` / 运营页 hash 标签逻辑。
- **保留 0.341 的其他三页标签页**：系统状态巡检、开源组件监控、ClickHouse 容量分析继续使用共享 `.df-tabbar/.df-tabs/.df-tab/.df-pane/.df-tab-actions`；共享样式不改，只移除平台运营分析的使用与文档描述。
- **文档与测试**：帮助手册、`skills/SKILL.md` 的运营分析章节恢复 0.340 口径（报表推送弹窗、单页展示），FAQ 说明「平台运营分析 0.341 曾改标签、0.342 已回退」；`tests/test_more_tabs_static.py` 更新为验证其余三页复用共享标签、运营页已恢复单页 + 弹窗且无标签残留、文档口径一致。全量 unittest 204 项通过；`node --check`、HTMLParser 校验通过；Playwright 验证运营页恢复单页与报表推送弹窗、巡检/组件/ClickHouse 标签正常、600px 无整页溢出、0 console error。

## 0.341 (2026-12-27)
- **新增页面内多标签页共享组件**：`static/style.css` 新增 `.df-tabbar` / `.df-tabs` / `.df-tab` / `.df-tab-actions` / `.df-pane[hidden]`（深/浅主题、键盘焦点、600px 标签横向滚动），四个既有功能页统一复用，不再各造一套基础标签样式；原有 `.rs-tabs` / `.ev-set-tabs` / `.ot-tabs` 仅保留在各自既有局部场景。
- **系统状态巡检（`/inspection.html`）改为四标签页**：**巡检总览（默认）/ 巡检明细 / 服务器巡检 / 巡检历史**，hash `#overview/#details/#server/#history`、支持深链与刷新保持；原默认收起的三个折叠卡改为标签页，明细内部仍保留搜索 / 状态筛选 / 分组折叠；「立即巡检」「导出报告」常驻标签栏右侧；「查看明细」按钮、总览异常/提醒/需确认芯片点击均切到明细并设置筛选；历史「查看」加载记录后切到明细并定位；定时巡检 / 巡检设置仍是顶部按钮 + 弹窗（设置弹窗内服务器命令 / kubeconfig 两个页签不变）；切换标签不重复请求、不丢筛选。
- **平台运营分析（`/operations.html`）改为五标签页（0.342 已回退，见下）**：**用户活跃度（默认）/ 功能使用 / API Top / 数据输出 / 报表推送**，hash `#users/#features/#api/#output/#report`；环境、时间范围、KPI 与错误/空态留在标签外常驻；标签栏右侧常驻「刷新」（按当前环境与时间范围重载）；报表推送设置（`#rptForm`）内联到「报表推送」标签页，顶部「报表推送」按钮直达该标签，旧 `#opsSetModal` 仅保留兼容壳；切标签后复用已加载数据，隐藏 pane 的列表高度/布局按现有渲染函数同步。
- **开源组件监控（`/component-monitor.html`）改为双标签页**：**组件状态（默认）/ 访问配置**，hash `#status/#config`；KPI 与环境选择留在标签外，组件列表/采集全部/刷新/单组件操作在状态页，SSH / kubectl 访问配置与后台采集开关移到配置页（状态页提供「访问配置 →」快捷入口）；组件配置/状态输出弹窗、30 秒轮询与未保存编辑保护不变；不自动开启后台采集。
- **ClickHouse 容量分析（`/ops-storage.html`）改为五标签页**：**容量总览（默认）/ 节点 / 库表排行 / 分区分布 / 采集配置**，hash `#overview/#nodes/#tables/#partitions/#config`；「立即采集」「刷新」常驻标签栏右侧；集群配置与采集/历史设置移到「采集配置」；未配置时总览显示空态与「去采集配置」按钮；从库表操作点「分区」切到分区标签并加载，分区面板提供「返回库表排行」；趋势图在切回总览后按当前宽度重绘，不因隐藏 pane 宽度为 0 丢图；所有原有 ID（`ckRunBtn` / `ckKpis` / `ckTrendWrap` / `ckTable` / `ckPartitionCard` / `ckNodes` 等）与接口保持不变，旧聚合页 / 安装页不受 storage 段改动影响。
- **文档与测试**：帮助手册与 `skills/SKILL.md` 同步四页标签结构、默认页、hash、常驻动作、配置/设置位置与验证要点；新增 `tests/test_more_tabs_static.py`（7 项）覆盖共享组件复用、四页标签/hash/动作常驻、报表内联无重复 DOM、ClickHouse 配置/空态/动作位置、旧页面无回归与文档口径。全量 unittest 204 项通过；`node --check static/ops-tools.js` 与四页内联脚本通过；Playwright 实测（真实 demo 环境、临时数据 + 假 ClickHouse 节点）：四页默认标签、全部标签切换、hash 直达/刷新、巡检芯片/查看明细/历史查看切明细、运营报表推送内联与顶部按钮直达、组件访问配置、ClickHouse 空态/已配置 KPI/趋势 SVG/节点/库表/分区切换与返回、1440 与 600px 无整页横向溢出、深/浅主题、0 console error；旧 `/ops-tools.html` / `/ops-install.html` 无回归。未改后端接口与生产数据。

## 0.340 (2026-12-27)
- **采集器安装改为四标签页：节点 / 安装 / 报告 / 脚本**（`/ops-install.html`，不再一页堆叠）：先在「节点」创建并维护节点组，再到「安装」选择节点组与安装包、填写本次登录密码安装；安装过程在右栏实时输出日志；完成后自动切到「报告」并选中本次记录；无法 SSH 直连时用「脚本」页生成手动脚本。安装页移除顶部任务卡 `#jobCard`；旧聚合页仍只有四个兼容入口。
- **节点组（先建后用，全局、不保存密码）**：`GET /api/ops-tools/install-node-groups`、`POST .../install-node-groups/save|delete`；节点组保存在 `ops_tools.json` 的 `install_node_groups`，只保存 host / 端口 / 用户名，**不保存登录密码与 sudo 密码**（不同密码拆组；安装时输入本次共享密码）。节点组名称 1–64 且不重名、节点 ≤200、同一 `host:port` 去重、异常 host/port/user 拒绝；运行中的安装 / 检测任务正在使用该组时禁止删除；删除节点组不影响历史报告。页面左侧新建 / 选择 / 删除并即时保存，右侧批量粘贴（`IP`、`IP:端口`、`用户名@IP`、`用户名@IP:端口`、`#` 注释；默认端口/用户名）+ 节点行编辑（Enter / Esc 保存，非法留在编辑并报错）/ 移除；失焦 / Enter 可改组名。
- **安装标签页左右等宽对称（左配置右日志）**：左栏选择目标节点组（无组时提示去「节点」创建，并展示节点芯片）、安装包（build 选择 / 管理弹窗）、DeepFlow 采集器组（Default 默认）、控制器地址与端口（30035）、强制重装 / 覆盖配置、**本次登录密码（必填，应用于节点组全部节点，不保存）**、sudo 密码（可选，不保存）；「检测节点组」「开始安装」按钮在缺少节点组 / 节点 / 安装包 / 密码 / 控制器或任务运行中时禁用并显示原因；开始安装前确认框汇总环境、节点组节点、安装包、Default 组、控制器、选项与凭据口径。`POST /api/ops-tools/agents/install/check|run` 新请求体 `{env, node_group, password, sudo_password, build, group, controllers, controller_port, force, overwrite_config}`；节点组不存在 / 为空 / 缺密码 / 密码非法返回明确 400；旧 `targets` 请求体仍兼容（测试 / 旧脚本；页面不再使用）。任务 `meta.node_group` 记录节点组快照（无密码），标题为「检测节点组 X」/「批量安装采集器 label · X」。
- **实时安装日志**：任务新增 `logs:[{seq,ts,node,level,text}]`（`GET /api/ops-tools/jobs?id=` 返回；`light=1` 不含 logs / results）；记录任务级、节点级步骤与远程 dpkg / rpm / systemctl 输出（stdout / stderr 流式追加，按级别着色）；日志只在进程内存与安装记录中保存，不写入 `ops_tools.json`。安装页右栏显示状态、进度条、成功 / 跳过 / 失败计数、实时日志（最多渲染最后 1500 条、任务最多保留 3000 条；接近底部自动滚动，上滚查看历史时显示「有新日志 ↓」）与完成摘要；检测完成留在安装页，安装完成 / 失败 / 中断后显示「查看安装报告」。运行中刷新页面可恢复该环境运行中的 `agent_install` 任务并继续回填日志。
- **永久安装记录与报告**：每次「开始安装」（run）生成一条永久记录，id = 任务 id，保存在 `DATA_DIR/install_records/<id>.json`（不自动清理、无过期，`.gitignore` 已排除；列表默认返回最近 200 条）；检测（check）不产生记录。记录含环境 / 操作人 / 节点组与节点快照 / 安装包快照 / DeepFlow 采集器组 / 控制器 / 选项 / 计数 / 逐节点结果 / 日志（最多 8000 条，超出标记 `logs_truncated`）/ 说明，**不含密码**；服务重启时仍为 running 的记录标为 `interrupted` 并保留已有日志与结果；删除节点组 / 安装包不影响已有报告。报告页左右等宽对称：左「安装记录」列表（成功 / 部分失败 / 失败 / 已中断 / 执行中、时间、节点组、安装包、计数），右「安装报告」（状态、时间 / 耗时 / 操作人、概览、逐节点结果表、完整日志、下载 JSON、复制摘要、刷新）；安装完成后自动切到「报告」并选中本次记录；`GET /api/ops-tools/install-records`、`GET ...?id=`。
- **脚本标签页左右等宽对称**：左 DeepFlow 采集器组（Default 默认）/ 控制器地址 / 端口，右 `deepflow-agent.yaml`、bash 脚本、注意事项与复制 YAML / 复制脚本 / 下载脚本；空组仍写 Default 组，缺失时告警回退；不读取节点组与安装包；切换环境清空结果。
- **安全口径**：节点组不保存密码；安装页密码只在当前页面内存与本次请求 / 后台任务内存中使用（askpass 一次性 0600 文件用后即删），不写入 `ops_tools.json`、`install_records` 或日志（日志 / 结果消息对密码脱敏）；刷新 / 离开 / 切换环境清空；仍仅支持 SSH 密码认证、非容器 systemd（rpm / deb）主机，不支持 tar.gz / 容器镜像 / 私钥 / 跳板机。
- **边界修复**：未配置任何环境时安装页不再四标签全隐藏（默认显示「节点」，节点组 / 安装包管理仍可用）；节点内联编辑校验 / 保存失败时保留用户输入草稿；再次点击已激活「节点」标签会先校验保存；报告「刷新」同时刷新列表与详情；日志上滚查看历史时保持滚动位置；切回「安装」可发现其它会话 / 标签页的运行中任务。
- **测试与验证**：`tests/test_agent_install.py` 扩至 39 项（节点组 CRUD / 校验 / 删除保护、node_group 安装与 400 文案、旧 targets 兼容、实时 logs / light=1、安装记录落盘 / 无密码 / 脱敏 / 失败节点仍 done / check 不产生记录 / 启动 interrupted）；`tests/test_agent_install_static.py` 重写为 17 项（四标签页、左右对称、节点组、日志、报告、脚本、旧页四入口、文档口径）；`tests/test_ops_tools_static.py` 适配安装页 4 个内部 pane。全量 unittest 197 项通过；Python 3.6 / 3.10 编译通过；Playwright 实测（真实 demo 环境 + 一次性 Docker 容器）：节点组 CRUD、多包上传 / 缺架构提示、检测、强制重装真实安装（容器成功 + 黑洞目标超时 → 部分失败报告）、实时日志（运行中可见「执行中」与安装输出）、自动切报告、报告下载 JSON / 复制摘要 / 刷新 / 删除节点组后仍保留、脚本默认组 YAML、旧 `#install` 跳转与旧页四入口、四个标签页左右卡片宽高差 0、600px 无溢出、0 console error。未在真实客户主机与 Windows 上实测；真实 SSH 安装只在一次性测试容器 / 实验主机验证。

## 0.339 (2026-12-27)
- **运维工具入口改为 3 列**：首页三排统一 `repeat(3, minmax(0, 1fr))`，三排卡片等宽，1440 / 1200 / 900px 下同高（113px）；运维工具 10 个入口按 3+3+3+1 排列（最后一行 1 个），不再使用 5 列窄卡。
- 验证：全量 unittest 183 项通过；1440 / 1200 / 900px 卡片同宽同高，761px 仍 3 列，≤760px 单列，600px 无整页横向溢出。

## 0.338 (2026-12-27)
- **首页统计移到页脚**：把 header 里的 3 个统计（功能模块 / 已配置环境 / 当前访问）全部移到页脚右侧，与左侧版本信息同一行；header 只保留「工作台 / 功能首页」和右侧工具按钮，首屏更干净。
- `.home-foot` 改为左右两端布局（窄屏自动换行），`homeOnline` / `.js-env-count` / `.js-online-count` 的统计刷新逻辑不变；帮助手册与技能文档同步。
- 验证：全量 unittest 183 项通过；1440px 与 600px 无整页横向溢出，页脚统计正常显示。

## 0.337 (2026-12-27)
- **首页移除独立大标题区**：删除 `.home-hero` 及右上角的大块标题 / 空白区域，`功能首页` 移到顶部品牌路径「工作台 / 功能首页」；三个统计（功能模块 / 已配置环境 / 当前访问）改成 header 内的紧凑内联统计，不再占用一整行空白。
- **统一面包屑为工作台**：全部功能页的「首页 / 当前页」改成「工作台 / 当前页」；DeepFlow logo 的返回提示改为「返回工作台」。服务墙保持「工作台 / 业务全景状态 / 服务墙」，环境引导与帮助手册同步。
- **响应式**：1440px header 单行，≤1140px 统计自动换行到第二行，600px 下保持品牌 / 工具按钮 / 统计排布且无整页横向溢出。全量 unittest 183 项通过。

## 0.336 (2026-12-27)
- **采集器安装：去掉人工“版本标签”，改为直接选择安装包（build 模型）**：上传安装包不再填写版本标签，`POST /api/ops-tools/agent-packages/upload` 只传 `filename`（不再有 `version` 参数）；`GET /api/ops-tools/agent-packages` 改为返回 `packages` + `builds`（`build / label / count / arches / formats / revs / size`），`packages` 不再有 `version`，新增 `build` / `build_label`（例如 `deepflow-agent 1.0-12231 · x86_64 rpm/deb / aarch64 deb`）。同一 `rev` 的 x86_64 / aarch64、rpm / deb 包自动归为一个 build；页面顶部「安装包」下拉直接选 build，安装时按目标架构与包管理器（rpm / deb）自动匹配同 build 的安装包，无需人工按架构选包。目标架构缺少安装包、或缺少对应 rpm / deb 格式时逐节点明确提示（如「所选安装包 1.0-99999 缺少目标架构 x86_64 的 deb 包（该架构已有：rpm；当前构建包含：x86_64/rpm）」）；页面覆盖提示只提示缺失的架构（x86_64 / aarch64），架构齐全即隐藏。重复上传判定改为同 build + 架构 + 格式；`rename` 接口 / `_opt_pkg_rename` / 版本标签正则移除；旧版带 `version` 标签的安装包在服务启动时自动迁移为 build（如旧 `V6.6.9` 的 x86_64 rpm 包按 `1.0-5298.systemd` / rev 5298 展示），不再显示旧标签。官方包内没有 DeepFlow 下载页的 `V6.6.9` 标签，页面不再做“环境配置版本 v6/v7 与标签主版本比较”的警告，只保留「请确认安装包版本不高于 DeepFlow Server 版本」静态提示。
- **未指定采集器组 = Default 组**：采集器组下拉默认选中 `Default（默认组）`（不再出现“不指定（不自动入组）”）；`_opt_install_config` 在组为空时自动查找 `name=default`（或 ID=1）的组并写入其 `SHORT_UUID` 到 `vtap-group-id-request`；手动脚本同样适用。当前环境找不到 Default 组或读取组列表失败时给出告警，并回退为不写 `vtap-group-id-request`（手动脚本的 `warnings` 会在 `#installScriptMsg` 展示）。
- **采集器安装页 UX 重构（`/ops-install.html`）**：从三张堆叠大卡片改为“安装配置 → 目标节点 → 折叠手动脚本”的紧凑流程。顶部配置卡：安装包下拉 + 「上传安装包 / 管理安装包（N）」按钮、采集器组（Default 默认）、控制器端口（30035）、控制器地址与紧凑控制器信息、强制重装 / 覆盖配置选项；检测 / 安装按钮移到目标节点卡底部动作栏，动作栏摘要显示安装包、采集器组（Default / 所选组）、目标数与运行进度。目标节点：批量粘贴 IP（支持 `IP`、`IP:端口`、`用户名@IP`、`用户名@IP:端口`、`#` 注释）+ 共享默认凭据（用户名 / SSH 端口 / 登录密码 / sudo 密码）+ 解析添加；每台目标为紧凑行卡片，内联显示状态（未检测 / 处理中 / 就绪 / 成功 / 跳过 / 失败）与结果消息，可「编辑」展开修改 host / 端口 / 用户名 / 密码 / sudo 并即时清除旧结果、「移除」；支持「将默认凭据应用到全部」（不改端口）/ 清空密码 / 清空列表；结果摘要显示就绪 / 失败 / 处理中数量。任务运行中目标列表非空时任务卡只显示进度、逐节点结果回看目标列表（刷新后目标列表为空时任务卡仍显示逐条结果表）；确认弹窗汇总环境、目标列表、build、组（Default 明示）、控制器、选项与 askpass 安全口径。
- **安装包管理改为弹窗**：顶部按钮打开「安装包管理」弹窗 `#installPkgModal`，支持点击 / 键盘 / 拖拽与一次多选文件，选择后逐个自动上传（XHR 原始二进制、进度条显示第 i/N 个 · 文件名 · 百分数 · 已传/总大小）；单文件失败继续后续并汇总成功 / 失败原因（去除重复句号）；列表按 build / 架构 / 格式展示每个安装包文件（`pkg_version` / rev、文件名、架构、格式、大小、上传时间）并可删除；上传 / 删除进行中禁止关闭，确认框可叠加在弹窗之上且 Esc 优先关闭确认框；单包 200MB、总量 2GB，仍拒绝 tar.gz / upstart / 非 deepflow-agent 包；无需版本标签。
- **旧聚合页与共享上传控件**：旧 `/ops-tools.html` 移除「采集器安装」页签与 `#pane-install`，仅保留分发策略导入导出、云资源录入、采集器批量升级、云平台密钥解密四个兼容入口；旧 `#install` 书签自动跳转 `/ops-install.html`，`pageJobKinds()` 不再在旧页恢复 `agent_install`；install 专属事件 / 清理仅在 `PAGE_TOOL === "install"` 执行。保留 0.335 的 `.ot-upload` 共享组件用于 NPB / 云资源 / ca.crt（旧页 3 处），安装页改用多文件拖拽上传。
- **文档与测试**：帮助手册、`skills/SKILL.md`、首页卡片与产品介绍页同步（直接选择安装包、build/Default 组、弹窗上传、目标列表、旧页四工具、无版本标签）；`tests/test_agent_install.py` 扩充到 30 项（build 分组与同 rev 合并、旧 version 迁移、无 version 响应、rename 移除、Default 组选择 / 回退告警、build 选择与未知 build 拒绝、缺架构 / 缺格式提示、容器拒绝、同版本跳过 / 强制重装等）；`tests/test_agent_install_static.py` 重写为 12 项（新页面 ID / 交互 / 无版本标签 / Default 组 / 弹窗上传 / 目标列表 / 旧页无 install 页签与 #install 跳转 / 共享上传控件调整 / 文档口径）。验证：Python 3.6 与 3.10 编译通过，全量 unittest 182 项通过；Playwright 实测多文件上传（真实 deb + 合成 rpm/aarch64 deb）、缺架构提示、缺格式逐节点提示、批量目标与编辑清结果、Default 组 YAML、检测与容器目标安装拒绝、手动脚本、删除包、刷新后任务卡结果、旧页重定向与四页签、600px 无整页横向溢出；一次性 Docker 测试容器（Ubuntu 22.04 + 假 systemctl）对真实 DeepFlow v7.0 deb 验证了 build 选包（同 build 有 rpm/deb 时按目标选 deb）、Default 组写入 `/etc/deepflow-agent.yaml`、安装与 SHA256 校验、缺格式提示。未在真实客户主机与 Windows 上验证，验证时避免对生产主机执行真实安装。


## 0.335 (2026-12-27)
- **统一重做文件上传控件**：分发策略 CSV、云资源 CSV、安装包、ca.crt 四个上传点不再直接显示原生 `input[type=file]`，统一改为共享的 `.ot-upload`：上传图标、文件名 / 空态文案、右侧「选择文件 / 更换文件」动作；支持键盘焦点、禁用态和选中态。原生 input 保留原 id / accept 供现有提交逻辑读取，文件选择 / 清空 / 安装包上传成功后的界面状态由 `syncUploadDisplay` 同步。
- **覆盖范围**：六个独立运维工具页与旧 `/ops-tools.html` 聚合页同步；样式集中在 `static/ops-tools.css`，逻辑在 `static/ops-tools.js`。
- **验证**：新增静态断言检查四个上传点、共享 JS/CSS、不再裸露原生文件输入；全量 unittest 168 项通过。Playwright 以真实文件选择器验证 NPB / 云资源 / 安装包 / ca.crt 四个上传点显示文件名与「更换文件」，解密页清空后恢复空态，1440px 与暗色主题无控制台错误。

## 0.334 (2026-12-27)
- **云资源录入只保留 CSV 全量导入**：移除「按级联快速录入」卡片、云平台 / 区域 / 可用区 / VPC / 子网下拉、<code>名称 IP MAC</code> 文本框及对应的快捷录入 JS；<code>/ops-cloud.html</code> 与旧聚合页 <code>/ops-tools.html</code> 都只保留 CSV 模板下载、文件 / 粘贴导入、仅演练和逐行结果。服务端移除旧 <code>GET /api/ops-tools/cloud-options</code>、<code>POST /api/ops-tools/cloud/import</code> 及 <code>_opt_cloud_options</code> / <code>_opt_cloud_import_worker</code>；CSV 全量录入逻辑（区域及以下按需创建、按名称 + 父级复用、导入前全量内存演练、IP/MAC/同名网卡/CIDR 冲突整批拦截、云平台需已存在）保持不变。帮助手册、<code>skills/SKILL.md</code>、首页卡片 / 产品介绍页文案同步；<code>tests/test_cloud_csv.py</code> 增加 CSV-only 静态断言（两个页面无旧快捷控件、<code>ops-tools.js</code> 无旧函数、服务端无旧接口）。
- **验证**：全量 unittest 167 项通过；<code>python3 -m py_compile server.py report_render.py</code> 通过；模板 / dry-run 行为不变。未执行真实云资源创建。

## 0.333 (2026-12-27)
- **首页头部继续精简**：删除标题旁的「共 16 项」，删除标题下的分类导语；顶部摘要移除「功能类型」统计，保留「功能模块 / 已配置环境 / 当前访问」3 项。
- **保留**：三排分类标题（01 业务观测 / 02 运营观测 / 03 运维工具）和排内的功能卡片横向布局不变；600px 仍为单列。
- **验证**：`tests/test_ops_tools_static.py` 断言首页不含 `home-count` / `home-lead` /「功能类型」，顶部仅 3 个 `.home-stat`；全量 unittest 166 项通过，Playwright 验证 1440px 与 600px 无控制台错误、无整页横向溢出。

## 0.332 (2026-12-27)
- **首页精简分类标题**：移除 01 业务观测 / 02 运营观测 / 03 运维工具标题下的分类说明句（`home-col-desc`），标题栏只保留序号、分类名和功能数量。
- **收敛顶部摘要的字号反差**：`.home-stat` 数字从 22px 收到 19px，指标标签从 9.5px 提到 10.5px；保留数字主、标签次的 KPI 层级，但不再过于悬殊。移动端布局与 600px 无横向溢出保持不变。
- **验证**：`tests/test_ops_tools_static.py` 增加首页无 `home-col-desc`、顶部统计字号及三排横排的断言；全量 unittest 166 项通过。Playwright 复核 1440px 三排布局、标题栏紧凑、顶部统计与 600px 单列无横向溢出、无控制台错误。

## 0.331 (2026-12-27)
- **采集器升级 10k 性能与任务卡状态同步修复**：
  - **落盘节流**：`agent_upgrade` 任务改为「首条结果落盘一次 + 之后最多每 60 秒 + 任务完成时」保存，不再按前 20 条逐条 / 每 200 条全量重写数 MB 的 `ops_tools.json`。修复前首次 10k 演练约 5–6s，保留一份 10k 结果后再跑 10k 演练会被磁盘 I/O 拖到约 19–21s，且保存持锁会拖慢结果分块与进度请求；修复后实测连续 5 个 10k 演练每个约 0.8–0.9s（有历史大结果时同样约 0.9s）。其他任务仍保持每 20 条落盘。
  - **任务卡与结果说明状态同步**：新增 `agentJobIsStale`，忽略滞后的列表快照（同任务本地已为终态时不再被旧 running 快照覆盖），`trackJob` / `applyAgentJob` / `refreshAgentJob` / `resumeRunningJob` 均加保护；`applyAgentJob` 拿到终态摘要时同步 `state.jobCurrent` 并重绘任务卡，避免刷新恢复运行中任务时 Result Note 已显示「已完成」而任务卡短暂停在「执行中」。
  - 新增后端落盘节流测试与前端静态保护断言；全量 unittest 166 项通过。QA 对 0.330 的独立验收为 API 73/73、采集器页 UI 90/90、其余页面 32/32 通过；本版本按 QA 的 P2/P3 观察完成上述性能与时序修复。

## 0.330 (2026-12-27)
- **采集器批量升级支持上万采集器规模与服务端升级计划预览**（`/ops-agents.html`）：
  - **服务端分页与搜索**：采集器列表改为服务端分页（每页 50 / 100 / 200，默认 100），关键字搜索（名称、采集器组、集群、当前镜像、LCUUID、架构、类型、OS，空白分词且全部命中）、处理范围、架构、运行状态均由服务端过滤。`GET /api/ops-tools/agents?paged=1&page=&page_size=&scope=&arch=&state_scope=&q=` 返回当前页与 `matched_total / total / pages / summary / images / groups / controllers`；不带 `paged` 参数保持旧的全量返回兼容。新增采集器概览 8 秒缓存（`refresh=1` 强制刷新，升级 worker 开始 / 结束清理）。
  - **紧凑选择（all / exclude / custom）**：默认「全选当前筛选」按过滤条件在服务端选择，不再向前端和接口传输上万条名单；取消勾选某行切换为「排除少量」模式（`exclude_ids / exclude_agents`），手动勾选为自定义选择（`selection_mode:"custom"` + `agents / agent_ids`）；旧式只传 `agents / agent_ids` 的请求仍按自定义选择兼容。行选择使用 lcuuid 优先、名称兜底，支持跨页保留自定义选择并提示不在当前筛选内的数量。
  - **升级前权威预览**：新增 `POST /api/ops-tools/agents/preview`（与升级 worker 共用 `_opt_agent_plan`），返回 `selection{selected,matched,all}` 与 `counts{selected,will_upgrade,skip,will_fail,missing_image,missing_version,missing_lcuuid}`；`will_upgrade` 只计当前版本低于目标版本、目标镜像可解析且 LCUUID 非空的采集器，缺 LCUUID 归入「不会生效」。页面 KPI、详情句、按钮文案（演练「将升级 N 个」/ 实际「将生效 N 个」）、确认弹窗（已选 / 当前筛选 / 本环境、将升级或会生效、跳过、不会生效及缺镜像 / 缺版本 / 缺 LCUUID 明细）均以服务端预览为准；`will_upgrade=0`、预览加载中或出错时禁止发起；演练与实际模式文案/警示区分；确认弹窗会写明实际将下发多少个升级请求。
  - **选择交互与分页**：默认全选模式随范围 / 架构 / 状态 / 搜索变化自动跟随全部匹配；取消勾选进入排除模式并显示已排除 / 筛选内排除数量；「清空选择」→ 自定义空，「恢复全选模式」→ 全部；表头全选 / 半选 / 取消按服务端 `selected / matched` 显示；表下明确「全选作用于当前筛选全部 M 个采集器，不只本页」。新增分页栏（上一页 / 下一页 / 页码信息 / 每页条数 / 跳页）与 `#agentPreviewDetail`、`#agentPlanMsg` 预览区。
  - **结果分块与规模**：`agent_upgrade` 任务逐条结果保留上限提升到 20000（其他任务仍 2000），按环境仅保留最近 2 个升级任务逐条结果（更老任务清空 `results`、保留 `results_total` 并标记 `results_trimmed`），升级任务落盘节流；`GET /api/ops-tools/jobs` 支持 `light=1`（列表 / 摘要省略 agent 结果）与 `results_offset / results_limit`（默认 2000、上限 5000）分块读取。页面用 light 摘要 + 分块加载把结果回填到原采集器列表「执行结果」列，仍不渲染独立结果表；刷新 / 运行中恢复 / 切换环境逻辑保持。
  - 帮助手册、首页卡片、产品介绍页、`skills/SKILL.md` 同步；新增 `tests/test_agent_upgrade_scale.py` 并更新 `tests/test_agent_upgrade_static.py`。验证：全量 unittest 通过；10,000 采集器 mock 下预览 / 分页 / 排除 / 搜索 / 任务结果分块与 Playwright 交互通过（不得真实下发）；`demo` 只读演练通过，未执行真实采集器升级。

## 0.329 (2026-12-27)
- **「数据盘 / 库表容量」升级为「ClickHouse 容量分析」**：页面 `/ops-storage.html` 改为面向 DeepFlow 集群多节点 ClickHouse 的容量分析，**不再采集 MySQL**、不再依赖 SSH 与 `df` / `clickhouse-client` 命令。通过各节点 HTTP 接口（默认 `8123`，HTTPS `8443`，支持忽略自签证书）配置用户名、密码、每个节点 IP / 主机名与端口；查询 `system.parts`、`system.tables`、`system.disks`，多节点并行采集后按数据库 / 表相加，保留每节点数据量与占比。原生 TCP 9000、单节点 / 全节点失败、部分节点失败均给出明确提示；`system.macros` / 多节点 `system.clusters` / 节点数据完全一致时提示疑似副本，但不会自动去重（分片部署直接相加；副本部署需只保留每分片一个节点）。配置、最近结果与快照保存到 `DATA_DIR/clickhouse_capacity.json`（`.gitignore` 已排除，权限 0600，含明文密码；接口不回显密码，留空保留旧密码，可显式清除）。
- **容量分析能力**：总览展示数据总量、节点成功数、本地磁盘使用率、TTL 覆盖、24 小时 / 7 天净增长与剩余天数估算；库表排行支持搜索、按数据库筛选、按大小 / 近 24h 增长 / TTL 保留天数 / 名称排序，展示大小与占比、行数 / part 数、分区与数据时间范围、TTL 老化策略、增长趋势 sparkline、节点分布；点击「分区」按天 / 按分区查看该表各节点合并后的分区柱状图与明细表。TTL 规则解析 DeepFlow 的 `TTL time + toIntervalHour(N)`（含 `ttl_only_drop_parts`）、`toIntervalDay`、`INTERVAL N DAY`、`TO DISK/VOLUME` 冷存迁移、`DELETE / RECOMPRESS / GROUP BY / WHERE` 等；结合 `system.parts` 的 `delete_ttl_info_min/max` 与最早数据时间区分「无 TTL / TTL 未知 / 正常 / 超出保留期 / 清理滞后 / 仅迁移冷存」，并按分区粒度估算日均写入与 TTL 稳态占用。时间字段用 `toUnixTimestamp` 返回 epoch，避免 ClickHouse 服务端时区与平台时区不一致。
- **趋势快照与定时采集**：首次采集即保存结果与快照；后台线程默认每 60 分钟（可配 5-1440）采集一次，历史保留 1-365 天（默认 30，最多 2000 条），只使用所有节点成功的完整快照计算 24h（需 ≥20h）/ 7 天（需 ≥6 天）净增长与剩余天数；节点配置变更后旧历史不套用并提示重新采集；趋势图可切换「全部表合计」或单表，支持显示数据点与历史快照表（最近 24 次）。**增长趋势从首次采集开始积累，无法回溯平台接入前的历史**；接入当天可用分区分布观察近期每天 / 每小时数据量。
- **接口与旧兼容**：新增 `GET /api/ops-tools/clickhouse`、`GET /api/ops-tools/clickhouse/partitions`、`POST /api/ops-tools/clickhouse/save|test|run`，全部走登录守卫。旧 `/api/ops-tools/storage` 系列接口保留兼容，但页面不再调用；旧聚合页 `/ops-tools.html` 移除「数据盘 / 库表容量」页签（保留其余 5 个），`#storage` 自动跳转 `/ops-storage.html`。首页、`feature-nav`、产品介绍页、帮助手册同步更名为「ClickHouse 容量分析」并更新说明。
- **测试与验证**：新增 `tests/test_clickhouse_capacity.py`（13 项离线：配置 / 密码 / 节点校验、TTL 解析、分区时间、真实 HTTP 假节点采集聚合、include_system、认证失败与 test 接口、多节点与副本告警、历史 / 增长 / 降采样 / 配置变更、分区接口、定时 tick）；`tests/test_ops_tools_static.py` 增加新页面 / 路由 / 无 MySQL SSH 表单断言并适配旧聚合页 5 页签。本地 Docker ClickHouse 24.8 实测 `system.parts` / `system.tables` / `system.disks` / TTL / 分区 / 两节点相加 / 认证失败；Playwright 1440px 与 600px 验证总览、趋势线、历史表、库表筛选排序、分区图、测试连接、无控制台错误与无整页横向溢出。**未连接客户真实 k8s ClickHouse 集群验证**：NodePort / Ingress / port-forward 可达性、HTTPS 自签证书与只读账号权限需按目标环境确认。

## 0.328 (2026-12-27)
- **首页改为三排横向分区**：`.home-cols` 从三列布局改为纵向三排，依次为 01 业务观测、02 运营观测、03 运维工具（原「平台运维」）。每排 `.home-col-list` 改为横向网格（`repeat(auto-fit, minmax(210px, 1fr))`）：1440px 下业务观测 / 运营观测各 3 张卡横排，运维工具 10 张卡按 5 列两行；600px 每排卡片单列，无整页横向溢出。
- **分类名统一**：首页标题、首页导语、`feature-nav.js` 分组、帮助手册分类说明与 `landing.html` 的「三大类」统一为「业务观测 / 运营观测 / 运维工具」。功能菜单仍为 16 项，三大组顺序不变。
- **验证**：新增静态布局检查并更新 `skills/SKILL.md`；全量 unittest 134 项通过。Playwright 1440px 验证三排、每排横排卡片、运维工具 10 张卡（5 列两行）、功能菜单三组标题；600px 验证单列排布与无整页横向溢出；浏览器无控制台错误。

## 0.327 (2026-12-27)
- **平台运维工具拆为六个独立功能页**：首页不再只有一张「平台运维工具箱」大卡，改为「平台运维」列下独立卡片：分发策略导入导出（`/ops-npb.html`）、云资源录入（`/ops-cloud.html`）、采集器批量升级（`/ops-agents.html`）、采集器安装（`/ops-install.html`）、数据盘 / 库表容量（`/ops-storage.html`）、云平台密钥解密（`/ops-key.html`）。首页共 16 张卡、平台运维 10 项，`feature-nav` 16 项，landing 35 项能力 / 16 项功能，帮助手册同步拆分六个工具章节。
- **页面与共享资源**：六个页面分别只包含自己的 `.ot-pane`，无页签；共用 `static/ops-tools.js` 和 `static/ops-tools.css`。JS 通过 `window.OPS_PAGE_TOOL` 识别当前页，只绑定当前工具事件；`pageJobKinds()` 让各页只恢复本页相关的运行中任务（storage / key 不恢复任务卡）。旧 `/ops-tools.html` 保留为兼容聚合页，仍支持 6 个页签，但不再出现在首页和功能菜单中。
- **文档与测试**：帮助手册按六个工具拆分章节并保留接口汇总；`skills/SKILL.md`、README、版本号同步。更新 `tests/test_ops_tools_static.py` 断言六个独立页面、首页 16 项、landing 16 项功能；适配 JS/CSS 提取后的静态测试（agent upgrade / install / cloud CSV / cloud key / env guide）；全量 133 项测试通过。Playwright 验证六页无控制台错误、加载工具数据、600px 无整页横向溢出，旧聚合页页签切换正常。

## 0.326 (2026-12-27)
- **平台运维工具箱「采集器安装」升级为 SSH 批量安装（仅非容器主机）**：页面明确只支持物理机 / 虚拟机等非容器类型（需 systemd + rpm 或 dpkg、允许 SSH 密码登录），不支持容器 / K8s / Docker 类型采集器；容器环境、非 systemd、非 x86_64 / aarch64 架构的目标会被探测并拒绝安装。平台用本机 OpenSSH 客户端（7.6+）+ 一次性 `SSH_ASKPASS` 完成密码登录，不依赖 sshpass / paramiko；Windows 部署或缺少 OpenSSH 时远程检测 / 安装不可用并提示改用「生成手动安装脚本」，安装包管理仍可使用。控制器端口默认由 20035 修正为 **30035**（Agent 默认 controller-port，对应 K8s Controller NodePort；页面与生成的 yaml / 脚本仍可手动改端口）。
- **安装包管理**：在本页上传并持久化安装包（`DATA_DIR/agent_packages/`，元数据写入 `ops_tools.json` 的 `agent_packages`），后续可重复使用、列表查看与删除；支持官方 `.rpm`、`.deb` 以及 `deepflow-agent-rpm.zip` / `deepflow-agent-deb.zip`，仅接受 systemd 版（拒绝 upstart `.deb`，跳过 tools 包），不支持二进制 tar.gz 与容器镜像。单包上限 200 MB、总量 2 GB；包内架构（x86_64 / aarch64）、格式、包版本（如 `1.0-12231` / rev）与 SHA256 自动识别；版本标签人工填写（如 `v7.0`；官方包内没有 v7.0 标签），安装时按版本选择；同版本 / 架构 / 格式去重，正在被任务使用的包禁止删除。前端用 XHR 原始二进制上传（进度条、已传字节、服务端错误透传）。
- **批量目标节点**：支持按行批量填写 IP、IP:端口、用户名@IP、用户名@IP:端口，设置默认 SSH 端口（22）、默认用户名（root）、默认登录密码与 sudo 密码（可选；未提供时要求目标为 root 或已配置 sudo NOPASSWD）；表内每行可单独修改，最多 200 个目标，同一主机端口去重；登录密码必填，仅支持密码认证（不支持 SSH 私钥 / 跳板机）。编辑目标字段、应用默认凭据或清空密码会清除该行旧结果；页面「清空所有密码」与离开页面时清空密码，密码不写 localStorage。
- **检测与安装**：`POST /api/ops-tools/agents/install/check`（只检测不安装）与 `/run`（实际安装，二次确认）；每台目标先探测架构、容器环境、systemd、rpm / dpkg、已安装版本、服务状态、`/tmp` 可用空间与 sudo NOPASSWD；安装包按「所选版本 + 目标架构 + 目标包管理器」自动选择（Debian 系选 deb、RHEL 系选 rpm），**缺乏对应架构 / 格式的安装包时逐节点明确提示**「目标架构缺少版本 X 的安装包」并列出该架构已有格式与当前已上传覆盖。安装动作：传输安装包到目标 `/tmp` 并校验 SHA256 → `dpkg -i` 或 `rpm -Uvh --replacepkgs --oldpackage` → 备份 `/etc/deepflow-agent.yaml` → 写入 `controller-ips` / 可选 `controller-port` / `vtap-group-id-request`（采集器组 SHORT_UUID）→ `systemctl daemon-reload`、enable、restart → 检查 active。已安装同版本且服务运行中默认跳过，可选「强制重装」与「覆盖已有配置（默认勾选；不勾选则保留已有 yaml，包安装可能覆盖时用备份恢复）」；失败按缺包管理器、包安装失败、enable / restart 失败、服务未 active、sudo 密码错误 / 无权限等明确归类。
- **任务、结果与安全口径**：批量任务 kind `agent_install`（同环境同类任务同时一个，最多 4 个目标并发，单批目标上限 200）；逐节点结果（`ok / skip / fail` + 架构 / 版本 / 错误说明）显示在顶部任务卡并回填目标节点列表「结果」列；刷新 / 重进页面恢复运行中任务与最近一次安装结果（目标与密码不持久化）。任务 `meta` 只保存版本、包 ID、目标数量、选项与告警，不保存密码；`_opt_ssh_run` 将本次密码写入一次性 0600 askpass 文件、用后立即删除，密码不写入 `ops_tools.json`、任务记录与日志；目标主机密钥记录到 `DATA_DIR/agent_install_known_hosts`（TOFU，重装后密钥变化需删除对应记录）。保留手动脚本兜底（折叠区「无法通过 SSH 直连时：生成手动安装脚本」，默认端口 30035）。
- **文档与测试**：帮助手册、首页卡片 / 产品介绍页、README、`skills/SKILL.md` 同步；新增 `tests/test_agent_install.py`（20 项离线：rpm / deb 元数据与架构归一化、zip 提取与 systemd 优先、upstart / tar.gz 拒绝、目标校验 / 去重 / 缺密码、探测解析、包格式选择、SSH / 安装错误分类、版本排序、默认端口 30035 与显式端口写入、远程脚本覆盖 / 保留、sudo 命令构造、版本分组视图、改名 / 删除等）与 `tests/test_agent_install_static.py`（8 项静态回归：页面 ID、非容器范围、上传原始二进制、无原生 dialog / 不落浏览器存储、askpass 安全口径、30035、路由与密码不入 job meta、文档口径）。验证：Python 3.6 / 3.10 编译通过，全量 unittest 132 项通过；Playwright 实测上传真实 deb、缺架构提示、批量节点、缺失密码校验、检测任务、缺版本包、容器目标安装拒绝、手动脚本、删除包、600px 无整页横向溢出；另在一次性 Docker 测试容器中对真实 DeepFlow v7.0 deb 与合成 rpm 跑通 SSH 密码登录、校验、安装、配置写入、同版本跳过 / 强制重装 / 保留已有配置 / sudo 密码错误与容器环境拒绝。真实客户主机与 Windows 未实测，避免对生产主机执行真实安装。

## 0.325 (2026-12-27)
- **对称布局整改**：分发策略导入 / 导出改为严格对称两栏——`.npb-layout` 等宽两列（`repeat(2, minmax(0, 1fr))`）、`align-items: stretch`、两张卡片等高；两侧描述区、两行操作行、底部说明的 y 坐标对齐，说明区 `margin-top:auto` 贴底并设相同 `min-height`。导出侧把「CSV 模板 / 打开分发链路诊断」放到第一行、「导出当前环境策略 / 当前策略数」放到第二行，与导入侧的「文件选择 / 仅演练」「开始导入 / 提示」逐行对应。密钥解密 `.key-layout` 同步改为左右等宽（多卡列总高度允许自然不同）。`skills/SKILL.md` 新增 §4.5「左右对称布局规范」，明确同级双栏必须等宽、单卡对单卡必须等高、操作行 / 底部说明对齐，禁止一边宽一边窄或只给一侧加第三行操作，并给出静态测试与 1440px 浏览器测量验证方法。
- **验证**：`python3 -m unittest tests.test_ops_tools_static tests.test_npb_csv -v` 通过；Playwright 在 1440px 实测 `.npb-import` / `.npb-export` 均为 685×259、两行操作行 y=256 / 302、底部说明 y=356 / 高 51px，完全对齐；≤1100px 单列；密钥页两列均宽 685px。

## 0.324 (2026-12-27)
- **开源组件监控独立为功能页**：从「平台运行状态」中移出（删除依赖组件卡片及 `/api/env-dependencies` 路由），新增 `/component-monitor.html` 和首页「平台运维」列第 5 张卡片；首页共 11 张功能卡、`feature-nav` 11 项、帮助手册与 `skills/SKILL.md` 同步更新。
- **Pod 状态 + 内部运行状态**：页面继续自动识别 DeepFlow 管理命名空间中的 MySQL / Redis / ClickHouse / RabbitMQ / Grafana / Kubernetes 等组件 Pod 状态；新增按环境配置 SSH 执行主机 / 用户 / 端口、kubectl 路径、kubeconfig 路径与 context，组件级可覆盖 SSH 主机 / 用户 / 端口。每个组件可配置 `kubectl exec`（进入 Pod 执行 shell 命令）、`kubectl`（执行 kubectl 参数）或 `SSH`（执行完整 shell 命令）三种访问方式、Namespace / Pod / Container、状态命令、后台启用开关。
- **命令采集与后台调度**：为 MySQL / Redis / ClickHouse / RabbitMQ / Grafana / Kube State Metrics / Kubernetes 等提供可编辑默认状态命令；保存 stdout / stderr / 退出码 / 耗时 / 目标 / 时间，支持单组件采集、已启用组件采集、保存并采集。后台采集默认关闭，开启后每 20 秒检查一次，按环境间隔只采集勾选启用的组件；访问配置 / 组件命令 / 结果保存在 `DATA_DIR/component_monitor.json`（`.gitignore` 排除）。
- **接口与页面**：新增 `GET /api/component-monitor`、`POST /api/component-monitor/access`、`POST /api/component-monitor/save`、`POST /api/component-monitor/collect`；页面含 5 张 KPI、访问配置卡、组件表、组件配置弹窗和命令输出弹窗，支持 30 秒自动刷新、未保存访问配置保护、600px 单列与表格横向滚动。
- **测试与验证**：新增 `tests/test_component_monitor.py`（组件识别、配置覆盖、自动 Pod、三种命令拼装、SSH 成功 / 失败结果、后台采集跳过 disabled 组件）；全量 unittest 104 项通过。浏览器验证首页 11 项、11 项功能菜单、平台运行状态无依赖卡、组件页 7 行（demo）、配置弹窗、输出弹窗、600px 无整页横向溢出；真实 SSH / kubeconfig 命令在目标环境按访问权限另行验证，默认不开启后台采集。

## 0.323 (2026-12-27)
- **分发策略导入改为仅上传 CSV 文件**：平台运维工具箱的分发策略导入卡移除粘贴文本框，只保留 CSV 文件选择；未选择文件、文件为空或读取失败时给出明确提示，确认弹窗改为显示文件名与大小。后端同步把空内容 / 错误格式的提示改为“上传 CSV 文件”，导入接口仍由前端读取文件后以 `data` 字符串提交（接口层未改成 multipart）。帮助手册与 `skills/SKILL.md` 同步说明不再支持粘贴文本；静态回归新增“导入区无 `npbText` / 无粘贴文案 / 必须有文件输入”的检查。

## 0.322 (2026-12-27)
- **云资源录入支持 CSV 全量导入（云平台 → 区域 → 可用区 → VPC → 子网 → 云主机 → MAC）**：平台运维工具箱的云资源录入页新增「CSV 全量录入」卡片和 CSV 模板下载（`GET /api/ops-tools/cloud/template`）。每行是一条完整链路，列 `云平台,区域,可用区,VPC,子网,子网CIDR,云主机,IP,MAC,网卡名称,云主机类型,子网类型,子网是否VIP`；区域 / 可用区 / VPC / 子网 / 云主机 / 网口不存在时按需创建（`v2/regions`、`v2/azs`、`v2/epcs`、`v2/subnets`、`v2/vms`、`v2/vinterfaces`，字段与 DeepFlow 页面新建表单一致），存在时按名称和父级复用；子网不存在时必须填写 CIDR；一个云主机多块网卡写多行。云平台本身必须已在 DeepFlow 中存在（创建云平台需要类型、凭据或同步配置，不能只靠名称），缺失时明确报错。`POST /api/ops-tools/cloud/import-csv` 启动后台任务：先做全量内存演练，发现格式、IP/MAC 冲突、同名网卡冲突、缺少 CIDR、同名资源类型不一致时整批终止且不创建任何资源；实际导入逐行记录创建 / 复用结果，支持仅演练。批次最多 2000 行、CSV ≤ 4MB；表头支持中英文别名，子网类型 / 是否 VIP 接受 3/4、0/1 及 内网/外网、是/否。原「按级联快速录入」保留，只创建云主机与网口。新增 `tests/test_cloud_csv.py`（解析、模板、复用 / 创建计划、IP/MAC 冲突、实际创建 payload 字段 mock、静态页面与接口检查）；帮助手册、`skills/SKILL.md` 同步。验证：全量 unittest 98 项通过；真实 demo 环境 dry-run 使用已有链路复用并规划新网口，未知云平台与 IP 冲突返回明确错误，未执行真实云资源创建。

## 0.321 (2026-12-27)
- **采集器批量升级增强**（平台运维工具箱）：
  - **单个 / 多个 / 全部**：采集器列表新增勾选列，表上方提供「全选当前筛选（N）」「清空选择」「恢复全选模式」、已选 / 匹配计数与搜索框（名称 / 采集器组 / 集群 / 当前镜像）。默认全选当前筛选，切换处理范围 / 架构 / 状态 / 搜索时自动跟随匹配集合；手动勾选后进入自定义选择，仅处理当前筛选内已选项并提示有多少已选项不在当前筛选内。确认弹窗列明处理对象、范围、架构、状态、目标镜像、将升级 / 跳过 / 缺镜像数量和演练 / 实际模式。
  - **容器当前镜像**：表格新增「当前镜像」列，容器采集器（TYPE 7 / 8）显示 `CURRENT_K8S_IMAGE`（为空显示「未上报」），非容器显示 `—`；目标版本单元格 title 显示目标镜像。后端新增镜像 `kind` / `kind_label`（按 `K8S_IMAGE` 是否非空判定，名称为容器镜像风格时兜底）和采集器 `image_kind` / `current_image`（保留 `current_k8s_image`），`summary` 增加 `host_images` / `container_images`。
  - **目标镜像与处理范围匹配**：`host` 范围只显示非容器镜像，`container` 范围只显示容器镜像，`all` 同时显示两组；x86_64 / aarch64 分别选择。页面保留 `agentImageX86` / `agentImageArm` 给非容器镜像，新增 `agentImageK8sX86` / `agentImageK8sArm` 给容器镜像。后端强制镜像类型与采集器类型匹配：结构化映射错配、镜像不存在、架构不符、scope 不允许的镜像类型会在任务开始前报错且不做任何 PATCH；单个采集器缺对应类型 / 架构镜像则记为逐条失败。兼容旧式 `images:{x86_64,aarch64}` 与 `host:x86_64` / `container:x86_64` 写法。
  - **选择与安全**：`POST /api/ops-tools/agents/upgrade` 支持 `agents`（名称）与 `agent_ids` / `agent_lcuuids`（LCUUID）显式选择；显式传空选择不再回退为全部；三个选择键都缺省时保持旧的“全部匹配过滤”行为。显式选择仍受 scope / arch / state_scope 过滤，`state_scope` 会去空白 / 统一小写。省略 `dry_run` 默认只演练；缺少 LCUUID 的采集器不再下发 `/upgrade/vtap//` 而记为失败；路由对显式未知 `env` 返回 400 而非回退第一个环境；`delay_seconds=0` 按 0 处理。任务 `meta.selection` 只记录选择数量，不保存完整名单。
  - **结果回填原采集器列表**：逐条结果追加 `lcuuid` / `arch` / `image_kind` / `from_revision` / `target_revision` / `target_image`；页面按 lcuuid 优先、名称回退把结果回填到原表格「执行结果」列（成功 / 跳过 / 失败 + 原因、版本变化、目标镜像）。`agent_upgrade` 任务不再在顶部任务卡渲染独立结果表，只保留进度 / 统计并提示结果位置；刷新 / 重进页面读取该环境最近一次 `agent_upgrade` 任务回填结果，运行中任务恢复轮询，切换环境清空选择与结果。表格最多显示前 200 个匹配采集器（未显示行仍按已选状态处理），任务记录最多保留 2000 条逐条结果。
  - 帮助手册、首页卡片 / 产品介绍页描述、`skills/SKILL.md` 同步；新增 `tests/test_agent_upgrade.py`（23 个离线用例）与 `tests/test_agent_upgrade_static.py`（22 个静态回归）。验证：全量 unittest 通过；真实 demo 环境只读 / dry-run 验证类型识别、范围匹配镜像、单个 / 多个 / 全选、结果回填；未执行真实采集器升级。

## 0.320 (2026-12-27)
- **云平台密钥解密页面改版**：密钥页签改为左右两栏布局——左侧按「1 选择 CA 证书 → 2 输入密文」组织，CA 来源改成两张可选卡片，默认 CA 可用 / 不可用用不同颜色提示；右侧固定显示「解密结果」和常驻的「CA 文件在哪里？」帮助卡片，未解密时显示结果占位，窄屏（≤1100px）自动单列。帮助卡片直接给出 DeepFlow 控制器固定读取的 `/run/secrets/kubernetes.io/serviceaccount/ca.crt`，以及查找控制器 Pod、`kubectl exec ... cat`、`kube-root-ca.crt` ConfigMap、`docker inspect` 挂载源文件等获取方式；帮助手册与 `skills/SKILL.md` 同步。算法自检移到「算法与安全」卡片，解密结果 / 切换页签后的占位状态同步修正。仅改页面与文档，不涉及接口 / 算法；验证：10 项密钥单测、内联 JS 语法检查、1440px / 390px 浏览器渲染无横向溢出、上传 CA 后解密成功、切换页签后结果自动清除。
- **分发策略导入 / 导出改为左右两栏**：平台运维工具箱的分发策略页签改为左侧导入、右侧导出两张卡片；导入卡保留文件 / 粘贴、仅演练和任务提示，导出卡保留导出按钮、CSV 模板、当前环境策略数和分发链路诊断入口，窄屏（≤1100px）自动单列。仅改页面布局，不涉及接口。

## 0.318 (2026-12-27)
- **开源组件监控移到「平台运行状态」并按 DeepFlow 实际依赖重做**：移除工具箱页的「开源组件监控」页签和手工组件表单（工具箱剩 6 项）；在平台运行状态新增「开源组件监控 · DeepFlow 依赖」卡片。后端新增 `GET /api/env-dependencies?env=`（60 秒缓存），从 DeepFlow `v2/pods` 的 `LABEL` 解析 `app:deepflow` + `component:*`，并以存在 `component=deepflow-server` 的集群 / 命名空间作为 DeepFlow 管理范围，识别 MySQL、Redis、ClickHouse、RabbitMQ、Grafana、Kafka、ZooKeeper、Elasticsearch、InfluxDB、Prometheus、MinIO、etcd、Kube State Metrics；不会把集群里其他业务的同名 MySQL / Redis 算进来。Kubernetes 行展示管理集群的节点 Ready / Pod 运行状态（`v2/pod-nodes` / `v2/pods`）；ClickHouse 另用 `v1/ck_version` 验证连接并显示版本。MySQL / Redis / ClickHouse 未发现时保留行并标「未发现」；其他组件只有发现 Pod 才显示。该监控只反映 Pod / 集群状态，不代表 SQL / Redis 连接可用，也不探测集群外实例。
- 首页「平台运维工具箱」卡片、产品介绍页、帮助手册和 `skills/SKILL.md` 同步：组件监控移到平台运行状态，工具箱描述改为 6 项；旧 `/api/ops-tools/components*` 接口保留兼容但页面不再调用，后台组件探测循环不再启动。新增静态回归检查（工具箱 6 个页签、平台运行状态依赖卡、`/api/env-dependencies` 路由）和 `tests/test_env_dependencies.py`（标签解析、DeepFlow 管理范围识别、其他业务 MySQL 不混入、Kubernetes 节点异常判定）。
- 本次发布同时包含工作区中已完成的 0.317 改动：分发策略导出 / 导入 / 模板改为 CSV、云平台密钥解密健壮性增强及对应测试。

## 0.317 (2026-12-27)
- **云平台密钥解密优化**：参考 `decrypt_secret_key.py` 补齐健壮性。原始明文不是合法 UTF-8 时不再误报为 CA 不匹配，响应新增 `utf8` / `byte_length` / `plaintext_b64`，页面改为展示 Base64 并提示先解码；密文自动去掉全部空白和首尾引号（兼容从数据库 / 终端复制的换行），错误细分为 Base64 非法、解码长度不是 16 字节整数倍、PKCS#7 填充失败（通常是 CA 不一致）；GET 信息接口新增 NIST FIPS-197 AES-256 自检并显示在页面；结果展示 CA 来源与明文字节数，切换页签 / 离开页面自动清除明文，并说明上传文件与粘贴文本的换行差异（浏览器会把 CRLF 归一为 LF）。新增 `tests/test_cloud_key_decrypt.py`，覆盖 NIST 向量、独立 AES 实现生成的 `MD5(ca.crt)` + AES-256-CBC 已知向量、非 UTF-8 明文、错误分类与默认 CA 路径。
- **分发策略导入 / 导出 / 模板全部改为 CSV**：导出不再输出 JSON，改为固定 42 列的宽表 CSV（策略字段一列一列，带 BOM，附件 `npb-policies-<env>-<时间>.csv`）；分发点、容器集群、命名空间、工作负载、服务、Pod、云主机、VPC、子网、采集器 / 采集器组的引用写资源名称，带上下文的写成 `名称 (集群=… / 命名空间=…)` 或 `名称 (VPC=… / 可用区=…)`，多个值用 `;` 分隔；源环境找不到名称的引用导出为 `ID:<id>` 占位，导入时明确报错而不是静默丢引用。导入只接受 CSV，宽表按列解析后仍按名称在目标环境解析资源 ID，并保留旧版四列 `名称,采集点过滤规则,分发点,流量标签` CSV 的兼容；JSON 导出 / 模板 / 导入移除（粘贴 JSON 或提交对象 / 数组返回明确错误）。模板接口忽略 `format` 参数，始终返回 CSV 模板（含工作负载、云主机两条示例）。页面去掉 JSON 模板按钮，文件选择 / 文案 / 帮助手册 / 产品介绍页 / `skills/SKILL.md` 同步。
- **验证**：Python 编译通过；导出 → 导入解析 → 资源名称解析 ID 的往返测试通过（pod 上下文、VM 上下文、采集器 / 采集器组、VNI 等）；模板两条示例可解析；旧四列 CSV 仍可导入；JSON 与 `ID:<id>` 占位均返回明确错误；接口导出 `text/csv`、模板 CSV、导入 CSV 文本路径均可用。未连接真实 DeepFlow 环境执行实际创建，按项目约定真实写入需在目标环境另行验证。

## 0.316 (2026-12-27)
- **新增「平台运维工具箱」**（`/ops-tools.html`，首页「平台运维」列第 4 张卡，功能下拉第 10 项），把原半自动脚本 / 手工运维动作收进平台，7 个页签：
  - **分发策略导出 / 导入 / 模板**：导出当前环境全部分发策略为 JSON，策略里所有分发点 / 集群 / 命名空间 / 工作负载 / 服务 / Pod / 云主机 / VPC / 子网 / 采集器的引用同时写成带上下文的 `ref_names`，导入时按名称在目标环境重新解析为 ID；支持 JSON 模板、CSV 模板和原 `npb-pod / npb-vm` 的 CSV 采集点过滤规则；同名策略跳过，支持仅演练。
  - **云平台资源录入**：云平台 → 区域 → 可用区 → VPC / EPC → 子网级联选择，按行批量创建云主机与网口（`v2/vms` + `v2/vinterfaces`），支持复用已存在云主机 / 跳过已有 IP / 仅演练，逐条返回成功、跳过或失败原因。
  - **采集器批量升级**：读取采集器仓库镜像，按类型、架构、状态过滤，x86_64 / aarch64 分别选择目标镜像；只升级当前版本低于目标版本的采集器，调用 `/v1/upgrade/vtap/{lcuuid}/`（与 `deepflow-ctl agent-upgrade` 等价），默认仅演练。
  - **采集器安装**：选择采集器组、控制器地址和端口，生成 `deepflow-agent.yaml` 与目标主机上的 rpm / deb 安装脚本；使用组 SHORT_UUID，覆盖配置前备份；平台只生成脚本，不自动登录主机执行。
  - **开源组件监控**：支持 MySQL / Redis / ClickHouse / Prometheus / Grafana / Elasticsearch / Nginx / Kafka / ZooKeeper / RabbitMQ / PostgreSQL / MongoDB / etcd / MinIO / 自定义 TCP；MySQL 只读握手、Redis PING、HTTP GET / TCP，不执行写操作。启用的组件由后台每 60 秒探测一次。
  - **数据盘容量与数据库表大小**：通过免密 SSH 在指定节点执行 `df`、MySQL `information_schema.tables`、ClickHouse `system.parts`，展示挂载点容量与全部表大小，命令可编辑，SSH 失败按错误返回，不伪造 0。
  - **云平台密钥解密**：按 DeepFlow 控制器算法（`key=MD5(ca.crt)` 十六进制字符串，AES-256-CBC，IV=key 前 16 字节，PKCS#7）解密密文；可用平台默认 CA 或上传 / 粘贴 `ca.crt`；明文只返回页面，不落盘、不写日志。
- **后台任务与持久化**：批量导入 / 录入 / 升级使用统一任务 API（`/api/ops-tools/jobs`）记录进度与逐条结果；组件配置、最近状态、存储采集配置和任务记录保存到 `DATA_DIR/ops_tools.json`（`.gitignore` 已排除），服务重启后将未完成任务标记为已中断。`do_GET` / `do_POST` 均走登录守卫。
- **页面与文档**：新增 `static/ops-tools.html`（复用公共主题、面包屑、功能下拉、搜索下拉、帮助、退出、访客心跳、版本号和无环境引导）；首页、`feature-nav.js`、产品介绍页、帮助手册、`README.md`、`skills/SKILL.md`、`CHANGELOG.md` 同步；新增静态回归测试 `tests/test_ops_tools_static.py`，并把工具箱加入 env-guide 的功能页列表。
- **验证**：Python 3.6.8 编译通过；NPB 导出 / 改名导入 / CSV 真实资源名 dry-run 通过；云资源录入使用 5 级有效级联 dry-run 通过；采集器 host / all dry-run 正确区分跳过与将升级；安装脚本生成、组件监控本机 HTTP 探测、密钥已知向量解密、SSH 存储失败路径均通过；浏览器验证页面 7 个页签、10 项功能菜单、600px 无横向溢出。**真实云资源创建、真实采集器升级、真实 SSH 存储采集未在客户 / 演示环境执行**，上线前请按环境实际权限另行验证。

## 0.315 (2026-12-27)
- **首页右上角新增 GitHub 仓库入口**：未登录产品介绍页的顶部导航、登录后功能首页的右上角都加了 `https://github.com/Hmuer/deepflow-dashboard` 外链（GitHub 图标 + 文案，新标签打开，移动端只显示图标）。帮助手册与 `skills/SKILL.md` 的页面说明同步；仅加外链，不涉及服务端逻辑，版本升至 0.315 并重新打包。

## 0.314 (2026-12-26)
- **发布纪律补充**：每次更新（代码 / 静态页 / 文档 / skills / 版本号）完成后，必须 `git commit` 并 `git push origin main` 到 GitHub，不能只留在本地或只更新生产服务器；推送后要检查 `git status -sb` 没有 ahead / behind。该规则已写入 `skills/SKILL.md` §0 和 `AGENTS.md`。GitHub 仓库不含 `dist/` 安装包和真实配置 / 运行时数据，安装包仍由本地与服务器 `dist/` 提供。

## 0.313 (2026-12-26)
- **安装版托盘助手不再弹出控制台窗口**：Windows 11 默认终端会给登录启动项里的 `powershell.exe` 弹出 Windows Terminal 黑窗，`-WindowStyle Hidden` / 最小化快捷方式都不能阻止。新增 `windows/tray_launcher.pyw`，启动快捷方式改为指向包内 `python\pythonw.exe`（GUI 子系统），由它用 `CREATE_NO_WINDOW` 拉起 PowerShell WinForms 托盘脚本；开始菜单「启动托盘图标」和登录启动项同步更新。
- 升级安装成功后会先结束旧的 `windows\tray.ps1` PowerShell 托盘进程，再经 explorer 启动新的无控制台托盘，避免旧黑窗常驻；托盘原有菜单、互斥量和 UAC 回退逻辑不变。仅改 Windows 启动方式与文档，无服务端 / 页面逻辑变更；版本升至 0.313 并重新打包。

## 0.312 (2026-12-26)
- **未登录首页（产品介绍页）文案同步**：底部 CTA 由只列 4 项功能改为「业务观测、运营观测、平台运维三大类共 9 项功能」，与 0.294 / 0.299 起的登录后功能首页分类一致，不再漏掉链路主动拨测、资源资产清单、分发链路诊断、系统状态巡检、版本变更比对。首屏能力计数的 HTML 占位由 25 改为实际的 28（页面 JS 本来会覆盖，仅是源码一致性修正）。
- 仅改静态文案与版本号，无后端 / 功能逻辑变更；按发布纪律重新打包 Linux 安装包与 Windows 三件套，文档当前版本号同步升至 0.312。

## 0.311 (2026-12-26)
- **全量重新打包**：按版本号递增重新构建 Linux 安装包与 Windows 三件套（Setup / Portable / zip），供安装包可用性手动验证。本版本无功能代码变更，包含 0.309 / 0.310 的 Windows 打包加固与无环境接入引导；文档中的当前版本号同步更新。

## 0.310 (2026-12-26)
- **无环境首次使用引导**：工作台还没有配置任何 DeepFlow 环境时，功能首页在标题区与功能卡片之间显示「还没有配置 DeepFlow 环境」接入指引卡，分三步说明从哪里进入（右上角「系统设置 → 环境管理」）、填写什么（环境名称、V7.x.x / V6.6.9、API Key 或账号密码、DeepFlow 地址与端口）以及如何验证（「保存并测试」），并提示凭据从哪里获取。点「去添加环境」直接打开系统设置的「环境管理」页签、滚动并聚焦「名称」；「查看帮助手册」可原地查看说明。保存第一个环境后指引卡与「已配置环境」计数即时更新并收起，删除最后一个环境后重新出现，无需刷新页面。
- **功能页无环境引导层**：新增共享 `static/env-guide.js`（加载于首页与全部 10 个已登录功能页，产品介绍页不加载）。未配置环境时，功能页显示与首页风格一致的三步引导，避免空环境被误认为看板 / 巡检 / 资产等功能异常；主按钮「去创建环境」跳到 `/?setup=env`，首页自动打开并定位到环境表单，仍可打开帮助手册或先返回首页。支持深色 / 浅色主题、桌面与窄屏单列布局；环境列表正常时不改变原页面行为。帮助手册与开发文档同步，版本升至 0.310。

## 0.309 (2026-12-26)
- **Windows 安装器可靠性**：修复卸载器没有重新读取 `service.ini` 导致 `DataDir` 为空、选择“删除数据”时实际删错目录的问题；删除数据询问默认改为“否”。修复卸载脚本完成后 NSIS 又调用 WinSW 导致已删除的 ProgramData 被重新创建出 `logs\wrapper.log` 的问题；`uninstall.ps1` 现在等待服务进程释放句柄、重试删除并写 `logs\uninstall.log` 便于排障。新增无人值守 `Uninstall.exe /S /REMOVEDATA`（单独 `/S` 仍保留数据）；ARP 补齐 `DisplayIcon`、`QuietUninstallString`、`URLInfoAbout` 等字段；启动前检查目标端口是否被其他程序占用（退出码 6，不改配置/不停止现有服务），健康检查改为校验 `/api/landing` 的应用身份与版本，未就绪时移除失败服务注册。
- **便携版 / 便携包启动器重写**：新增标准库 `windows/portable_launcher.py`。`start.bat`（保持 ASCII + CRLF）委托启动器：启动前校验 `PORT`（1–65535）与 `HOST`；以原子写入生成缺失的 `data\settings.json` / `environments.json`，已有或损坏文件绝不覆盖；Windows 命名互斥量保证同一目录只运行一个实例，再次双击直接打开已有页面而不是再起一个绑定失败的进程；父启动器被强制结束后可从陈旧 `portable.runtime.json` / `portable.port` 自恢复；先用 TCP 探测再用 `/api/landing` 识别，明确区分“本程序已在运行”和“端口被其他程序占用”；健康检查确认版本后才打开浏览器，`DF_OPEN_BROWSER=0` 可关闭自动打开。
- **单文件便携 exe**：支持 `DF_PORTABLE_HOME` 指定解压目录（默认仍 `%LOCALAPPDATA%\DeepFlowDashboard`）。同版本启动前检查核心文件是否齐全，缺失会自动修复解压；升级前读取 `portable.port` 得到旧实例真实端口（支持自定义 `PORT`），旧版运行中时提示关闭并打开现有页面，不再错误启动第二个 `start.bat`。保留数据目录、旧模板清理与新版启动器一致。
- **Windows 原生构建**：新增 `windows/build_windows.ps1`（Windows PowerShell 5.1，NSIS 3.x），与原有 Linux/WSL `build_windows.sh` 共用 NSIS 脚本和确定性 zip 打包器 `package_windows_zip.py`；NSIS 与含中文的 PowerShell 脚本统一 UTF-8 BOM。保留稳定别名和 `SHA256SUMS-windows-<版本>.txt`。
- **自动化验收**：新增 `windows/tests/test_portable_launcher.py`（13 项单测，随包内置 Python 可运行）与 `windows/tests/smoke_windows_packages.py`（真实 zip、真实便携 exe：首次运行、二次启动、陈旧状态恢复、非法/被占用端口、旧版升级及中文/Unicode 配置保留）。本机另完成提权安装器验收：真实 0.307→0.309 升级、重复安装、`/S` 保留数据卸载、全新安装默认回环、占用端口预检、`/S /REMOVEDATA` 彻底卸载、备份恢复后最终安装健康，64 项检查通过。文档同步，版本升至 0.309。

## 0.308 (2026-12-26)
- **便携 exe / zip 不再带 `*.example` 配置模板**：0.304 便携 exe 运行后出现 Windows「选择一个应用以打开此 .example 文件」弹窗并挡住启动。0.308 起 `start.bat` 不再引用模板（ASCII + CRLF）；便携 exe 的 NSIS 启动器把模板嵌入 exe、从解压目录排除（旧 0.304 解压目录里残留的 `.example` 会被删除），首次运行或缺失时直接写出 `data\settings.json`（完整默认模板）与 `data\environments.json`（空环境）；便携 zip 不再包含 `.example`，`start.bat` 用 `echo` 生成默认的 `data\settings.json`（含默认 `exclude_services`）与空的 `data\environments.json`。安装器仍保留模板（`install.ps1` 用它们初始化 ProgramData），并增加无模板时写最小默认值的回退。登录后到系统设置配置环境，或编辑 `%LOCALAPPDATA%\DeepFlowDashboard\data\*.json`；旧版本解压目录里的 `.example` 可直接删除。
- `windows/start.bat` 改为 ASCII + CRLF，并去掉端口探测 / `start` 分支，只保留启动 Python 服务与错误时 `pause`（端口被占用时 `server.py` 会打印明确错误并以 1 退出）；便携 exe 仍是首次解压到 `%LOCALAPPDATA%\DeepFlowDashboard`、自动打开 `http://127.0.0.1:8787/`。
- `server.py` 的 `load_store()` 对空文件 / 半截 JSON 的 `environments.json` 改为回退空环境并打印警告（旧代码直接 `json.load` 抛异常，服务启动即退出）；正常文件的行为不变，损坏文件不会被覆盖，便于排查。
- `windows/INSTALL_WINDOWS.md`、`skills/SKILL.md` 同步；版本号升至 0.308。

## 0.307 (2026-12-26)
- **install.sh 安装后默认监听 0.0.0.0**：不再需要额外传 `HOST=0.0.0.0`，安装完成即可从内网访问 `http://<服务器IP>:18573/`；`server.py` 直接运行仍默认 `127.0.0.1`，只改 systemd unit 的默认 `HOST`。要恢复仅本机监听，安装时设置 `HOST=127.0.0.1`（或改 unit 里 `Environment=HOST=127.0.0.1` 后 `systemctl daemon-reload && systemctl restart deepflow-dashboard`）。
- 安装成功提示中的健康检查改为 GET 状态码（此前 `curl -I` 因未实现 HEAD 会显示 501），并在 0.0.0.0 模式下提示确认防火墙端口、尽快修改默认登录密码；帮助手册的部署说明与产品介绍页的 Python 版本 / 监听说明同步；`install_README.md`、`README.md`、`skills/SKILL.md` 同步，版本号升至 0.307。

## 0.306 (2026-12-26)
- **修复 install.sh 生成的 systemd service 无法启动**：此前 `PYTHON_BIN` 默认值 `python3` 被原样写入 `ExecStart=`，systemd 报 `Executable path is not absolute` 并拒绝启动（0.305 及以前在未使用绝对路径的机器上都会触发）。`install.sh` 现在先用 `command -v` 把 `python3` / `python3.6` / 相对路径解析成绝对路径，再用于版本检查和 `ExecStart=`；生成的 unit 中 `ExecStart` 恒为绝对路径。
- 已用 Python 3.6.8 容器验证默认 `PYTHON_BIN=python3` 和显式绝对路径两种安装方式，生成的 unit 均为绝对路径；版本号升至 0.306。

## 0.305 (2026-12-26)
- **兼容 Python 3.6.8 运行环境**：`server.py` 自行定义与 3.7+ 等价的 `ThreadingHTTPServer`（`ThreadingMixIn + HTTPServer`，`daemon_threads=True`），3.6 不再因导入失败；两处 `subprocess.run` 去掉 3.7+ 的 `capture_output` / `text` 参数，改用 `stdout/stderr=PIPE` + `universal_newlines`，其中 SSH 巡检文本输出显式按 UTF-8 解码（`encoding="utf-8", errors="replace"`），避免 3.6 在 C locale 下解码失败。
- `install.sh` 最低版本门槛从 3.8 调整为 3.6（仍建议 3.10+；3.6 / 3.7 官方已停止安全更新），systemd unit 增加 `PYTHONIOENCODING=utf-8`；`install_README.md`、`README.md`、`skills/SKILL.md` 同步兼容性说明。已用 Python 3.6.8 实测启动、登录与 SSH 输出解码。

## 0.304 (2026-12-26)
- **修复 Windows 便携版「看起来没运行 / 打不开」**：便携包 `start.bat` 现在会在服务成功监听端口后自动打开 `http://127.0.0.1:8787/`（此前 README 写了自动打开浏览器但脚本并未实现，启动后只有黑色命令行窗口，浏览器还停在别的端口，容易被当成没启动）。`server.py` 改为先绑定端口、成功后再启动定时线程并打开浏览器；端口占用时打印明确提示并以退出码 1 结束，`start.bat` 会保留窗口便于查看错误。若端口已被监听，`start.bat` 不再启动第二个实例，直接打开现有页面。
- **新增 Windows 单文件便携版 exe**：`dist/DeepFlowDashboard-Portable-<版本>.exe`（稳定别名 `DeepFlowDashboard-Portable.exe`）。NSIS 静默自解压：首次运行把内置 Python / 程序 / 静态资源解压到 `%LOCALAPPDATA%\DeepFlowDashboard` 后启动 `start.bat`，免安装、无需管理员权限、不注册服务；数据在 `%LOCALAPPDATA%\DeepFlowDashboard\data`，同版本再次双击直接启动，升级先关闭旧窗口再运行新版 exe（数据保留）。旧版仍在运行时升级会提示先关闭旧命令行窗口。启动后会自动打开浏览器；首次登录 `admin / Yunshan@3302`，再在系统设置 → 环境管理中添加 DeepFlow 环境（首次启动显示 `0 environment(s)` 是配置为空，不是启动失败；此时控制台会额外提示去添加环境）。
- 首页 / 产品介绍页下载菜单新增「Windows 便携版（EXE）」，接口 `GET /api/download-package?platform=windows-portable` 返回稳定别名文件；保留原 zip 便携包（真正零写入 / U 盘场景）。`windows/INSTALL_WINDOWS.md`、README、帮助手册、`skills/SKILL.md` 同步；版本号升至 0.304。

## 0.303 (2026-12-26)
- **链路主动拨测：HTTPS 证书有效期检测 + 新列**：`curl` 且 URL 为 `https://` 的任务在拿到目标观测后，由平台服务器直接做 TLS 握手读取证书 notAfter（纯标准库 DER 解析，过期 / 自签证书也能读到到期时间）；记录新增 `cert_expire` / `cert_error`，任务列表新增「证书有效期」列（到期日期 + 剩余 / 今天到期 / 已过期天数；≤30 天琥珀色、已过期红色；平台无法访问目标显示「检测失败」）；同一 host:port 缓存成功 300s / 失败 60s，多节点任务不重复握手。证书到期不改变任务质量等级、目标可用率、时延、丢包或 KPI。
  - 检测点在平台网络侧（DeepFlow 实时拨测只有 5 个固定命令、curl verbose 输出不含证书信息），节点可达但平台不可达的内网目标会显示检测失败；详情弹窗与 HTML 拨测报告同步显示证书有效期。
  - **任务列表操作列收成一个「操作」按钮**：鼠标悬停或点击后展开 详情 / 立即拨测 / 编辑 / 启用或停用 / 删除，菜单 fixed 定位不被表格滚动容器裁剪；表格改为 14 列、空态 `colspan=14`、操作列宽度收窄，证书列不自动隐藏。
  - 帮助手册、首页 / 产品介绍页功能描述、`skills/SKILL.md` 同步；版本号升至 0.303。

## 0.302 (2026-12-26)
- **平台运营分析默认查询最近 1 天**：打开 `/operations.html` 默认时间范围为最近 1 天（`state.minutes=1440`、时间标签「最近 1 天」、1d 快捷按钮高亮）；`/api/ops` 未传 `minutes` 时默认 1440，`build_operations` / 局部 builder 的缺省 `minutes` 同步改为 1440。时间选择器仍支持 5m–30d 手动切换；报表推送弹窗的数据范围仍是独立配置，不受页面默认值影响。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.302。

## 0.301 (2026-12-26)
- **平台运行状态：整页监控结果缓存 60 秒**：`/api/env-overview`（`include_checks=False`）按环境 + 分钟对齐时间窗口复用 `_cache_key` / `_cached_json`，返回 `X-Cache: HIT|MISS`；重复进入、多标签 / 多用户查询同一窗口时只计算一次。相对时间窗口改为 `_resolve_window` 分钟对齐。
  - 缓存只放在路由层；系统状态巡检 `_run_env_inspection` 调用的 `build_env_overview(include_checks=True)` 不经过该缓存，手动 / 定时巡检仍取最新结果。环境 / 设置变更由 `_CACHE_CFG_VER` 让旧缓存失效。
  - 当前一次整页约 76 个并行 DeepFlow 任务（14 个基础指标 + 10 个 v1 / v2 / warrant 接口 + 26 组告警 × 2）；缓存主要省多标签 / 多用户 / 切换回同一窗口的重复计算，首次打开仍需完整查询。
  - 分发链路诊断 `/api/npb-check` 按之前建议暂不缓存（显式「运行诊断」需保留强制刷新语义）；资源资产清单、业务健康看板 / 业务 / 服务墙、HTTP / MySQL 资源卡片已有各自缓存，未改动。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.301。

## 0.300 (2026-12-26)
- **平台运营分析：用户筛选改为卡片级局部刷新 + 服务端整页基础缓存**：
  - 「功能使用情况」/「API 调用 Top」切换用户下拉时只请求对应卡片（`/api/ops?...&only=module` / `only=api`），沿用当前已展示窗口，不再重跑 KPI、用户活跃度、数据输出监控和上期对比。完整整页约 20 条 `deepflow_admin` 查询；局部功能 1 条、局部 API 2 条。
  - 后端新增 `build_operations_module` / `build_operations_api`，抽出 `_ops_api_query` / `_ops_api_view` / `_ops_mods_from` 与整页共用；`/api/ops` 新增 `only` 参数，窗口改由 `_resolve_window` 解析（相对窗口对齐到最近一个已完成分钟）。
  - 无用户筛选的整页结果按 `(env, minutes, start, end)` 缓存 60 秒（返回 `X-Cache`），切回「全部用户」的局部请求优先复用该缓存；局部请求失败时前端回退整页加载。新增 `module_error`，功能查询失败时显示错误而不是当作 0 / 无访问。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.300。

## 0.299 (2026-12-26)
- **首页第三类名称改为「平台运维」**：首页 03 分类、功能切换下拉分组、帮助手册与文档同步「平台运维」；分类下的三个功能不变（分发链路诊断 / 系统状态巡检 / 版本变更比对）。
- `skills/SKILL.md` 同步；版本号升至 0.299。

## 0.298 (2026-12-26)
- **「系统合规巡检」改名「系统状态巡检」**：首页卡片、功能页标题、面包屑、功能切换下拉、产品介绍页、帮助手册与巡检报告标题同步改名；巡检 23 项口径、页面 URL 与接口不变。
- **功能页下拉按首页三类分组**：菜单内显示「业务观测 / 运营观测 / 运维」分组标题与分隔线，功能顺序与首页一致；9 个功能页统一生效，菜单过高时内部滚动。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.298。

## 0.297 (2026-12-26)
- **系统合规巡检默认时间范围改为最近 7 天**：页面时间选择器默认「最近 7 天」（10080 分钟）、快捷按钮 7d 高亮；首次进入不调整时间直接点击「立即巡检」也按 7 天窗口执行。手动切换其他范围或自定义时间不受影响。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.297。

## 0.296 (2026-12-26)
- **平台运营分析：功能使用情况 / API 调用 Top 的用户下拉各自按卡片口径取数**：
  - 「功能使用情况」的用户下拉只列出当前窗口内有功能访问记录（`apientry` 的 `tag.http_referer` 命中功能页面正则）的用户，按功能使用次数降序；只调用 API、未使用功能的用户不再出现（例如 demo 的 admin / 李飞 / Zhenyu Zhou）。
  - 「API 调用 Top」的用户下拉只列出当前窗口内有 API 调用（`apientry` 调用次数 > 0）的用户，按 API 调用次数降序；两个下拉不再复用同一份选项，空值仍为全部用户，当前选择不在选项里时保留，切换环境重置为全部用户。
  - `/api/ops` 新增 `module_users` 字段；`filter_users` 保留为 API 调用 Top 的用户选项（均排除未识别 `'-'`，Top1000）。KPI、上期对比、数据输出监控与报表邮件仍为全量口径。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.296。

## 0.295 (2026-12-26)
- **服务墙无流量业务改为空态**：业务在当前时间窗口内完全没有流量时，`build_report` 会抛「无数据」错误；`/api/service-wall` 现在捕获该错误，返回 200 空服务墙（`services=[]`、`empty_reason="当前时间窗口内该业务没有流量数据"`），页面显示空态提示而不是加载失败；业务不存在等其他错误仍返回 502。帮助手册、`skills/SKILL.md` 同步；版本号升至 0.295。
- **V6 未归属业务服务数去重**：V6「未归属业务」业务卡片的服务数改为按 `auto_service` 名称去重（与服务墙唯一服务数一致），不再按同名多行数计算。

## 0.294 (2026-12-26)
- **功能首页按新分类整理并统一改名**：
  - 01 **业务观测**：业务全景状态（原「业务墙」）/ 业务健康看板（原「业务健康总览」）/ 链路主动拨测（原「自动拨测」）。
  - 02 **运营观测**：平台运营分析（原「运营数据总览」）/ 平台运行状态（原「运行环境总览」）/ 资源资产清单（原「资源总览」）。
  - 03 **运维**：分发链路诊断（原「分发自检」）/ 系统合规巡检（原「系统巡检」）/ 版本变更比对（原「升级对比」）。
  - 首页三列顺序、分类说明、卡片悬停说明与标签同步调整；功能页标题、面包屑、功能切换下拉、帮助手册、产品介绍页、报告标题与运营邮件标题同步使用新名称。页面 URL、API 路径与数据结构不变。
  - `skills/SKILL.md` 同步；版本号升至 0.294。

## 0.293 (2026-12-26)
- **业务墙下钻改为「业务 → 服务墙 → 业务健康总览」**：业务墙点击业务卡片后进入新页面 `/service-wall.html?env=…&biz=…`，展示该业务下全部服务的状态卡片（正常 / 需关注 / 风险 / 无数据、健康分、请求 / 错误率 / 时延 / 超时与请求走势）；点击某个服务后才进入业务健康总览，并自动只筛选该服务（`/dashboard.html?env=…&biz=…&service=…`）。
  - 新增 `GET /api/service-wall`，与业务健康总览（选中同一业务）共用 `build_report` 响应缓存；`build_report` 选业务时额外返回全部服务基础指标 `service_items`，服务级异常检测 Top 从 150 提高到 300。
  - DeepFlow 返回的同名服务多行按服务名合并（请求 / 超时求和，错误率 / 时延按请求量加权）；V7 业务卡片的「N 个服务」按名称去重，业务墙与服务墙数量一致。
  - 服务墙标题不进入功能切换下拉（业务墙的上下文下钻页）；业务健康总览的 `env / biz / service` 同步到 URL，支持直达与刷新保持；业务墙、帮助手册、首页 / 介绍页、README、`skills/SKILL.md` 同步；版本号升至 0.293。

- **系统巡检：新增「巡检设置」与 DeepFlow 集群 kubeconfig**：顶部原「服务器巡检」并入「巡检设置」，内含「服务器命令巡检」「DeepFlow 集群 kubeconfig」两个页签；kubeconfig 按当前环境配置执行节点 / kubectl 路径 / kubeconfig 绝对路径 / 可选 context，复用当前环境 SSH 用户 / 端口，不保存 kubeconfig 内容 / 密码 / 私钥；设置内可测试 kubectl 可用性、节点查询权限、Pod 列表权限。
  - 启用后「K8S集群状态」「所有POD状态」通过 SSH 在执行节点使用 kubectl + kubeconfig 查询 DeepFlow Server 所在集群（节点 Ready / NotReady、Pod phase / 容器就绪），不再使用 Web API 返回的全部容器集群；未启用时这两项保持 Web API，其他检查始终 Web API。检查方式新增 `kubectl`。
  - 新增 `POST /api/env-inspection/kube`、`POST /api/env-inspection/kube/test`；`GET /api/env-inspection` 增加当前环境 `kube` 配置；run 记录 `kube` / `kube_result`。环境字段 `kubeEnabled / kubeHost / kubectlPath / kubeconfigPath / kubeContext`；帮助手册、`skills/SKILL.md`、首页 / 介绍页同步。

## 0.292 (2026-12-26)
- **运营数据总览加载失败提示更醒目**：页面顶部新增红色错误卡片（图标 / 标题 / 错误原文 / 操作按钮），不再只显示一行小字；保留「重新加载」按钮。
- **缺少 deepflow_admin 数据源时额外提醒切换环境**：错误卡片显示「请切换到其他组织对应的环境后再查看」的说明（列出当前环境名，并提示例如 Default 环境），提供「切换环境」按钮聚焦 / 打开右上角环境下拉；没有对应环境时提示到「系统设置 → 环境管理」添加该组织的 API Key 环境。
- `load()` 增加请求序号，切换环境或连续刷新时丢弃过期响应；帮助手册、`skills/SKILL.md` 同步；版本号升至 0.292。

## 0.291 (2026-12-26)
- **环境管理「当前」标记改为按当前浏览器选择显示**：此前首页系统设置环境列表的「当前」取自服务端 `environments.json.active`，各功能页又优先使用浏览器 `localStorage.df_env_id`，会出现列表显示一个「当前」、页面实际用另一个环境的情况。现在列表优先按 `localStorage.df_env_id` 标记当前环境，未选择时回退服务端默认；点击「使用」同时写入浏览器选择和服务端默认；新增环境后同步当前浏览器选择；删除当前环境时清理本地选择。帮助手册、`skills/SKILL.md` 同步；版本号升至 0.291。

## 0.290 (2026-12-26)
- **多组织提示按认证方式细化**：环境管理提示改为「V6 / V7 均支持多组织；使用 API Key 认证时一个 Key 只对应一个组织，多组织请添加多个环境并在页面顶部切换；用户名密码登录一般无需按组织拆分」。
- **维保到期改读独立维保授权文件**：环境管理的「维保到期」手工字段移除（环境配置不再保存 / 返回 `warranty`，旧配置残留值忽略）；运行环境总览和系统巡检的「授权 / 维保到期」改为读取 DeepFlow 授权管理的 `/api/warrant/maintenance` 维保授权文件，`EXPIRATION_DATE` 为空时按 `MAINTENANCE.activation_time + expiration_days` 计算，多个文件取最近到期，未上传标「需人工确认」、接口失败标「无法检查」；巡检检查方式改为 Web API（旧记录保留 Web API + 本地）。帮助手册、README、`skills/SKILL.md` 同步；版本号升至 0.290。

## 0.289 (2026-12-26)
- **环境管理新增多组织提示**：系统设置 → 环境管理顶部新增「多组织请添加多个环境：一个环境对应一个组织 / API Key，使用时在页面顶部切换。」帮助手册、README、`skills/SKILL.md` 同步；版本号升至 0.289。

## 0.288 (2026-12-26)
- **回退环境管理的单环境多 Key 改动**：移除 0.286 新增的 `adminApiKey` 环境字段、`deepflow_admin` 按库切换 Key 的自动路由，以及前端「deepflow_admin API Key（可选）」输入 / 清除控件；环境恢复为单 API Key 模型，每个环境对应一个组织，多组织场景通过添加多个环境并手动切换。帮助手册、README、`skills/SKILL.md` 同步恢复；版本号升至 0.288。

## 0.287 (2026-12-26)
- **定时巡检支持两种模式，并明确显示下次执行时间**：
  - 设置弹窗新增「执行模式」：**按间隔执行**（原有 5 分钟 – 30 天）和**每周指定日期**（周几 + HH:MM，按服务器本地时区）。总览的定时巡检卡片直接显示「每 X」或「每周X HH:MM」以及「下次 YYYY-MM-DD HH:MM」。
  - `settings.json.inspection` 增加 `schedule_mode`、`weekday`（0=周一..6=周日）、`time`（HH:MM）、`interval_anchor`、`next_run_at`；旧配置自动按 interval 兼容。
  - 按间隔模式从保存 / 启用时刻起算，首次在一个间隔后执行；设置弹窗显示当前起算时间和下次执行时间，修改配置时显示「保存后预计」。每周模式按服务器本地时区到点执行，下一次为下周同一时间。
  - `next_run_at` 持久化，服务重启不再重新计时；只有启用 / 模式 / 间隔 / 周几 / 时间变化才重算，修改数据窗口或服务器命令不重置；API 忽略客户端提交的 `next_run_at / interval_anchor`。
  - 旧版本没有保存起算时间，升级后首次启动会以启动时刻初始化下一次执行时间，之后重启不再重置。帮助手册、`skills/SKILL.md`、`settings.json.example` 同步；版本号升至 0.287。

## 0.286 (2026-12-26)
- **多组织 Cloud 环境支持：deepflow_admin 数据使用独立组织的 API Key**（该能力已在 0.288 回退，多组织场景改用多个环境）：一个 DeepFlow API Key 只属于创建时的组织；当业务数据在 Sandbox、deepflow_admin 数据在 Default 时，环境配置新增可选的「deepflow_admin API Key（Default 组织）」。
  - 后端：`environments.json` 增加 `adminApiKey`；`env_request` 按请求体 `DATABASE == "deepflow_admin"` 自动使用该 Key，运营页的 `/api/fuser/v1/users_all` 和 `_has_admin_ds` 数据源检查也走该 Key；其余业务 / 资源 / 采集器数据仍使用主 API Key，留空则回退主认证；「保存并测试」会同时验证 deepflow_admin Key 与 deepflow_admin 数据源。
  - 前端：环境管理新增「deepflow_admin API Key（可选）」输入框（留空保留已设置值、不回显）和「清除已设置的 deepflow_admin Key」勾选项；环境列表显示是否已设置；帮助手册、README、`skills/SKILL.md` 同步；版本号升至 0.286。

## 0.285 (2026-12-26)
- **巡检总览状态芯片适配窄屏**：调整等宽芯片的 `flex-basis` 与间距，在 1370（常见 2x 截图对应的 CSS 宽度）、1600、1440、600 下异常 / 提醒 / 需确认保持单行，不再出现 2+1 换行；版本号升至 0.285。

## 0.284 (2026-12-26)
- **巡检总览状态更醒目**：结果卡将异常 / 提醒 / 需确认改为 3 个等宽彩色芯片（异常红、提醒橙、需确认蓝），有「无法检查」时追加第 4 个，0 项芯片置灰不可点；点击芯片直接展开巡检明细并筛选到对应状态（同时清空搜索）。「需确认」在明细行、状态过滤、分组统计和行边框同步改用蓝色，与异常 / 提醒 / 正常形成清晰区分；检查方式标签里的「人工确认」仍保持灰色，避免和状态混淆。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.284。

## 0.283 (2026-12-26)
- **功能首页改为按类型分区**：把原先 9 张等权卡片按用途分成三列，每列 3 项，降低刚打开页面时的选择负担。
  - 01 **业务与运营**：业务健康总览 / 业务墙 / 运营数据总览；02 **环境与资源**：运行环境总览 / 资源总览 / 系统巡检；03 **验证与升级**：自动拨测 / 分发自检 / 升级对比。每列有类型序号、名称、项数和一句分类说明。
  - 卡片从竖向大卡改为横向紧凑行：图标 / 标题 / 两行内描述 / 标签 / 右侧箭头，完整说明保留在悬停 `title`；顶部摘要条保留，并新增「功能类型」统计（共 3 类 / 9 项）。
  - 桌面三列、≤760px 单列；1366×768 下三类分区与页脚完整可见，600px 下无整页横向溢出。帮助手册首页说明、`skills/SKILL.md` 同步；版本号升至 0.283。

## 0.282 (2026-12-26)
- **修复巡检历史「查看」点击无响应**：此前点击「查看」只重新渲染当前记录，且巡检明细默认收起，当前记录看起来没有任何变化；切换旧记录也只更新总览、不展开明细。现在历史「查看」会切换到该记录、强制展开巡检明细并滚动定位（`openInspectionDetails`），当前记录与旧记录都生效；按钮补充「查看该巡检记录的巡检明细」提示。帮助手册、`skills/SKILL.md` 同步；版本号升至 0.282。

## 0.281 (2026-12-26)
- **系统巡检新增首屏总览**：进入页面不再先铺 23 项明细，而是显示 5 张 KPI：**巡检结果**（结论级别及异常 / 提醒 / 无法检查 / 需确认构成）、**健康度**（0–100 加权分与等级）、**巡检项目**（23 项及状态构成）、**巡检次数**（该环境历史巡检记录总数）、**定时巡检**（启用状态 / 间隔 / 数据窗口）。
  - 巡检明细默认收起，点击总览右上角「查看明细」展开；总览同时提供「立即巡检 / 导出报告」。服务器命令巡检、巡检历史继续默认收起。
  - 健康度口径：`（正常×1 + 提醒×0.5 + 无法检查/需人工确认×0.25）÷（总项−不适用）×100`；等级沿用 ≥85 优秀、≥70 良好、≥50 需关注、其余风险；不适用不计入分母。
  - `GET /api/env-inspection` 新增 `history_total`（该环境全部历史记录数，`limit` 只截断 `history` 列表）；帮助手册、`skills/SKILL.md` 同步；版本号升至 0.281。

## 0.280 (2026-12-25)
- **系统巡检页面重构**：从 23 项等权长表格改为「结论 + 筛选 + 分组检查项」，仅改前端展示与交互，不改变 23 项检查口径与接口。
  - 巡检结果顶部显示结论和可点击状态统计（全部 / 需处理 / 异常 / 提醒 / 需确认 / 正常）；默认只看需处理项，支持按状态、关键词筛选；切换记录时自动恢复合适的默认视图，空结果提供一键查看全部。
  - 检查项按 系统 / Web / 监控 分组，组可折叠；同组内按严重程度排序；每项显示状态、检查方式、检查结果与处理建议，正常项不展示处理建议，长详情可展开 / 收起。
  - 服务器命令巡检、巡检历史默认收起为折叠卡片，摘要显示状态 / 条数；历史表结论列压成状态徽标，减少横向占用；时间统一为 `YYYY-MM-DD HH:mm:ss`。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.280。

## 0.279 (2026-12-25)
- **分发自检页面移除「口径与限制」区**：`/npb-check.html` 不再渲染 notes、指标查询失败列表和「口径与限制」卡片；页面只保留链路、定位路径、采集器明细和检查项。业务流量查询范围、方向 / 源端口限制、分发发送 `tx_dropped` 口径、资源监听 24h 回看、IP 策略按流量 agent 推导等说明统一放到帮助手册。API 仍返回 `notes` / `metric_errors` / `resource_errors`，便于排障。
  - `skills/SKILL.md` 同步；版本号升至 0.279。

## 0.278 (2026-12-25)
- **修复「升级对比」升级前检查结果不可见**：之前点完升级前检查只显示“基线已记录 / 版本 / 时间”，看不到检查了什么；现在完成后立即在页面显示完整结果。
  - 升级前检查摘要（14 项中正常 / 提醒 / 异常 / 无法检查 / 人工确认 / 不适用数量）、升级前基线结果表，以及默认展开的 **14 项检查详情**：每项的检查状态和实际读取值（认证用户、版本、控制器数量、资源对象数量、采集器状态、应用请求量 / 网络流量 / L7 响应 / 分发流量、异常指标、自身监控、容量、License）。
  - 空状态先列出 14 项检查范围；按钮改名为「执行升级前检查」/「执行升级后对比」；对比结果中新增可展开的升级前 / 升级后检查详情，升级前检查结果不会在对比后被抹掉。
  - 检查结果仍然不是门禁：升级前已有的提醒 / 异常会显示但不阻断，升级后只比较是否新增或变差。帮助手册、`skills/SKILL.md` 同步；版本号升至 0.278。

## 0.277 (2026-12-25)
- **分发自检不再用团队全部采集器检查 IP 策略**：业务流量查询改为按 `agent` 分组；对 IP / CIDR 等没有采集点资源的策略，采集器只从第 2 步业务流量中出现的 agent 推导，并与策略采集器范围取交集。
  - 第 2 步业务流量为 0（或查询失败 / 流量中未找到 agent）时，采集器采集、分发发送两个阶段标为 unknown「无匹配采集器 / 无法验证」，不再检查团队全部采集器，因此不会再出现「采集器范围 8/10 失联」「系统负载高」这类与本策略无关的风险。
  - 第 2 步有流量时按流量中匹配到的 agent 检查采集器 / 分发发送；资源类策略仍保留 工作负载 → POD → 容器节点 → 采集器 反查。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.277。

## 0.276 (2026-12-25)
- **分发自检表格精简**：
  - 「采集器定位路径」去掉「策略范围」列；采集器本身就是由策略采集点和范围反查出来的，单独列「在策略范围」没有信息量。仅在异常时在采集器单元格副行提示「不在策略范围 / 采集器未找到」；POD IP 列移到 POD 后面，列序改为 工作负载 / POD / POD IP / 容器节点 / 采集器 / 侧。
  - 「采集器明细」右半区合并列：队列%（覆盖 / 熔断）合并为「队列」（副行覆盖 · 熔断），资源监听错 + 日志错/警合并为「资源 / 日志」（主行监听，副行日志 错/警），减少列数并加清晰标签；问题列保留。
  - 版本号升至 0.276。

## 0.275 (2026-12-25)
- **分发自检资源监听辅助指标改为至少回看最近 24h**：`deepflow_agent_resource_watcher.metrics.list_error` 上报较稀疏（可能数小时一次），之前按 1h 检查窗口查询，会把正常的采集器误显示为「未上报资源监听指标」。现在辅助检查固定回看至少 24h；窗口内无上报但 24h 有上报且 list_error=0 时显示正常，只有 24h 仍无上报才标未知，且仍不参与采集器节点状态判定。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.275。

## 0.274 (2026-12-25)
- **系统巡检清单新增「检查方式」列**：每条检查返回 `method`，区分 `Web API`（DeepFlow HTTP 接口查询）、`SSH`（服务器命令巡检）、`人工确认`（平台不自动采集）和 `Web API + 本地`（授权 API + 维保本地日期）；页面与 HTML 报告均展示并带悬浮说明。时间同步、MySQL 备份默认「人工确认」，配置并成功执行同名服务器命令后改为 `SSH`；读取旧记录时由 `_inspection_fill_methods` 自动补齐，不改写历史文件。
- **「巡检设置」拆成两个独立入口**：顶部「定时巡检」只维护全局启用 / 间隔 / 数据窗口；顶部「服务器巡检」只维护当前环境 SSH（启用 / 用户 / 端口 / 额外主机）与全局巡检命令。保存服务器配置不再重置定时巡检的下一次执行时间；接口仍按增量提交到 `/api/env-inspection/config` 与 `/api/env-inspection/ssh`。
- 帮助手册、`skills/SKILL.md`、`static/inspection.html`、`server.py`、`report_render.py` 同步；版本号升至 0.274。

## 0.273 (2026-12-25)
- **「变更中心」简化为「升级对比」**：去掉变更单、用途 / 类型 / 组件、测试环境、关联演练单、回滚、门禁和编辑弹窗，只保留「记录升级前基线」和「升级后对比」两个动作；升级前后不需要填写任何表单。
  - 页面 `/changes.html` 改为环境选择 + 两个按钮；记录升级前快照后，升级完成再取一次快照，页面输出异常 / 需关注 / 变化计数、问题列表、环境对比表和可折叠的检查项状态。数据量取检查时最近 15 分钟窗口对比。
  - 对比只看**相对升级前新出现的变差**：资源对象或采集器缺失、运行采集器变失联 / 未注册、数据窗口无数据、数据量低于基线 50%、新出现异常指标、监控数据中断、认证 / 控制器 / License 等检查变差；版本变化、Agent 版本变化、资源新增属于信息。升级前基线已有的异常不计入升级回归，页面会提示基线异常 / 提醒数量。
  - 新后端 `_upgrade_*` 和独立数据文件 `DATA_DIR/upgrade_compare.json`，接口 `GET /api/upgrade-compare`、`GET /api/upgrade-compare/detail?id=`、`POST /api/upgrade-compare/before`、`POST /api/upgrade-compare/after`；快照在后台线程执行，页面轮询。复用原有 14 项检查采集数据，但自动探测版本并临时使用 v6 / v7 adapter，不要求先同步环境版本。
  - 旧变更中心后端、`changes.json` / `change_runs/` 和已有记录保留但不再从页面进入；首页、功能下拉、产品介绍页、帮助手册和 `skills/SKILL.md` 的功能名同步为「升级对比」；版本号升至 0.273。

## 0.272 (2026-12-25)
- **分发自检进入页面不再自动开始**：打开页面不自动选中第一个策略、不自动请求 `/api/npb-check`；改为提示「请选择分发策略」/「选择分发策略后点击开始自检」。手动选择策略后点击「开始自检」才执行；切换环境会清空已选策略和结果，修改时间范围也不自动触发。避免打开页面即跑一次查询、或误看上一个策略的结果。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.272。

## 0.271 (2026-12-25)
- **采集器运行健康：Agent 配额 / 异常拆成两列**：`Agent 配额` 只显示 `CPU 配额 · 内存配额`（CPU 左、内存右）；`异常` 单独一列显示 `v1/vtaps` 当前异常位徽标（CB / 内存 / 线程等），可按异常数排序；当前窗口无异常时显示「—」。表格从 11 列变 12 列，`agents[]` 增加 `exception_count`，表描述 / 表头提示 / 帮助 / `skills/SKILL.md` 同步。
- 旧的「熔断 / 限值」合并列、旧截图里的「内存限值 / CPU 限值」是历史文案。

## 0.270 (2026-12-25)
- **分发自检策略过滤节点显示策略内容**：节点 01「策略过滤」副标题从「分发点 127.0.0.1」改为配置的采集点内容，如「工作负载 ticket-web」「工作负载 grafana、radius 等 7 个」「POD / 容器服务 / 命名空间 / 集群 / 云主机 / IP」；分发点只在节点 05 显示，避免重复。
  - 版本号升至 0.270。

## 0.269 (2026-12-25)
- **分发自检拓扑分发发送节点精简**：节点副标题从「本机发送失败 X · 队列覆盖 Y · 熔断 Z · 高负载 H 台」压缩为「本机失败 X · 覆盖 Y · 熔断 Z」；高负载且无失败时显示「高负载 N 台」。完整指标仍在检查项与采集器明细，避免 180px 节点内文字溢出。
  - 版本号升至 0.269。

## 0.268 (2026-12-25)
- **分发自检业务流量 / 策略匹配流量只看是否有流量、是否掉到 0**：不再与上期比较下降幅度，也不在页面上显示「较上期 -X%」风险；上期数据只用于判断当前窗口是否为 0 且上期有流量（提示掉到 0）。当前有流量即正常，当前 0 / 上期有流量才提示风险，上期也为 0 则未知。拓扑业务流量节点只显示业务流量与策略匹配包数。
  - 帮助手册、产品介绍页、`skills/SKILL.md` 同步；版本号升至 0.268。

## 0.267 (2026-12-25)
- **Agent 配额列按 CPU 左、内存右排列**：表头已是「Agent 配额 / 异常」、值已是「CPU 配额 16% · 内存配额 63%」，本次把单元格顺序调整为 CPU 在前、内存在后，表描述 / 表头提示 / 帮助同步；旧的「熔断 / 限值」「内存限值 / CPU 限值」是 0.264 之前的文案，刷新旧实例或确认页脚版本即可。
- 旧截图对应的 23 项巡检与配额逻辑不变。

## 0.266 (2026-12-25)
- **采集器运行健康：把「链路 / 流量」改为「采集网卡 / 流量」**：`链路` 之前容易被理解成业务链路 / 物理网卡；实际是 `deepflow_agent_net` 的 `tag.name` 去重，即采集器在多少个接口（含 lo / veth / cali 等虚拟接口）上采集了流量，不是物理网卡数。列头、单元格（「29 采集网卡」）、表描述、表头提示、帮助手册和 `skills/SKILL.md` 同步。
- **明确 RX/TX 口径**：`rx_gbps = Sum(metrics.rx_bytes) / 窗口秒 × 8 / 1e9`，`tx_gbps` 同理；Agent monitor 上报的 `rx_bytes` / `tx_bytes` 是每个上报周期的累计差值（`new - old`），Dashboard 汇总窗口内增量后除以窗口秒，得到窗口平均 Gbps（不是瞬时值）；虚拟接口可能重复计数。

## 0.265 (2026-12-25)
- **修复分发自检「策略匹配流量」误显示 0**：`flow_metrics.traffic_policy`（当前窗口与上一窗口）查询漏了 `DATA_SOURCE:"1m"`，导致 ticket-web 这类策略在页面显示「策略匹配 0 包」，但 DeepFlow 资源分析里按 `pod_group=ticket-web` 能查到流量。现在当前窗口 / 上一窗口都带 `DATA_SOURCE:"1m"`，实测 ticket-web 的策略匹配流量与业务流量一致（约 6,570 包），并继续与业务流量对比展示。
  - 这是分发自检查询自身的问题，不是 DeepFlow 没有采集到策略流量。`skills/SKILL.md` 补充：所有 `flow_metrics` 查询（包括 `traffic_policy`）必须带 `DATA_SOURCE:"1m"`，不能只在网络指标查询里带。
  - 版本号升至 0.265。

## 0.264 (2026-12-25)
- **采集器运行健康 · 「熔断 / 限值」列改名为「Agent 配额 / 异常」**：原「内存限值 63% · CPU 限值 16%」容易误读为主机内存 / CPU；实际是 Agent 进程自身占用 ÷ `max_memory` / `max_millicpus` 的窗口内峰值（默认 768MiB / 1 核）。列文案改为「内存配额 63% · CPU 配额 16%」，表描述、表头提示、巡检项（采集器内存增长 / 熔断阈值命中）、瓶颈提示和帮助手册统一用「配额」表述，并明确 ≥100% 的后果（内存连续两次会保护性重启，CPU ≥100% 可能限流）。

## 0.263 (2026-12-25)
- **分发自检节点状态可解释性**：
  - 采集器节点只由「采集器范围 / 窗口内重启 / 内核丢包」判定；`deepflow_agent_resource_watcher` 的「采集器资源同步（辅助）」保留为辅助检查项，未上报时仍是 unknown，但不再把整个采集器节点拉成未知。
  - 业务流量节点在业务流量较上期下降超过阈值时，节点副标题显示「较上期 -X% · 匹配 Y 包」，直接说明「风险」的来源（之前只显示策略匹配包数，看不到触发原因）。策略匹配流量仍单独作为检查项，两者不混用。
  - `skills/SKILL.md` 同步；版本号升至 0.263。

## 0.262 (2026-12-25)
- **系统巡检独立成功能**：
  - 新增 `/inspection.html` 与第 9 张功能卡「系统巡检」，`feature-nav`、产品介绍页、帮助手册同步；运行环境总览移除巡检清单、巡检设置与巡检弹窗，只保留环境监控 / 授权 / 告警 / 瓶颈提示。
  - 巡检设置的执行间隔扩展到 5 分钟–30 天（最长 1 月），数据窗口同步支持到 30 天；定时巡检对全部环境执行，首次在启用后一个间隔。
  - 每次手动 / 定时巡检都保存完整记录：`inspections.json` 存索引、`inspection_runs/<run_id>.json` 存完整记录；历史表可查看任意记录并导出独立 HTML 报告（含 23 项检查、结论、服务器命令结果），支持打印 / 另存 PDF。
  - 新增服务器命令巡检：按环境配置 SSH 启用 / 用户 / 端口 / 额外主机，全局配置巡检命令；通过免密 SSH（`BatchMode=yes`，不保存密码 / 私钥）登录 DeepFlow 上报的 server 主机执行命令，未配置 / 连接失败时自动跳过；时间同步 / MySQL 备份命令可映射回巡检清单。默认命令覆盖时间同步、根分区、系统负载、DeepFlow 服务、内核版本。
  - 巡检 API 扩展：`/api/env-inspection` 返回最近记录、历史、SSH 与配置；新增 `GET /api/env-inspection/run`、`/api/env-inspection/ssh`、`/api/env-inspection/report`；`interval_minutes` 上限 43200；`settings.json.inspection.ssh_commands`；`environments.json` 增加 `sshEnabled / sshUser / sshPort / sshHosts`。
  - 版本号升至 0.262，重建 Linux tar 与 Windows 安装器 / 便携包。

## 0.261 (2026-12-25)
- **品牌区「工作台」视觉修正**：
  - 首页 / 产品介绍页品牌链接统一 `text-decoration:none`，去掉「工作台」下方意外出现的浏览器默认下划线（0.258 只改了字号，没有处理 `<a>` 的下划线继承）。
  - 「工作台」从 18px / 500 / 字距 .08em 调整为 24px / 500 / 字距 .04em / `line-height:1`，新增共享变量 `--brand-title-size`；去掉 `top:-2px` 的硬编码偏移，改用品牌区 `align-items:center` 对齐。字号与 30px wordmark 的视觉高度匹配，字重保持 500 以免压过 logo；首页与介绍页保持一致，介绍页窄屏为 19 / 16px。
  - 首页品牌链接 hover / focus-visible 时「工作台」切到 accent 色并显示焦点轮廓；1366 / 1280 深色、浅色与 390px 移动端截图检查，无横向溢出。
  - `skills/SKILL.md` 字号约定同步；版本号升至 0.261，重建 Linux tar 与 Windows 安装器 / 便携包。

## 0.260 (2026-12-25)
- **运行环境巡检：采集丢包 / 数据丢包拆分**
  - 原巡检项「是否丢包」拆成 **采集丢包** 与 **数据丢包**：采集丢包只看 `deepflow_agent_net` 的 `drop_in / drop_out`（采集侧网卡）；数据丢包只看告警分析-Agent 的 `drop / lost / invalid / overwritten / throttle / over-limit / write_failed` 指标，不含告警分析-Server 的 ingester 丢弃指标。
  - 采集器运行健康表把「丢包」拆成两列：**采集丢包**（包数）和 **数据丢包**（非零指标项数 + Top 指标名），增加 `internal_drop_count` 与排序键；`agent_health.drops.internal` 只保留告警分析-Agent 指标，瓶颈提示拆成采集丢包 / 数据丢包两条。
  - 巡检清单由 22 项改为 23 项；帮助手册、`skills/SKILL.md`、首页 / 产品介绍页同步。注意分发自检页的「采集器丢包」取 `deepflow_agent_dispatcher.metrics.kernel_drops`，在本页归入数据丢包；如需把 `kernel_drops` / `kern_lost` 移到采集丢包需另定口径。
  - 版本号升至 0.260，重建 Linux tar 与 Windows 安装器 / 便携包。

## 0.259 (2026-12-25)
- **分发自检修正**：
  - 拓扑与检查项顺序改为 **策略过滤 → 业务流量 → 采集器采集 → 分发发送 → 分发点 → 消费方接收**；策略过滤放第一位并优先显示。
  - 策略过滤：要求策略开启、配置有效，且配置的过滤条件能在资源中找到有效资源；工作负载必须有实际运行 POD，且 POD 有 IP / MAC（HostNetwork 也按缺失标示，需人工确认）。过滤资源有问题时策略过滤直接标异常，不再只是提醒。
  - 业务流量匹配：按策略采集点过滤条件在 `flow_metrics.network` 查询（对应「网络观测 → 资源分析」的搜索方式），支持工作负载 / POD / 命名空间 / 集群 / 云主机 / IP + 协议 / 目的端口；与 `flow_metrics.traffic_policy` 的策略匹配流量并列展示。方向、源端口等无法映射的条件不纳入，页面显示查询条件并提示可在资源分析中人工复核。
  - 分发发送：只把 `npb_packet_sender.tx / tx_bytes` 当作采集器上报的分发发送量；`tx_dropped` 是本机发送失败计数，UDP 没有端到端确认，不能据此判定分发丢包，页面不再出现「分发丢包」告警，agent 表列改为「发送失败计数」。分发队列覆盖 / 使用率 / 熔断仍保留。
  - 帮助手册、`skills/SKILL.md`、测试项同步；版本号升至 0.259。

## 0.258 (2026-12-25)
- **功能首页重做**：原页面是 3 列等高卡片 + 每张塞整段说明，8 项在底行留空一格、描述用低对比 `--dim`、无图标和分组，观感像模板。改为「顶部摘要条 + 4 列紧凑卡片网格」，8 项恰好 2×4，不再有空格。
  - 卡片新增 34px 图标、01–08 序号、一句话短描述和 2 个标签；完整长描述移到链接的 `title` 属性（悬停可见），不丢信息。`进入 →` 固定在卡片底部，hover / 键盘焦点统一为边框 + 顶部 accent 线 + 图标底色变化。
  - 顶部摘要条展示功能模块 8、已配置环境数（`/api/envs` 实时读取）与当前访问人数；保留 `#homeOnline`、`.js-online-count` 供 `presence.js` 更新，环境数新增 `.js-env-count`。
  - 响应式：>1120px 4 列、≤1120px 2 列、≤640px 1 列；支持 `prefers-reduced-motion`。1366×768 实测 8 张卡和页脚全部在首屏内，1440×1000 深 / 浅色与 390px 移动端截图检查通过；系统设置弹窗、下载菜单、在线人数、环境数均正常，浏览器控制台无报错。
  - `skills/SKILL.md` 的首页设计约定同步（0.258 起取代 0.249 的紧凑工具栏方案）。版本号升至 0.258，重建 Linux tar 与 Windows 安装器 / 便携包。
- **品牌区「工作台」字号校正**：首页 h1 原先没有显式字重（浏览器默认 700），产品介绍页品牌名是 20px / 600，和 30px 高的 DeepFlow wordmark 放在一起显得过大过重。两处统一改为 18px / 500、`letter-spacing:.08em`、`top:-2px` 做视觉对齐；logo 高度保持 30px，介绍页窄屏仍用 16px / 14px 档位。`skills/SKILL.md` 的字号档位同步。

## 0.257 (2026-12-25)
- **分发自检接收端术语通用化**：功能不再绑定具体系统名称，所有「接收」侧文案统一为「消费方 / 消费方接收」；拓扑末端节点为「消费方接收」，检查项、结论、操作建议、帮助手册、首页与产品介绍页同步，说明「平台只观测采集器发送侧，分发点之后的网络与消费方是否收到需在消费方侧核对」。状态仍固定为需人工，不冒充端到端正常。
  - `skills/SKILL.md` 的关键链路、策略匹配流量、状态结论与测试文案同步；版本号升至 0.257。

## 0.256 (2026-12-25)
- **大列表下拉统一支持搜索**：新增共享组件 `static/search-select.js`，把原生 `<select>` 包装成带搜索框的下拉（`dfMakeSearchSelect(select, { placeholder })`）。保留原生 select 的 `value / change / options` 语义与动态 options 同步（MutationObserver），搜索按选项文本和 value 子串、不区分大小写，支持无匹配提示、Esc / 点击外部关闭、点击关联 label 打开；wrapper id 为 `<select id>SS`，样式复用 `style.css` 的 `.ss / .ss-*`。
  - 已接入：分发自检策略下拉 `#npbPolicy`（替代 datalist，策略选项可搜索）、运营用户筛选 `#moduleUserSel` / `#apiUserSel`、变更中心演练单 `#chgFDrill`。业务 / 服务下拉沿用 dashboard 已有的等价搜索实现。
  - **设计规范**：`skills/SKILL.md` 新增 §4.4「大列表下拉搜索规范」——凡是数据源可增长、条数可能很多的 `<select>`（业务 / 服务、分发策略、用户、Agent / 节点、资源对象、变更演练单等）必须支持搜索；固定小枚举可保留原生 select；禁止用 `<input list=...>` + datalist 充当业务下拉；新增页面需在业务脚本前引入 `search-select.js` 并显式调用。
  - 帮助手册补充运营用户筛选与变更演练单支持搜索的说明；当前版本号升至 0.256，重建 Linux tar 与 Windows 安装器 / 便携包。

## 0.255 (2026-12-25)
- **平台名称统一为「DeepFlow 工作台」**：8 张功能卡片已覆盖业务、运营、运行环境、资源、拨测、分发自检与变更，「业务与运营观测」无法概括实际范围，统一改名。
  - 产品介绍页 `<title>` 改为「DeepFlow 工作台」、导航品牌位显示「工作台」（与 logo 连读）、页脚改为「DeepFlow 工作台」；`meta description` 保留功能说明，避免丢掉平台定位。
  - 功能首页品牌标题改为「工作台」、页脚改为「DeepFlow 工作台 · 功能首页」；帮助手册开头改为「DeepFlow 工作台」。
  - 功能分组名「业务观测 / 资源观测」、落地页「6 大观测总览」「三层观测」等描述性文案保持不变；`DeepFlow Dashboard` 仍作为技术名用于帮助弹窗、登录提示与 Windows 服务 / 数据目录，避免影响已有部署与升级。`skills/SKILL.md` 同步。版本号升至 0.255，重建 Linux tar。

## 0.254 (2026-12-25)
- **运行环境总览：巡检改为手动 / 定时触发，资源规划基线移入帮助手册**
  - 巡检清单不再随 `/api/env-overview` 每次加载自动生成：新增 `inspections.json` 快照（每环境最近一次）、`GET /api/env-inspection`、`POST /api/env-inspection/run`、`GET|POST /api/env-inspection/config`；定时配置存 `settings.json.inspection`（`enabled` / `interval_minutes` / `window_minutes`），后台 `_inspection_scheduler_loop` 遍历所有环境定时执行，`/api/env-overview` 固定 `include_checks=False`，只返回监控数据与顶层 `cloud / license`。
  - 页面新增巡检卡片右上角「立即巡检」、右上角「巡检设置」弹窗（启用 / 执行间隔 / 数据窗口）、`#insMeta` 显示上次巡检时间 / 手动或定时 / 窗口与定时状态；无快照时显示「尚未巡检」。`settings.json` 的定时配置与 `inspections.json` 均为运行时数据，不打包。
  - 运行环境总览新增帮助手册入口（`#readmeBtn` + `help.js`）；原页面「资源规划基线」卡片移除，官方规格、默认熔断 / 重启规则和规划口径移入帮助手册「运行环境巡检 · 资源规划基线」章节。
  - 移除「采集器内存趋势」总内存曲线 / Top10 卡片与 `sparkSvg`，保留采集器表的内存 / 内存增长列和巡检项「采集器内存增长」；`agent_health.memory` 只服务该检查与 findings，不再下发到列表页。
  - 顺带修复 `do_POST` 缺少登录守卫：登录 / 登出之后统一 `_auth_user()` 校验，未登录写接口返回 401（此前 `/api/active` 等未登录可写）；`/api/env-overview` 的 `inspection` 字段移除，页面改用顶层 `cloud / license`。
  - 帮助手册、`skills/SKILL.md`、首页 / 产品介绍页同步；版本号升至 0.254，重建 Linux tar 与 Windows 安装器 / 便携包。

## 0.253 (2026-12-25)
- **分发自检 · 策略下拉改为真正的 `<select>`**：原来的 `<input list=...>` 是浏览器原生 datalist，点击输入框不会稳定展开候选；现在改为可见下拉列表，选项显示策略名与「已启用 / 已禁用 · 有效 / 无效 · 分发 / 丢弃」，值使用策略 ID，请求改用 `policy_id=`。当前环境没有策略 / 策略接口失败时下拉框和页面会显示明确提示；URL / localStorage 里旧策略名会按名称映射到 ID。
- **分发自检 · 采集器由「工作负载 → POD → 容器节点 → 采集器」反查**：当采集点是工作负载 / POD / 命名空间 / 集群时，不再把策略的 `VTAP_TYPE=1 + VTAP_IDS=[]`（全部采集器）直接展开成整个团队；先用采集点资源条件找运行中的 POD，再由 POD 的 `POD_NODE_ID` / `POD_NODE_NAME` 找容器节点，通过 POD 的 `VTAP_ID` / `VTAP_NAME`（缺省用节点 `VTAP_*`，再按节点 IP 匹配 vtaps 的 `CTRL_IP` / `LAUNCH_SERVER`）反查采集器。策略是显式采集器 / 采集器组时取交集；POD 未关联采集器、采集器未在 vtaps 中找到或不在策略范围都会进入资源问题。采集器状态、内核丢包、系统负载、分发发送异常、队列 / 熔断只统计反查出的采集器。
  - 新增 `resources.pod_mapping` 与页面「采集器定位路径」卡片：工作负载 / POD / 容器节点 / 采集器 / 是否在策略范围 / 采集点或对端 / POD IP；最多返回 200 条并单独给总数。采集器范围文案显示「工作负载 POD 所在采集器」。
  - 采集点配置为容器服务时暂不用来反查采集器：资源清单中服务与 POD 可能多对多，避免误缩小范围；服务存在性 / 目标 POD 检查仍保留。仅 IP / 网段过滤不做资源清单同步检查。
  - 帮助手册的入口说明改为「从下拉列表选择分发策略」并补充采集器来源说明；`skills/SKILL.md` 同步。版本号升至 0.253。

## 0.252 (2026-12-25)
- **新增「变更中心」**：功能首页第 8 张卡片（`/changes.html`），把「记录变更内容 / 版本变化 → 手动触发环境检查 → 实施 → 再次检查并逐项对照 → 关闭或回滚」串成可留证流程。只记录和检查，不执行备份、升级、回滚。
  - **变更单**：环境、用途（生产 / 测试验证与回滚演练）、类型（Server 大版本 / Server 补丁 / Agent 升级 / 配置变更）、组件、Server 版本与 Agent REVISION 变化、Agent 范围、测试环境、关联演练单、变更内容、附带配置变更（只记录）、回滚方案与证据；编辑会清空检查摘要并回到草稿。
  - **环境检查套件**：认证、平台版本、控制器 / 数据节点、五类资源对象、采集器范围与版本、Server / Agent 自身监控、应用指标、网络指标、L7 调用日志、分发流量、数据连续性、26 项异常指标、容量与 License；后置额外扫描实施窗口（`change_window`）。同一变更单用同一 `suite_version/hash`，前置基线在开始实施时锁定，后置必须使用同一基线；检查在后台线程执行，页面轮询，结果包含证据 JSON。
  - **版本差异适配**：每次检查自动调用 `/api/df-web/v1/config/system` 读取实际平台版本，按 v6 / v7 选择适配；版本字符串支持 `DeepFlow-V6.6.9-266` 与 `v7.2.0`。实际版本与环境管理配置不一致时检查失败，页面提供「同步环境版本配置」写回环境配置（并清理业务缓存）。
  - **门禁**：前置检查通过且 60 分钟内有效才能开始实施；后置失败不能关闭，可登记回滚并运行回滚后检查；`server_upgrade` 必须关联已完成升级后检查、回滚后检查并填写回滚 / 恢复证据的演练单，且测试环境当前版本与生产升级前版本一致。
  - **数据口径**：数据窗口默认 15 分钟、结束于已完成分钟前 180 秒；前后同长度窗口的数据量 <25% 判异常、<50% 提醒、无数据不算通过；资源按 LCuuid / ID 做对象级对比；采集器按 pre 解析的节点名单核对状态与目标 REVISION；异常指标 post 新增 Server 侧非零才阻断；实施窗口连续缺口 >2 分钟判异常。DeepFlow 不可见的主机级 Pod、数据库备份 / 恢复等仍由人工证据承担，页面不冒充自动检查。
  - 首页、产品介绍页、帮助手册与 `feature-nav.js` 同步；数据写入 `DATA_DIR/changes.json` 与 `DATA_DIR/change_runs/`（运行时数据，不随包分发）；版本号升至 0.252，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.251 (2026-12-25)
- **功能首页去掉功能卡片的「已上线」标记**：八张功能卡片全部移除 `已上线` 徽标，卡片标题上移；标题旁的计数由「已上线 8 项」改为「共 8 项」。后续新增功能卡片同样不加该标记。
  - 同步清理首页徽标样式、帮助手册中的「（已上线）」标注与 `skills/SKILL.md` 的新增功能约定；版本号升至 0.251，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.250 (2026-12-25)
- **运行环境总览新增「授权 / 维保到期」观测**：巡检清单由 21 项扩展到 **22 项**，新增「授权 / 维保到期」检查与页面卡片，按到期日显示剩余天数 / 已过期天数，并在 30 天内提醒、7 天内或已过期标异常。
  - 授权到期取 `warrant/license`：优先 `EXPIRATION_DATE`；为空 / 0 时按 `activation_time`（或 `issuance_time`）+ `expiration_days` 计算；`expiration_days=0` 显示长期有效。V7 / DeepFlow Cloud 无本地 License 时标「需人工确认」，不伪造到期日。
  - 维保到期由环境管理中的新字段 `warranty` 维护（`environments.json`，可选 `YYYY-MM-DD`）：`public_env` 返回、`_save_env` 校验并保存、系统设置 → 环境管理表单新增 `#fWarranty` 日期输入，环境列表显示「维保至 …」。DeepFlow License 本身不含维保字段，未配置时页面明确显示「未配置」。
  - 新增「授权 / 维保到期」卡片（`#evExpiryCard` / `renderExpiry`）与 `license_view.expiration_date / expiration_days_left / expiration_status / expiration_note / warranty`；巡检项按授权、维保两者较差状态（bad > warn > manual > ok）判定。
  - 帮助手册、`skills/SKILL.md`、首页与产品介绍页同步；版本号升至 0.250，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.249 (2026-12-25)
- **功能首页标题区精简**：去掉独立 30px「功能首页」大标题和副标题行，合并为紧凑工具栏 `.home-toolbar`：左侧「功能首页 · 已上线 7 项」，右侧「当前访问 N 人」；工具栏上下留白由 46px / 28px 收至 16px / 14px，首屏卡片整体上移约 75px，不再挤占首屏空间。
  - 保留卡片顺序、入口和 `.home-grid` 响应式布局；`home-sub` 不再使用。帮助手册、`skills/SKILL.md` 同步；版本号升至 0.249。

## 0.248 (2026-12-25)
- **帮助手册重新设计**：从「弹窗 + 平铺目录 + 大段列表」改为文档式阅读界面，保留全部 22 章内容并按主题重新组织。
  - 弹窗改为最大 1360×900 的大尺寸文档窗口（≤900px 铺满视口）；头部增加标题、版本、全文搜索框与关闭按钮；新增阅读进度条和悬浮「回到顶部」。
  - 左侧目录按 `data-group` 分为「开始 / 功能指南 / 配置与口径 / 部署与排障」，章节自动编号、当前章节随滚动高亮并自动滚入视区；正文首节 7 个功能列表自动改为两列特性卡片（窄屏单列），表格包横向滚动容器，统一代码、列表、分隔线与暗色 / 浅色主题排版。
  - 搜索：按 `/` 或 Ctrl/Cmd+K 聚焦；多词 AND 过滤；显示命中章节数与次数、目录命中角标、正文高亮；Enter / Shift+Enter 或「下一处」逐处定位；无结果有空状态和一键清除；清除后恢复搜索前阅读位置。
  - 移动端：≤900px 左侧目录改为抽屉（`#helpTocBtn` / `.toc-open` / 遮罩），Esc / 遮罩 / 关闭按钮收起；抽屉关闭时侧栏 `inert` + `aria-hidden`；页面无横向溢出。
  - 可访问性：`role="dialog"` / `aria-modal`、打开时焦点进入弹窗、Tab 焦点陷阱、关闭还原触发按钮、目录 `aria-current`、抽屉 `aria-expanded`、章节标题可编程聚焦。`help-content.html` 的 h3 必须带 `data-group`，未标注归入「其他」；新增的「分发自检」章节自动纳入目录。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.248，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.247 (2026-12-25)
- **新增「分发自检」**：功能名由「流量分发异常自查」缩短为 **分发自检**（入口 `/npb-check.html`，首页第 7 张卡片）。输入流量分发策略名称并选择时间范围，用 6 节点拓扑展示「策略过滤 → 业务流量 → 采集器采集 → 分发发送 → 分发点 → 消费方接收」，逐个阶段给出正常 / 风险 / 异常 / 未知 / 需人工，点击节点只看该阶段检查项。
  - 策略侧：通过 DeepFlow `/api/talker/v1/deepflow/npb-policies/` 与 `npb-tunnels` 读取策略、分发点、采集器范围（全部 / 指定 / 采集器组），检查策略禁用、配置无效、流量处理为丢弃、分发点不存在、采集器失联 / 禁用 / 未注册 / 窗口内重启。
  - 流量与丢包：`flow_metrics.traffic_policy` 的 Sum(packet / byte) 及上期对比；`deepflow_agent_dispatcher.metrics.kernel_drops`（采集器丢包）；`deepflow_agent_npb_packet_sender.metrics.tx_dropped`（UDP 分发发送异常）；`deepflow_agent_queue.overwritten`（NPB 分发队列覆盖）；`deepflow_agent_npb_bandwidth_watcher` 的 `queue_percent / fuse_count`（队列使用率 / 分发熔断）。
  - 负载与资源同步：`deepflow_agent_system.metrics.load1` ÷ 采集器 CPU 核数，> 70% 标风险；过滤引用的 POD / POD 组 / 容器服务 / 命名空间 / 集群 / 云主机是否存在，POD MAC / IP、采集器关联与策略采集器范围，云平台同步（只在错误信息点名本策略容器集群时提示），以及 `deepflow_agent_resource_watcher.metrics.list_error`（采集器 K8s 资源监听失败）。
  - 判定口径：已确认问题标异常（策略、采集器、内核丢包、分发发送异常、队列覆盖、熔断）；系统负载 > 70%、窗口内重启、资源同步、策略匹配流量明显下降、队列接近拥塞标风险；指标未上报 / 查询失败 / 无匹配流量标未知；消费方接收端固定为需人工，不把平台侧正常冒充端到端正常。指标查询失败与资源查询失败分别写入响应和页面，不当作 0 或正常。
  - 页面：`GET /api/npb-policies?env=` 提供策略下拉，`GET /api/npb-check?env=&policy=&minutes=`（支持 `start`/`end` / `policy_id`）执行自检；桌面横向拓扑，≤760px 纵向拓扑；采集器表按问题优先显示前 100 个，展示匹配 / 采集 / 核丢包 / 分发发送 / 分发发送异常 / 负载 / 队列 / 熔断 / 资源监听 / 日志计数；帮助手册、功能介绍页、首页与 `feature-nav.js` 同步。版本号升至 0.247。
- 桌面横向拓扑的 `topology` 状态 / 数值由后端给出，前端只做渲染；策略匹配单位为包，流量阈值与负载阈值在 `server.py` 常量 `_NPB_LOAD_WARN_RATIO / _NPB_QUEUE_WARN / _NPB_QUEUE_BAD` 中。

## 0.246 (2026-12-25)
- **运行环境总览 · 采集器运行健康**：巡检清单由 16 项扩展到 **21 项**，新增采集器内存增长、采集器重启、eBPF 与内核版本、是否丢包、熔断阈值命中；新增「采集器内存趋势」卡片与「资源规划基线」卡片，采集器表扩展为 10 列健康视图。
  - 内存趋势取 `deepflow_agent_monitor.memory`：`Last(memory)` 取当前值，窗口内约 60 点曲线取 `Avg(memory)`；每台采集器的窗口增长用首采样与当前值计算，总内存按最后已知值前向填充并在末尾追加当前总内存（避免缺报造成假下跌）；Top10 增长带 sparkline，≥80% 内存限值提醒、≥100% 异常，窗口增长 ≥20% 且 ≥100MiB 提醒。
  - 重启按 `agent_monitor.create_time` 最大值是否落在窗口内判断，原因综合 `max_memory_ratio`、系统内存阈值、线程 / Socket 限值与 `v1/vtaps.EXCEPTIONS`（Agent 异常枚举），无法确认时写“未上报明确原因”，不臆断 OOM。**不要用 `Min(create_time)`**：窗口内无样本时 Min 会返回 0。
  - eBPF / 内核版本取 `v1/vtaps.KERNEL_VERSION / OS / TYPE / EXCEPTIONS`；`KERNEL_VERSION_CIRCUIT_BREAKER=8388608` 标内核版本熔断；未上报内核版本标提醒；eBPF 相关状态以 Agent 上报的内核版本和异常为准。
  - 丢包同时看 `deepflow_agent_net` 的网卡 `drop_in / drop_out` 与 26 项告警中的 drop / lost / invalid / overwritten / throttle / write_failed 内部丢弃指标；熔断阈值命中看 `EXCEPTIONS` 与内存 / CPU 限值使用率（NPB、系统负载、空闲磁盘、系统内存、内核、内存、socket、线程等）。
  - 采集器表新增：内存增长、内核 / OS、运行 / 重启、链路 / 流量、丢包、熔断 / 限值；支持按 CPU / 内存 / 内存增长 / 运行重启 / 流量 / 丢包 / 内存限值排序。链路数取 `deepflow_agent_net.Uniq(tag.name)`（含 lo / veth / cali 等虚拟接口），流量按接口字节求和，虚拟接口可能重复计数，不当作物理网卡数。
  - 「资源规划基线」按 DeepFlow 官方推荐规格列出 KVM/容器、ESXi、专属服务器、Workload 的 CPU / 内存与采集 / 分发能力，并按默认配置说明系统负载、空闲内存、空闲磁盘、内核版本、NPB、max_memory、socket、线程、watchdog 的熔断 / 重启动作与建议。官方按流量 / PPS 规划，不按网卡数线性换算内存。
  - 查询侧新增 `_ev_top_multi`（一次查多条指标，第一条指标别名必须为 `c`）、`amem_trend`、`ametrics`、`anet`、`aload`、`adisk`；`amem` 改为 `Last(memory)` + `INCLUDE_HISTORY:false`。响应新增 `inspection.agent_health`（`memory / restarts / kernels / drops / circuit_breakers`），采集器对象增加约 20 个健康字段；10k+ 采集器下响应会变大，后续继续扩展应改服务端分页。
  - 窄屏：告警分析单列、KPI 两列，服务器 / 采集器 / 巡检 / 内存 Top / 基线表在容器内横向滚动，600px 下不整页横向溢出。
  - 帮助手册、`skills/SKILL.md`、首页与产品介绍页同步；版本号升至 0.246，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.245 (2026-12-24)
- **自动拨测列表数据列颜色统一**：环境 / 周期 / 最近拨测三列原使用辅助灰（`pb-muted`），与任务名、协议、节点数量、目标可用率等正文列不一致；现统一使用正文色（`pb-text`）。
  - 目标副行、操作按钮、表头仍保留辅助色，状态/标签继续用色点，阈值异常仍用红/绿。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.245，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.244 (2026-12-24)
- **自动拨测提示框改为站内弹窗**：移除拨测页全部浏览器原生 `alert()` / `confirm()`。
  - 新增 `#pbNoticeModal` 复用站内弹窗样式：图标 + 标题 + 说明文字 + 「知道了」按钮；保存后清空历史、拨测失败、启停失败、删除失败、时间范围校验均使用该提示。
  - 删除任务改为站内确认弹窗（取消 / 删除）；不再使用浏览器原生确认框。保存后的「历史记录已清空」提示改为在列表刷新完成后显示，避免被加载遮罩遮住。
  - 支持 Esc、遮罩、右上角 × 关闭；删除确认关闭 / Esc / 取消都会取消操作。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.244，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.243 (2026-12-24)
- **移除采集器覆盖卡片底部重复汇总**：总览和采集器页签的「采集器覆盖」卡片只保留四类资源覆盖块（云主机 / KVM / Pod / 容器节点），删除底部「采集器状态（按采集器）」「采集器类型（按采集器）」「查看采集器明细」整块；这些信息与顶部采集器 KPI / 采集器页签重复。
  - 同时删除对应的 `.rs-cov-foot`、`.rs-chip` / `.rs-chips` 样式和 `data-jump` 点击分支；覆盖卡片不再有底部跳转。
  - 帮助手册、`skills/SKILL.md`、首页与产品介绍页功能说明同步；版本号升至 0.243，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.243 (2026-12-24)
- **运行环境总览对齐客户巡检模板**：页面顶部新增「巡检清单」，按「类型 / 检查项 / 状态 / 检查结果（异常描述）/ 处理建议」展示 16 项检查，并给出巡检结论与状态计数。
  - 检查项：系统 6 项（磁盘使用率、系统负载、时间同步、K8S集群状态、所有POD状态、MySQL数据库备份是否正常）、web 8 项（控制器 / 数据节点 / 采集器状态与监控曲线、云平台同步状态、网络观测、应用观测、流量分发、授权）、监控 2 项（进程 CPU、告警指标）；状态取 `ok / warn / bad / manual / na / unknown`。
  - 自动判定使用 `v1/controllers`、`v1/analyzers`、`v1/vtaps/`、`v2/domains`、`v2/pod-clusters`、`v2/pod-nodes`、`v2/pods?state=0`、`warrant/license`、`warrant/check/license`：控制器 / 数据节点 STATE 2 正常、4 异常、5 维护；K8s 节点 STATE 0 异常 / 1 正常；Pod 只拉 `state=0`（资源清单 STATE 基于 K8s Ready）；云平台排除 `TYPE=23` 采集器自同步，STATE=1 且 ERROR_MSG 为空才正常；License 校验到期与 10 项能力位。
  - DeepFlow 不采集的时间同步、MySQL 备份固定标「需人工确认」，接口失败标「无法检查」，未接入 K8s 标「不适用」；V7 / DeepFlow Cloud 无本地 License 数据时相关项标「需人工确认」，不把 `CHECK_* = false` 当成授权失败。
  - 新增「云平台同步」「授权信息」卡片与服务器「磁盘使用率%」列（`used_percent` 各 path 最大值；≥80% 提醒 / ≥90% 异常）。
  - 窄屏：告警分析改单列、KPI 改两列，服务器 / 采集器 / 巡检表在各自容器内横向滚动，600px 下不再整页横向溢出。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.243，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.242 (2026-12-24)
- **修复 DaemonSet 工作负载「期望 0」**：DeepFlow `pod_groups.POD_NUM` 对 DaemonSet 固定上报 0，但 DaemonSet 的期望数随节点调度，不是 0。workloads 维度行的 `desired` 对 DaemonSet 置空；Kubernetes 树与工作负载表的「期望」列显示「随节点」，资源清单信息显示 `DaemonSet · 随节点`；按「期望」排序时置空项排在最后。Deployment / StatefulSet / ReplicaSet / CloneSet 仍使用 `POD_NUM`。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.242，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.241 (2026-12-24)
- **拨测详情记录表收口**：只对「结果」列不换行；时间 / 节点列允许正常换行，修复上一版把节点列和时间列都设 nowrap 后导致的详情表横向溢出。保留 KPI 数值 22px 不换行的布局修复。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.241，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.240 (2026-12-24)
- **拨测视觉收尾**：详情最近拨测记录的「时间 / 节点 / 结果」列不换行，避免「启动失败」被挤成竖排；KPI 卡片数值字号 22px 且不换行，避免 9 张 KPI 下「193.5 ms」被拆成两行。仅样式调整，不改统计口径与接口。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.240，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.239 (2026-12-24)
- **云平台「附属容器集群」改为按需弹窗，适配 100+ 集群**：云平台表不再在单元格或悬停提示里平铺集群名称 / Pod 数，单元格只保留「查看 N 个 →」入口；点击后打开独立弹窗，按平台过滤容器集群，支持集群名 / 版本搜索（260ms 防抖）、按 Pod / 命名空间 / 节点 / 工作负载 / 服务 / Ingress / Pod 失联 / 采集覆盖排序、升序 / 降序切换、每页 20 条分页。ESC、遮罩和关闭按钮均可关闭。
  - `GET /api/resource-dimension` 新增 `domain` 精确过滤与 `q` 名称 / 版本搜索；弹窗通过 `kind=clusters&domain=…` 懒加载，不依赖总览。云平台行不再下发 `cluster_info` / `cluster_names`，避免 100+ 集群把总览响应和 DOM 撑大。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.239，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.238 (2026-12-24)
- **自动拨测状态与质量标签视觉调整**：去掉任务行、详情页状态和标签的「红色字体 + 红色描边」方框样式。
  - 状态改为「色点 + 中性色文字」：严重红点、需关注橙点、正常绿点、无数据灰点；不再给「严重」套红框。
  - 质量标签（拨测严重 / 拨测需关注 / 启动失败 / 已停用 / 拨测中）同样改为色点 + 中性色文字，去掉描边；严重、启动失败、需关注仍分别用红 / 橙点区分。
  - 拨测报告的 KPI 状态徽标同步去掉描边，改为色点 + 中性文字；卡片左侧状态色条保留。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.238，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.237 (2026-12-24)
- **自动拨测区分「目标失败」与「启动失败」**：
  - 记录新增 `failure_kind`：`target`（已执行并拿到目标观测结果）与 `start`（启动 / 执行失败，未拿到目标观测）。旧记录加载时按已知错误模式推断补齐；启动失败包括节点不存在、节点不支持、无拨测权限、API 参数 / 鉴权 / 网络错误、命令定义获取失败等。
  - 目标可用率只看成功目标观测 / 已执行目标观测；目标失败只统计已执行但目标不达标。启动失败单独计入 `start_fail_runs` / `start_failed`，不进入目标可用率、时延、丢包，也不再按目标「拨测严重」节点计数。
  - 任务行新增「启动失败 N 个节点」标签；「拨测需关注 / 严重 N 个节点」只反映目标观测质量。KPI 新增「启动失败」卡；详情与报告增加启动失败 KPI、节点表启动失败列，记录结果区分「成功 / 目标失败 / 启动失败」。
  - 任务状态取目标质量与启动失败的较差者：出现启动失败至少「需关注」；最近 5 次全部启动失败，或启动失败 ≥3 次且占窗口记录 ≥50% 时「严重」。目标可用率、目标标签仍单独按目标观测计算。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.237，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.236 (2026-12-24)
- **资源总览 · 采集器覆盖增加 KVM**：覆盖可视化在云主机 / Pod / 容器节点之外新增 **KVM** 行。KVM 取 DeepFlow `v2/hosts` 中 `HTYPE=3` 的宿主机（ESXi=2、KVM=3、Hyper-V=5、Gateway=6），同样按 `VTAP_LCUUID` / `VTAP_STATE` 统计已部署、运行、失联、未部署；当前 demo / cloud 环境没有 KVM 宿主机时显示 0，不隐藏该行。
  - 采集器覆盖卡片改为四列等宽覆盖块（云主机 / KVM / Pod / 容器节点），仍保留分色堆叠条和失联红色；底部「按采集器」状态 / 类型汇总不变。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.236，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.235 (2026-12-24)
- **Kubernetes 树形视图补全 Pod 层**：工作负载行可继续展开为 Pod 列表，形成「集群 → 命名空间 → 工作负载 → Pod」四级树。
  - 新增 `GET /api/resource-pods?env=…&group_id=…&page=…&page_size=…`；后端用 DeepFlow `v2/pods?pod_group_id=…` 只拉取该工作负载的 Pod，按 2 分钟缓存、每页 20 条分页。工作负载维度行新增 `group_id` 供树形节点使用。
  - Pod 行展示名称、节点、IP、Pod 状态与采集器状态；工作负载 / 命名空间 / 集群仍按需懒加载，超过 20 条显示「加载更多」。树形视图默认按 Pod 数降序；可切到「表格」视图继续使用全部数量列排序与分页。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.235，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.234 (2026-12-24)
- **云平台增加附属容器集群信息**：云平台维度的每一行新增 `cluster_info` / `cluster_names`（来自该平台下的容器集群，按 Pod 数排序），云平台表新增「附属容器集群」列，直接展示集群名与 Pod 数，完整集群 / 节点 / 版本信息放在悬停提示中；`get /api/resource-dimension?kind=domains` 也包含这些字段。
- **Kubernetes 数据改为树形结构**：Kubernetes 页签默认显示「集群 → 命名空间 → 工作负载」三级树，展开节点时按需加载下一级（默认按 Pod 数降序），每级最多 20 条并支持「加载更多」；集群行展示命名空间 / 节点 / 工作负载 / Pod / 采集覆盖，命名空间行展示 Pod / 工作负载 / 服务 / 副本集 / Ingress，工作负载行展示类型与 Pod / 期望数。
  - 维度接口新增 `cluster`、`namespace` 过滤参数，供树形懒加载使用；原有表格视图保留为「表格」切换，继续支持所有数量列排序与 20 条分页。
  - 采集器覆盖 / 云平台 / 区域 / 采集器等既有页签与失联标红、采集器查询口径不变。帮助手册、`skills/SKILL.md` 同步；版本号升至 0.234，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.233 (2026-12-24)
- **自动拨测功能术语统一为「节点」**：拨测页面、报告、表单与错误提示不再使用 DeepFlow 资源域的「采集器」叫法，统一称执行拨测的「节点」。
  - 任务列表列头改为「节点数量」；质量标签改为「拨测需关注 N 个节点 / 拨测严重 N 个节点」，提示改为「拨测观测（按节点）」。
  - 表单改为「节点范围」「指定节点」「全部节点（动态）」「按节点组（动态）」，搜索、空态、命令不支持、保存 / 调度失败、详情和报告的「采集器」文案同步改为「节点」。
  - 底层接口不变：`/api/probe/agents`、`agent_mode`、`agents[]` 等字段仍沿用 agent 命名；DeepFlow 资源总览 / 环境管理仍使用「采集器」，因为那里指的是 DeepFlow 采集器资源。
  - 帮助手册拨测章节与 FAQ、`skills/SKILL.md` 同步并补充节点/底层采集器映射说明；版本号升至 0.233，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.232 (2026-12-24)
- **自动拨测任务行质量标签改名，避免与 DeepFlow agent 状态混淆**：原「采集器异常 N / 采集器严重 N」容易被理解为 DeepFlow 采集器失联 / 禁用 / 未注册，实际它是平台按采集器统计的拨测观测质量。
  - 改为「**拨测需关注 N 个采集器**」（无 critical、N 个采集器 warning）与「**拨测严重 N 个采集器**」（N 个采集器 critical）。
  - 悬停提示改为「拨测观测（按采集器）：正常 / 需关注 / 严重 / 无数据」，明确 N 为采集器数量而不是任务数；无数据的采集器不计入异常数。
  - 帮助手册补充说明：该标签不是 DeepFlow agent 健康状态。没有改成「拨测失败」文案，是因为标签还涵盖可用率、P95 时延、平均丢包与连续失败，不只是单次失败。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.232，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.231 (2026-12-24)
- **系统设置默认进入「环境管理」**：首页系统设置弹窗打开时不再默认停留在「页面颜色」，改为默认选中「环境管理」；服务管理 tab 在当前环境不可用时同样回退到「环境管理」。同步更新 `skills/SKILL.md`，版本号升至 0.231，并重新生成 Linux 安装包与 Windows 安装器 / 便携包。

## 0.230 (2026-12-24)
- **自动拨测改为默认显示全部环境**：
  - 顶部不再提供环境选择；任务列表上方（状态筛选行最左侧）新增环境下拉，包含「全部环境」与各 DeepFlow 环境，**默认全部环境**；切换后只显示该环境任务并同步刷新 KPI、时间窗口数据，报告也跟随当前环境过滤。
  - 任务列表新增「环境」列（13 列），显示每个任务所属环境；任务名与目标相同仍只显示任务名，最近拨测仍单行显示。
  - 后端 `GET /api/probe/overview` 支持 `env=all` 或省略（全部环境），每个任务带 `env_name`；全部环境时返回 `environment={id:"all",name:"全部环境"}` 与 `environments[]`。`GET /api/probe/report.html` 同样支持 `env=all`，报告逐任务标注环境。
  - 新建 / 编辑表单仍保留环境选择（任务归属环境）；表单默认环境优先跟随当前环境过滤，否则取当前 active / 第一个环境。`/api/probe/agents`、`/api/probe/commands` 仍要求具体环境。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.230，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.229 (2026-12-24)
- **修复资源总览「采集器覆盖」卡片底部汇总布局**：原先采集器状态 / 类型的 chips 堆在左下角、与上方三列覆盖卡片不对齐且口径不明确；现在改为与上方三列对齐的底部三列：**采集器状态（按采集器）**、**采集器类型（按采集器）**、**明细**，并保留「查看采集器明细 →」。明确区分采集器（agent）口径与上方云主机 / Pod / 容器节点的资源级覆盖口径；采集器页签内该卡片省略明细列、保持两列。窄屏统一单列。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.229，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.228 (2026-12-24)
- **业务墙不再显示当前密度的文字标注**：移除工具栏「密度」下拉右侧的 `→ 详细 / → 紧凑 / → 密集` 提示（`#bwDensityNow`）；下拉本身仍显示「自动 / 详细 / 紧凑 / 密集」，自动密度的实现与 `localStorage.df_wall_density` 持久化不变。
- 帮助手册、`skills/SKILL.md` 同步移除 `#bwDensityNow` 说明；版本号升至 0.228，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.227 (2026-12-24)
- **自动拨测任务列表显示去重**：
  - 任务单元格中，任务名与目标相同（trim 后忽略大小写比较）时只显示任务名，不再在下方重复显示目标；任务名与目标不同时仍显示目标副行。
  - 「最近拨测」列改为一行显示「时间 成功 / 失败」（不换行），完整时间放在 title 中。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.227，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.226 (2026-12-24)
- **修复「编辑保存误创建新任务」**：编辑表单与新建表单不再共用同一条保存路径。
  - 后端新增 `POST /api/probe/tasks/update`：必须带已存在的任务 `id`，缺少 `id` 直接 400、`id` 不存在返回「拨测任务不存在」，**不会退化成新建**；`POST /api/probe/tasks` 仍保留新建（带 id 也兼容更新）。
  - 前端编辑表单用隐藏字段 `#pbFEditId` 保存原任务 id，编辑态走 update 接口、新建态走 create 接口；标题为「编辑拨测任务」但拿不到 id 时在表单内报错且不发请求。编辑态保存按钮显示「保存修改」，新建态显示「创建任务」。
  - 增加 `state.submitting` 与隐藏表单守卫，避免重复点击 / 已关闭表单再次提交造成重复创建；`closeForm()` 清空编辑 id。已存在的任务（包括此前误创建的任务）不会自动删除。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.226，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.225 (2026-12-24)
- **资源总览维度表分页与数量列排序**：
  - 新增 `GET /api/resource-dimension?env=…&kind=…&page=…&page_size=…&sort=…&dir=asc|desc`，支持 `clusters / namespaces / workloads / agents / domains / regions / azs`；总览快照缓存内部保留完整维度行 `_full`（**不下发**，`/api/resource-overview` 已过滤），维度接口按页返回，默认每页 20 条、最大 200。
  - 云平台 / 区域 / 可用区 / 容器集群 / 命名空间 / 工作负载表的所有数量列支持表头排序，首次降序、再次点击升序，当前排序列显示 ▲/▼；集群「采集覆盖」按已部署 Pod / 总 Pod 的百分比排序，Pod 失联按失联数排序；排序字段有服务端白名单，非法字段 / 维度返回错误。
  - Kubernetes 页签的命名空间 / 工作负载改为分页完整表（工作负载不再是 Top 30），容器集群和采集器清单也分页；各页签懒加载，手动刷新 / 切换环境时重载当前页签；采集器表默认按失联 / 禁用 / 未注册优先排序。
  - 前端增加 `state.dims`、`DIM_META`、`DIM_VIEWS`、`loadDimension` / `loadViewData` / `resetDimensions` 和每张表的 `*Pager`；排序 / 翻页请求用 token 防止旧响应覆盖新结果。帮助手册、`skills/SKILL.md` 同步；版本号升至 0.225，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.224 (2026-12-24)
- **自动拨测采集器选择列表排除失联 / 禁用 / 未注册采集器**：按反馈，新建 / 编辑任务时不再列出失联采集器。后端 `_probe_agents` 在 `/v1/vtaps` 结果中过滤 `STATE` 0（失联）/ 2（禁用）/ 3（未注册）以及 `ENABLE=0` 和 Windows 采集器，只保留运行中或状态未知的采集器。
  - `/api/probe/agents`、表单「指定采集器」列表、全选当前筛选 / 分组计数、「全部采集器（动态）」「按采集器组（动态）」解析以及命令候选校验都只使用这些可用采集器；任务列表的采集器数量（全部 / 按组）随之只统计运行中采集器。
  - 已有 `explicit` 任务里保存过的旧采集器 / 失联采集器仍保留在任务中（历史记录、失败记录和任务数量保留）；编辑表单会提示「已选中有 N 个当前不可用」，可清空后重新选择；后端保存仍允许已有旧采集器名，不会因采集器失联直接拒绝任务。
  - 表单提示补充失联 / 禁用 / 未注册不显示；帮助手册、`skills/SKILL.md` 同步过滤口径与验证项；版本号升至 0.224，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.223 (2026-12-24)
- **自动拨测任务列表列简化**：按反馈调整 0.220 新增的两列。
  - **采集器数量**只显示当前解析出的数量（如 `1 个` / `2 个` / `10 个`），不再显示具体采集器名称、指定/全部/按组范围副行和悬停名称；具体采集器范围与名称仍在详情弹窗 / 编辑表单中查看；解析失败仍显示 `—`。
  - **拨测次数**只显示一行 `成功 X / 失败 Y`（当前时间窗口内所有采集器合计），不再另显示总数；失败数大于 0 时标红。
  - 其余列、12 列表格结构、响应式规则（≤1180px 隐藏 P95 / 周期，≤900px 再隐藏协议 / 丢包）和 `#pbTable` 不变。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.223，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.222 (2026-12-24)
- **资源构成饼图与图例 / 资源类型明细悬停联动**：鼠标移到环图扇区、下方分组图例、右侧资源类型行或类型分组标题时，同一分组在饼图、图例和类型分组中同步突出——对应扇区描边加粗并提亮、对应图例行背景高亮并放大色块、类型分组标题变强调色；其余扇区 / 图例自动变淡。移出后恢复。实现使用 `data-group` + `.rs-compose-wide` 上的 `mouseover` / `mouseleave` 事件委托，无第三方图表库；切环境或刷新重绘时清除高亮。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.222，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.221 (2026-12-24)
- **资源总览总览页改为全宽纵向分区，解决卡片高低不齐**：不再采用左右混排的卡片拼贴（资源构成 / 类型明细 / 采集器覆盖 / Top / 云平台 / 区域 / 集群各自独立成卡片、高度由内容决定）；现在按顺序堆叠四个全宽区块：
  - 资源构成：左侧环图 + 分组图例，右侧两列资源类型明细；
  - 采集器覆盖：三个等宽覆盖卡片（云主机 / Pod / 容器节点）在同一行，下面统一放采集器状态与类型 chips；
  - Top 命名空间 / 工作负载：两个等宽排行列，均为 Top 8；
  - Kubernetes 集群：全宽集群卡片网格。
  云平台 / 区域 / 可用区 / 集群的完整表格保留在各自页签；总览不再放矮卡片旁的长卡片，也不再有左右高度不一致的空白。窄屏（≤1080px）覆盖 / 排行为两列或单列，≤760px 统一单列。失联红色口径不变。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.221，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.220 (2026-12-24)
- **自动拨测任务列表显示采集器数量与拨测次数**：表头新增「采集器数量」「拨测次数」两列。
  - **采集器数量**：显示当前解析出的采集器个数（单个 / 多个 / 全部 / 按组均为实际数量），副行显示范围（agent 名 / 指定采集器 / 全部采集器 / 按组：…）；全部采集器 / 按组为动态解析后的当前数量，解析失败显示「—」，悬停可看具体采集器或采集器组。
  - **拨测次数**：显示当前时间窗口内该任务所有采集器的记录数，副行显示成功 / 失败次数（失败数 > 0 标红）；可用率列不再重复显示 ok/total。
  - 响应式调整：≤1180px 隐藏 P95 与周期列，保留采集器数量 / 拨测次数；≤900px 再隐藏协议与丢包列；空态 colspan 改为 12，表格 min-width 1120px，窄屏仍由表格自身横向滚动。
  - 帮助手册、`skills/SKILL.md` 同步任务列表列说明与验证项；版本号升至 0.220，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.219 (2026-12-24)
- **自动拨测支持多采集器范围**：新建 / 编辑任务不再只能选一个采集器，支持 **指定采集器（单个 / 多个 / 全选当前筛选）**、**全部采集器（动态）**、**按采集器组（动态，可多选组）** 三种范围；「全部采集器 / 按组」每轮按当前环境可用采集器动态解析，后续新增采集器和入组成员会自动纳入。
  - 一个任务周期会为范围内每个采集器各执行一次，全局最多 8 并发、同一任务不重入；`POST /api/probe/run` 立即返回 `{started, agent_count}`，页面在任务 `running` 期间每 3 秒轮询结果；没有可用采集器 / 采集器范围解析失败会写入一条任务级失败记录。
  - 质量改为同时给出任务聚合与**按采集器质量**：任务级状态取最差采集器（不被平均值掩盖），判定原因带采集器名；详情弹窗与拨测报告新增按采集器质量表和最近记录的采集器列；`/api/probe/runs` 支持 `minutes/start/end` 并返回 `agent_stats`。
  - 记录保留上限调整为每任务 12000 条（所有采集器合计）、最近 100 条输出；周期内结果先在内存聚合、整轮结束统一写盘，减少 `probe.json` 写入次数；旧版只有 `agent` 字段的任务 / 无 agent 字段的记录加载时自动兼容迁移。
  - 表单新增采集器范围选择与搜索 / 全选当前筛选 / 清空 / 按组勾选；任务行显示「2 个采集器」「按组：… · N 个」「全部采集器 · N 个」，并显示「采集器异常 N / 采集器严重 N」标签；`/api/probe/agents` 返回 `groups[]`。
  - 帮助手册、`skills/SKILL.md` 同步多采集器范围 / 周期语义 / 测试与踩坑；版本号升至 0.219，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.218 (2026-12-24)
- **统一功能页页头标题字号**：`style.css` 新增 `--page-title-size`（桌面 22px、≤760px 19px），`.brand-head h1`、`.crumb-home`、`.crumb-sep` 共用；修复自动拨测页 h1 未设字号（桌面继承浏览器默认 28px，而「首页」为 22px；≤760px 又反过来，h1 为 19px）以及资源总览页 ≤760px 标题缩小、面包屑仍为 22px 的问题。业务墙 / 运营 / 环境 / 资源 / 自动拨测页的标题统一为 `--display` 字体、600 字重、.04em 字距。
- `skills/SKILL.md` 新增「字体层级」规范与页面标题约束，补充六个功能页跨断点的标题一致性检查项；版本号升至 0.218，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.217 (2026-12-24)
- **资源总览界面重排与生产大资源量适配**（`resource.html` + 资源接口）：
  - 总览改为 12 列布局：资源构成环图 + 两列资源类型明细、采集器覆盖堆叠条、Top 命名空间 / 工作负载、云平台 / 区域 / Kubernetes 集群卡片化预览；窄屏自动回退单列，长表格独立滚动、表头吸顶。
  - **失联采集器统一标红**：采集器 KPI 卡红边并显示红色「失联 N」；云主机 / Pod / 容器节点的覆盖条按运行 / 失联 / 禁用 / 未注册 / 未知 / 未部署分色，失联段为红色；采集器清单与资源清单中失联状态的行整行标红、状态徽标红色；集群卡片展示 Pod 失联数。
  - **大资源量**：总览快照不再携带明细库存，只返回聚合结果；资源清单按类型懒加载、每类独立缓存（2 分钟、LRU 最多 4 类），全部资产不带搜索时按快照类型计数定位当前页、只拉覆盖该页的类型；全局搜索最多 3 类并发并提示优先按类型查询。总览里采集器 / 命名空间最多 200 条、集群 / 云平台 / 区域 / 可用区最多 500 条、工作负载 Top 30，并返回 `dimension_totals` 提示完整数量；完整列表通过资源清单分页获取。DeepFlow v2 资源接口本身不支持分页，单类型清单仍需后端拉取该类全量后再分页返回，页面已明确说明。
  - 采集器类型 / 状态映射、软删除过滤、失败类型显式提示等口径保持不变；Pod 采集覆盖补充失联计数并按集群展示。
  - 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.217，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.216 (2026-12-24)
- **运营数据总览 · 用户活跃度补全用户并增加功能 / API 次数**：用户列表改为 `deepflow_user_active` 与 `apientry` 用户的并集（排除未识别 `'-'`），不再漏掉只在 API 调用里出现的用户；每个团队 / 用户行新增「功能」「API」两列（功能次数 = apientry 命中功能页面正则的调用次数，API 次数 = apientry 全部调用次数）。活跃用户 KPI 同步改为两表并集口径，上期对比同口径。
- 团队的功能 / API 次数按 `/api/fuser/v1/users_all` 的团队成员归属汇总（缓存 5 分钟；成员可属多个团队，团队合计会跨团队重复）；users_all 查询失败时对应次数返回 `null` 并显示 `--` 与错误提示，不静默当 0。
- **API 调用 Top 增加「用户」列**：分组维度增加 `tag.username`，同一 API 被不同用户调用会拆成多行；仍支持按用户筛选，占比按当前范围（全部或所选用户）的 apientry 总数计算。API 调用 Top 的报表邮件同步增加用户列，用户活跃度报表同步显示活跃 / 功能 / API 三列。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.216，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.215 (2026-12-24)
- **新增自动拨测**（`/probe.html`）：使用 DeepFlow **实时拨测**（采集器远程执行命令）实现全自动拨测，支持按周期下发 ping / tcping / curl / dig / traceroute 任务、查看拨测质量并生成拨测报告。
  - **任务管理**：任务 = 环境 + 采集器 + 协议 + 目标参数 + 执行间隔（30–86400 秒）+ 质量阈值（可用率 / P95 时延 / 平均丢包，0 表示不检查），支持启用 / 停用、编辑、删除、立即拨测；采集器列表自动过滤 Windows 与未启用采集器；协议选项从 DeepFlow 实时拨测命令接口获取。
  - **全自动调度**：新增后台调度线程，每 5 秒检查到期任务并下发（最多 8 个并发、同一任务不重入）；服务重启后到期任务自动恢复。每次结果写入 `DATA_DIR/probe.json`（每任务最多 3000 条、最近 30 条保留命令行输出）；修改环境 / 采集器 / 协议 / 目标参数会清空该任务历史。
  - **拨测质量**：窗口内统计可用率、平均 / P95 / 最大时延、平均 / 最大丢包、成功失败次数与连续失败，按阈值判定 正常 / 需关注 / 严重 / 无数据 并给出原因；页面支持环境、5m–30d 或自定义时间范围、自动刷新、状态筛选、搜索、排序、详情与输出查看。
  - **拨测报告**：`GET /api/probe/report.html` 生成独立 HTML 报告（总体 KPI + 逐任务质量与原因 + 最近记录 / 输出），支持下载 HTML、打印或保存 PDF；单任务报告通过 `task` 参数生成。报告由平台调度记录生成，不伪称 DeepFlow 内置拨测历史。
  - **接口与加密兼容**：新增 `GET /api/probe/agents|commands|overview|runs|report.html` 与 `POST /api/probe/tasks|tasks/delete|run`；实时拨测调用 `deepflow-server` 的 `agent/<name>/cmd?type=probe` 与 `cmd/run`。兼容旧版明文和新版 AES-256-CBC 加密请求 / 响应（PBKDF2(user_id, org_id)，userId / orgId 来自 `/api/fuser/v1/users/current`），内置纯 Python AES 实现，不增加第三方依赖。curl 自动开启 verbose 解析 HTTP 状态码；DeepFlow 出于安全策略不返回响应正文。
  - 功能首页新增「自动拨测」卡片（已上线 6 项），功能标题下拉新增「自动拨测」，产品介绍页新增功能卡片，帮助手册新增自动拨测章节，`skills/SKILL.md` 同步 §3.10 与测试 / 踩坑；新增页面加入访客心跳与版本号；版本号升至 0.215，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.214 (2026-12-24)
- **运营数据总览 · 功能使用情况 / API 调用 Top 支持按用户筛选**：两个卡片右上角各新增「用户」下拉，默认「全部用户」；选择某个用户后，功能使用情况只统计该用户在 `apientry` 中访问过的功能（仍按来源页面正则归类），API 调用 Top 只统计该用户的调用并按其调用总数计算占比。两个筛选互不影响，KPI、上期对比、数据输出监控与报表邮件仍为全量口径。
- 后端 `build_operations` / `GET /api/ops` 新增可选参数 `module_user`、`api_user`；用户选项来自当前窗口 `apientry` 中出现过的用户（Top300、排除未识别 `'-'`），返回 `filter_users`；按用户筛选时 `api_stats.total` 为该用户总数并带 `scope_user` / `scope_error`，SQL 用户名按字面量转义。帮助手册、`skills/SKILL.md` 同步；版本号升至 0.214，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.213 (2026-12-24)
- **新增资源总览**（`/resource.html`）：使用 DeepFlow 云资源 / Kubernetes 资源清单接口，展示当前环境的多维度资源视图，包含总览 / 云平台 / 区域与可用区 / Kubernetes / 采集器 / 资源清单六个页签。
  - 资源对象 KPI：资源对象总数、云平台 / 区域 / 可用区、云主机 / Pod / 集群 / 采集器；资源类型分布按云平台与位置、计算、网络、数据、Kubernetes、运行时、采集器分组。
  - 维度汇总：云平台、区域、可用区、容器集群、命名空间、工作负载 Top；Pod / 工作负载 / 服务 / 副本集 / Ingress 数量均按存活资源重新计数，不用包含软删除对象的预计算计数字段。
  - 采集器覆盖：云主机 / Pod / 容器节点按「已部署 / 运行 / 失联 / 禁用 / 未注册 / 未部署」统计；采集器类型与状态按 DeepFlow 编码映射（KVM、ESXi、云主机-V/P、专属采集器、容器-P/V、隧道解封装、Hyper-V）。
  - 资源清单：统一字段（名称、类型、云平台、区域 / 可用区、IP、集群 / 命名空间、采集器、详情），支持按 20 类资产筛选、关键字搜索和每页 50 条分页；总览类型条可直达对应清单。
  - 后端新增 `GET /api/resource-overview?env=…`、`GET /api/resources?env=…&type=…&q=…&page=…&page_size=…`（`refresh=1` 强制重建快照）；共享 2 分钟环境级缓存与并发单飞，所有列表过滤 `DELETED_AT` 软删除；单类型失败写入 `errors` 并在页面顶部提示，不静默当 0；v2/subnets 的 NETS 对象数组解析为 CIDR。
  - 功能首页新增「资源总览」卡片（已上线 5 项），功能标题下拉新增「资源总览」，产品介绍页新增资源观测分组与功能卡片（5 大观测总览 / 24 项平台能力），帮助手册新增资源总览章节，`skills/SKILL.md` 同步 §3.9 / 测试方法；版本号升至 0.213，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.212 (2026-12-24)
- **当前访问人数改为按匿名访客 Cookie 统计**：服务端为浏览器设置 `df_visitor` 匿名 Cookie（HttpOnly、SameSite=Lax、1 年、仅随机 ID，不关联账号 / IP），首页显示最近 5 分钟内活跃的访客数；同一浏览器多标签 / 多次登录算 1 个，不同浏览器 / 设备分别计数，未登录浏览产品介绍页也计入。
- `GET /api/online` 改为公开：未登录只返回访客数，登录后额外返回登录会话数 `online`；`/api/online` 心跳与 HTML 页面响应都会写入 Cookie / 刷新访客活跃时间，`landing.html` 也引入 `presence.js` 心跳。访客活跃数据只存内存，5 分钟窗口，服务重启后重新计起。
- 首页人数提示悬停时同时显示活跃访客数与活跃登录会话数；帮助手册、`skills/SKILL.md` 同步；版本号升至 0.212，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.211 (2026-12-24)
- **面包屑「首页」颜色与功能标题一致**：「首页」文字由 `--muted` 改为 `--text`，与当前功能标题同色；悬停仍变 `--accent`。
- **功能标题支持下拉切换**：业务健康总览 / 运营数据总览 / 运行环境总览 / 业务墙四个页面的标题改为下拉按钮（新增 `static/feature-nav.js`），点击标题展开四项功能，当前页高亮；支持 Esc / 点击菜单外关闭；切换不再需要先返回功能首页，环境仍沿用浏览器 `df_env_id`。标题保留 `h1` 语义，菜单项是普通链接（可新标签打开）。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.211，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.210 (2026-12-24)
- **调整首页系统设置页签顺序**：把「环境管理」页签移到最左边，顺序变为 环境管理 / 页面颜色 / 邮件推送 / 登录密码（服务管理仍在 Windows 本机模式显示）。打开设置时默认仍停留在「页面颜色」。
- 同步 `skills/SKILL.md`；版本号升至 0.210，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.209 (2026-12-24)
- **功能首页显示当前访问人数**：标题下方新增「当前访问 N 人」，数据来自新接口 `GET /api/online`。口径是最近 5 分钟内有请求（含页面心跳）的登录会话数；同一账号在不同浏览器 / 设备登录分别计数，未登录浏览产品介绍页不计入；接口只返回数量，不返回用户名或 IP。
- 登录后的每个页面在可见时每 30 秒心跳一次（新增 `static/presence.js`），后台标签页暂停、切回前台立即刷新；长驻页面不会因为一段时间没有接口请求而被误判离线。服务重启后活跃时间重新计起，不影响已登录状态。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.209，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.208 (2026-12-24)
- **业务墙适配 30+ 业务的一屏展示**：新增「密度」下拉（自动 / 详细 / 紧凑 / 密集），选择保存在浏览器 `localStorage.df_wall_density`；自动模式根据业务数量、当前窗口可用宽高选择能放下的最宽松密度。
  - 紧凑：卡片最小宽度 205px，隐藏独立异常行与「查看业务详情」行，异常数量并入卡片元信息，请求走势缩小；卡片约 116px 高。
  - 密集：卡片最小宽度 180px，再隐藏请求走势；卡片约 80px 高，顶栏 KPI 与页面间距同步压缩。
  - 实测 1440×1000 下 36 个业务自动紧凑可一屏、60 个业务自动密集可一屏（包含页脚版本号）；1920×1080 下 40 个业务自动紧凑；窗口 resize 后自动密度会重新计算。
  - 卡片提示补充首条异常标题/详情；紧凑/密集下保留状态徽标、健康分、异常数以及请求 / 错误率 / 时延 / 超时四项指标。
- 帮助手册、产品介绍页与 `skills/SKILL.md` 同步；版本号升至 0.208，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.207 (2026-12-24)
- **调整标题面包屑样式**：去掉「首页」前的 `←` 箭头；「首页」字号改为与页面标题一致（22px，业务墙窄屏 19px），字体改用标题同一族（`--display`，600 字重），分隔符 `/` 同字号；仍用 `--muted` 颜色、悬停变 `--accent` 来保持可点击提示。帮助手册与 `skills/SKILL.md` 同步；版本号升至 0.207，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.206 (2026-12-24)
- **返回首页改为标题面包屑**：4 个子页（业务健康总览 / 业务墙 / 运营数据总览 / 运行环境总览）去掉原来塞在 `<h1>` 里、带边框的「返回首页」小方框（`.back-home`），改为标题左侧的「← 首页 / 当前页」面包屑（`.crumb` / `.crumb-home`）；当前页标题仍是 `h1`，视觉焦点回到标题本身。窄屏（≤600px）下面包屑单独占一行，隐藏斜杠分隔符。
- logo 返回首页的行为不变；帮助手册与 `skills/SKILL.md` 文案同步；版本号升至 0.206，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.205 (2026-12-24)
- **第四大功能：业务墙**（`/business-wall.html` + `GET /api/business-wall`）：把当前环境的全部业务系统排成状态卡片墙，一屏查看正常 / 需关注 / 风险 / 无数据；窗口内无流量的业务也会显示（无数据），有流量的「未归属业务」单独成卡。卡片展示服务数、健康分、请求量、错误率、平均时延、超时、近 30 个时间桶请求走势、异常项数与首条异常；支持状态筛选、名称搜索、排序、全屏展示与自动刷新。
- **状态口径**：按窗口内异常事件判定——存在 critical → 风险，否则存在 warning → 需关注，否则正常，无流量 → 无数据；健康分仍与业务健康总览同口径（同一业务同一指标只扣最重一次），避免把有 warning 异常的业务因 80/90 分误标为正常。
- **复用与缓存**：业务墙路由直接复用 `build_report(biz=None)` 的结果与 `/api/overview` 的 60 秒响应缓存（同一窗口先看总览再看业务墙不会重复查询 DeepFlow）；业务系统清单复用 5 分钟 `_BIZ_CACHE`。
- **下钻**：点击业务卡片进入 `/dashboard.html?env=…&biz=…`；业务健康总览支持读取 URL 的 `env` / `biz` 参数（含 `__unassigned__`）并把当前环境 / 业务同步回 URL。
- 功能首页新增「业务墙」卡片（已上线 4 项）；产品介绍页新增业务墙功能卡片与「4 大观测总览」；帮助手册新增业务墙章节；`skills/SKILL.md` 同步 §3.8 与测试方法。
- 版本号升至 0.205，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.204 (2026-12-24)
- **修复 API Key 认证请求头**：发送 DeepFlow 官方要求的 `API-KEY`，同时保留 `X-API-Key` 兼容旧部署。此前只发 `X-API-Key`，DeepFlow 6.5+ 会忽略它并返回 `OPT_STATUS: REDIRECT`，造成「Demo/企业版不支持 API Key」的误判。
- 启用邮箱验证码双因子的环境现在可以通过 API Key 接入（账号密码模式的自动重登无法完成验证码）。已用 Demo 的 API Key 验证连接测试、统计查询和总览数据均正常。
- 更新 README 与 `skills/SKILL.md`；版本号升至 0.204，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.203 (2026-12-24)
- **返回首页提示**：业务健康总览、运营数据总览、运行环境总览页面的标题右侧增加可见的「返回首页」链接（`.back-home`），不再只依赖用户发现 logo 可点击；logo 保留返回首页行为，补充 `aria-label`、悬停反馈与键盘焦点描边。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.203，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.202 (2026-12-24)
- **每个页面底部显示版本号**：业务健康总览、运营数据总览、运行环境总览的页脚加入 `<span class="js-app-version"></span>` 并加载 `version.js`；运营 / 环境页脚只更新数据源文字、不再整块覆盖版本号。功能首页与产品介绍页原本已有版本号，保留。
- 帮助手册、`skills/SKILL.md` 同步；版本号升至 0.202，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.201 (2026-12-23)
- **移除独立登录页**：删除 `static/login.html`，登录统一在产品介绍页的弹窗完成。未登录访问受保护页面时 302 到 `/?login=1`，介绍页检测到该参数自动弹出登录框；关闭弹窗时清理 query；退出登录也回到 `/?login=1`。
- 旧链接 `/login.html` 保留 302 兼容（未登录 → `/?login=1`，已登录 → `/`）；帮助手册、`skills/SKILL.md`、安装脚本与安装说明里的健康检查地址同步改为 `/`。未登录访问接口仍返回 401，登录弹窗、`/api/landing` 与安装包下载不变。

## 0.200 (2026-12-23)
- 产品介绍页导航恢复「业务与运营观测平台」标题，按功能首页品牌区样式显示在 DeepFlow logo 右侧（logo 30px、标题 20px、间距 14px，窄屏自动缩小），不再显示重复的「DeepFlow Dashboard」英文。

## 0.199 (2026-12-23)
- 产品介绍页顶部导航去掉 logo 旁重复的「DeepFlow Dashboard / 业务与运营观测平台」文字，避免与 DeepFlow 图形 logo 重复；导航只保留 logo、功能链接和登录按钮。同步重新打包。

## 0.198 (2026-12-23)
- **补齐 Windows 便携包（zip）的下载入口**：首页「下载安装包」下拉菜单新增「Windows 便携包」项（`?platform=windows-zip`）；此前下拉只有 Linux 包和 Windows Setup.exe，zip 只存在于 `/api/landing` 与介绍页的小链接。未登录产品介绍页 Windows 卡片里的便携包链接也改为完整按钮（`下载 Windows 便携包（ZIP）`），三个包的下载入口现在在登录前后都可见。
- 帮助手册、`skills/SKILL.md` 同步；统一新增静态文件权限；版本号升至 0.198，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.197 (2026-12-23)
- **未登录产品介绍页**：未登录访问根目录 `/`（或 `/index.html`）不再直接跳转登录页，而是展示新的 `static/landing.html`——动态 hero、21 项功能分组筛选卡片、一次刷新工作流程、安装包下载（版本 / 大小 / 更新时间 / SHA256）和登录弹窗；已登录访问 `/` 仍进入原功能首页，访问 `/landing.html` 会跳回 `/`。
- **公开接口**：新增 `GET /api/landing`（只返回版本与三个安装包的元信息，按文件 mtime + 大小缓存 SHA256）；`GET /api/download-package` 与产品介绍页对未登录公开，`/api/envs`、`/api/version` 等其它接口仍需登录。登录页底部增加「返回平台介绍」入口。
- 帮助手册、`skills/SKILL.md`、`README.md`、`install_README.md` 同步；版本号升至 0.197，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.196 (2026-12-23)
- **Windows 桌面图标、系统托盘与页面服务管理**（需 64 位 Windows 桌面会话）：
  - 安装器创建带 DeepFlow 图标的桌面 / 开始菜单快捷方式，并注册登录后自动启动的托盘助手；托盘菜单支持打开页面、启动 / 停止 / 重启服务、打开数据目录 / 日志目录、退出，服务停止后仍可启动服务。
  - 首页 → 系统设置新增「服务管理」（仅本机直连且运行在 Windows 服务模式时显示）：查看状态 / 监听地址 / 数据目录，重启、停止服务，修改监听端口（保存后自动重启，失败回滚旧端口，并同步快捷方式与防火墙规则）。
  - 安装时给交互登录用户授予 `DeepFlowDashboard` 服务的启动 / 停止权限，托盘启停默认不再弹 UAC；权限不足或授予失败时自动回退为 UAC。注意这会允许任何交互登录用户启停该服务。
  - 页面管理接口 `/api/service/status`、`/api/service/action`、`/api/service/port` 只接受本机直连（拒绝经过反代的远程请求）；停止服务后当前页面会断开，重新启动由托盘或 Windows 服务管理器负责，页面不提供启动按钮。
  - 服务控制脚本通过 WMI `Win32_Process.Create` 启动独立进程，避免被 WinSW 停止服务时清理进程树一起结束；新增 `windows/tray.ps1`、`windows/service-control.ps1`、`windows/deepflow.ico`（基于 logo 的 D 标记与品牌三色点设计）、`windows/deepflow-icon.svg`。
- 帮助手册、`skills/SKILL.md`、`windows/INSTALL_WINDOWS.md` 同步；版本号升至 0.196，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.195 (2026-12-23)
- 业务健康缓存命中提示：响应头增加 `X-Cache: HIT/MISS`；主报表命中 60 秒缓存时，前端总耗时中的「查询」后标注「（缓存）」，避免缓存命中时总耗时很小但查询耗时仍显示缓存数据的生成耗时造成误解。
- 帮助手册、`skills/SKILL.md` 同步更新；版本号升至 0.195。

## 0.194 (2026-12-23)
- **业务健康响应缓存**：`/api/overview`、`/api/http-resources`、`/api/mysql-resources` 增加服务端 60 秒内存缓存（LRU 64 项）与同 key 单飞；相对时间窗口结束时间对齐到最近一个已完成分钟，同一分钟内的重复页面刷新、手动刷新、多标签页 / 多用户共用一次 DeepFlow 查询；自定义 start/end 保持原样。失败不缓存，配置变更自动失效。
- **后台标签页暂停自动刷新**：`document.hidden` 时不倒计时、不刷新；回到前台且距上次刷新已超过设定间隔时立即补刷，可见时仍按 300 秒自动刷新。
- 帮助手册、`skills/SKILL.md` 同步更新；版本号升至 0.194。

## 0.193 (2026-12-23)
- **首页下载入口改为单按钮下拉**：恢复一个「下载安装包」按钮，按钮与下拉标题显示当前版本（`.js-app-version`）；点击或鼠标悬停展开菜单，分别下载 Linux 安装包（tar.gz）与 Windows 安装包（Setup.exe），支持点击外部 / Esc 收起，窄屏按视口夹取位置避免溢出。
- 新增 `static/home-download.js`（`#homeDl` / `#homeDownloadBtn` / `#homeDownloadMenu`），帮助手册同步；版本号升至 0.193，并重新生成 Linux tar 与 Windows 安装器 / 便携包。

## 0.192 (2026-12-23)
- **HTTP / MySQL 请求资源卡片默认折叠**：业务健康总览两张资源卡片改为可折叠 `<details>`；首次进入、手动刷新、自动刷新时，折叠的卡片不请求 `/api/http-resources` / `/api/mysql-resources`，不查询、不计算；点击展开后才单独查询对应卡片。
- 折叠会作废该卡片可能还在途的查询（`resToken`）；展开时先显示加载态，查询完成后渲染。保留 0.190 的 HTTP → MySQL 顺序加载，主报表仍与资源接口并行。
- 帮助手册、`skills/SKILL.md` 同步更新；版本号升至 0.192。

## 0.191 (2026-12-23)
- **新增 Windows 交付物**：`dist/DeepFlowDashboard-Setup-<版本>.exe`（NSIS 安装器，内置 Python 3.12.8 embeddable 与 WinSW 2.15.0，注册自动启动的 Windows 服务 `DeepFlowDashboard`，安装界面可选端口与是否允许内网访问）与 `dist/deepflow-dashboard-<版本>-windows.zip`（解压后 `start.bat` 直接运行）；首页新增 Windows 包下载入口（`/api/download-package?platform=windows`，Linux 包改为 `platform=linux`）。
- **代码目录与数据目录分离**：新增 `DF_DATA_DIR` 环境变量，`settings.json` / `environments.json` / `sessions.json` 写入数据目录；未设置时仍为代码目录（Linux 现有部署不变）。Windows 安装器把数据放在 `C:\ProgramData\DeepFlow Dashboard`，升级与卸载默认保留数据。
- 打包源码在 `windows/`（安装/卸载 PowerShell 脚本、WinSW 配置生成、NSIS 脚本、Linux 构建脚本 `build_windows.sh`、Windows 安装说明），Linux 发布包同步包含这些脚本与模板。
- 说明：构建在 Linux 上完成，**尚未在 Windows 真机验证**；首次使用需按 `windows/INSTALL_WINDOWS.md` 验证服务安装、重启自启、升级保留配置、卸载与 HTTPS 证书。
- 版本号升至 0.191。

## 0.190 (2026-12-23)
- **资源接口改为前端顺序加载**：业务健康总览先发出主报表请求，HTTP 请求资源接口完成后再请求 MySQL 请求资源接口（两者不再同时发出）；后端 `_l7_env_lock` 继续作为同一环境 `l7_flow_log` 串行执行的最终保障。
- 原因说明：0.188 已在后端串行调用日志查询，但前端同时发两个资源接口时，后发起的接口耗时包含等待锁的时间，页面「MySQL请求资源」看起来像与 HTTP 并行。改为顺序加载后，两项耗时分别是各自接口的查询耗时；主报表仍与资源接口并行。
- 同步更新帮助手册与 `skills/SKILL.md`；版本号升至 0.190。

## 0.189 (2026-12-23)
- **运行环境总览四项优化**：采集器监控分页由 200 条/页改为 10 条/页；告警分析每项新增窗口内该指标 `>0` 的主机数（server 台 / agent 个，如 `ebpf_collector.metrics.period_push_max_delay` 涉及 4 个 agent）；控制器/数据节点表格明确区分 server 进程自身指标（进程 CPU% / RSS）与节点级指标（主机 load1 / 磁盘 / agent 上报的主机可用内存%）；瓶颈提示的 load1 阈值改为按节点真实 CPU 核数折算（≥0.5/核提醒、≥1.0/核风险，取不到核数时退回按 8 核的 4/8）。
- **主机整体指标核实**：DeepFlow 内置 `deepflow_server_monitor` 的 `cpu_percent` 来自 `process.Percent`、`mem_rss` 来自 `process.MemoryInfo`，是 server 进程自身占用；`load1` / `load1_by_cpu_num` / `disk` 为节点级。DeepFlow 的 admin/tenant 全表均没有主机整体 CPU% 指标，因此页面不再把进程 CPU 当作主机 CPU；主机可用内存% 取自同机 agent 的 `sys_available_memory`（百分比，无 agent 显示 --）。CPU 核数由 `load1 / load1_by_cpu_num` 反推。
- 帮助手册、`skills/SKILL.md` 同步更新；版本号升至 0.189。

## 0.188 (2026-12-23)
- **业务健康总览 · 调用日志查询降载**：HTTP / MySQL 请求资源涉及的 `l7_flow_log` 查询不再用线程池并行，改为按环境串行（HTTP / MySQL 两个资源接口共用一把锁）；1 小时窗口拆成 2 个 30 分钟片串行查询并本地合并，长窗口最多 8 片。
- `_l7_top` 改为 `INCLUDE_HISTORY=False`，只取行级聚合值（旧版本仍返回 HISTORY 时自动兼容），大幅减少返回数据量；响应码 Top 资源合并为一次 `response_code × request_resource` 查询（原 HTTP 最多 8 次、MySQL 最多 50 次），时延桶仅对非零桶查询 Top 资源。
- **自动刷新默认间隔 60 秒 → 300 秒**；旧版本保存过且无版本标记的 60 秒配置自动迁移为 300 秒一次，保存后再按新版本标记保留用户选择。
- 同步更新帮助手册、`skills/SKILL.md`、README；版本号升至 0.188。

## 0.187 (2026-12-23)
- **移除「导出明细」区块**：运营页不再展示「导出明细」标题与逐节点 / 配置下标的 exporter 明细表；导出输出保留三张协议汇总卡、导出队列与说明。
- 邮件报表（HTML）同步移除「导出配置明细（按节点 / 协议 / 配置下标）」表格；后端 `exports` 不再返回 `rows`（内部仍用该查询计算 `protocols` 汇总、队列关联与 warnings），协议汇总与 `queues` 队列不变。
- 帮助手册、`skills/SKILL.md`、`export-monitoring.md` 同步更新；版本号升至 0.187。

## 0.186 (2026-12-23)
- **移除 `Exporter Config` 区块**：运营页不再展示「Exporter Config · 配置入口」标题与配置入口说明卡片；导出输出只保留 OpenTelemetry / Prometheus Remote Write / Kafka 三张协议卡、导出明细与导出队列。
- 邮件报表（HTML）同步删除「Exporter Config · 配置入口（不是输出协议）」区块；后端移除 `missing_configs` 字段及对应列表构造（队列有上报但 exporter 表无记录时，仍通过 `warnings` 提示检查 enabled / 时间范围 / tag.type）。
- 帮助手册、`skills/SKILL.md`、`export-monitoring.md` 同步更新；版本号升至 0.186。

## 0.185 (2026-12-23)
- 按反馈移除 API 调用统计中的口径说明：API 调用 Top 卡片/报表不再显示「apientry 全量（不区分外部 / 内部）」，数据搜索说明不再显示「apientry 全量（含页面 / 内部请求，非纯外部）」；改为直接描述「按 功能 × 数据表 × API 组合取 Top20」与「SQL / PromQL / Trace 按路径、MCP 按 tag.app_name=mcp 识别；请求体不入指标」。KPI 与统计范围未改。
- 同步更新帮助手册、`export-monitoring.md`、报表 PNG/HTML 的描述；`skills/SKILL.md` 保留工程口径核实记录。版本号升至 0.185。

## 0.184 (2026-12-23)
- **精简运营页描述**：用户活跃度 / 功能使用 / API 调用 Top / 数据输出监控的卡片说明改为单行短句；搜索与导出说明各压缩为 2–3 行，Exporter Config 只保留「不计入协议数量、以 exporter 指标为准」；完整口径仍保留在帮助手册、`skills/SKILL.md`、`export-monitoring.md` 与 API 调用 Top 的悬浮说明中。搜索提示同步改为「apientry 全量（含页面 / 内部请求，非纯外部）；SQL / PromQL / Trace 按路径、MCP 按 tag.app_name=mcp 识别；请求体不入指标」「Top1000 聚合可能截断、URL 不可识别可能漏报；未命中不等于 0」。
- **优化 API 调用 Top 列宽**：功能列 180px、数据表列 410px、API 列自适应（method + path），调用次数 / 占比固定右对齐；`deepflow_admin.deepflow_server_ingester_ext_metrics_writer` 等最长表名在 1440 宽屏可完整显示，不再出现 `deepflow_admin.deepflow_team_...` 截断；窄屏保留横向滚动。
- 数据表汇总行压缩为「全量 180,597 次 · 展示 Top20：带表 11 / 仅库 0 / 未上报 9」，并在悬浮提示解释「带表 / 仅库 / 未上报」；版本号升至 0.184。

## 0.183 (2026-12-23)
- **移除「数据推送」模块**：运营数据总览页不再展示 Prometheus 写入 / 外部指标（ext_metrics）写入 / UDP 接收三张卡片及 ext_metrics 写入表；后端同步删除 `deepflow_server_ingester_prometheus_writer` / `ext_metrics_writer` / `recviver` 三个查询，`/api/ops` 不再返回 `pushes` / `ext_tables`（旧响应中的同名字段被忽略）。
- 邮件报表（PNG/HTML）同步移除「数据推送」区块，数据源脚注改为 `apientry / deepflow_*_active / deepflow_server_ingester_exporter / deepflow_server_ingester_queue`；帮助手册、首页说明、`skills/SKILL.md`、`export-monitoring.md` 同步更新。
- 未改动用户活跃度、功能使用情况、API 调用 Top、数据搜索输出与导出输出监控的口径；版本号升至 0.183。

## 0.182 (2026-12-23)
- **API 调用统计改为 apientry 全量口径**：不再按 `tag.http_referer = '-'`、`tag.username != '-'` 过滤，也不区分外部/内部来源；KPI「外部 API 调用次数」改为「API 调用次数」，`api_calls` 改用 `tag.request_method` 分组对全量求和（修复旧实现仅汇总 Top15 用户的问题），上期对比同口径。demo 30 天实测全量 180,597 次；**同一指标在 demo 中包含控制台页面与内部服务请求，并非纯外部访问**，页面与文档已如实标注，不再宣称「都是外部调用」。
- **API 调用 Top 丰富为 功能 × 数据表 × API**：按 `tag.app_name / tag.app_url / tag.request_method / tag.db / tag.table` 取 Top20 组合，新增「功能（服务 · 接口用途）」「数据表（tag.db / tag.table）」「占比」列；API 列展示 method + path，悬浮看完整 URL。功能由 `_api_feature()` 按服务和接口路径归类（如 `statistics · 指标 Top 查询`、`fpermit · 组织列表`、`fuser · 当前用户`、`df-web · 系统配置`、`mcp · MCP 工具调用`），识别不出显示 `<service> · 其他接口`，不编造；数据表取 `tag.db / tag.table`，`-`/空/缺失显示「未上报」，仅有 db 时显示 `db（表未上报）`，不把 `-` 当表名。SQL / PromQL / MCP 的 SQL、查询内容在请求体里不入指标，无法拆出具体表，页面已说明。环境未上报 db/table 标签时回退为不含数据表的查询并标注。
- **修复 MCP 漏计**：`_api_output_type()` 增加 `tag.app_name=mcp` 识别（兼容 host/path 含 `mcp`、`df-claw`）；搜索查询改为 `app_name + app_url` Top1000，不再用旧外部口径，demo 30 天 MCP 由 87 次恢复为 139 次（`df-claw` 137 + `df-mcp` 2）。SQL / PromQL / Trace Completion 仍按 URL 路径识别；请求体内容不入指标。
- 新增 `api_stats`（`shown / with_table / db_only / unreported / total / fallback_no_table_tags`）、`api_error`、`api_total_error`；总数/明细查询失败分别标记，不能当作 0 或无调用。页面新增 API 汇总说明行；邮件 PNG/HTML、帮助手册、`skills/SKILL.md`、`export-monitoring.md` 同步更新；版本号升至 0.182。

## 0.181 (2026-12-23)
- 「数据输出监控」扩展覆盖 DeepFlow 全部数据输出类型：**数据搜索输出（API / MCP）**——SQL API、PromQL API、Trace Completion API、MCP Server；**导出输出（Exporter）**——OpenTelemetry Exporter、Prometheus Remote Write、Kafka Exporter；**Exporter Config** 作为配置入口单独展示，不计入协议数量。
- 数据搜索调用基于 `apientry` 外部 API 口径，按 `tag.app_url` 归类（`/v1/query`、`/prom/api/`、`tracing-completion`、host/路径段 `mcp`）；**MCP 走 API 访问通道（API 关键字包含 mcp），不是 exporter**。四类搜索输出固定展示，无命中/查询失败/旧响应缺失分别显示「无调用记录 / 查询失败 / 统计未返回」，不伪造 0。
- 导出输出补齐 OpenTelemetry Exporter：`tag.type=otlp`、单位 Span/秒；当前版本不累加 `drop_batch_count`，批次失败率显示「未上报」；`drop_count` 是批次/条混合的失败事件，按「失败事件 N 次（非 Span 数，不计算丢弃率）」展示，不当作失败 Span 数。Prometheus（兼容 `promethues` 拼写）与 Kafka 维持原口径。
- 无上报 / 未接入监控 / 查询失败分别展示；新增 `exports.search`、`exporter_query_failed`、`queue_query_failed`，页面与邮件均区分搜索输出与导出输出，队列查询失败不再被当作无队列。
- 邮件 HTML 报表、帮助手册、`skills/SKILL.md` 同步更新；版本号升至 0.181。

## 0.180 (2026-12-23)
- 运营数据总览新增「数据输出监控」区块（独立卡片，保留原「数据推送」）：基于 `deepflow_server_ingester_exporter` 与 `deepflow_server_ingester_queue` 展示 Prometheus Remote Write / Kafka 的成功与丢弃速率、批次失败率、接收调用次数、发送耗时、上报次数，以及队列 in/out/overwritten 与峰值 pending。
- 口径：无记录不等于 0（默认 10s 上报，缺报时标记）；兼容 7.1 的 `promethues` 拼写；批次失败率分母为 0 显示「无发送批次」；overwritten 与 drop_count 不可相加。
- 后端新增 `_build_export_monitor()`，两条 Top 查询使用 `INCLUDE_HISTORY: False` 并独立捕获错误（`exports.errors`）；`/api/ops` 新增 `exports` 字段。
- 邮件 HTML 报表、帮助手册与 `skills/SKILL.md` 同步更新。

## v1
- 首个带版本号的基线：功能首页、业务健康总览、运营数据总览、运行环境总览、登录/多端登录、帮助手册、邮件推送、报表推送（HTML 邮件）、发布包与下载。
- 之后每次修改：VERSION +1，并重新打包上传（见 skills/SKILL.md §0）。
