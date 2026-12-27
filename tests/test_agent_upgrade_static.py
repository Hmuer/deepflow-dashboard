"""Static regression guards for the collector batch-upgrade UI (stdlib only).

These tests are intentionally static/offline: they assert the page and JS
contract (paged list, compact all/exclude/custom selection, server preview
counts, chunked job results, inline result column) without starting a server
or touching any real environment.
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


def agent_pane(html):
    start = html.index('id="pane-agents"')
    end = html.find('id="pane-install"', start)
    if end < 0:
        end = html.find('<div class="ot-foot"', start)
    if end < 0:
        end = len(html)
    return html[start:end]


class AgentUpgradeStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = read_static("ops-tools.js")
        cls.standalone = read_static("ops-agents.html")
        cls.legacy = read_static("ops-tools.html")
        cls.css = read_static("ops-tools.css")
        cls.pane = agent_pane(cls.standalone)
        cls.legacy_pane = agent_pane(cls.legacy)
        cls.html = cls.standalone + "\n" + cls.js
        cls.bind = extract_js_function(cls.js, "bindEvents")
        cls.payload = extract_js_function(cls.js, "agentSelectionPayload")
        cls.plan_key = extract_js_function(cls.js, "agentPlanKey")
        cls.counts = extract_js_function(cls.js, "agentCounts")
        cls.selection_bar = extract_js_function(cls.js, "renderAgentSelectionBar")
        cls.render_table = extract_js_function(cls.js, "renderAgentTable")
        cls.render_plan = extract_js_function(cls.js, "renderAgentPlan")
        cls.render_job = extract_js_function(cls.js, "renderJob")
        cls.track_job = extract_js_function(cls.js, "trackJob")
        cls.sync_results = extract_js_function(cls.js, "syncAgentJobResults")
        cls.load_paged = extract_js_function(cls.js, "loadAgentsPaged")
        cls.load_data = extract_js_function(cls.js, "loadAgentsData")
        cls.refresh_job = extract_js_function(cls.js, "refreshAgentJob")
        cls.upgrade = extract_js_function(cls.js, "agentUpgrade")
        cls.ensure_preview = extract_js_function(cls.js, "ensureAgentPreviewForUpgrade")

    # ---- DOM structure -------------------------------------------------

    def test_agents_page_has_pagination_and_preview_regions(self):
        for ident in (
            "agentPager", "agentPrevBtn", "agentNextBtn", "agentPageInfo",
            "agentPageSize", "agentPageJump", "agentPageGo",
            "agentPreviewDetail", "agentPlanMsg", "agentPlanWrap",
            "agentToolbar", "agentSearch", "agentSelectAll", "agentSelectAllText",
            "agentSelectClear", "agentSelectDefault", "agentSelectCount",
            "agentTable", "agentTableWrap", "agentTableNote", "agentResultNote",
            "agentKpis", "agentPreview", "agentUpgradeBtn", "agentDry",
        ):
            with self.subTest(id=ident):
                self.assertIn('id="%s"' % ident, self.pane)
                self.assertIn('id="%s"' % ident, self.legacy_pane)
        for text in (
            "全选当前筛选（0）", "清空选择", "恢复全选模式",
            "上一页", "下一页", "每页", "跳至", "跳转",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.pane)
        # page size options
        for size in ("50", "100", "200"):
            self.assertIn('value="%s"' % size, self.pane)

    def test_agent_table_has_ten_columns_and_required_headers(self):
        table = extract_between(self.pane, 'id="agentTable"', "</table>")
        headers = re.findall(r"<th[^>]*>(.*?)</th>", table, re.S)
        self.assertEqual(len(headers), 10)
        for label in ("采集器", "类型", "架构", "状态", "当前版本",
                      "当前镜像", "目标版本", "采集器组", "执行结果"):
            with self.subTest(label=label):
                self.assertIn(label, headers)
        self.assertIn("选择", table)  # checkbox column aria-label
        self.assertIn('class="agent-check"', table)

    def test_agent_scope_image_groups_preserved(self):
        for ident in ("agentScope", "agentArch", "agentStateScope",
                      "agentHostImageGroup", "agentContainerImageGroup",
                      "agentImageX86", "agentImageArm",
                      "agentImageK8sX86", "agentImageK8sArm"):
            with self.subTest(id=ident):
                self.assertIn('id="%s"' % ident, self.pane)
        for text in ("处理范围", "非容器（TYPE ≤ 6）", "容器（TYPE 7 / 8）",
                     "全部类型", "x86_64 目标镜像（非容器）",
                     "aarch64 目标镜像（非容器）", "x86_64 目标镜像（容器）",
                     "aarch64 目标镜像（容器）"):
            with self.subTest(text=text):
                self.assertIn(text, self.pane)
        sync = extract_js_function(self.js, "syncAgentImageGroups")
        self.assertIn('scope === "container"', sync)
        self.assertIn('scope === "host"', sync)

    def test_no_extra_results_table_in_agents_page(self):
        # shared job card is still the only result table; agent jobs hide it and
        # render results in the collector table's 执行结果 column.
        self.assertEqual(self.standalone.count('id="jobResultsTable"'), 1)
        self.assertIn('id="jobResultsTable"', self.standalone)
        self.assertIn("jobResultsWrap", self.render_job)
        self.assertIn("执行结果", self.pane)

    # ---- paged list / search -------------------------------------------

    def test_paged_query_uses_server_filters_and_page_size(self):
        for snippet in (
            'params.set("paged", "1")',
            'params.set("page",',
            'params.set("page_size",',
            'params.set("scope", filters.scope)',
            'params.set("arch", filters.arch)',
            'params.set("state_scope", filters.state_scope)',
            'params.set("q", filters.q)',
            'if (force) params.set("refresh", "1")',
            '"/api/ops-tools/agents?" + params.toString()',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.load_paged)
        # server paging replaces the old 200-row client cap
        self.assertNotIn("slice(0, 200)", self.render_table)
        self.assertNotIn("表格最多显示前 200", self.js)
        self.assertIn("matched_total", self.load_paged)

    def test_search_uses_300ms_debounce_and_resets_page(self):
        self.assertIn('$("agentSearch").addEventListener("input"', self.bind)
        idx = self.bind.index('$("agentSearch").addEventListener("input"')
        snippet = self.bind[idx:idx + 900]
        self.assertIn("state.agentPage = 1", snippet)
        self.assertIn("300", snippet)
        self.assertIn("loadAgentsPaged", snippet)
        self.assertIn("scheduleAgentPreview(300", snippet)

    def test_agent_pager_and_jump_controls(self):
        pager = extract_js_function(self.js, "renderAgentPager")
        for snippet in (
            "agentPageInfo", "agentPrevBtn", "agentNextBtn",
            "agentPageSize", "agentPageJump", "agentPageGo",
            "当前筛选", "本环境共",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, pager)
        self.assertIn('$("agentPrevBtn").addEventListener("click"', self.bind)
        self.assertIn('$("agentNextBtn").addEventListener("click"', self.bind)
        self.assertIn('$("agentPageSize").addEventListener("change"', self.bind)
        self.assertIn('$("agentPageGo").addEventListener("click"', self.bind)
        self.assertIn("jumpAgentPage", self.bind)

    # ---- compact selection ---------------------------------------------

    def test_selection_payload_is_compact_for_all_and_excludes(self):
        for snippet in (
            'selection_mode: state.agentSelectMode === "custom" ? "custom" : "all"',
            'body.agents = vals.map',
            'body.agent_ids = vals.map',
            'body.exclude_agents = vals.map',
            'body.exclude_ids = vals.map',
            'state.agentSelectMode === "exclude"',
            'q: f.q',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.payload)
        # all mode enqueues no agent list; only custom/exclude read maps.
        all_branch = self.payload[self.payload.index("selection_mode:"):]
        self.assertNotIn("state.agents.agents", self.payload)
        self.assertNotIn(".map((a) => a.name)", self.upgrade)
        self.assertNotIn(".map((a) => a.lcuuid)", self.upgrade)
        self.assertIn("const payload = agentSelectionPayload();", self.upgrade)

    def test_all_exclude_custom_modes_are_handled_in_events(self):
        idx = self.bind.index('$("agentTable").addEventListener("change"')
        snippet = self.bind[idx:idx + 1400]
        self.assertIn('state.agentSelectMode === "all"', snippet)
        self.assertIn('state.agentSelectMode = "exclude"', snippet)
        self.assertIn("state.agentExcluded.set(key, pick)", snippet)
        self.assertIn("state.agentExcluded.delete(key)", snippet)
        self.assertIn("state.agentSelected.set(key, pick)", snippet)
        self.assertIn('state.agentSelectMode = "all"', self.bind)
        self.assertIn("state.agentSelectMode = \"custom\"", self.bind)
        self.assertIn("state.agentSelectMode = \"exclude\"", self.payload + self.counts + self.bind)

    def test_selection_bar_counts_and_header_state(self):
        for snippet in (
            "全选当前筛选（", "已选 ", "当前筛选 ", "本环境共 ",
            "已排除 ", "当前筛选内排除 ", "已勾选 ", "不在当前筛选内 ",
            "indeterminate", "chk.checked", "chk.disabled",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.selection_bar)
        self.assertIn("c.selected != null", self.selection_bar)
        self.assertIn("c.selected >= matched", self.selection_bar)

    def test_row_checkbox_state_and_table_notes(self):
        self.assertIn("agentPageRowChecked(a)", self.render_table)
        self.assertIn('data-agent-key="', self.render_table)
        self.assertIn('data-agent-id="', self.render_table)
        self.assertIn('data-agent-name="', self.render_table)
        self.assertIn("全选作用于当前筛选全部", self.render_table)
        self.assertIn("不只本页", self.render_table)
        self.assertIn("当前第 ", self.render_table)
        self.assertIn("agent-cur-image", self.render_table)
        self.assertIn("agent-result", self.render_table)
        self.assertIn("当前筛选没有采集器", self.render_table)

    # ---- server preview UI ---------------------------------------------

    def test_preview_request_uses_filter_selection_and_images(self):
        run_preview = extract_js_function(self.js, "runAgentPreview")
        self.assertIn('"/api/ops-tools/agents/preview"', run_preview)
        self.assertIn("agentSelectionPayload()", run_preview)
        self.assertIn("postJSON", run_preview)
        self.assertIn("state.agentPreviewSeq", run_preview)
        for snippet in ("agentPreviewKey", "state.agentPreviewLoading", "state.agentPreviewError"):
            self.assertIn(snippet, self.counts + run_preview + self.render_plan)
        self.assertIn("agentPlanKey", self.ensure_preview)

    def test_preview_kpis_and_detail_explain_selected_and_effective_counts(self):
        for text in (
            "已选采集器", "将升级（演练）", "会生效（实际）", "跳过", "不会生效",
            "当前筛选 ", "本环境共 ", "缺镜像 ", "缺版本 ", "缺 LCUUID ",
            "当前没有选中采集器", "没有需要升级的采集器", "无法发起升级",
        ):
            with self.subTest(text=text):
                self.assertIn(text, self.render_plan)
        for text in (
            "已选 ", "→ ", "将升级", "会生效", "演练模式", "实际模式",
            "不真实下发 upgrade", "将真实下发 upgrade",
        ):
            with self.subTest(detail=text):
                self.assertIn(text, self.render_plan)
        self.assertIn("c.will_upgrade <= 0", self.render_plan)
        self.assertIn("btn.disabled = !canRun", self.render_plan)
        self.assertIn('dry ? "将升级（演练）" : "会生效（实际）"', self.render_plan)
        self.assertIn("开始批量升级（", self.render_plan)

    def test_preview_loading_error_gate_and_dry_toggle(self):
        sched = extract_js_function(self.js, "scheduleAgentPreview")
        self.assertIn("state.agentPreviewLoading = true", sched)
        self.assertIn("renderAgentPlan()", sched)
        self.assertIn("runAgentPreview", sched)
        self.assertIn('$("agentDry").addEventListener("change", renderAgentPlan)', self.bind)
        self.assertIn("agentPreviewError", self.ensure_preview)
        self.assertIn("升级计划计算失败", self.upgrade)
        self.assertIn("c.will_upgrade <= 0", self.upgrade)

    def test_confirm_modal_lists_selected_effective_skip_and_reason_counts(self):
        for snippet in (
            "处理对象：", "全部匹配采集器", "已排除 ", "已勾选 ",
            "已选 ", "当前筛选 ", "本环境共 ",
            "将升级 ", "会生效 ", "跳过 ", "不会生效 ",
            "缺镜像 ", "缺版本 ", "缺 LCUUID ",
            "演练模式：仅记录结果，不会真实下发 upgrade",
            "实际模式：将真实下发 ", "升级请求",
            "ensureAgentPreviewForUpgrade",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.upgrade)
        # modal is built from server preview counts, not just client targets
        self.assertIn("c.matched", self.upgrade)
        self.assertIn("c.will_upgrade", self.upgrade)
        self.assertIn("c.will_fail", self.upgrade)
        self.assertIn("c.skip", self.upgrade)

    def test_upgrade_payload_sends_selection_mode_and_dry_run(self):
        for snippet in (
            "const payload = agentSelectionPayload();",
            "payload.dry_run = dry;",
            "payload.delay_seconds =",
            '"/api/ops-tools/agents/upgrade"',
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.upgrade)
        # no old full-selection array construction in upgrade handler
        self.assertNotIn("selected.map", self.upgrade)

    # ---- results chunking / job card -----------------------------------

    def test_agent_job_hides_top_results_table_and_points_to_list(self):
        for snippet in (
            "jobResultsWrap",
            "jobResultsTable",
            "jobMore",
            "results_total",
            "results_available",
            "results_keep",
            "results_trimmed",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.render_job)
        self.assertNotIn("仅显示前 400 条", self.js)
        self.assertNotIn("最多保留 2000 条逐条结果", self.js)

    def test_job_tracking_uses_light_summary_and_offset_chunks(self):
        for snippet in (
            "light=1",
            "syncAgentJobResults",
            "applyAgentJob",
            "results_offset=",
            "results_limit=2000",
            "results_available",
            "results_keep",
            "results_trimmed",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.track_job + self.sync_results + self.refresh_job)
        self.assertIn('"&results_offset=" + offset', self.sync_results)
        self.assertIn('"&results_limit=2000"', self.sync_results)
        self.assertIn("state.agentJobResults", self.sync_results)
        self.assertIn("state.agentResults", self.sync_results)
        self.assertIn("renderAgentTable", self.sync_results)

    def test_refresh_hydrates_latest_job_without_stale_card(self):
        for snippet in (
            "/api/ops-tools/jobs?env=",
            "light=1",
            "created_at",
            "syncAgentJobResults",
            "resetAgentResults",
            "loadAgentsData(true)",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.refresh_job)
        # completed latest job is applied inline only (no renderJob / stale card)
        self.assertNotIn("renderJob(job)", self.refresh_job)
        self.assertIn("agentJobResultsId", self.sync_results)
        self.assertIn("agentJobResultsId", self.js)

    def test_result_mapping_and_cell_markup(self):
        for snippet in (
            "matchAgentResultMap", "byId", "byName", "agentKey",
            "agent-result", "ot-badge", "ot-down", "is-bad",
            "target_revision", "target_image", "未上报",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, self.render_table + self.sync_results + self.js)
        cell = extract_js_function(self.js, "agentResultCell")
        self.assertIn("agent-result-none", cell)
        self.assertIn("成功", cell)
        self.assertIn("跳过", cell)
        self.assertIn("失败", cell)

    def test_stale_agent_job_guard_and_card_sync(self):
        stale = extract_js_function(self.js, "agentJobIsStale")
        apply = extract_js_function(self.js, "applyAgentJob")
        self.assertIn("cur.status !== \"running\" && job.status === \"running\"", stale)
        self.assertIn("Number(job.finished_at) < Number(cur.finished_at)", stale)
        # every place that may receive a stale list/snapshot must ignore running after done
        self.assertIn("agentJobIsStale(job)", self.track_job)
        self.assertIn("agentJobIsStale(j)", self.track_job)
        self.assertIn("agentJobIsStale(job)", apply)
        self.assertIn("agentJobIsStale(job)", self.refresh_job)
        resume = extract_js_function(self.js, "resumeRunningJob")
        self.assertIn("agentJobIsStale(running)", resume)
        # a terminal job applied from refresh/hydration syncs the visible job card
        self.assertIn("state.jobCurrent = Object.assign({}, state.jobCurrent, job)", apply)
        self.assertIn("renderJob(state.jobCurrent)", apply)

    def test_result_source_note_uses_server_counts(self):
        note = extract_js_function(self.js, "renderAgentResultNote")
        for snippet in (
            "已加载 ", "已产生 ", "上限 ", "results_available",
            "results_total", "results_keep", "results_trimmed",
            "正在分块加载执行结果", "结果加载失败",
        ):
            with self.subTest(snippet=snippet):
                self.assertIn(snippet, note)

    # ---- environment / install compatibility -----------------------------

    def test_env_change_resets_agent_state(self):
        idx = self.bind.index('$("envSel").addEventListener("change"')
        snippet = self.bind[idx:idx + 2400]
        for call in ("resetAgentResults();", "resetAgentPlan();", "resetAgentSelection();"):
            with self.subTest(call=call):
                self.assertIn(call, snippet)
        self.assertIn("state.agentSeq++", snippet)
        self.assertIn("state.agentJobSeq++", snippet)
        self.assertIn("delete sel.dataset.agentImageInit", snippet)

    def test_install_page_safe_load_agents_branch(self):
        self.assertIn("function agentHasDom()", self.js)
        self.assertIn('$("agentTable")', self.js)
        self.assertIn("独立安装页没有采集器列表 DOM", self.load_data)
        self.assertIn("paged=1", self.load_data)
        self.assertIn("groups", self.js)
        self.assertIn("renderInstallControls", self.js)
        # standalone agents page has no install pane; legacy page has both
        self.assertNotIn('id="pane-install"', self.standalone)
        self.assertIn('id="pane-install"', self.legacy)

    def test_css_has_agent_pager_and_plan_styles(self):
        for selector in (
            ".agent-plan", ".agent-preview-detail", ".agent-pager",
            ".agent-page-size", ".agent-page-jump", ".agent-toolbar",
            ".agent-result", ".agent-cur-image",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, self.css)

    def test_dynamic_strings_are_escaped_in_new_markup(self):
        for fn in (self.render_table, self.render_plan):
            self.assertIn("esc(", fn)
        self.assertIn("esc(curImageText)", self.render_table)
        self.assertIn("esc(key)", self.render_table)
        self.assertIn("esc(targetTitle)", self.render_table)

    def test_docs_mention_scale_and_preview(self):
        help_html = read_static("help-content.html")
        for text in ("服务端分页", "全选当前筛选", "升级前", "将升级", "会生效",
                     "缺 LCUUID", "20000"):
            with self.subTest(text=text):
                self.assertIn(text, help_html)
        self.assertIn("采集器批量升级", read_static("index.html"))
        self.assertIn("采集器批量升级", read_static("landing.html"))

    def test_existing_agents_controls_are_preserved(self):
        for ident in ("agentScope", "agentArch", "agentStateScope", "agentDry",
                      "agentDelay", "agentSelectAll", "agentSelectClear",
                      "agentSelectDefault", "agentSearch"):
            with self.subTest(id=ident):
                self.assertIn('id="%s"' % ident, self.pane)
        for text in ("仅演练（不 upgrade）", "每个采集器间隔(秒)", "当前镜像", "执行结果"):
            with self.subTest(text=text):
                self.assertIn(text, self.pane)


if __name__ == "__main__":
    unittest.main(verbosity=2)
