"""Static regression guards for the collector batch-upgrade UI (stdlib only).

These tests are intentionally static/offline: they assert the page contract
(DOM ids, labels, inline result column, grouped image payload, job hydration)
without starting a server or touching any real environment.
"""

import os
import re
import unittest


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "static")


def read_static(name):
    with open(os.path.join(STATIC, name), "r", encoding="utf-8") as fh:
        return fh.read()


def extract_between(src, start, end, start_at=0):
    start_pos = src.index(start, start_at)
    end_pos = src.index(end, start_pos + len(start))
    return src[start_pos:end_pos]


def extract_js_function(src, name):
    """Extract a top-level JS function body (brace-matched, string/comment aware)."""
    match = re.search(r"(?:async\s+)?function\s+" + re.escape(name) + r"\s*\(", src)
    if not match:
        raise AssertionError("JS function not found: " + name)
    index = src.index("{", match.end())
    depth = 0
    quote = ""
    escaped = False
    line_comment = False
    block_comment = False
    while index < len(src):
        ch = src[index]
        nxt = src[index + 1] if index + 1 < len(src) else ""
        if line_comment:
            if ch == "\n":
                line_comment = False
            index += 1
            continue
        if block_comment:
            if ch == "*" and nxt == "/":
                block_comment = False
                index += 2
                continue
            index += 1
            continue
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
            index += 1
            continue
        if ch == "/" and nxt == "/":
            line_comment = True
            index += 2
            continue
        if ch == "/" and nxt == "*":
            block_comment = True
            index += 2
            continue
        if ch in "'\"`":
            quote = ch
            index += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[match.start():index + 1]
        index += 1
    raise AssertionError("Unbalanced JS function: " + name)


class AgentUpgradeStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = read_static("ops-tools.js")
        cls.html = read_static("ops-tools.html") + "\n" + cls.js
        cls.pane = extract_between(cls.html, 'id="pane-agents"', 'id="pane-install"')
        cls.bind = extract_js_function(cls.html, "bindEvents")
        cls.agent_upgrade = extract_js_function(cls.html, "agentUpgrade")
        cls.agent_selection = extract_js_function(cls.html, "agentSelection")
        cls.render_table = extract_js_function(cls.html, "renderAgentTable")
        cls.render_job = extract_js_function(cls.html, "renderJob")

    # ---- DOM structure -------------------------------------------------

    def test_agents_pane_has_selection_toolbar(self):
        for ident in (
            "agentToolbar", "agentSearch", "agentSelectAll", "agentSelectAllText",
            "agentSelectClear", "agentSelectDefault", "agentSelectCount",
        ):
            with self.subTest(id=ident):
                self.assertIn('id="%s"' % ident, self.pane)
        for text in (
            "搜索采集器", "名称 / 采集器组 / 集群 / 当前镜像",
            "全选当前筛选（0）", "清空选择", "恢复全选模式",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.pane)
        self.assertIn('id="agentSelectDefault" hidden', self.pane)

    def test_agents_pane_has_host_and_container_image_groups(self):
        host_group = extract_between(
            self.pane, 'id="agentHostImageGroup"', 'id="agentContainerImageGroup"')
        container_group = extract_between(
            self.pane, 'id="agentContainerImageGroup"', '<div class="ot-row">')
        for ident in ("agentImageX86", "agentImageArm"):
            with self.subTest(host_id=ident):
                self.assertIn('id="%s"' % ident, host_group)
        for ident in ("agentImageK8sX86", "agentImageK8sArm"):
            with self.subTest(container_id=ident):
                self.assertIn('id="%s"' % ident, container_group)
        self.assertIn("目标镜像（非容器）", host_group)
        self.assertIn("目标镜像（容器）", container_group)
        self.assertNotIn(" hidden", host_group.split(">")[0])
        self.assertIn(" hidden", container_group.split(">")[0])
        # 旧的非容器 select id 必须保留。
        self.assertIn('id="agentImageX86"', self.html)
        self.assertIn('id="agentImageArm"', self.html)

    def test_agent_table_has_ten_columns_including_current_image_and_result(self):
        thead = extract_between(
            self.pane, '<table class="ot-table" id="agentTable">', "</thead>")
        headers = re.findall(r"<th(?:\s[^>]*)?>(.*?)</th>", thead, re.S)
        self.assertEqual(headers, [
            "", "采集器", "类型", "架构", "状态", "当前版本", "当前镜像",
            "目标版本", "采集器组", "执行结果",
        ])
        self.assertIn('<th class="agent-check" aria-label="选择">', thead)
        self.assertIn("当前镜像", thead)
        self.assertIn("执行结果", thead)
        self.assertIn('colspan="10"', self.render_table)
        self.assertIn('<td class="agent-check">', self.render_table)
        self.assertIn('data-agent-key="', self.render_table)
        self.assertIn('aria-label="选择采集器 ', self.render_table)

    def test_current_image_column_shows_container_image_or_placeholder(self):
        current = extract_js_function(self.html, "agentCurrentImage")
        self.assertIn('agentImageKind(a) !== "container"', current)
        self.assertIn('a.current_k8s_image || a.current_image || ""', current)
        self.assertIn("agentCurrentImage", self.render_table)
        self.assertIn('ti.kind === "container"', self.render_table)
        self.assertIn("curImageText", self.render_table)
        self.assertIn('未上报', self.render_table)
        self.assertIn("agentTargetInfo", self.render_table)
        self.assertIn("current_k8s_image", self.html)
        self.assertIn("current_image", self.html)

    def test_target_version_cell_carries_target_image_title(self):
        self.assertIn("targetTitle", self.render_table)
        self.assertIn('"目标镜像：" + ti.img.name', self.render_table)
        self.assertIn("REV ", self.render_table)
        self.assertIn("未选择该类型 / 架构的目标镜像", self.render_table)
        self.assertIn("esc(targetTitle)", self.render_table)
        self.assertIn(
            "当前筛选没有采集器；可尝试把状态改为「全部状态」、调整处理范围或清空搜索。",
            self.render_table)

    # ---- selection behaviour ------------------------------------------

    def test_selection_defaults_to_all_matched_and_custom_intersects_filter(self):
        self.assertIn('agentSelectMode: "all"', self.html)
        self.assertIn('agentSelected: new Set()', self.html)
        self.assertIn("state.agentSelectMode === \"all\"", self.agent_selection)
        self.assertIn("matched.slice()", self.agent_selection)
        self.assertIn("matched.filter((a) => state.agentSelected.has(agentKey(a)))",
                      self.agent_selection)
        bar = extract_js_function(self.html, "renderAgentSelectionBar")
        for snippet in (
            '"全选当前筛选（" + fmtInt(matched.length)',
            "全选模式：范围 / 架构 / 状态 / 搜索变化时自动跟随匹配集合",
            "自定义选择：仅当前筛选内已勾选的 ",
            "个已选不在当前筛选内，不会处理",
            "已选 ",
            "当前筛选 ",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, bar)

    def test_select_all_clear_and_restore_events(self):
        for snippet in (
            '$("agentSelectAll").addEventListener("change"',
            "if (state.agentSelectMode !== \"all\") keys.forEach((k) => state.agentSelected.add(k));",
            "if (state.agentSelectMode === \"all\") state.agentSelected = new Set(keys);",
            "state.agentSelectMode = \"custom\";",
            "keys.forEach((k) => state.agentSelected.delete(k));",
            '$("agentSelectClear").addEventListener("click"',
            "state.agentSelectMode = \"custom\";\n      state.agentSelected = new Set();",
            '$("agentSelectDefault").addEventListener("click"',
            "state.agentSelectMode = \"all\";\n      state.agentSelected = new Set();",
            '$("agentSearch").addEventListener("input"',
            "state.agentSearch = e.target.value || \"\";",
            '$("agentTable").addEventListener("change"',
            'e.target.closest("input[data-agent-key]")',
            "state.agentSelected = new Set(agentSelection().matched.map(agentKey));",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.bind)
        self.assertIn('$("agentSearch").addEventListener("input", (e) => {', self.bind)
        search_body = extract_between(
            self.bind, '$("agentSearch").addEventListener("input"', "renderAgentPreview();")
        self.assertIn("state.agentSearch = e.target.value", search_body)
        # 搜索与其它筛选共用 agentSelection，因此全选模式跟随、自定义模式取交集。
        matches = extract_js_function(self.html, "agentMatches")
        for snippet in (
            "agentInScope(a, scope)", "a.arch !== arch", "a.state !== 1",
            'a.name || ""', 'a.group || ""', 'a.cluster || ""',
            'a.current_k8s_image || a.current_image || ""',
            ".every((t) => hay.indexOf(t) >= 0)",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, matches)

    # ---- image kind / scope matching ----------------------------------

    def test_image_kind_and_agent_kind_detection(self):
        image_kind = extract_js_function(self.html, "imageKind")
        for snippet in ("img.kind", '"container"', '"host"', "img.k8s_image"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, image_kind)
        agent_kind = extract_js_function(self.html, "agentImageKind")
        for snippet in ("a.image_kind", "typ === 7 || typ === 8", '"container"', '"host"'):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, agent_kind)
        self.assertIn('host: { x86_64: "agentImageX86", aarch64: "agentImageArm" }', self.html)
        self.assertIn(
            'container: { x86_64: "agentImageK8sX86", aarch64: "agentImageK8sArm" }', self.html)

    def test_image_selects_filter_by_kind_and_scope(self):
        fill = extract_js_function(self.html, "fillImageSelect")
        self.assertIn("imageKind(i) === kind", fill)
        self.assertIn("不选择镜像", fill)
        self.assertIn("无可用镜像", fill)
        # 首次加载 / 切换环境自动选第一个镜像；用户显式选择“不选择镜像”后刷新保留空选择。
        self.assertIn("agentImageInit", fill)
        self.assertIn('touched && prev === ""', fill)
        self.assertIn("AGENT_IMAGE_IDS", self.html)
        for snippet in (
            'fillImageSelect($("agentImageX86"), "x86_64", "host")',
            'fillImageSelect($("agentImageArm"), "aarch64", "host")',
            'fillImageSelect($("agentImageK8sX86"), "x86_64", "container")',
            'fillImageSelect($("agentImageK8sArm"), "aarch64", "container")',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.html)
        sync = extract_js_function(self.html, "syncAgentImageGroups")
        self.assertIn('hostGroup.hidden = scope === "container"', sync)
        self.assertIn('containerGroup.hidden = scope === "host"', sync)
        current = extract_js_function(self.html, "currentAgentImage")
        self.assertIn("AGENT_IMAGE_SELECTS[k][arch]", current)
        self.assertIn("imageKind(i) === k", current)

    def test_preview_keywords_match_selected_counts(self):
        preview = extract_js_function(self.html, "renderAgentPreview")
        for snippet in ("匹配筛选", "将升级", "跳过", "缺镜像 / 版本"):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, preview)
        self.assertIn("已选 \" + selected.length + \" 个", preview)
        self.assertIn("agentTargetInfo(a)", preview)
        self.assertIn("renderAgentTable(info)", preview)
        # 运行中的采集器升级任务保持按钮禁用并提示执行中，避免重复点击 409。
        for snippet in (
            'const running = !!(state.agentJob && state.agentJob.status === "running");',
            "btn.disabled = running || !selected.length",
            'btn.textContent = running ? "采集器升级执行中…" : "开始批量升级";',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, preview)
        self.assertIn("当前已有采集器升级任务在执行中，请等待完成后再发起。", self.agent_upgrade)
        self.assertIn('if (state.agentJob && state.agentJob.status === "running")', self.agent_upgrade)

    # ---- upgrade payload / confirmation ------------------------------

    def test_upgrade_payload_sends_agents_ids_and_grouped_images(self):
        for snippet in (
            'postJSON("/api/ops-tools/agents/upgrade"',
            "const images = { host: {}, container: {} };",
            'if (scope !== "container")',
            "images.host.x86_64 = hx;",
            "images.host.aarch64 = ha;",
            'if (scope !== "host")',
            "images.container.x86_64 = kx;",
            "images.container.aarch64 = ka;",
            "env: state.envId, scope, arch, state_scope: stScope,",
            "images,",
            "dry_run: dry, delay_seconds:",
            "agents: selected.map((a) => a.name),",
            "agent_ids: selected.map((a) => a.lcuuid).filter(Boolean),",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.agent_upgrade)

    def test_confirm_modal_states_target_images_mode_and_counts(self):
        for snippet in (
            "环境：", "处理对象：", "处理范围：", "目标镜像：", "将处理：", "模式：",
            "全部匹配采集器（", "已选采集器（", "非容器 x86_64：", "容器 x86_64：",
            "将升级 ", "跳过 ", "缺镜像/版本 ",
            "仅演练（不下发 upgrade）", "实际下发升级",
            "缺镜像 / 版本的 ", "不会下发升级",
            "演练批量升级采集器", "确认批量升级采集器",
            "开始演练", "开始升级",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.agent_upgrade)
        self.assertIn("selected.length", self.agent_upgrade)
        self.assertIn("const info = agentSelection();", self.agent_upgrade)

    # ---- inline results / job card -----------------------------------

    def test_agent_job_hides_top_results_table_and_points_to_agent_list(self):
        self.assertIn('job.kind === "agent_upgrade"', extract_js_function(self.html, "isAgentJob"))
        self.assertIn("if (isAgentJob(job)) {", self.render_job)
        self.assertIn('$("jobResultsWrap").hidden = true;', self.render_job)
        self.assertIn('body.innerHTML = "";', self.render_job)
        self.assertIn("「采集器批量升级」页签的采集器列表「执行结果」列", self.render_job)
        self.assertIn("任务记录最多保留 2000 条逐条结果", self.render_job)
        self.assertNotIn("保留前 400 条", self.render_job)
        # NPB / 云资源任务仍复用顶部任务卡的结果表。
        self.assertIn('$("jobResultsWrap").hidden = false;', self.render_job)
        self.assertIn('$("jobResultsTable").querySelector("tbody")', self.render_job)
        self.assertIn("JOB_KINDS", self.html)
        self.assertIn("npb_import: ", self.html)
        self.assertIn("cloud_import: ", self.html)

    def test_no_extra_results_table_exists(self):
        table_ids = re.findall(r'<table[^>]*\bid="([^"]+)"', self.html)
        self.assertEqual(table_ids.count("jobResultsTable"), 1)
        self.assertIn("agentTable", table_ids)
        self.assertNotIn("agentResultTable", table_ids)
        self.assertNotIn("agentJobResultsTable", table_ids)
        extra = [t for t in table_ids if "result" in t.lower() and t != "jobResultsTable"]
        self.assertEqual(extra, [])
        self.assertEqual(self.html.count('id="jobResultsWrap"'), 1)
        self.assertNotIn("agentResultTable", self.html)
        self.assertNotIn("agentJobResultsTable", self.html)

    def test_results_render_inside_collector_table_rows(self):
        self.assertIn('<td class="agent-result">', self.render_table)
        self.assertIn("agentResultCell(r, a)", self.render_table)
        cell = extract_js_function(self.html, "agentResultCell")
        for snippet in (
            'r.status === "ok"', 'r.status === "skip"', '"成功"', '"跳过"', '"失败"',
            "from_revision", "target_revision", "target_image",
            "版本 ", "镜像 ", "esc(msg)", "esc(r.target_image)",
            "msg.indexOf(String(r.target_image)) < 0",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, cell)
        # 缺结果时默认显示 —；只有本页发起且仍在运行的任务才显示“等待处理”。
        self.assertIn("等待处理", cell)
        self.assertIn('state.agentJob.status === "running"', cell)
        self.assertIn("state.agentJobSelected.has(agentKey(a))", cell)
        self.assertIn('—', cell)
        self.assertNotIn("未处理", cell)
        self.assertIn("agentJobSelected: new Set()", self.html)
        self.assertIn("state.agentJobSelected = new Set(selected.map(agentKey));",
                      self.agent_upgrade)
        self.assertIn("state.agentJobSelectedId = r.job.id;", self.agent_upgrade)
        apply = extract_js_function(self.html, "applyAgentJob")
        self.assertIn("state.agentJobSelectedId !== job.id", apply)
        self.assertIn('if (job.status !== "running") state.agentJobSelected = new Set();', apply)

    def test_result_matching_prefers_lcuuid_then_falls_back_to_name(self):
        index = extract_js_function(self.html, "indexAgentResults")
        self.assertIn("if (r.lcuuid) byId[String(r.lcuuid)] = r;", index)
        self.assertIn("if (r.object) byName[String(r.object)] = r;", index)
        match = extract_js_function(self.html, "matchAgentResultMap")
        self.assertIn("results.byId[String(a.lcuuid)]", match)
        self.assertIn("results.byName[String(a.name || \"\")]", match)
        self.assertIn("!used.has(r)", match)
        self.assertIn("matchAgentResultMap(matched, state.agentResults", self.render_table)

    def test_result_source_note(self):
        note = extract_js_function(self.html, "renderAgentResultNote")
        for snippet in (
            "执行结果来自最近一次采集器升级任务",
            "JOB_STATES[job.status]",
            "演练（未下发升级）",
            "实际执行",
            "结果 ",
            "任务记录最多保留 2000 条逐条结果",
            'if (job.error) parts.push("错误：" + job.error);',
            'id="agentResultNote"',
        ):
            if snippet.startswith('id='):
                self.assertIn(snippet, self.pane)
            else:
                self.assertIn(snippet, note)
        self.assertIn("renderAgentResultNote()", self.render_table)

    # ---- hydration / polling / env reset -----------------------------

    def test_latest_agent_job_is_hydrated_without_rendering_stale_card(self):
        refresh = extract_js_function(self.html, "refreshAgentJob")
        for snippet in (
            '"/api/ops-tools/jobs?env=" + enc(envId) + "&limit=40"',
            "const agentJobs = (d.jobs || []).filter((x) => isAgentJob(x));",
            "agentJobs.sort((a, b) => Number(b.created_at || 0) - Number(a.created_at || 0));",
            "const job = agentJobs[0] || null;",
            "applyAgentJob(job);",
            "job.finished_at",
            "loadAgentsData(true)",
            'job.status === "running"',
            "state.jobDone = async () => { await loadAgentsData(true); };",
            "await trackJob(job);",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, refresh)
        # 已完成的最新任务只回填列表，不在顶部任务卡渲染陈旧任务卡。
        self.assertNotIn("renderJob", refresh)
        self.assertNotIn("state.jobCurrent = job", refresh)
        load_tab = extract_js_function(self.html, "loadAgentsTab")
        self.assertIn("await loadAgentsData();", load_tab)
        self.assertIn("await refreshAgentJob();", load_tab)
        self.assertIn('else if (name === "agents") loadAgentsTab();', self.html)

    def test_track_job_updates_rows_live_and_reloads_after_finish(self):
        track = extract_js_function(self.html, "trackJob")
        for snippet in (
            "if (isAgentJob(job)) applyAgentJob(job);",
            "if (isAgentJob(j)) applyAgentJob(j);",
            "if (isAgentJob(j) && j.env && state.envId && String(j.env) !== String(state.envId)) return;",
            "await finish(j);",
            "await finish(job);",
            "state.jobDone = null;",
            "if (cb) {",
            "await cb(j);",
            "loadAgentsData(true)",
            'state.tab === "agents"',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, track)
        self.assertIn('state.jobDone = async () => { await loadAgentsData(true); };',
                      self.agent_upgrade)
        self.assertIn("resumeRunningJob", self.html)
        resume = extract_js_function(self.html, "resumeRunningJob")
        self.assertIn("await trackJob(running);", resume)
        # 运行中任务恢复：与刷新一致取最近 40 条，并按 created_at 取最新运行中任务。
        self.assertIn('"/api/ops-tools/jobs?env=" + enc(state.envId) + "&limit=40"', resume)
        self.assertIn(
            "runningList.sort((a, b) => Number(b.created_at || 0) - Number(a.created_at || 0));",
            resume)

    def test_env_change_clears_selection_results_and_stale_agent_card(self):
        env_handler = extract_between(
            self.bind, '$("envSel").addEventListener("change", () => {',
            '$("otTabs").addEventListener("keydown"')
        for snippet in (
            "state.agents = null;",
            "state.agentSeq++;",
            "state.agentJobSeq++;",
            "state.jobDone = null;",
            "resetAgentResults();",
            "resetAgentSelection();",
            "AGENT_IMAGE_IDS.forEach",
            "isAgentJob(state.jobCurrent)",
            "state.jobCurrent = null;",
            "renderJob(null);",
            "loadTab(state.tab);",
            "resumeRunningJob();",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, env_handler)
        reset_results = extract_js_function(self.html, "resetAgentResults")
        for snippet in (
            "state.agentJob = null;",
            "state.agentResults = { byId: {}, byName: {} };",
            "state.agentJobSelected = new Set();",
            'state.agentJobSelectedId = "";',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, reset_results)
        reset_sel = extract_js_function(self.html, "resetAgentSelection")
        for snippet in (
            'state.agentSelectMode = "all";',
            "state.agentSelected = new Set();",
            'state.agentSearch = "";',
            'input.value = "";',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, reset_sel)

    # ---- escaping / safety -------------------------------------------

    def test_dynamic_agent_strings_are_escaped(self):
        # 结果说明 / 选择计数走 textContent，不需要 esc；HTML 拼接处必须 esc。
        for func_name in ("renderAgentTable", "agentResultCell", "fillImageSelect"):
            body = extract_js_function(self.html, func_name)
            self.assertIn("esc(", body, func_name)
        for func_name in ("renderAgentSelectionBar", "renderAgentResultNote"):
            body = extract_js_function(self.html, func_name)
            self.assertIn(".textContent", body, func_name)
        for snippet in (
            "esc(a.name)", "esc(a.type_label || a.type || \"—\")", "esc(a.arch || \"—\")",
            "esc(a.state_label || a.state || \"—\")", "esc(a.group || \"未分组\")",
            "esc(key)", "esc(targetTitle)", "esc(msg)", "esc(r.target_image)",
            "esc(i.name)", "esc(i.rev_count || \"?\")", "esc(i.os || \"\")",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.html)

    def test_existing_agents_controls_are_preserved(self):
        for ident in (
            "agentScope", "agentArch", "agentStateScope", "agentDelay", "agentDry",
            "agentUpgradeBtn", "agentKpis", "agentPreview", "agentMsg", "agentTable",
            "agentTableWrap", "agentTableNote",
        ):
            with self.subTest(id=ident):
                self.assertIn('id="%s"' % ident, self.pane)
        for label in (
            "处理范围", "架构", "状态", "x86_64 目标镜像", "aarch64 目标镜像",
            "每个采集器间隔(秒)", "仅演练（不 upgrade）", "开始批量升级",
        ):
            with self.subTest(label=label):
                self.assertIn(label, self.pane)
        self.assertIn('/api/ops-tools/agents/upgrade', self.html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
