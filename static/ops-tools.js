(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]
  ));
  const enc = encodeURIComponent;
  const PAGE_TOOL = window.OPS_PAGE_TOOL || "";
  const TOOL_IDS = ["npb", "cloud", "agents", "install", "storage", "key"];
  const state = {
    envs: [], envId: "", envName: "", tab: "npb",
    agents: null, agentSeq: 0,
    agentFilters: { scope: "host", arch: "", state_scope: "running", q: "" },
    agentPage: 1, agentPageSize: 100, agentPages: 1,
    agentMatched: 0, agentTotal: 0, agentLoading: false, agentListError: "",
    agentSelectMode: "all", agentSelected: new Map(), agentExcluded: new Map(),
    agentSearch: "", agentSearchTimer: null,
    agentPreview: null, agentPreviewKey: "", agentPreviewLoadingKey: "",
    agentPreviewSeq: 0, agentPreviewLoading: false, agentPreviewError: "",
    agentPreviewTimer: null, agentPlanEpoch: 0,
    agentJob: null, agentJobSeq: 0,
    agentJobResults: [], agentResults: { byId: {}, byName: {} },
    agentJobResultsId: "", agentJobResultsLoading: false, agentJobResultsError: "",
    agentJobResultsPromise: null,
    ck: null, ckSeq: 0, ckPartition: null, ckPartitionSeq: 0, ckTab: "",
    ckDb: "", ckSearch: "", ckNodeColors: {}, ckNodeNames: {},
    ckSlow: null, ckSlowSeq: 0, ckSlowLoading: false,
    ckSlowRange: 1440, ckSlowThreshold: 1000, ckSlowLoadedKey: "", ckSlowSearch: "",
    capMode: "", capServer: null, capServerSeq: 0, capServerRange: 60, capServerLoading: false,
    capMysql: null, capMysqlSeq: 0, capMysqlLoading: false,
    capMysqlSearch: "", capMysqlDb: "", capMysqlSort: "total",
    mysqlTab: "overview",
    capMysqlSlow: null, capMysqlSlowSeq: 0, capMysqlSlowLoading: false,
    capMysqlSlowThreshold: 1000, capMysqlSlowLoadedKey: "", capMysqlSlowSearch: "",
    capSort: {},
    capQueueFilters: {
      ingesterQueues: { host: new Set(), module: new Set() },
      serverQueues: { host: new Set(), module: new Set() },
    },
    capFilterPop: null,
    installPkgs: null, installPkgSeq: 0, installPkgBusy: false, installPkgError: "",
    installUploading: false, installStarting: false, installPortTouched: false,
    installBuild: "", installTargets: [], installResults: {}, installEditing: null,
    installJob: null, installJobSeq: 0, installScript: "",
    installPkgModalOpen: false,
    installTab: "", nodeGroups: [], nodeGroupId: "", nodeNodes: [],
    nodeEditing: null, nodeEditMsg: "", nodeEditIdx: null, nodeEditDraft: null, nodeSaving: false,
    installNodeGroupId: "", installLogs: [], installLogSeq: -1,
    installLogAutoScroll: true, installJobRecordId: "",
    installReports: [], installReportId: "", installReport: null,
    installReportSeq: 0,
    jobCurrent: null, jobSeq: 0, jobDone: null,
  };

  function setMsg(id, text, kind) {
    const el = $(id);
    if (!el) return;
    el.textContent = text || "";
    el.className = "ot-msg" + (kind ? " " + kind : "");
  }
  function fmtInt(v) {
    const n = Number(v);
    if (!isFinite(n)) return "—";
    return Math.round(n).toLocaleString("en-US");
  }
  function fmtBytes(v) {
    let n = Number(v);
    if (!isFinite(n) || n < 0) return "—";
    const units = ["B", "KB", "MB", "GB", "TB", "PB"];
    let i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    return (i === 0 ? String(Math.round(n)) : n.toFixed(n >= 100 ? 1 : 2)) + " " + units[i];
  }
  function fmtTime(ms) {
    const n = Number(ms);
    if (!isFinite(n) || n <= 0) return "—";
    const d = new Date(n);
    const p = (x) => String(x).padStart(2, "0");
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " +
      p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
  }

  async function api(url, opts) {
    const r = await fetch(url, Object.assign({ cache: "no-store" }, opts || {}));
    let j = null;
    try { j = await r.json(); } catch (e) {}
    if (r.status === 401) {
      location.href = "/?login=1";
      throw new Error("登录已失效");
    }
    if (!r.ok) throw new Error((j && (j.error || j.message)) || ("HTTP " + r.status));
    if (j && j.error) throw new Error(j.error);
    return j;
  }
  function postJSON(url, body) {
    return api(url, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
  }
  function decodeFileText(buf) {
    const bytes = new Uint8Array(buf || new ArrayBuffer(0));
    if (typeof TextDecoder !== "undefined") {
      if (bytes.length >= 2) {
        if (bytes[0] === 0xff && bytes[1] === 0xfe) {
          try { return new TextDecoder("utf-16le").decode(buf); } catch (e) {}
        }
        if (bytes[0] === 0xfe && bytes[1] === 0xff) {
          try { return new TextDecoder("utf-16be").decode(buf); } catch (e) {}
        }
      }
      try { return new TextDecoder("utf-8", { fatal: true }).decode(buf); } catch (e) {}
      // 中文 Windows 上 Excel 默认另存 CSV 可能是 GBK / ANSI；UTF-8 解码失败时回退 GBK。
      try { return new TextDecoder("gbk").decode(buf); } catch (e) {}
      return new TextDecoder("utf-8").decode(buf);
    }
    let raw = "";
    for (let i = 0; i < bytes.length; i++) raw += String.fromCharCode(bytes[i]);
    return raw;
  }
  function readFileText(file) {
    return new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => {
        try { resolve(decodeFileText(fr.result)); }
        catch (e) { reject(new Error("读取文件失败")); }
      };
      fr.onerror = () => reject(new Error("读取文件失败"));
      fr.readAsArrayBuffer(file);
    });
  }
  function readFileBase64(file) {
    return new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => {
        const bytes = new Uint8Array(fr.result || new ArrayBuffer(0));
        let bin = "";
        for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
        resolve(btoa(bin));
      };
      fr.onerror = () => reject(new Error("读取文件失败"));
      fr.readAsArrayBuffer(file);
    });
  }
  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise((resolve, reject) => {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy") ? resolve() : reject(new Error("复制失败"));
      } catch (e) {
        reject(e);
      }
      document.body.removeChild(ta);
    });
  }
  function downloadText(filename, text, mime) {
    const blob = new Blob([text], { type: mime || "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function syncUploadDisplay(input) {
    if (!input || !input.closest) return;
    const wrap = input.closest(".ot-upload");
    if (!wrap) return;
    const name = wrap.querySelector("[data-upload-name]");
    const action = wrap.querySelector(".ot-upload-action");
    const file = input.files && input.files[0];
    const empty = wrap.dataset.uploadEmpty || "未选择文件";
    if (name) name.textContent = file ? file.name : empty;
    if (action) action.textContent = file ? "更换文件" : "选择文件";
    wrap.classList.toggle("has-file", !!file);
    wrap.title = file ? file.name + "（" + fmtBytes(file.size) + "）" : empty;
  }
  function initUploads() {
    document.querySelectorAll(".ot-upload").forEach((wrap) => {
      const input = wrap.querySelector('input[type="file"]');
      if (!input) return;
      if (!input.dataset.uploadBound) {
        input.dataset.uploadBound = "1";
        input.addEventListener("change", () => syncUploadDisplay(input));
      }
      syncUploadDisplay(input);
    });
  }
  function loading(on, text) {
    $("otToast").hidden = !on;
    if (text) $("otToastText").textContent = text;
  }

  // ---------------- modal ----------------
  let modalResolve = null;
  function modalAsk(opts) {
    return new Promise((resolve) => {
      modalResolve = resolve;
      $("otModalTitle").textContent = (opts && opts.title) || "提示";
      $("otModalBody").textContent = (opts && opts.body) || "";
      $("otModalOk").textContent = (opts && opts.okLabel) || "确定";
      $("otModalCancel").hidden = !!(opts && opts.notice);
      $("otModal").hidden = false;
      setTimeout(() => $("otModalOk").focus(), 30);
    });
  }
  function modalClose(val) {
    if (!modalResolve) return;
    const r = modalResolve;
    modalResolve = null;
    $("otModal").hidden = true;
    r(val);
  }
  function confirmAction(title, body, okLabel) {
    return modalAsk({ title, body, okLabel: okLabel || "确定" });
  }
  function notice(title, body) {
    return modalAsk({ title, body, notice: true, okLabel: "知道了" });
  }

  // ---------------- jobs ----------------
  const JOB_KINDS = {
    npb_import: "分发策略导入", cloud_import: "云资源录入",
    agent_upgrade: "采集器升级", agent_install: "采集器安装",
  };
  const JOB_STATES = {
    running: "执行中", done: "已完成", error: "失败", interrupted: "已中断",
  };
  function isAgentJob(job) {
    return !!(job && job.kind === "agent_upgrade");
  }
  function isInstallJob(job) {
    return !!(job && job.kind === "agent_install");
  }
  function renderJob(job) {
    const card = $("jobCard");
    if (!card) return;
    if (!job) { card.hidden = true; return; }
    card.hidden = false;
    card.className = "ot-job " + (job.status || "running");
    $("jobTitle").textContent = job.title || "批处理任务";
    $("jobStatus").textContent = JOB_STATES[job.status] || job.status || "";
    const meta = [
      job.env_name || "当前环境",
      JOB_KINDS[job.kind] || job.kind || "任务",
      job.dry_run ? "演练（不写入）" : "实际执行",
      "开始 " + fmtTime(job.created_at),
    ];
    if (job.finished_at) meta.push("结束 " + fmtTime(job.finished_at));
    $("jobMeta").textContent = meta.join(" · ");
    const total = Number(job.total || 0);
    const done = Number(job.done || 0);
    const pct = job.status === "running"
      ? (total ? Math.min(100, Math.round(done / total * 100)) : 10)
      : 100;
    $("jobBar").style.width = pct + "%";
    const counts = "进度 " + done + " / " + total +
      " · 成功 " + (job.success || 0) +
      " · 跳过 " + (job.skipped || 0) +
      " · 失败 " + (job.failed || 0);
    $("jobCounts").textContent = counts + (job.message ? " · " + job.message : "");
    $("jobError").textContent = job.error ? "错误：" + job.error : "";
    const results = job.results || [];
    const body = $("jobResultsTable").querySelector("tbody");
    if (isAgentJob(job)) {
      // 采集器升级的结果直接回填到采集器列表的「执行结果」列，任务卡不再单独渲染结果表。
      $("jobResultsWrap").hidden = true;
      body.innerHTML = "";
      const produced = Number(job.results_total != null ? job.results_total
        : (job.done != null ? job.done : 0));
      const available = Number(job.results_available != null ? job.results_available : produced);
      const keep = job.results_keep != null && job.results_keep !== "" ? Number(job.results_keep) : null;
      const trimmed = !!job.results_trimmed || (available === 0 && produced > 0);
      if (job.status === "running") {
        $("jobMore").textContent = "执行结果会显示在「采集器批量升级」页签的采集器列表「执行结果」列，并随任务进度分块加载；任务卡只显示进度。";
      } else if (produced > 0) {
        let extra = "";
        if (trimmed) {
          extra = "（该任务逐条结果已清理，本次共 " + fmtInt(produced) + " 条）";
        } else if (keep != null) {
          extra = "（任务记录最多保留 " + fmtInt(keep) + " 条逐条结果，本次共 " + fmtInt(produced) + " 条）";
        } else {
          extra = "（本次共 " + fmtInt(produced) + " 条）";
        }
        $("jobMore").textContent = "执行结果见「采集器批量升级」页签的采集器列表「执行结果」列" + extra + "。";
      } else {
        $("jobMore").textContent = "本次任务没有逐条结果；可在「采集器批量升级」页签的采集器列表查看采集器当前状态。";
      }
    } else if (!results.length) {
      $("jobResultsWrap").hidden = true;
      $("jobMore").textContent = job.status === "running" ? "任务执行中，结果会逐条显示。" : "";
    } else {
      $("jobResultsWrap").hidden = false;
      const shown = results.slice(0, 400);
      body.innerHTML = shown.map((r) => {
        const st = r.status === "ok" ? "ok" : (r.status === "skip" ? "skip" : "fail");
        const stTxt = st === "ok" ? "成功" : (st === "skip" ? "跳过" : "失败");
        return "<tr>" +
          "<td class=\"name\">" + esc(r.object || "") + "</td>" +
          "<td>" + esc(r.action || "—") + "</td>" +
          "<td class=" + (st === "fail" ? '"ot-down"' : (st === "ok" ? '"ot-up"' : '"ot-unknown"')) + ">" +
            '<span class="ot-badge"><i class="ot-dot"></i>' + stTxt + "</span></td>" +
          "<td class=\"wrap\">" + esc(r.message || "") + "</td>" +
          "</tr>";
      }).join("");
      $("jobMore").textContent = (job.results_total && job.results_total > shown.length)
        ? "仅显示前 " + shown.length + " 条，共 " + job.results_total + " 条。"
        : "";
    }
  }
  async function trackJob(job) {
    if (!job) return;
    // 列表快照可能滞后：同一任务已在本地完成时，不要用旧的 running 状态覆盖卡片。
    if (isAgentJob(job) && agentJobIsStale(job)) return;
    state.jobCurrent = job;
    renderJob(job);
    if (isAgentJob(job)) {
      applyAgentJob(job);
      await syncAgentJobResults(job);
    }
    if (isInstallJob(job)) applyInstallJob(job);
    const seq = ++state.jobSeq;
    let doneHandled = false;
    async function finish(j) {
      if (doneHandled) return;
      doneHandled = true;
      const cb = state.jobDone;
      state.jobDone = null;
      if (cb) {
        try { await cb(j); } catch (e) {}
        return;
      }
      if (isAgentJob(j) && j && String(j.env || "") === String(state.envId || "") && state.tab === "agents") {
        try { await loadAgentsData(true); } catch (e) {}
      }
    }
    async function tick() {
      if (seq !== state.jobSeq) return;
      try {
        const r = await api("/api/ops-tools/jobs?id=" + enc(job.id) +
          (isAgentJob(job) ? "&light=1" : ""));
        if (seq !== state.jobSeq) return;
        const j = r.job;
        if (isAgentJob(j) && j.env && String(j.env) !== String(state.envId || "")) return;
        if (isInstallJob(j) && j.env && state.envId && String(j.env) !== String(state.envId)) return;
        if (isAgentJob(j) && agentJobIsStale(j)) return;
        state.jobCurrent = j;
        renderJob(j);
        if (isAgentJob(j)) {
          applyAgentJob(j);
          await syncAgentJobResults(j);
        }
        if (isInstallJob(j)) applyInstallJob(j);
        if (j.status === "running") {
          setTimeout(tick, 1000);
        } else {
          await finish(j);
        }
      } catch (e) {
        if (seq === state.jobSeq) setTimeout(tick, 2000);
      }
    }
    if (job.status === "running") {
      setTimeout(tick, 1000);
    } else {
      await finish(job);
    }
  }

  // ---------------- tabs / environment ----------------
  function bindTabs() {
    document.querySelectorAll("#otTabs .ot-tab").forEach((b) => {
      b.addEventListener("click", () => selectTab(b.dataset.tab));
    });
  }
  function selectTab(name) {
    if (PAGE_TOOL) {
      name = TOOL_IDS.includes(PAGE_TOOL) ? PAGE_TOOL : "npb";
    } else if (name === "install") {
      // 采集器安装已独立成页；旧聚合页的 #install 书签（含 hash）跳到独立页面。
      location.href = "/ops-install.html";
      return;
    } else if (name === "storage") {
      // 旧聚合页的 #storage 入口跳到独立的平台容量分析页
      location.href = "/ops-storage.html";
      return;
    } else if (!TOOL_IDS.includes(name)) {
      name = "npb";
    }
    if (PAGE_TOOL === "install") {
      // 采集器安装页内部有 节点 / 安装 / 报告 / 脚本 四个标签页，由 selectInstallTab 控制；
      // 这里只标记外层页签并触发 loadInstall，不能按 data-pane 隐藏安装页内部 pane。
      state.tab = "install";
      loadTab("install");
      return;
    }
    const prev = state.tab;
    state.tab = name;
    document.querySelectorAll("#otTabs .ot-tab").forEach((b) => {
      const on = b.dataset.tab === name;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    document.querySelectorAll(".ot-pane").forEach((p) => {
      p.hidden = p.dataset.pane !== name;
    });
    if (!PAGE_TOOL) {
      try { history.replaceState(null, "", "#" + name); } catch (e) {}
    }
    if (prev === "key" && name !== "key") {
      clearKeyResult();
      setMsg("keyMsg", "");
    }
    loadTab(name);
  }
  function loadTab(name) {
    if (name === "npb") loadNpb();
    else if (name === "agents") loadAgentsTab();
    else if (name === "install") {
      // 仅独立安装页允许加载 install；旧聚合页已无 install DOM（见 selectTab 重定向）。
      if (PAGE_TOOL === "install") loadInstall();
    }
    else if (name === "storage") loadCapActive();
    else if (name === "key") loadKeyInfo();
  }
  function syncNpbLinks() {
    const link = $("npbExportLink");
    const xlsxLink = $("npbExportXlsxLink");
    const tplXlsxLink = $("npbTemplateXlsxLink");
    if (!link && !xlsxLink && !tplXlsxLink) return;
    if (!state.envId) {
      if (link) {
        link.href = "#";
        link.setAttribute("aria-disabled", "true");
      }
      if (xlsxLink) {
        xlsxLink.href = "#";
        xlsxLink.setAttribute("aria-disabled", "true");
      }
      if (tplXlsxLink) tplXlsxLink.href = "/api/ops-tools/npb/template?format=xlsx";
      return;
    } else {
      if (link) {
        link.href = "/api/ops-tools/npb/export?env=" + enc(state.envId);
        link.removeAttribute("aria-disabled");
      }
      if (xlsxLink) {
        xlsxLink.href = "/api/ops-tools/npb/export?env=" + enc(state.envId) + "&format=xlsx";
        xlsxLink.removeAttribute("aria-disabled");
      }
      if (tplXlsxLink) {
        tplXlsxLink.href = "/api/ops-tools/npb/template?format=xlsx&env=" + enc(state.envId);
        tplXlsxLink.removeAttribute("aria-disabled");
      }
    }
  }
  async function loadEnvs() {
    const j = await api("/api/envs");
    state.envs = j.envs || [];
    const sel = $("envSel");
    const params = new URLSearchParams(location.search);
    let wanted = params.get("env") || "";
    try { wanted = wanted || localStorage.getItem("df_env_id") || ""; } catch (e) {}
    if (!state.envs.some((e) => String(e.id) === String(wanted))) wanted = "";
    if (!wanted) {
      if (state.envs.some((e) => String(e.id) === String(j.active))) wanted = j.active;
      else if (state.envs[0]) wanted = state.envs[0].id;
    }
    if (!state.envs.length) {
      sel.innerHTML = '<option value="">未配置环境</option>';
      sel.disabled = true;
      state.envId = "";
    } else {
      sel.disabled = false;
      sel.innerHTML = state.envs.map((e) => (
        '<option value="' + esc(e.id) + '">' + esc(e.name || e.id) + "</option>"
      )).join("");
      state.envId = String(wanted);
      const _env = state.envs.find((e) => String(e.id) === state.envId);
      state.envName = (_env && (_env.name || _env.id)) || state.envId;
      sel.value = state.envId;
    }
    syncNpbLinks();
    syncCapLinks();
  }
  function pageJobKinds() {
    // 旧聚合页只剩 npb / cloud / agents / key 四个页签；agent_install 结果只在独立安装页恢复，
    // 避免旧页恢复出没有对应 DOM 的安装任务卡。
    if (!PAGE_TOOL) return ["npb_import", "cloud_import", "agent_upgrade"];
    if (PAGE_TOOL === "install") return [];
    const kinds = {
      npb: ["npb_import"],
      cloud: ["cloud_import"],
      agents: ["agent_upgrade"],
      // 安装页运行中任务由 refreshInstallJob 恢复，避免与 resumeRunningJob 重复跟踪。
      install: [],
      storage: [],
      key: [],
    };
    return kinds[PAGE_TOOL] || [];
  }
  async function resumeRunningJob() {
    if (!state.envId) return;
    const allowed = pageJobKinds();
    if (allowed && !allowed.length) return;
    try {
      const d = await api("/api/ops-tools/jobs?env=" + enc(state.envId) + "&limit=40&light=1");
      const runningList = (d.jobs || []).filter((x) => x.status === "running");
      runningList.sort((a, b) => Number(b.created_at || 0) - Number(a.created_at || 0));
      const running = allowed
        ? runningList.find((x) => allowed.includes(x.kind))
        : runningList[0];
      if (running && !(isAgentJob(running) && agentJobIsStale(running)) &&
          (!state.jobCurrent || state.jobCurrent.status !== "running" ||
          state.jobCurrent.env !== state.envId)) {
        state.jobDone = null;
        await trackJob(running);
      }
    } catch (e) {}
  }

  // ---------------- NPB ----------------
  async function loadNpb() {
    syncNpbLinks();
    if (!state.envId) {
      $("npbPolicyCount").textContent = "请先配置 DeepFlow 环境";
      return;
    }
    try {
      const d = await api("/api/npb-policies?env=" + enc(state.envId));
      const count = (d.policies || []).length;
      $("npbPolicyCount").textContent = "当前环境共有 " + count + " 个分发策略" +
        (d.tunnel_error ? "（" + d.tunnel_error + "）" : "");
    } catch (e) {
      $("npbPolicyCount").textContent = "策略数量读取失败：" + e.message;
    }
  }
  function npbFileExt(name) {
    const n = String(name || "").toLowerCase();
    const i = n.lastIndexOf(".");
    return i >= 0 ? n.slice(i) : "";
  }
  function npbUnsupportedExcelMsg() {
    return "不支持 .xls / .xlsm 文件，请在 Excel 中另存为 .xlsx 后再上传。";
  }
  function npbImport() {
    const btn = $("npbImportBtn");
    (async () => {
      const file = $("npbFile").files && $("npbFile").files[0];
      if (!file) {
        setMsg("npbMsg", "请选择 CSV 或 Excel（.xlsx）文件。", "err");
        return;
      }
      const ext = npbFileExt(file.name);
      if (ext === ".xls" || ext === ".xlsm") {
        setMsg("npbMsg", npbUnsupportedExcelMsg(), "err");
        return;
      }
      const isXlsx = ext === ".xlsx";
      let text = "";
      let b64 = "";
      if (isXlsx) {
        if (!file.size) {
          setMsg("npbMsg", "Excel 文件内容为空。", "err");
          return;
        }
        try { b64 = await readFileBase64(file); }
        catch (e) { setMsg("npbMsg", "读取 Excel 文件失败：" + e.message, "err"); return; }
        if (!b64) {
          setMsg("npbMsg", "Excel 文件内容为空。", "err");
          return;
        }
      } else {
        try { text = await readFileText(file); }
        catch (e) { setMsg("npbMsg", e.message, "err"); return; }
        if (!String(text || "").trim()) {
          setMsg("npbMsg", "CSV 文件内容为空。", "err");
          return;
        }
      }
      const dry = $("npbDry").checked;
      const ok = await confirmAction(
        dry ? "演练导入分发策略" : "导入分发策略",
        (dry ? "将只校验文件中的策略名称与资源引用，不创建策略。" : "将创建文件中的分发策略；目标环境已有同名策略会跳过。") +
          "\n\n环境：" + (state.envName || state.envId) +
          "\n文件：" + file.name + "（" + fmtBytes(file.size) + "）" +
          "\n格式：" + (isXlsx ? "Excel（.xlsx，简表 / 基础字段）" : "CSV（完整字段 / 旧四列）") +
          (isXlsx ? "\n说明：Excel 仅基础字段（对端不限制、高级字段用默认值）；需要时请用 CSV。" : ""),
        dry ? "开始演练" : "开始导入");
      if (!ok) return;
      btn.disabled = true;
      setMsg("npbMsg", "");
      try {
        const payload = isXlsx
          ? {
            env: state.envId, data_base64: b64, file_name: file.name,
            dry_run: dry, delay_seconds: 0.2,
          }
          : { env: state.envId, data: text, dry_run: dry, delay_seconds: 0.2 };
        const r = await postJSON("/api/ops-tools/npb/import", payload);
        state.jobDone = () => loadNpb();
        await trackJob(r.job);
      } catch (e) {
        setMsg("npbMsg", e.message, "err");
      } finally {
        btn.disabled = false;
      }
    })();
  }

  // ---------------- cloud resources (CSV only) ----------------
    function updateCloudCsvPreview() {
    const text = ($("cloudCsvText").value || "").trim();
    const file = $("cloudCsvFile").files && $("cloudCsvFile").files[0];
    if (!text && !file) {
      $("cloudCsvPreview").textContent = "尚未解析输入";
      return;
    }
    if (file) {
      $("cloudCsvPreview").textContent = "将使用文件：" + file.name;
      return;
    }
    const lines = text ? text.split(/\r?\n/).filter((x) => x.trim()).length : 0;
    $("cloudCsvPreview").textContent = lines > 0
      ? ("已输入 " + lines + " 行（含表头）")
      : "尚未解析输入";
  }
  function cloudCsvImport() {
    const btn = $("cloudCsvRunBtn");
    (async () => {
      if (!state.envId) {
        setMsg("cloudCsvMsg", "请先配置 DeepFlow 环境", "err");
        return;
      }
      let text = $("cloudCsvText").value || "";
      const file = $("cloudCsvFile").files && $("cloudCsvFile").files[0];
      if (file) {
        try { text = await readFileText(file); }
        catch (e) { setMsg("cloudCsvMsg", e.message, "err"); return; }
      }
      if (!String(text || "").trim()) {
        setMsg("cloudCsvMsg", "请选择 CSV 文件，或粘贴 CSV 内容。", "err");
        return;
      }
      const dry = $("cloudCsvDry").checked;
      const ok = await confirmAction(
        dry ? "演练 CSV 云资源录入" : "确认 CSV 云资源录入",
        (dry ? "将只校验 CSV 与现有资源，不创建任何资源。" :
          "将按 CSV 创建缺失的区域 / 可用区 / VPC / 子网 / 云主机 / 网口，并复用已存在的资源。云平台必须已存在。") +
          "\n\n环境：" + (state.envName || state.envId) +
          "\n内容长度：" + text.length + " 字符" +
          "\n模式：" + (dry ? "仅演练（不写入）" : "实际创建"),
        dry ? "开始演练" : "开始导入");
      if (!ok) return;
      btn.disabled = true;
      setMsg("cloudCsvMsg", "");
      try {
        const r = await postJSON("/api/ops-tools/cloud/import-csv", {
          env: state.envId, data: text, dry_run: dry, delay_seconds: 0.1,
        });
        await trackJob(r.job);
      } catch (e) {
        setMsg("cloudCsvMsg", e.message, "err");
      } finally {
        btn.disabled = false;
        updateCloudCsvPreview();
      }
    })();
  }

  // ---------------- agents ----------------
  const AGENT_IMAGE_SELECTS = {
    host: { x86_64: "agentImageX86", aarch64: "agentImageArm" },
    container: { x86_64: "agentImageK8sX86", aarch64: "agentImageK8sArm" },
  };
  const AGENT_IMAGE_IDS = ["agentImageX86", "agentImageArm", "agentImageK8sX86", "agentImageK8sArm"];
  const AGENT_SCOPE_LABELS = {
    host: "非容器（TYPE ≤ 6）",
    container: "容器（TYPE 7 / 8）",
    all: "全部类型",
  };
  function agentInScope(a, scope) {
    const typ = Number(a.type || 0);
    if (scope === "host") return typ <= 6;
    if (scope === "container") return typ === 7 || typ === 8;
    return true;
  }
  function agentImageKind(a) {
    const k = a && a.image_kind;
    if (k === "container" || k === "host") return k;
    const typ = Number((a && a.type) || 0);
    return typ === 7 || typ === 8 ? "container" : "host";
  }
  function imageKind(img) {
    const k = img && img.kind;
    if (k === "container" || k === "host") return k;
    return img && img.k8s_image ? "container" : "host";
  }
  function agentKey(a) {
    return a.lcuuid ? "id:" + a.lcuuid : "name:" + a.name;
  }
  function agentCurrentImage(a) {
    if (agentImageKind(a) !== "container") return "";
    return a.current_k8s_image || a.current_image || "";
  }
  function agentMatches(a, scope, arch, stScope, q) {
    if (!agentInScope(a, scope)) return false;
    if (arch && a.arch !== arch) return false;
    if (stScope === "running" && a.state !== 1) return false;
    if (!q) return true;
    const hay = [
      a.name || "", a.group || "", a.cluster || "",
      a.current_k8s_image || a.current_image || "",
    ].join(" ").toLowerCase();
    return String(q).toLowerCase().split(/\s+/).filter(Boolean)
      .every((t) => hay.indexOf(t) >= 0);
  }
  function agentPick(a) {
    return {
      id: String((a && a.lcuuid) || ""),
      name: String((a && a.name) || ""),
    };
  }
  function agentHasDom() {
    return !!($("agentTable") && $("agentKpis") && $("agentPreview"));
  }
  function readAgentFilters() {
    const scopeEl = $("agentScope");
    const archEl = $("agentArch");
    const stEl = $("agentStateScope");
    const qEl = $("agentSearch");
    return {
      scope: scopeEl ? (scopeEl.value || "host") : (state.agentFilters.scope || "host"),
      arch: archEl ? (archEl.value || "") : (state.agentFilters.arch || ""),
      state_scope: stEl ? (stEl.value || "running") : (state.agentFilters.state_scope || "running"),
      q: String((qEl ? qEl.value : state.agentSearch) || "").trim(),
    };
  }
  function agentImagesPayload(scope) {
    const out = { host: {}, container: {} };
    if (scope !== "container") {
      const hx = $("agentImageX86") ? $("agentImageX86").value : "";
      const ha = $("agentImageArm") ? $("agentImageArm").value : "";
      if (hx) out.host.x86_64 = hx;
      if (ha) out.host.aarch64 = ha;
    }
    if (scope !== "host") {
      const kx = $("agentImageK8sX86") ? $("agentImageK8sX86").value : "";
      const ka = $("agentImageK8sArm") ? $("agentImageK8sArm").value : "";
      if (kx) out.container.x86_64 = kx;
      if (ka) out.container.aarch64 = ka;
    }
    return out;
  }
  function agentSelectionPayload() {
    const f = readAgentFilters();
    const body = {
      env: state.envId,
      scope: f.scope,
      arch: f.arch,
      state_scope: f.state_scope,
      q: f.q,
      selection_mode: state.agentSelectMode === "custom" ? "custom" : "all",
      images: agentImagesPayload(f.scope),
    };
    if (state.agentSelectMode === "custom") {
      const vals = Array.from(state.agentSelected.values());
      body.agents = vals.map((v) => v.name).filter(Boolean);
      body.agent_ids = vals.map((v) => v.id).filter(Boolean);
    } else if (state.agentSelectMode === "exclude") {
      const vals = Array.from(state.agentExcluded.values());
      body.exclude_agents = vals.map((v) => v.name).filter(Boolean);
      body.exclude_ids = vals.map((v) => v.id).filter(Boolean);
    }
    return body;
  }
  function agentPlanKey() {
    const f = readAgentFilters();
    const imgs = agentImagesPayload(f.scope);
    let sel = "a";
    if (state.agentSelectMode === "custom") {
      sel = "c:" + Array.from(state.agentSelected.keys()).join(",");
    } else if (state.agentSelectMode === "exclude") {
      sel = "e:" + Array.from(state.agentExcluded.keys()).join(",");
    }
    return [
      state.envId || "", String(state.agentPlanEpoch || 0), f.scope, f.arch, f.state_scope, f.q,
      state.agentSelectMode, sel,
      imgs.host.x86_64 || "", imgs.host.aarch64 || "",
      imgs.container.x86_64 || "", imgs.container.aarch64 || "",
    ].join("|");
  }
  function agentPageRowChecked(a) {
    const key = agentKey(a);
    if (state.agentSelectMode === "all") return true;
    if (state.agentSelectMode === "exclude") return !state.agentExcluded.has(key);
    return state.agentSelected.has(key);
  }
  function agentCounts() {
    const key = agentPlanKey();
    const fresh = !!(state.agentPreview && state.agentPreviewKey === key &&
      !state.agentPreviewLoading && !state.agentPreviewError);
    const p = fresh ? state.agentPreview : null;
    const sel = p && p.selection ? p.selection : null;
    const counts = p && p.counts ? p.counts : null;
    const matched = Number(sel && sel.matched != null ? sel.matched : (state.agentMatched || 0));
    const total = Number(sel && sel.all != null ? sel.all : (state.agentTotal || 0));
    let selected = null;
    if (counts && counts.selected != null) selected = Number(counts.selected);
    else if (sel && sel.selected != null) selected = Number(sel.selected);
    else if (state.agentSelectMode === "all") selected = matched;
    else if (state.agentSelectMode === "custom" && state.agentSelected.size === 0) selected = 0;
    return {
      fresh,
      selected,
      matched,
      total,
      will_upgrade: counts ? Number(counts.will_upgrade || 0) : null,
      skip: counts ? Number(counts.skip || 0) : null,
      will_fail: counts ? Number(counts.will_fail || 0) : null,
      missing_image: counts ? Number(counts.missing_image || 0) : 0,
      missing_version: counts ? Number(counts.missing_version || 0) : 0,
      missing_lcuuid: counts ? Number(counts.missing_lcuuid || 0) : 0,
      excludedTotal: state.agentExcluded.size,
      customTotal: state.agentSelected.size,
      hiddenCustom: selected == null ? null : Math.max(0, state.agentSelected.size - selected),
      excludedInFilter: selected == null ? null : Math.max(0, matched - selected),
    };
  }
  function normalizeAgentPaged(d, filters) {
    d = d || {};
    if (d.paged || d.page != null || d.pages != null || d.matched_total != null) {
      const agents = Array.isArray(d.agents) ? d.agents : [];
      const pageSize = Number(d.page_size || state.agentPageSize || 100) || 100;
      const matched = Number(d.matched_total != null ? d.matched_total : agents.length);
      return Object.assign({}, d, {
        paged: true,
        agents,
        page: Math.max(1, Number(d.page || 1) || 1),
        page_size: pageSize,
        pages: Math.max(1, Number(d.pages || Math.ceil(matched / pageSize)) || 1),
        matched_total: matched,
        total: Number(d.total != null ? d.total : matched),
      });
    }
    // 旧后端兼容：全量返回时按当前筛选在客户端分页（上线过渡用）。
    const all = Array.isArray(d.agents) ? d.agents : [];
    const matched = all.filter((a) => agentMatches(a, filters.scope, filters.arch,
      filters.state_scope, filters.q));
    const size = state.agentPageSize || 100;
    const pages = Math.max(1, Math.ceil(matched.length / size));
    const page = Math.min(Math.max(1, state.agentPage || 1), pages);
    const start = (page - 1) * size;
    return Object.assign({}, d, {
      paged: true,
      agents: matched.slice(start, start + size),
      page,
      page_size: size,
      pages,
      matched_total: matched.length,
      total: all.length,
      filters,
    });
  }
  function syncAgentImageGroups() {
    const scope = $("agentScope").value;
    const hostGroup = $("agentHostImageGroup");
    const containerGroup = $("agentContainerImageGroup");
    if (hostGroup) hostGroup.hidden = scope === "container";
    if (containerGroup) containerGroup.hidden = scope === "host";
  }
  function fillImageSelect(sel, arch, kind) {
    if (!sel) return;
    const images = (state.agents && state.agents.images) || [];
    const items = images.filter((i) => i.arch === arch && i.name && imageKind(i) === kind);
    const touched = sel.dataset.agentImageInit === "1";
    const prev = sel.value;
    sel.innerHTML = '<option value="">' + (items.length ? "不选择镜像" : "无可用镜像") + "</option>" + items.map((i) => (
      '<option value="' + esc(i.name) + '">' + esc(i.name) +
      " · " + esc(i.rev_count || "?") + " · " + esc(i.os || "") + "</option>"
    )).join("");
    if (prev && items.some((i) => i.name === prev)) sel.value = prev;
    else if (touched && prev === "") sel.value = "";
    else if (items.length) sel.value = items[0].name;
    else sel.value = "";
    sel.dataset.agentImageInit = "1";
  }
  function currentAgentImage(arch, kind) {
    const images = (state.agents && state.agents.images) || [];
    const k = kind === "container" ? "container" : "host";
    const selId = AGENT_IMAGE_SELECTS[k][arch];
    const sel = selId ? $(selId) : null;
    if (!sel || !sel.value) return null;
    return images.find((i) => i.name === sel.value && i.arch === arch && imageKind(i) === k) || null;
  }
  function agentTargetInfo(a) {
    const kind = agentImageKind(a);
    const img = currentAgentImage(a.arch, kind);
    return {
      kind,
      img,
      target: img && img.revision_num != null ? Number(img.revision_num) : null,
      cur: a.revision_num != null ? Number(a.revision_num) : null,
    };
  }
  function indexAgentResults(results) {
    const byId = {}, byName = {};
    (results || []).forEach((r) => {
      if (!r) return;
      if (r.lcuuid) byId[String(r.lcuuid)] = r;
      if (r.object) byName[String(r.object)] = r;
    });
    return { byId, byName };
  }
  function agentJobIsStale(job) {
    if (!isAgentJob(job)) return false;
    const cur = state.agentJob;
    if (!cur || String(cur.id || "") !== String(job.id || "")) return false;
    if (cur.status !== "running" && job.status === "running") return true;
    if (cur.finished_at && job.finished_at &&
        Number(job.finished_at) < Number(cur.finished_at)) return true;
    return false;
  }
  function applyAgentJob(job) {
    if (!isAgentJob(job)) return;
    if (job.env && String(job.env) !== String(state.envId || "")) return;
    if (agentJobIsStale(job)) return;
    const jobId = String(job.id || "");
    if (state.agentJobResultsId !== jobId) {
      state.agentJobResults = [];
      state.agentResults = { byId: {}, byName: {} };
      state.agentJobResultsId = jobId;
      state.agentJobResultsLoading = false;
      state.agentJobResultsError = "";
      state.agentJobResultsPromise = null;
    }
    const prevJob = state.agentJob;
    if (prevJob && String(prevJob.id || "") === jobId &&
        prevJob.status === "running" && job.status && job.status !== "running") {
      // 任务结束意味着采集器版本可能已变化：使旧升级计划失效，等列表刷新后重新计算。
      state.agentPlanEpoch = (state.agentPlanEpoch || 0) + 1;
    }
    state.agentJob = job;
    if (state.jobCurrent && String(state.jobCurrent.id || "") === jobId &&
        state.jobCurrent.status === "running" && job.status && job.status !== "running") {
      // refreshAgentJob / 恢复轮询可能先拿到完成摘要：同步任务卡状态，避免卡片停在执行中。
      state.jobCurrent = Object.assign({}, state.jobCurrent, job);
      if ($("jobCard") && !$("jobCard").hidden) renderJob(state.jobCurrent);
    }
    if (Array.isArray(job.results) && job.results.length) {
      // 旧后端 / 非 light 响应内联了逐条结果时直接使用；light 响应的 results 为空，不覆盖已累计分块。
      state.agentJobResults = job.results.slice();
      state.agentResults = indexAgentResults(state.agentJobResults);
    }
    if (agentHasDom()) {
      if (state.agents) renderAgentTable();
      renderAgentResultNote();
      renderAgentPlan();
    } else {
      renderAgentResultNote();
    }
  }
  function resetAgentResults() {
    state.agentJob = null;
    state.agentJobResults = [];
    state.agentResults = { byId: {}, byName: {} };
    state.agentJobResultsId = "";
    state.agentJobResultsLoading = false;
    state.agentJobResultsError = "";
    state.agentJobResultsPromise = null;
  }
  function resetAgentSelection() {
    state.agentSelectMode = "all";
    state.agentSelected = new Map();
    state.agentExcluded = new Map();
    state.agentSearch = "";
    state.agentPage = 1;
    state.agentPages = 1;
    state.agentMatched = 0;
    state.agentTotal = 0;
    state.agentLoading = false;
    state.agentListError = "";
    if (state.agentSearchTimer) {
      clearTimeout(state.agentSearchTimer);
      state.agentSearchTimer = null;
    }
    const input = $("agentSearch");
    if (input) input.value = "";
  }
  function resetAgentPlan() {
    state.agentPreview = null;
    state.agentPreviewKey = "";
    state.agentPreviewLoadingKey = "";
    state.agentPreviewLoading = false;
    state.agentPreviewError = "";
    state.agentPreviewSeq++;
    if (state.agentPreviewTimer) {
      clearTimeout(state.agentPreviewTimer);
      state.agentPreviewTimer = null;
    }
  }
  function syncAgentJobResults(job) {
    if (!isAgentJob(job)) return Promise.resolve();
    if (job.env && String(job.env) !== String(state.envId || "")) return Promise.resolve();
    const jobId = String(job.id || "");
    if (!jobId) return Promise.resolve();
    if (state.agentJobResultsId !== jobId) {
      state.agentJobResults = [];
      state.agentResults = { byId: {}, byName: {} };
      state.agentJobResultsId = jobId;
      state.agentJobResultsLoading = false;
      state.agentJobResultsError = "";
      state.agentJobResultsPromise = null;
    }
    if (state.agentJobResultsLoading && state.agentJobResultsPromise) {
      return state.agentJobResultsPromise;
    }
    const inline = job.results_omitted === false ||
      (Array.isArray(job.results) && job.results.length > 0 &&
        job.results_available == null && job.results_keep == null);
    if (inline) {
      renderAgentResultNote();
      return Promise.resolve();
    }
    const envId = state.envId;
    const available = Number(job.results_available != null ? job.results_available
      : (job.results_total != null ? job.results_total : (job.done || 0)));
    if (state.agentJobResults.length >= available) {
      renderAgentResultNote();
      return Promise.resolve();
    }
    state.agentJobResultsLoading = true;
    state.agentJobResultsError = "";
    renderAgentResultNote();
    const p = (async () => {
      let guard = 0;
      let avail = available;
      while (guard < 64) {
        guard++;
        if (state.agentJobResultsId !== jobId || String(state.envId || "") !== String(envId || "")) break;
        if (state.agentJobResults.length >= avail) break;
        const offset = state.agentJobResults.length;
        let r;
        try {
          r = await api("/api/ops-tools/jobs?id=" + enc(jobId) +
            "&results_offset=" + offset + "&results_limit=2000");
        } catch (e) {
          if (state.agentJobResultsId === jobId) {
            state.agentJobResultsError = (e && e.message) || "未知错误";
          }
          break;
        }
        if (state.agentJobResultsId !== jobId || String(state.envId || "") !== String(envId || "")) break;
        const j = (r && r.job) || {};
        // 旧后端不支持 results_offset 时避免重复追加同一批结果。
        if (offset > 0 && j.results_offset == null) break;
        if (state.agentJob) {
          ["status", "done", "total", "success", "skipped", "failed", "message",
            "error", "finished_at", "results_total", "results_available",
            "results_keep", "results_trimmed", "results_omitted"].forEach((k) => {
            if (j[k] !== undefined) state.agentJob[k] = j[k];
          });
        }
        if (j.results_keep != null) job.results_keep = j.results_keep;
        if (j.results_total != null) job.results_total = j.results_total;
        if (j.results_available != null) {
          job.results_available = j.results_available;
          avail = Number(j.results_available) || 0;
        }
        if (j.results_trimmed) job.results_trimmed = true;
        const chunk = Array.isArray(j.results) ? j.results : [];
        if (chunk.length) {
          state.agentJobResults = state.agentJobResults.concat(chunk);
          state.agentResults = indexAgentResults(state.agentJobResults);
        }
        if (agentHasDom()) {
          if (state.agents) renderAgentTable();
          renderAgentResultNote();
        } else {
          renderAgentResultNote();
        }
        if (!chunk.length || state.agentJobResults.length >= avail) break;
      }
    })().catch((e) => {
      if (state.agentJobResultsId === jobId) {
        state.agentJobResultsError = (e && e.message) || "未知错误";
      }
    }).finally(() => {
      if (state.agentJobResultsId === jobId) {
        state.agentJobResultsLoading = false;
        state.agentJobResultsPromise = null;
        if (agentHasDom()) {
          if (state.agents) renderAgentTable();
          renderAgentResultNote();
        } else {
          renderAgentResultNote();
        }
      }
    });
    state.agentJobResultsPromise = p;
    return p;
  }
  function matchAgentResultMap(agents, results) {
    const map = new Map();
    const used = new Set();
    (agents || []).forEach((a) => {
      const r = a.lcuuid ? results.byId[String(a.lcuuid)] : null;
      if (r) { map.set(agentKey(a), r); used.add(r); }
    });
    (agents || []).forEach((a) => {
      if (map.has(agentKey(a))) return;
      const r = results.byName[String(a.name || "")];
      if (r && !used.has(r)) { map.set(agentKey(a), r); used.add(r); }
    });
    return map;
  }
  function agentResultCell(r, a) {
    if (!r) {
      // 未加载 / 未处理 / 未选中：统一显示 —；结果分块到达后按 lcuuid 或名称回填。
      return '<span class="agent-result-none">—</span>';
    }
    const st = r.status === "ok" ? "ok" : (r.status === "skip" ? "skip" : "fail");
    const stTxt = st === "ok" ? "成功" : (st === "skip" ? "跳过" : "失败");
    const cls = st === "ok" ? "ot-up" : (st === "skip" ? "ot-unknown" : "ot-down");
    const msg = r.message ? String(r.message) : "";
    let meta = "";
    const hasFrom = r.from_revision != null && r.from_revision !== "";
    const hasTo = r.target_revision != null && r.target_revision !== "";
    const revShown = hasFrom && hasTo && msg.indexOf(String(r.from_revision)) >= 0 &&
      msg.indexOf(String(r.target_revision)) >= 0;
    if ((hasFrom || hasTo) && !revShown) {
      meta += "版本 " + esc(hasFrom ? r.from_revision : "?") + " → " + esc(hasTo ? r.target_revision : "?");
    }
    if (r.target_image && msg.indexOf(String(r.target_image)) < 0) {
      meta += (meta ? " · " : "") + "镜像 " + esc(r.target_image);
    }
    return '<span class="ot-badge ' + cls + '"><i class="ot-dot"></i>' + stTxt + "</span>" +
      (msg ? '<div class="agent-result-msg">' + esc(msg) + "</div>" : "") +
      (meta ? '<div class="agent-result-meta">' + meta + "</div>" : "");
  }
  function renderAgentResultNote() {
    const el = $("agentResultNote");
    if (!el) return;
    const job = state.agentJob;
    if (!job) { el.textContent = ""; return; }
    const loaded = state.agentJobResults.length;
    const produced = Number(job.results_total != null ? job.results_total
      : (job.done != null ? job.done : 0));
    const available = Number(job.results_available != null ? job.results_available : produced);
    const keep = job.results_keep != null && job.results_keep !== "" ? Number(job.results_keep) : null;
    const trimmed = !!job.results_trimmed || (available === 0 && produced > 0);
    const parts = [
      "执行结果来自最近一次采集器升级任务",
      job.title || "采集器升级",
      fmtTime(job.created_at),
      job.dry_run ? "演练（未下发升级）" : "实际执行",
      JOB_STATES[job.status] || job.status || "",
    ];
    if (produced > 0 || loaded > 0 || available > 0 || keep != null) {
      let res = "已加载 " + fmtInt(loaded) + " / 已产生 " + fmtInt(produced) + " 条";
      if (keep != null) res += "，上限 " + fmtInt(keep) + " 条";
      if (available !== produced && available > 0) res += "（可加载 " + fmtInt(available) + " 条）";
      if (trimmed) res += "（该任务逐条结果已清理）";
      parts.push(res);
    }
    if (state.agentJobResultsLoading) parts.push("正在分块加载执行结果…");
    if (state.agentJobResultsError) parts.push("结果加载失败：" + state.agentJobResultsError);
    if (job.error) parts.push("错误：" + job.error);
    el.textContent = parts.filter(Boolean).join(" · ") + "。";
  }
  function renderAgentSelectionBar() {
    const c = agentCounts();
    const mode = state.agentSelectMode;
    const matched = c.matched;
    let allChecked = false;
    let someChecked = false;
    if (matched > 0) {
      if (c.selected != null) {
        allChecked = c.selected >= matched;
        someChecked = c.selected > 0 && !allChecked;
      } else if (mode === "all") {
        allChecked = true;
      } else if (mode === "exclude") {
        someChecked = true;
      } else {
        someChecked = state.agentSelected.size > 0;
      }
    }
    const chk = $("agentSelectAll");
    if (chk) {
      chk.checked = allChecked;
      chk.indeterminate = !allChecked && someChecked;
      chk.disabled = !state.agents || matched <= 0;
    }
    $("agentSelectAllText").textContent = "全选当前筛选（" + fmtInt(matched) + "）";
    const clearBtn = $("agentSelectClear");
    if (clearBtn) {
      clearBtn.disabled = !state.agents ||
        (mode === "all" && matched <= 0) ||
        (mode === "custom" && state.agentSelected.size === 0 && c.selected === 0);
    }
    const defBtn = $("agentSelectDefault");
    if (defBtn) defBtn.hidden = mode === "all";
    let text = "已选 " + (c.selected != null ? fmtInt(c.selected) : "计算中") +
      " 个（当前筛选 " + fmtInt(matched) + " 个 / 本环境共 " + fmtInt(c.total) + " 个）";
    if (mode === "all") {
      text += " · 全选模式：范围 / 架构 / 状态 / 搜索变化时自动跟随全部匹配";
    } else if (mode === "exclude") {
      text += " · 已排除 " + fmtInt(c.excludedTotal) + " 个（当前筛选内排除 " +
        (c.excludedInFilter != null ? fmtInt(c.excludedInFilter) : "计算中") + " 个）";
    } else {
      text += " · 已勾选 " + fmtInt(c.customTotal) + " 个";
      if (c.hiddenCustom != null) {
        text += "，其中不在当前筛选内 " + fmtInt(c.hiddenCustom) + " 个不会处理";
      } else {
        text += "（当前筛选内生效数计算中）";
      }
    }
    $("agentSelectCount").textContent = text;
  }
  function renderAgentTable() {
    if (!agentHasDom()) return;
    if (!state.envId) { renderAgentNoEnv(); return; }
    const d = state.agents;
    if (!d) {
      const body0 = $("agentTable").querySelector("tbody");
      if (body0) body0.innerHTML = '<tr><td colspan="10" class="ot-empty">正在读取采集器列表…</td></tr>';
      return;
    }
    const c = agentCounts();
    const rows = Array.isArray(d.agents) ? d.agents : [];
    const resultMap = matchAgentResultMap(rows, state.agentResults || { byId: {}, byName: {} });
    const body = $("agentTable").querySelector("tbody");
    const wrap = $("agentTableWrap");
    const sc = wrap ? wrap.scrollTop : 0;
    if (state.agentLoading) {
      body.innerHTML = '<tr><td colspan="10" class="ot-empty">正在读取采集器列表…</td></tr>';
    } else {
      body.innerHTML = rows.length ? rows.map((a) => {
        const key = agentKey(a);
        const ti = agentTargetInfo(a);
        const r = resultMap.get(key) || null;
        const target = ti.target != null ? ti.target : "—";
        const targetTitle = ti.img
          ? "目标镜像：" + ti.img.name + "（REV " + (ti.img.revision_num != null ? ti.img.revision_num : "?") + "）"
          : "未选择该类型 / 架构的目标镜像";
        const curImageText = ti.kind === "container" ? agentCurrentImage(a) : "";
        const curImage = ti.kind === "container"
          ? (curImageText ? esc(curImageText) : '<span class="ot-warn">未上报</span>')
          : '<span class="agent-result-none">—</span>';
        const trCls = r && r.status !== "ok" && r.status !== "skip" ? ' class="is-bad"' : "";
        return "<tr" + trCls + ">" +
          '<td class="agent-check"><input type="checkbox" data-agent-key="' + esc(key) + '"' +
            ' data-agent-id="' + esc((a.lcuuid || "")) + '"' +
            ' data-agent-name="' + esc(a.name || "") + '"' +
            (agentPageRowChecked(a) ? " checked" : "") +
            ' aria-label="选择采集器 ' + esc(a.name) + '"></td>' +
          '<td class="name">' + esc(a.name) + "</td>" +
          "<td>" + esc(a.type_label || a.type || "—") + "</td>" +
          "<td>" + esc(a.arch || "—") + "</td>" +
          "<td>" + esc(a.state_label || a.state || "—") + "</td>" +
          '<td class="num">' + esc(a.revision_num != null ? a.revision_num : (a.revision || "—")) + "</td>" +
          '<td class="agent-cur-image"' + (curImageText ? ' title="' + esc(curImageText) + '"' : "") + ">" + curImage + "</td>" +
          '<td class="num" title="' + esc(targetTitle) + '">' + esc(target) + "</td>" +
          "<td>" + esc(a.group || "未分组") + "</td>" +
          '<td class="agent-result">' + agentResultCell(r, a) + "</td>" +
          "</tr>";
      }).join("") : '<tr><td colspan="10" class="ot-empty">当前筛选没有采集器；可尝试把状态改为「全部状态」、调整处理范围或清空搜索。</td></tr>';
    }
    if (wrap) wrap.scrollTop = sc;
    const page = Math.max(1, Number(state.agentPage || 1));
    const pages = Math.max(1, Number(state.agentPages || 1));
    let note = "全选作用于当前筛选全部 " + fmtInt(c.matched) + " 个采集器，不只本页";
    if (state.agentLoading) {
      note += "；正在读取第 " + page + " 页…";
    } else {
      note += "；当前第 " + page + " / " + pages + " 页（每页 " + state.agentPageSize +
        " 个），本页 " + rows.length + " 个";
      if (c.selected != null) note += "；已选 " + fmtInt(c.selected) + " 个";
    }
    $("agentTableNote").textContent = note + "。";
    renderAgentSelectionBar();
    renderAgentResultNote();
  }
  function renderAgentData() {
    const d = state.agents;
    if (!d || !agentHasDom()) return;
    const s = d.summary || {};
    const totalAgents = s.agents != null ? s.agents : (state.agentTotal || 0);
    const imgSub = (s.host_images != null || s.container_images != null)
      ? "非容器 " + (s.host_images || 0) + " · 容器 " + (s.container_images || 0)
      : "来自 DeepFlow 采集器仓库";
    const envLabel = (d.environment && d.environment.name) ? d.environment.name
      : (state.envName || state.envId || "");
    $("agentKpis").innerHTML = [
      ["采集器总数", totalAgents, "非容器 " + (s.host_agents || 0) + " · 容器 " + (s.container_agents || 0)],
      ["运行中", s.running || 0, "升级默认仅处理运行中"],
      ["升级镜像", s.images || 0, imgSub],
      ["当前环境", envLabel, (d.generated_at ? fmtTime(d.generated_at) : "")],
    ].map((k) => '<div class="ot-kpi"><div class="k">' + esc(k[0]) +
      '</div><div class="v">' + esc(k[1]) + '</div><div class="s">' + esc(k[2]) + "</div></div>").join("");
    fillImageSelect($("agentImageX86"), "x86_64", "host");
    fillImageSelect($("agentImageArm"), "aarch64", "host");
    fillImageSelect($("agentImageK8sX86"), "x86_64", "container");
    fillImageSelect($("agentImageK8sArm"), "aarch64", "container");
    syncAgentImageGroups();
    const errs = [];
    if (d.errors && d.errors.repo) errs.push("升级镜像仓库：" + d.errors.repo);
    if (d.errors && d.errors.groups) errs.push("采集器组：" + d.errors.groups);
    if (d.errors && d.errors.controllers) errs.push("控制器：" + d.errors.controllers);
    if (!(d.images || []).length) errs.push("当前环境没有可用的采集器升级镜像，请先在 DeepFlow 仓库上传 deepflow-agent 包。");
    setMsg("agentMsg", errs.join("；"), errs.length ? "warn" : "");
    if ($("installGroup")) renderInstallControls();
    renderAgentPlan();
  }
  function renderAgentPager() {
    if (!agentHasDom()) return;
    const page = Math.max(1, Number(state.agentPage || 1));
    const pages = Math.max(1, Number(state.agentPages || 1));
    const matched = Number(state.agentMatched || 0);
    const total = Number(state.agentTotal || 0);
    const info = $("agentPageInfo");
    if (info) {
      info.textContent = state.agentLoading
        ? "正在读取第 " + page + " 页…"
        : "第 " + page + " / " + pages + " 页 · 当前筛选 " + fmtInt(matched) +
          " 个 / 本环境共 " + fmtInt(total) + " 个";
    }
    const prev = $("agentPrevBtn"), next = $("agentNextBtn");
    if (prev) prev.disabled = state.agentLoading || page <= 1;
    if (next) next.disabled = state.agentLoading || page >= pages;
    const sizeSel = $("agentPageSize");
    if (sizeSel) {
      const val = String(state.agentPageSize || 100);
      if (sizeSel.querySelector('option[value="' + val + '"]')) sizeSel.value = val;
    }
    const jump = $("agentPageJump");
    if (jump) {
      jump.max = String(pages);
      if (document.activeElement !== jump) jump.value = String(page);
    }
    const go = $("agentPageGo");
    if (go) go.disabled = state.agentLoading || pages <= 1;
    const pager = $("agentPager");
    if (pager) pager.hidden = !state.envId;
  }
  function renderAgentPlan() {
    if (!agentHasDom()) return;
    if (!state.envId) { renderAgentNoEnv(); return; }
    syncAgentImageGroups();
    const c = agentCounts();
    const dry = !!($("agentDry") && $("agentDry").checked);
    const running = !!(state.agentJob && state.agentJob.status === "running");
    const loading = !!state.agentPreviewLoading;
    const listLoading = !!state.agentLoading;
    const err = state.agentPreviewError || state.agentListError || "";
    const fresh = c.fresh;
    const selVal = c.selected != null ? fmtInt(c.selected) : "…";
    const upVal = fresh && c.will_upgrade != null ? fmtInt(c.will_upgrade) : "…";
    const skipVal = fresh && c.skip != null ? fmtInt(c.skip) : "…";
    const failVal = fresh && c.will_fail != null ? fmtInt(c.will_fail) : "…";
    const failSub = fresh
      ? "缺镜像 " + fmtInt(c.missing_image) + " / 缺版本 " + fmtInt(c.missing_version) +
        " / 缺 LCUUID " + fmtInt(c.missing_lcuuid)
      : (loading ? "正在计算升级计划…" : (err ? "升级计划计算失败" : "等待升级计划"));
    const upLabel = dry ? "将升级（演练）" : "会生效（实际）";
    const upSub = dry ? "演练：仅记录，不会真实下发 upgrade" : "实际：将真实下发 upgrade";
    $("agentPreview").innerHTML = [
      ["已选采集器", selVal, "当前筛选 " + fmtInt(c.matched) + " 个 / 本环境共 " + fmtInt(c.total) + " 个"],
      [upLabel, upVal, upSub],
      ["跳过", skipVal, "已不低于目标版本，不会下发升级"],
      ["不会生效", failVal, failSub],
    ].map((k) => '<div class="ot-kpi"><div class="k">' + esc(k[0]) +
      '</div><div class="v">' + esc(k[1]) + '</div><div class="s">' + esc(k[2]) + "</div></div>").join("");
    const detail = $("agentPreviewDetail");
    if (detail) {
      if (fresh && c.will_upgrade != null) {
        const verb = dry ? "将升级" : "会生效";
        const modeNote = dry ? "演练模式：仅记录结果，不真实下发 upgrade"
          : "实际模式：将真实下发 upgrade";
        detail.textContent = "已选 " + fmtInt(c.selected) + " 个 → " + verb + " " +
          fmtInt(c.will_upgrade) + " 个（" + modeNote + "）；跳过 " + fmtInt(c.skip) +
          " 个；不会生效 " + fmtInt(c.will_fail) + " 个（缺镜像 " + fmtInt(c.missing_image) +
          " / 缺版本 " + fmtInt(c.missing_version) + " / 缺 LCUUID " + fmtInt(c.missing_lcuuid) + "）。";
      } else if (loading) {
        detail.textContent = "正在向服务端计算升级计划（已选 / 将升级 / 跳过 / 不会生效）…";
      } else if (err) {
        detail.textContent = "无法计算升级计划：" + err;
      } else {
        detail.textContent = "等待计算升级计划…";
      }
    }
    let msg = "", kind = "";
    if (running) {
      msg = "当前已有采集器升级任务在执行中，请等待完成后再发起。";
      kind = "warn";
    } else if (loading) {
      msg = "正在计算升级计划，计算完成后才能开始批量升级…";
    } else if (err) {
      msg = "升级计划计算失败：" + err;
      kind = "err";
    } else if (listLoading) {
      msg = "正在刷新采集器列表，更新升级计划…";
    } else if (!fresh || c.selected == null || c.will_upgrade == null) {
      msg = "等待升级计划计算结果…";
      kind = "warn";
    } else if (c.selected <= 0) {
      msg = "当前没有选中采集器：请勾选当前页采集器、恢复全选模式或调整筛选。";
      kind = "warn";
    } else if (c.will_upgrade <= 0) {
      msg = "已选 " + fmtInt(c.selected) + " 个，但没有需要升级的采集器（跳过 " +
        fmtInt(c.skip) + " 个 / 不会生效 " + fmtInt(c.will_fail) + " 个），无法发起升级。";
      kind = "warn";
    } else if (c.will_fail > 0) {
      msg = "已选 " + fmtInt(c.selected) + " 个，其中 " + fmtInt(c.will_upgrade) + " 个将" +
        (dry ? "升级" : "生效") + "；不会生效的 " + fmtInt(c.will_fail) +
        " 个会逐条记录失败（缺镜像 " + fmtInt(c.missing_image) + " / 缺版本 " +
        fmtInt(c.missing_version) + " / 缺 LCUUID " + fmtInt(c.missing_lcuuid) + "）。";
      kind = "warn";
    } else {
      msg = "升级计划：已选 " + fmtInt(c.selected) + " 个，" +
        (dry ? "演练将升级 " : "实际将生效 ") + fmtInt(c.will_upgrade) +
        " 个；点击「开始批量升级」后会再次确认。";
      kind = "ok";
    }
    setMsg("agentPlanMsg", msg, kind);
    const btn = $("agentUpgradeBtn");
    if (btn) {
      const canRun = !running && !loading && !listLoading && !err && fresh &&
        c.selected > 0 && c.will_upgrade > 0;
      btn.disabled = !canRun;
      if (running) {
        btn.textContent = "采集器升级执行中…";
      } else if (canRun) {
        btn.textContent = "开始批量升级（" + (dry ? "演练：将升级 " : "将生效 ") +
          fmtInt(c.will_upgrade) + " 个）";
      } else if (loading) {
        btn.textContent = "开始批量升级（正在计算升级计划…）";
      } else if (listLoading) {
        btn.textContent = "开始批量升级（正在刷新采集器列表…）";
      } else if (err) {
        btn.textContent = "开始批量升级（升级计划计算失败）";
      } else {
        btn.textContent = "开始批量升级";
      }
    }
    renderAgentTable();
    renderAgentPager();
  }
  function renderAgentNoEnv() {
    if (!agentHasDom()) return;
    $("agentKpis").innerHTML = '<div class="ot-kpi"><div class="k">当前环境</div><div class="v">—</div><div class="s">请先配置 DeepFlow 环境</div></div>';
    $("agentPreview").innerHTML = "";
    const detail = $("agentPreviewDetail");
    if (detail) detail.textContent = "";
    setMsg("agentPlanMsg", "请先配置 DeepFlow 环境。", "warn");
    $("agentTable").querySelector("tbody").innerHTML = '<tr><td colspan="10" class="ot-empty">请先配置 DeepFlow 环境</td></tr>';
    $("agentTableNote").textContent = "";
    $("agentResultNote").textContent = "";
    $("agentSelectCount").textContent = "";
    const chk = $("agentSelectAll");
    if (chk) { chk.checked = false; chk.indeterminate = false; chk.disabled = true; }
    $("agentSelectAllText").textContent = "全选当前筛选（0）";
    $("agentSelectClear").disabled = true;
    $("agentSelectDefault").hidden = true;
    const btn = $("agentUpgradeBtn");
    if (btn) { btn.disabled = true; btn.textContent = "开始批量升级"; }
    const pager = $("agentPager");
    if (pager) pager.hidden = true;
  }
  function scheduleAgentPreview(delay, force) {
    if (!agentHasDom() || !state.envId) return;
    const key = agentPlanKey();
    if (state.agentPreviewLoading && key === state.agentPreviewLoadingKey) return;
    if (!force && key === state.agentPreviewKey && !state.agentPreviewLoading) return;
    const token = ++state.agentPreviewSeq;
    state.agentPreviewLoading = true;
    state.agentPreviewLoadingKey = key;
    state.agentPreviewError = "";
    if (state.agentPreviewTimer) {
      clearTimeout(state.agentPreviewTimer);
      state.agentPreviewTimer = null;
    }
    renderAgentPlan();
    const wait = Math.max(0, Number(delay) || 0);
    if (wait > 0) {
      state.agentPreviewTimer = setTimeout(() => {
        state.agentPreviewTimer = null;
        runAgentPreview(token, key);
      }, wait);
    } else {
      runAgentPreview(token, key);
    }
  }
  async function runAgentPreview(token, key) {
    if (token !== state.agentPreviewSeq) return;
    const envId = state.envId;
    const body = agentSelectionPayload();
    try {
      const r = await postJSON("/api/ops-tools/agents/preview", body);
      if (token !== state.agentPreviewSeq || envId !== state.envId) return;
      state.agentPreview = r || {};
      state.agentPreviewKey = key;
      state.agentPreviewLoading = false;
      state.agentPreviewLoadingKey = "";
      state.agentPreviewError = "";
      renderAgentTable();
      renderAgentPlan();
    } catch (e) {
      if (token !== state.agentPreviewSeq || envId !== state.envId) return;
      state.agentPreview = null;
      state.agentPreviewKey = key;
      state.agentPreviewLoading = false;
      state.agentPreviewLoadingKey = "";
      state.agentPreviewError = (e && e.message) || "预览计算失败";
      renderAgentTable();
      renderAgentPlan();
    }
  }
  async function loadAgentsPaged(force, opts) {
    opts = opts || {};
    if (!agentHasDom()) return null;
    if (!state.envId) { renderAgentNoEnv(); return null; }
    const seq = ++state.agentSeq;
    const filters = readAgentFilters();
    state.agentFilters = filters;
    if (force) state.agentPlanEpoch = (state.agentPlanEpoch || 0) + 1;
    state.agentLoading = true;
    state.agentListError = "";
    renderAgentTable();
    renderAgentPager();
    renderAgentSelectionBar();
    try {
      const params = new URLSearchParams();
      params.set("env", state.envId);
      params.set("paged", "1");
      params.set("page", String(Math.max(1, Number(state.agentPage || 1))));
      params.set("page_size", String(state.agentPageSize || 100));
      if (filters.scope) params.set("scope", filters.scope);
      if (filters.arch) params.set("arch", filters.arch);
      if (filters.state_scope) params.set("state_scope", filters.state_scope);
      if (filters.q) params.set("q", filters.q);
      if (force) params.set("refresh", "1");
      const d = await api("/api/ops-tools/agents?" + params.toString());
      if (seq !== state.agentSeq || !state.envId) return null;
      const normalized = normalizeAgentPaged(d, filters);
      state.agents = normalized;
      state.agentPage = Math.max(1, Number(normalized.page || 1) || 1);
      state.agentPageSize = Number(normalized.page_size || state.agentPageSize || 100) || 100;
      state.agentPages = Math.max(1, Number(normalized.pages || 1) || 1);
      state.agentMatched = Number(normalized.matched_total != null
        ? normalized.matched_total : (normalized.agents || []).length);
      state.agentTotal = Number(normalized.total != null ? normalized.total : state.agentMatched);
      state.agentLoading = false;
      state.agentListError = "";
      renderAgentData();
      if (opts.preview !== false) scheduleAgentPreview(0);
      return normalized;
    } catch (e) {
      if (seq !== state.agentSeq) return null;
      state.agentLoading = false;
      state.agentListError = (e && e.message) || "采集器列表读取失败";
      setMsg("agentMsg", state.agentListError, "err");
      renderAgentTable();
      renderAgentPager();
      renderAgentPlan();
      return null;
    }
  }
  async function loadAgentsData(force) {
    if (!agentHasDom()) {
      // 独立安装页没有采集器列表 DOM：只取分页响应里的 groups / controllers / images / summary。
      if (!state.envId) return null;
      if (state.agents && !force) return state.agents;
      const seq = ++state.agentSeq;
      try {
        const d = await api("/api/ops-tools/agents?env=" + enc(state.envId) +
          "&paged=1&page=1&page_size=1&scope=host&arch=&state_scope=running&q=");
        if (seq !== state.agentSeq) return null;
        state.agents = d;
        return d;
      } catch (e) {
        if (seq !== state.agentSeq) return null;
        throw e;
      }
    }
    if (state.agents && !force) {
      renderAgentData();
      if (state.agentPreviewKey !== agentPlanKey() && !state.agentPreviewLoading) {
        scheduleAgentPreview(0);
      }
      return state.agents;
    }
    return loadAgentsPaged(force);
  }
  async function refreshAgentJob() {
    if (!agentHasDom()) return;
    if (!state.envId) {
      resetAgentResults();
      renderAgentTable();
      renderAgentResultNote();
      return;
    }
    const envId = state.envId;
    const seq = ++state.agentJobSeq;
    try {
      const d = await api("/api/ops-tools/jobs?env=" + enc(envId) + "&limit=40&light=1");
      if (seq !== state.agentJobSeq || envId !== state.envId) return;
      const agentJobs = (d.jobs || []).filter((x) => isAgentJob(x));
      agentJobs.sort((a, b) => Number(b.created_at || 0) - Number(a.created_at || 0));
      const job = agentJobs[0] || null;
      if (!job) {
        resetAgentResults();
        if (agentHasDom()) { renderAgentTable(); renderAgentPlan(); }
        renderAgentResultNote();
        return;
      }
      applyAgentJob(job);
      await syncAgentJobResults(job);
      if (seq !== state.agentJobSeq || envId !== state.envId) return;
      if (job.status === "running") {
        const tracking = state.jobCurrent && state.jobCurrent.id === job.id &&
          state.jobCurrent.status === "running";
        if (!tracking && !agentJobIsStale(job)) {
          state.jobDone = async () => { await loadAgentsData(true); };
          await trackJob(job);
        }
        return;
      }
      // 已完成 / 失败任务只回填列表结果与说明，不主动在顶部任务卡渲染，避免出现陈旧任务卡。
      if (state.agents && job.finished_at &&
          Number(job.finished_at) > Number(state.agents.generated_at || 0)) {
        await loadAgentsData(true);
      }
    } catch (e) {
      // 任务列表读取失败不影响采集器列表展示
    }
  }
  async function loadAgentsTab() {
    if (!agentHasDom()) return;
    await loadAgentsData();
    await refreshAgentJob();
  }
  async function ensureAgentPreviewForUpgrade() {
    let c = agentCounts();
    if (c.fresh) return c;
    if (state.agentPreviewTimer) {
      clearTimeout(state.agentPreviewTimer);
      state.agentPreviewTimer = null;
    }
    const key = agentPlanKey();
    const token = ++state.agentPreviewSeq;
    state.agentPreviewLoading = true;
    state.agentPreviewLoadingKey = key;
    state.agentPreviewError = "";
    renderAgentPlan();
    await runAgentPreview(token, key);
    c = agentCounts();
    if (!c.fresh || state.agentPreviewError) {
      throw new Error(state.agentPreviewError || "升级计划计算失败，请稍后重试");
    }
    return c;
  }
  function agentUpgrade() {
    (async () => {
      if (!agentHasDom()) return;
      if (!state.agents) { setMsg("agentMsg", "采集器列表尚未加载", "err"); return; }
      if (state.agentJob && state.agentJob.status === "running") {
        setMsg("agentMsg", "当前已有采集器升级任务在执行中，请等待完成后再发起。", "err");
        renderAgentPlan();
        return;
      }
      if (state.agentListError) {
        setMsg("agentMsg", "采集器列表读取失败：" + state.agentListError, "err");
        return;
      }
      // 先 await 最新 preview：按钮在计划加载/出错时本就禁用，这里再兜底一次。
      let c;
      try {
        c = await ensureAgentPreviewForUpgrade();
      } catch (e) {
        setMsg("agentMsg", "升级计划计算失败：" + ((e && e.message) || "未知错误"), "err");
        renderAgentPlan();
        return;
      }
      if (c.selected <= 0) {
        setMsg("agentMsg", "请先选择要升级的采集器。", "err");
        renderAgentPlan();
        return;
      }
      if (c.will_upgrade <= 0) {
        setMsg("agentMsg", "已选 " + fmtInt(c.selected) + " 个，但没有需要升级的采集器（跳过 " +
          fmtInt(c.skip) + " 个 / 不会生效 " + fmtInt(c.will_fail) + " 个）。", "err");
        renderAgentPlan();
        return;
      }
      const f = readAgentFilters();
      const dry = !!($("agentDry") && $("agentDry").checked);
      const images = agentImagesPayload(f.scope);
      const imgLines = [];
      if (f.scope !== "container") {
        imgLines.push("  · 非容器 x86_64：" + (images.host.x86_64 || "未选择"));
        imgLines.push("  · 非容器 aarch64：" + (images.host.aarch64 || "未选择"));
      }
      if (f.scope !== "host") {
        imgLines.push("  · 容器 x86_64：" + (images.container.x86_64 || "未选择"));
        imgLines.push("  · 容器 aarch64：" + (images.container.aarch64 || "未选择"));
      }
      let targetLine;
      if (state.agentSelectMode === "all") {
        targetLine = "全部匹配采集器（当前筛选 " + fmtInt(c.matched) + " 个，已选 " +
          fmtInt(c.selected) + " 个）";
      } else if (state.agentSelectMode === "exclude") {
        targetLine = "全部匹配采集器，已排除 " + fmtInt(c.excludedTotal) + " 个（当前筛选内排除 " +
          fmtInt(c.excludedInFilter != null ? c.excludedInFilter : 0) + " 个；当前筛选内选中 " +
          fmtInt(c.selected) + " 个）";
      } else {
        targetLine = "已勾选 " + fmtInt(c.customTotal) + " 个（当前筛选内 " + fmtInt(c.selected) + " 个" +
          (c.hiddenCustom > 0 ? "；其中不在当前筛选内 " + fmtInt(c.hiddenCustom) + " 个不会处理" : "") + "）";
      }
      const lines = [
        "环境：" + (state.envName || state.envId),
        "处理对象：" + targetLine,
        "处理范围：" + (AGENT_SCOPE_LABELS[f.scope] || f.scope),
        "架构过滤：" + (f.arch || "全部"),
        "运行状态：" + (f.state_scope === "running" ? "仅运行中" : "全部状态"),
        "搜索过滤：" + (f.q || "无"),
        "目标镜像：",
      ].concat(imgLines).concat([
        "已选 " + fmtInt(c.selected) + " 个 / 当前筛选 " + fmtInt(c.matched) + " 个（本环境共 " +
          fmtInt(c.total) + " 个）",
        (dry ? "将升级 " : "会生效 ") + fmtInt(c.will_upgrade) + " 个",
        "跳过 " + fmtInt(c.skip) + " 个",
        "不会生效 " + fmtInt(c.will_fail) + " 个（缺镜像 " + fmtInt(c.missing_image) +
          " / 缺版本 " + fmtInt(c.missing_version) + " / 缺 LCUUID " + fmtInt(c.missing_lcuuid) + "）",
      ]).concat(c.will_fail > 0 ? [
        "提示：不会生效的 " + fmtInt(c.will_fail) + " 个采集器会逐条记录失败，不会下发升级。",
      ] : []).concat([
        "模式：" + (dry ? "仅演练（不下发 upgrade）" : "实际下发升级"),
      ]).concat(dry ? [
        "演练模式：仅记录结果，不会真实下发 upgrade。",
      ] : [
        "实际模式：将真实下发 " + fmtInt(c.will_upgrade) + " 个采集器升级请求。",
      ]);
      const ok = await confirmAction(dry ? "演练批量升级采集器" : "确认批量升级采集器",
        lines.join("\n"), dry ? "开始演练" : "开始升级");
      if (!ok) { renderAgentPlan(); return; }
      const btn = $("agentUpgradeBtn");
      if (btn) btn.disabled = true;
      setMsg("agentMsg", "");
      try {
        const payload = agentSelectionPayload();
        payload.dry_run = dry;
        payload.delay_seconds = Number(($("agentDelay") && $("agentDelay").value) || 1);
        const r = await postJSON("/api/ops-tools/agents/upgrade", payload);
        state.jobDone = async () => { await loadAgentsData(true); };
        await trackJob(r.job);
      } catch (e) {
        setMsg("agentMsg", e.message, "err");
      } finally {
        renderAgentPlan();
      }
    })();
  }

  // ---------------- install ----------------
  const INSTALL_USER_RE = /^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$/;
  const INSTALL_HOST_RE = /^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/;
  const INSTALL_PORT_DEFAULT = 30035;
  const INSTALL_MAX_TARGETS_DEFAULT = 200;
  const INSTALL_FORMAT_RANK = { rpm: 0, deb: 1 };

  function installLimits() {
    return (state.installPkgs && state.installPkgs.limits) || {};
  }
  function installJobRunning() {
    return !!(state.installJob && state.installJob.status === "running");
  }
  function installBusy() {
    return installJobRunning() || !!state.installStarting;
  }
  // 与后端 result.object 口径一致：host:port，并在 key 中统一去掉 IPv6 方括号。
  // 注意：不做 lower（后端 result.object 保留主机大小写）；去重另用 lower。
  function installTargetKey(host, port) {
    const h = String(host == null ? "" : host).trim().replace(/^\[|\]$/g, "");
    const p = Number(port);
    return h + ":" + (isFinite(p) ? p : 0);
  }
  function installTargetLabel(t) {
    const h = String((t && t.host) == null ? "" : t.host).trim().replace(/^\[|\]$/g, "");
    const p = t && t.port !== "" && t.port != null ? Number(t.port) : NaN;
    const hostTxt = h.indexOf(":") >= 0 ? "[" + h + "]" : h;
    return hostTxt + ":" + (isFinite(p) ? p : "?");
  }
  function installHostValid(raw) {
    const h = String(raw == null ? "" : raw).trim().replace(/^\[|\]$/g, "");
    if (!h || h.length > 253) return false;
    if (/[ \t\r\n'"`$;&|<>\\]/.test(h)) return false;
    if (h.indexOf(":") >= 0) return /^[0-9A-Fa-f:.]+$/.test(h);
    if (/^\d{1,3}(\.\d{1,3}){3}$/.test(h)) {
      return h.split(".").every((x) => Number(x) <= 255);
    }
    return INSTALL_HOST_RE.test(h);
  }
  function applyInstallLimits() {
    const inp = $("installPort");
    if (!inp || state.installPortTouched) return;
    const def = Number(installLimits().controller_port_default || INSTALL_PORT_DEFAULT);
    inp.value = String(def >= 1 && def <= 65535 ? def : INSTALL_PORT_DEFAULT);
  }
  function installControllerPort() {
    const raw = $("installPort") ? $("installPort").value : "";
    if (raw === "" || raw == null) {
      return Number(installLimits().controller_port_default || INSTALL_PORT_DEFAULT);
    }
    return Number(raw);
  }

  // ---- 安装包视图 / 构建选择 ----
  function installAllPackages() {
    return (state.installPkgs && state.installPkgs.packages) || [];
  }
  function installBuilds() {
    return (state.installPkgs && state.installPkgs.builds) || [];
  }
  function installArchOrder() {
    const known = installLimits().arches;
    return (known && known.length) ? known : ["x86_64", "aarch64"];
  }
  function installFormatList(formats) {
    const rank = (f) => (INSTALL_FORMAT_RANK[f] == null ? 9 : INSTALL_FORMAT_RANK[f]);
    return (formats || []).slice().sort((a, b) =>
      rank(a) - rank(b) || String(a).localeCompare(String(b)));
  }
  function installBuildCoverageText(b) {
    const arches = (b && b.arches) || {};
    const order = [];
    installArchOrder().forEach((a) => { if ((arches[a] || []).length) order.push(a); });
    Object.keys(arches).forEach((a) => {
      if (order.indexOf(a) < 0 && (arches[a] || []).length) order.push(a);
    });
    // 架构之间用 " / "，同一架构多格式用 "/"（如 x86_64 rpm/deb / aarch64 rpm），避免多格式时歧义。
    return order.map((a) => a + " " + installFormatList(arches[a]).join("/")).join(" / ");
  }
  function installBuildOptionText(b) {
    const label = (b && (b.label || b.build)) || "未知构建";
    const cov = installBuildCoverageText(b);
    return "deepflow-agent " + label + (cov ? " · " + cov : "");
  }
  function renderInstallBuilds() {
    const sel = $("installPackage");
    if (!sel) return;
    const builds = installBuilds();
    const prev = state.installBuild || sel.value || "";
    if (!builds.length) {
      sel.innerHTML = '<option value="">还没有安装包，请先上传</option>';
      sel.disabled = true;
      state.installBuild = "";
    } else {
      sel.disabled = false;
      sel.innerHTML = builds.map((b) => (
        '<option value="' + esc(b.build) + '">' + esc(installBuildOptionText(b)) + "</option>"
      )).join("");
      const pick = builds.some((b) => String(b.build) === String(prev))
        ? String(prev) : String(builds[0].build || "");
      sel.value = pick;
      state.installBuild = pick;
    }
    const btn = $("installPkgManageBtn");
    if (btn) {
      const n = Number((state.installPkgs && state.installPkgs.summary &&
        state.installPkgs.summary.packages) || installAllPackages().length);
      btn.textContent = n ? "管理安装包（" + n + "）" : "上传安装包";
    }
  }
  function selectedInstallBuild() {
    const sel = $("installPackage");
    const v = (sel && !sel.disabled) ? String(sel.value || "") : "";
    return v || state.installBuild || "";
  }
  function selectedInstallBuildInfo() {
    const build = selectedInstallBuild();
    return {
      build,
      info: installBuilds().find((b) => String(b.build) === String(build)) || null,
    };
  }
  function installGroupDisplay() {
    const sel = $("installGroup");
    if (!sel) return "Default（默认组）";
    const v = sel.value || "";
    if (!v) return "Default（默认组）";
    const opt = sel.selectedOptions && sel.selectedOptions[0];
    const txt = opt ? String(opt.textContent || "").trim() : "";
    return txt || v;
  }
  function applyInstallPkgView(view) {
    if (!view || typeof view !== "object") return;
    state.installPkgSeq++;
    state.installPkgs = view;
    state.installPkgError = "";
    applyInstallLimits();
    renderInstallPackages();
    renderInstallBuilds();
    updateInstallHints();
    updateInstallButtons();
  }

  // ---- 加载 ----
  async function loadInstall() {
    updateInstallHints();
    await loadInstallPackages();
    await loadNodeGroups(state.nodeGroupId || "");
    fillInstallNodeGroupOptions();
    // 初始标签页：优先 URL hash；否则无节点组 → 节点，有节点组 → 安装。
    // 必须在无环境提前返回之前选定标签页，否则四个 pane 初始均 hidden，页面会空白。
    if (!state.installTab) {
      const h = installTabFromHash();
      state.installTab = h || (state.nodeGroups.length ? "install" : "nodes");
    }
    if (!state.envId) {
      await selectInstallTab(state.installTab, { initial: true });
      setMsg("installMsg", "请先配置 DeepFlow 环境，再检测 / 安装采集器；安装包管理仍可使用。", "warn");
      updateInstallHints();
      updateInstallButtons();
      return;
    }
    try {
      await loadAgentsData();
      renderInstallControls();
    } catch (e) {
      setMsg("installMsg", "读取环境采集器组 / 控制器失败：" + ((e && e.message) || "未知错误"), "err");
    }
    await selectInstallTab(state.installTab, { initial: true });
    refreshInstallJob();
    updateInstallHints();
    updateInstallButtons();
  }

  async function loadInstallPackages() {
    const seq = ++state.installPkgSeq;
    try {
      const d = await api("/api/ops-tools/agent-packages");
      if (seq !== state.installPkgSeq) return;
      applyInstallPkgView(d);
    } catch (e) {
      if (seq !== state.installPkgSeq) return;
      state.installPkgError = (e && e.message) || "未知错误";
      setMsg("installPkgMsg", "读取安装包失败：" + state.installPkgError, "err");
      updateInstallHints();
      updateInstallButtons();
    }
  }

  // ---- 安装包弹窗列表 ----
  function renderInstallPackages() {
    const table = $("installPkgTable");
    if (!table) return;
    const d = state.installPkgs;
    const pkgs = (d && d.packages) || [];
    const builds = (d && d.builds) || [];
    const s = (d && d.summary) || {};
    const lim = installLimits();
    const total = Number(s.total_bytes != null
      ? s.total_bytes
      : pkgs.reduce((a, p) => a + Number(p.size || 0), 0));
    const cap = Number(lim.total_max_bytes || 2 * 1024 * 1024 * 1024);
    const buildCount = Number(s.builds != null ? s.builds : builds.length);
    const pkgCount = Number(s.packages != null ? s.packages : pkgs.length);
    const sumEl = $("installPkgSummary");
    if (sumEl) {
      sumEl.textContent = buildCount + " 个构建 / " + pkgCount + " 个安装包 · 占用 " +
        fmtBytes(total) + " / " + fmtBytes(cap);
    }
    const body = table.querySelector("tbody");
    if (!body) return;
    if (!pkgs.length) {
      body.innerHTML = '<tr><td colspan="6" class="ot-empty install-pkg-empty">还没有安装包，点击上方区域或拖入文件上传</td></tr>';
      return;
    }
    const buildOrder = {};
    builds.forEach((b, i) => { buildOrder[String(b.build)] = i; });
    const archOrder = installArchOrder();
    const archRank = (a) => {
      const i = archOrder.indexOf(String(a || ""));
      return i >= 0 ? i : archOrder.length;
    };
    const fmtRank = (f) => (INSTALL_FORMAT_RANK[f] == null ? 9 : INSTALL_FORMAT_RANK[f]);
    const sorted = pkgs.slice().sort((a, b) => {
      const ia = buildOrder[String(a.build)] != null ? buildOrder[String(a.build)] : 999;
      const ib = buildOrder[String(b.build)] != null ? buildOrder[String(b.build)] : 999;
      if (ia !== ib) return ia - ib;
      const aa = archRank(a.arch), ab = archRank(b.arch);
      if (aa !== ab) return aa - ab;
      const fa = fmtRank(a.format), fb = fmtRank(b.format);
      if (fa !== fb) return fa - fb;
      return String(a.filename || "").localeCompare(String(b.filename || ""));
    });
    const busy = state.installUploading || state.installPkgBusy;
    body.innerHTML = sorted.map((p) => {
      const fname = p.filename || p.source || p.name || "";
      const verTxt = p.pkg_version || p.build_label || "—";
      const revTxt = "rev " + (p.rev != null && p.rev !== "" ? esc(String(p.rev)) : "—");
      const uploader = p.uploaded_by ? "上传人：" + p.uploaded_by : "";
      return "<tr>" +
        '<td class="install-pkg-main" title="' + esc(fname) + '">' +
          '<div class="install-pkg-ver">' + esc(verTxt) + "</div>" +
          (fname ? '<div class="install-pkg-sub">' + esc(fname) + "</div>" : "") +
          '<div class="install-pkg-sub">' + revTxt + "</div>" +
        "</td>" +
        "<td>" + esc(p.arch || "—") + "</td>" +
        "<td>" + esc(p.format || "—") + "</td>" +
        '<td class="num">' + esc(fmtBytes(p.size)) + "</td>" +
        '<td title="' + esc(uploader) + '">' + esc(fmtTime(p.uploaded_at)) + "</td>" +
        '<td class="install-pkg-op"><button type="button" class="ot-btn small danger" data-pkg-delete="' +
          esc(p.id) + '"' + (busy ? " disabled" : "") + ">删除</button></td>" +
        "</tr>";
    }).join("");
  }

  // ---- 提示 / 摘要 / 按钮 ----
  function setInstallHint(id, text, kind) {
    const el = $(id);
    if (!el) return;
    el.textContent = text || "";
    el.className = "ot-msg" + (kind ? " " + kind : "");
    el.hidden = !text;
  }
  function setInstallCapHint(text, kind) {
    const el = $("installCapHint");
    if (!el) return;
    el.textContent = text || "";
    el.className = "install-cap" + (kind ? " " + kind : "");
    el.hidden = !text;
  }
  function updateInstallCoverageHint() {
    if (!state.installPkgs) { setInstallHint("installCoverageHint", "", ""); return; }
    if (state.installPkgError && !installBuilds().length) {
      setInstallHint("installCoverageHint",
        "读取安装包列表失败：" + state.installPkgError + "；请刷新页面重试。", "err");
      return;
    }
    if (!installBuilds().length) {
      setInstallHint("installCoverageHint",
        "还没有安装包：点击「上传安装包」上传官方 .rpm / .deb / deepflow-agent-*.zip（仅 systemd 版）；安装时会按目标架构与包管理器自动匹配同一构建的安装包。",
        "warn");
      return;
    }
    const cur = selectedInstallBuildInfo();
    if (!cur.build || !cur.info) {
      setInstallHint("installCoverageHint", "请选择要安装的构建。", "warn");
      return;
    }
    const arches = cur.info.arches || {};
    // 覆盖提示只检查架构覆盖（x86_64 / aarch64）；格式覆盖已体现在安装包下拉选项中，
    // 缺对应格式的逐节点失败提示由检测 / 安装结果给出，避免只上传 rpm 时也常驻告警。
    const missing = [];
    installArchOrder().forEach((a) => {
      if (!(arches[a] || []).length) missing.push(a);
    });
    if (!missing.length) {
      // 架构覆盖齐全时隐藏，避免常驻噪音；构建覆盖已体现在安装包下拉选项中。
      setInstallHint("installCoverageHint", "", "");
      return;
    }
    const label = cur.info.label || cur.build;
    setInstallHint("installCoverageHint",
      "所选构建 " + label + " 缺少 " + missing.join(" / ") +
      " 架构安装包；对应架构的目标节点会在检测 / 安装时逐条失败，请先上传该架构的安装包（缺对应 rpm / deb 格式的目标也会逐节点提示）。",
      "warn");
  }
  function updateInstallEnvHint() {
    const env = state.envs.find((e) => String(e.id) === String(state.envId)) || null;
    if (!state.envId || !env) {
      setInstallHint("installEnvHint",
        "尚未配置 DeepFlow 环境：请先按首页引导创建环境；安装包管理仍可使用。", "warn");
      return;
    }
    const envName = env.name || env.id || state.envId;
    const envVer = String(env.version || "") || "未知";
    setInstallHint("installEnvHint",
      "当前环境 " + envName + " · 环境配置版本 " + envVer +
      "（请确认安装包版本不高于 DeepFlow Server 版本）", "");
  }
  function updateInstallCapHint() {
    const caps = state.installPkgs && state.installPkgs.capabilities;
    if (!caps) {
      if (state.installPkgError) {
        setInstallCapHint("读取安装包 / 平台 SSH 能力失败：" + state.installPkgError + "；请刷新页面重试。", "err");
      } else {
        setInstallCapHint("正在检测平台 SSH 能力…（不影响安装包上传 / 管理）", "");
      }
      return;
    }
    if (caps.ready) {
      const sshTxt = caps.ssh
        ? "SSH 可用：" + caps.ssh + (caps.ssh_version ? "（OpenSSH " + caps.ssh_version + "）" : "")
        : "SSH 可用";
      setInstallCapHint(sshTxt + " · 平台 " + (caps.platform || "—"), "");
    } else {
      setInstallCapHint("当前无法远程安装：" + (caps.reason || "运行环境不支持 SSH 密码登录") +
        "；仍可使用下方「生成手动安装脚本」。", "err");
    }
  }
  // ---- 节点组 / 节点编辑 / 四标签页 / 安装日志与报告辅助 ----
  const INSTALL_TABS = ["nodes", "install", "reports", "scripts"];
  const INSTALL_TAB_LABEL = { nodes: "节点", install: "安装", reports: "报告", scripts: "脚本" };
  const INSTALL_LOG_RENDER_MAX = 1500;
  const INSTALL_REPORT_LOG_RENDER_MAX = 3000;
  const INSTALL_NODE_MAX = 200;

  function installPanelMsg(id, text, kind) {
    setMsg(id, text || "", kind || "");
  }
  function installTabFromHash() {
    const h = (location.hash || "").replace(/^#/, "");
    return INSTALL_TABS.includes(h) ? h : "";
  }
  function fmtClock(ms) {
    const d = new Date(Number(ms) || Date.now());
    const p = (x) => String(x).padStart(2, "0");
    return p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
  }
  function fmtDuration(ms) {
    const n = Number(ms);
    if (!isFinite(n) || n < 0) return "—";
    if (n < 1000) return Math.round(n) + " ms";
    const s = n / 1000;
    if (s < 60) return (Math.round(s * 10) / 10) + " 秒";
    const m = Math.floor(s / 60);
    const rs = Math.round(s - m * 60);
    return m + " 分 " + rs + " 秒";
  }
  function splitControllers(raw) {
    return String(raw == null ? "" : raw).split(/[\s,，;；]+/).map((x) => x.trim()).filter(Boolean);
  }
  function nodeGroupById(id) {
    return (state.nodeGroups || []).find((g) => String(g.id) === String(id)) || null;
  }
  function currentInstallNodeGroup() {
    return nodeGroupById(state.installNodeGroupId);
  }
  function copyNode(n) {
    return { host: String((n && n.host) || "").trim(), port: Number((n && n.port) || 22) || 22,
             user: String((n && n.user) || "root").trim() || "root" };
  }
  function setNodeSaveState(kind, text) {
    const el = $("nodeSaveState");
    if (!el) return;
    el.className = "inst-save-state" + (kind ? " is-" + kind : "");
    el.textContent = text || "";
  }
  function selectNodeGroupLocal(id) {
    state.nodeGroupId = String(id || "");
    state.nodeEditing = null;
    state.nodeEditMsg = "";
    state.nodeEditIdx = null;
    state.nodeEditDraft = null;
    const g = nodeGroupById(state.nodeGroupId);
    state.nodeNodes = g ? (g.nodes || []).map(copyNode) : [];
    if (!state.installNodeGroupId || !nodeGroupById(state.installNodeGroupId)) {
      state.installNodeGroupId = state.nodeGroups && state.nodeGroups.length
        ? String(state.nodeGroups[0].id) : "";
    }
  }
  function renderNodeGroups() {
    const box = $("nodeGroupList");
    if (!box) return;
    const gs = state.nodeGroups || [];
    if (!gs.length) {
      box.innerHTML = '<div class="inst-empty">还没有节点组，先在上方新建。</div>';
      return;
    }
    box.innerHTML = gs.map((g) => {
      const on = String(g.id) === String(state.nodeGroupId);
      const n = (g.nodes || []).length;
      const upd = g.updated_at ? fmtTime(g.updated_at).slice(5, 16) : "";
      return '<div class="node-group-item' + (on ? " is-active" : "") +
        '" data-ng-pick="' + esc(g.id) + '" role="button" tabindex="0" aria-pressed="' +
        (on ? "true" : "false") + '">' +
        '<div class="node-group-main"><span class="node-group-name">' + esc(g.name || "未命名") +
        '</span><span class="node-group-meta">' + esc(String(n)) + " 台" +
        (upd ? " · 更新 " + esc(upd) : "") + "</span></div>" +
        '<button type="button" class="ot-btn small danger" data-ng-delete="' + esc(g.id) +
        '" aria-label="删除节点组 ' + esc(g.name || "") + '">删除</button></div>';
    }).join("");
  }
  function renderNodes() {
    const g = nodeGroupById(state.nodeGroupId);
    const empty = $("nodeEmpty");
    const editor = $("nodeEditor");
    const title = $("nodeGroupTitle");
    const cnt = $("nodeCount");
    if (cnt) cnt.textContent = String((state.nodeNodes || []).length) + " 台";
    if (!g) {
      if (empty) { empty.hidden = false; empty.textContent = "请先在左侧新建或选择一个节点组，再添加节点。"; }
      if (editor) editor.hidden = true;
      const box0 = $("nodeList");
      if (box0) box0.innerHTML = "";
      return;
    }
    if (empty) empty.hidden = true;
    if (editor) editor.hidden = false;
    if (title && document.activeElement !== title) title.value = g.name || "";
    const box = $("nodeList");
    if (!box) return;
    const rows = state.nodeNodes || [];
    if (!rows.length && state.nodeEditing == null) {
      box.innerHTML = '<div class="inst-empty">该节点组还没有节点：在上方粘贴 IP 并点击「解析并添加节点」。</div>';
      return;
    }
    box.innerHTML = rows.map((n, idx) => {
      if (state.nodeEditing === idx) {
        const err = state.nodeEditIdx === idx ? (state.nodeEditMsg || "") : "";
        // 校验失败时保留用户刚输入的草稿，避免重渲染把输入回退成旧值。
        const d = state.nodeEditDraft || n;
        return '<div class="node-item is-editing" data-nidx="' + idx + '">' +
          '<div class="node-item-edit"><div class="node-item-edit-grid">' +
          '<label class="ot-field"><span>IP / 主机名</span><input type="text" data-nfield="host" value="' +
          esc(d.host == null ? "" : d.host) + '" autocomplete="off" spellcheck="false"></label>' +
          '<label class="ot-field"><span>SSH 端口</span><input type="number" data-nfield="port" min="1" max="65535" value="' +
          esc(d.port == null ? "" : d.port) + '"></label>' +
          '<label class="ot-field"><span>用户名</span><input type="text" data-nfield="user" value="' +
          esc(d.user == null ? "root" : d.user) + '" autocomplete="off" spellcheck="false"></label>' +
          "</div>" +
          (err ? '<div class="node-item-msg is-bad">' + esc(err) + "</div>" : "") +
          '<div class="ot-row node-item-edit-ops"><button type="button" class="ot-btn small primary" data-ndone="' +
          idx + '">完成</button><button type="button" class="ot-btn small danger" data-nremove="' + idx +
          '">移除</button><span class="ot-hint">Enter / Esc 保存；校验失败会留在编辑状态。</span></div></div></div>';
      }
      return '<div class="node-item" data-nidx="' + idx + '"><div class="node-item-main">' +
        '<span class="node-item-host">' + esc(installTargetLabel(n)) + "</span>" +
        '<span class="node-user">' + esc(n.user || "root") + "</span>" +
        '<span class="node-item-spacer"></span><span class="node-item-ops">' +
        '<button type="button" class="ot-btn small" data-nedit="' + idx + '">编辑</button>' +
        '<button type="button" class="ot-btn small danger" data-nremove="' + idx + '">移除</button>' +
        "</span></div></div>";
    }).join("");
  }
  async function loadNodeGroups(selectId) {
    try {
      const d = await api("/api/ops-tools/install-node-groups");
      state.nodeGroups = d.groups || [];
      let id = selectId != null ? String(selectId) : String(state.nodeGroupId || "");
      if (!id || !state.nodeGroups.some((g) => String(g.id) === id)) {
        id = state.nodeGroups[0] ? String(state.nodeGroups[0].id) : "";
      }
      selectNodeGroupLocal(id);
      renderNodeGroups();
      renderNodes();
      fillInstallNodeGroupOptions();
      return state.nodeGroups;
    } catch (e) {
      setMsg("nodeGroupMsg", "读取节点组失败：" + ((e && e.message) || "未知错误"), "err");
      return [];
    }
  }
  async function selectNodeGroup(id) {
    if (String(id || "") === String(state.nodeGroupId || "")) return;
    if (state.nodeEditing != null) {
      const ok = await finishNodeEdit();
      if (!ok) return;
    }
    selectNodeGroupLocal(id);
    renderNodeGroups();
    renderNodes();
    fillInstallNodeGroupOptions();
    setMsg("nodeMsg", "");
    setMsg("nodeBulkMsg", "");
  }
  async function saveNodeGroup(extra) {
    const g = nodeGroupById(state.nodeGroupId);
    if (!g || state.nodeSaving) return false;
    const payload = Object.assign({
      id: g.id, name: g.name || "",
      nodes: (state.nodeNodes || []).map((n) => ({ host: n.host, port: Number(n.port) || 22, user: n.user || "root" })),
    }, extra || {});
    state.nodeSaving = true;
    setNodeSaveState("saving", "保存中…");
    try {
      const r = await postJSON("/api/ops-tools/install-node-groups/save", payload);
      state.nodeGroups = r.groups || [];
      const gid = String((r.group && r.group.id) || payload.id || "");
      state.nodeGroupId = gid;
      const ng = nodeGroupById(gid);
      state.nodeNodes = ng ? (ng.nodes || []).map(copyNode) : [];
      state.nodeEditing = null;
      state.nodeEditMsg = "";
      state.nodeEditIdx = null;
      if (!state.installNodeGroupId || !nodeGroupById(state.installNodeGroupId)) {
        state.installNodeGroupId = gid;
      }
      setNodeSaveState("ok", "已保存 " + fmtClock(Date.now()));
      setMsg("nodeMsg", "");
      renderNodeGroups();
      renderNodes();
      fillInstallNodeGroupOptions();
      return true;
    } catch (e) {
      setNodeSaveState("bad", "保存失败");
      setMsg("nodeMsg", (e && e.message) || "保存节点组失败", "err");
      await loadNodeGroups(state.nodeGroupId);
      return false;
    } finally {
      state.nodeSaving = false;
    }
  }
  async function createNodeGroup() {
    if (state.nodeSaving) return;
    const inp = $("nodeGroupName");
    const name = String((inp && inp.value) || "").trim();
    if (!name) { setMsg("nodeGroupMsg", "请填写节点组名称。", "err"); return; }
    if (name.length > 64) { setMsg("nodeGroupMsg", "节点组名称不能超过 64 个字符。", "err"); return; }
    if ((state.nodeGroups || []).some((g) => String(g.name || "").trim().toLowerCase() === name.toLowerCase())) {
      setMsg("nodeGroupMsg", "节点组名称已存在，请换一个名称。", "err");
      return;
    }
    state.nodeSaving = true;
    setMsg("nodeGroupMsg", "");
    try {
      const r = await postJSON("/api/ops-tools/install-node-groups/save", { name });
      state.nodeGroups = r.groups || [];
      if (inp) inp.value = "";
      const gid = (r.group && r.group.id) || "";
      if (gid) state.installNodeGroupId = String(gid);
      selectNodeGroupLocal(gid);
      renderNodeGroups();
      renderNodes();
      fillInstallNodeGroupOptions();
      setMsg("nodeGroupMsg", "已创建节点组「" + ((r.group && r.group.name) || name) + "」，请在右侧添加节点。", "ok");
    } catch (e) {
      setMsg("nodeGroupMsg", (e && e.message) || "创建节点组失败", "err");
    } finally {
      state.nodeSaving = false;
    }
  }
  async function deleteNodeGroup(id) {
    const g = nodeGroupById(id);
    if (!g || state.nodeSaving) return;
    if (state.nodeEditing != null && String(state.nodeGroupId) === String(id)) {
      const ok0 = await finishNodeEdit();
      if (!ok0) return;
    }
    const n = (g.nodes || []).length;
    const ok = await confirmAction("删除节点组",
      "将删除节点组「" + (g.name || "未命名") + "」及其 " + n + " 个节点；历史安装报告不受影响。\n" +
      "正在被检测 / 安装任务使用的节点组不能删除。", "删除");
    if (!ok) return;
    state.nodeSaving = true;
    try {
      const r = await postJSON("/api/ops-tools/install-node-groups/delete", { id: g.id });
      state.nodeGroups = r.groups || [];
      if (String(state.nodeGroupId) === String(g.id)) {
        selectNodeGroupLocal(state.nodeGroups[0] ? state.nodeGroups[0].id : "");
      }
      if (String(state.installNodeGroupId) === String(g.id)) {
        state.installNodeGroupId = state.nodeGroups[0] ? String(state.nodeGroups[0].id) : "";
      }
      renderNodeGroups();
      renderNodes();
      fillInstallNodeGroupOptions();
      setMsg("nodeGroupMsg", "已删除节点组「" + (g.name || "未命名") + "」。", "ok");
    } catch (e) {
      setMsg("nodeGroupMsg", (e && e.message) || "删除节点组失败", "err");
    } finally {
      state.nodeSaving = false;
    }
  }
  async function renameNodeGroup() {
    const g = nodeGroupById(state.nodeGroupId);
    const inp = $("nodeGroupTitle");
    if (!g || !inp) return;
    const name = String(inp.value || "").trim();
    if (!name || name === (g.name || "")) { inp.value = g.name || ""; return; }
    if (name.length > 64) {
      setMsg("nodeMsg", "节点组名称不能超过 64 个字符。", "err");
      inp.value = g.name || "";
      return;
    }
    if ((state.nodeGroups || []).some((x) => String(x.id) !== String(g.id) &&
        String(x.name || "").trim().toLowerCase() === name.toLowerCase())) {
      setMsg("nodeMsg", "节点组名称已存在，请换一个名称。", "err");
      inp.value = g.name || "";
      return;
    }
    await saveNodeGroup({ name });
  }
  async function openNodeEdit(idx) {
    if (state.nodeEditing === idx) return;
    if (state.nodeEditing != null) {
      const ok = await finishNodeEdit();
      if (!ok) return;
    }
    const n = state.nodeNodes[idx];
    if (!n) return;
    state.nodeEditing = idx;
    state.nodeEditIdx = idx;
    state.nodeEditMsg = "";
    state.nodeEditDraft = { host: n.host || "", port: n.port == null ? 22 : n.port, user: n.user || "root" };
    setMsg("nodeMsg", "");
    renderNodes();
    const row = pageQuery("#nodeList .node-item.is-editing");
    if (row) {
      try { row.scrollIntoView({ block: "nearest", behavior: "smooth" }); } catch (e) {}
      const inp = row.querySelector('[data-nfield="host"]');
      if (inp) { inp.focus(); try { inp.select(); } catch (e) {} }
    }
  }
  function pageQuery(sel) {
    try { return document.querySelector(sel); } catch (e) { return null; }
  }
  async function finishNodeEdit() {
    if (state.nodeEditing == null) return true;
    const idx = state.nodeEditing;
    const row = pageQuery('#nodeList .node-item[data-nidx="' + idx + '"]');
    if (!row) { state.nodeEditing = null; return true; }
    const val = (f) => {
      const el = row.querySelector('[data-nfield="' + f + '"]');
      return el ? String(el.value == null ? "" : el.value) : "";
    };
    const host = val("host").trim().replace(/^\[|\]$/g, "");
    const portRaw = val("port").trim();
    const user = val("user").trim() || "root";
    let err = "";
    if (!host) err = "IP / 主机名不能为空";
    else if (!installHostValid(host)) err = "IP / 主机名格式无效：" + host;
    else if (!/^\d+$/.test(portRaw) || Number(portRaw) < 1 || Number(portRaw) > 65535) err = "SSH 端口需为 1-65535 的数字";
    else if (!INSTALL_USER_RE.test(user)) err = "用户名格式无效：" + user;
    else {
      const key = installTargetKey(host, Number(portRaw)).toLowerCase();
      for (let i = 0; i < state.nodeNodes.length; i++) {
        if (i === idx) continue;
        if (installTargetKey(state.nodeNodes[i].host, state.nodeNodes[i].port).toLowerCase() === key) {
          err = "节点重复：" + host + ":" + Number(portRaw) + "（同一主机端口只需保留一个）";
          break;
        }
      }
    }
    if (err) {
      state.nodeEditMsg = err;
      state.nodeEditIdx = idx;
      state.nodeEditDraft = { host: val("host"), port: val("port"), user: val("user") };
      setMsg("nodeMsg", err, "err");
      renderNodes();
      return false;
    }
    state.nodeNodes[idx] = { host, port: Number(portRaw), user };
    state.nodeEditing = null;
    state.nodeEditMsg = "";
    state.nodeEditIdx = null;
    state.nodeEditDraft = null;
    setMsg("nodeMsg", "");
    const ok = await saveNodeGroup();
    if (!ok) {
      state.nodeEditing = idx;
      state.nodeEditIdx = idx;
      state.nodeEditMsg = "保存失败，请检查后重试";
      state.nodeEditDraft = { host: val("host"), port: val("port"), user: val("user") };
      renderNodes();
      return false;
    }
    return true;
  }
  async function flushNodeEdit() {
    if (state.nodeEditing == null) return true;
    return await finishNodeEdit();
  }
  async function removeNode(idx) {
    if (state.nodeEditing != null && state.nodeEditing !== idx) {
      const ok0 = await finishNodeEdit();
      if (!ok0) return;
    }
    if (state.nodeEditing === idx) {
      state.nodeEditing = null;
      state.nodeEditMsg = "";
      state.nodeEditIdx = null;
    }
    const n = state.nodeNodes[idx];
    if (!n) return;
    state.nodeNodes.splice(idx, 1);
    if (state.nodeEditing != null && state.nodeEditing > idx) state.nodeEditing--;
    const ok = await saveNodeGroup();
    if (ok) setMsg("nodeMsg", "已移除节点 " + installTargetLabel(n) + "。", "ok");
  }
  function parseNodeLines(text, defs) {
    const rows = [];
    const errors = [];
    const lines = String(text || "").split(/\r?\n/);
    lines.forEach((raw, i) => {
      const line = raw.trim();
      if (!line || line.charAt(0) === "#") return;
      const lineNo = i + 1;
      let user = defs.user;
      let rest = line;
      const at = rest.indexOf("@");
      if (at >= 0) {
        user = rest.slice(0, at).trim();
        rest = rest.slice(at + 1).trim();
      }
      let host = rest;
      let port = defs.port;
      if (rest.charAt(0) === "[") {
        const close = rest.indexOf("]");
        if (close < 0) { errors.push("第 " + lineNo + " 行 IPv6 地址缺少 ]"); return; }
        host = rest.slice(1, close).trim();
        const tail = rest.slice(close + 1).trim();
        if (tail) {
          if (tail.charAt(0) !== ":") { errors.push("第 " + lineNo + " 行格式错误：" + line); return; }
          port = tail.slice(1).trim();
        }
      } else {
        const c1 = rest.indexOf(":");
        const c2 = rest.lastIndexOf(":");
        if (c1 >= 0 && c1 === c2) {
          host = rest.slice(0, c1).trim();
          port = rest.slice(c1 + 1).trim();
        } else {
          host = rest.trim();
        }
      }
      host = host.replace(/^\[|\]$/g, "");
      if (!host) { errors.push("第 " + lineNo + " 行缺少 IP / 主机名：" + line); return; }
      if (!installHostValid(host)) { errors.push("第 " + lineNo + " 行主机格式无效：" + line); return; }
      if (!user || !INSTALL_USER_RE.test(user)) { errors.push("第 " + lineNo + " 行用户名格式无效：" + line); return; }
      const portNum = Number(port);
      if (!Number.isInteger(portNum) || portNum < 1 || portNum > 65535) {
        errors.push("第 " + lineNo + " 行 SSH 端口无效（需 1-65535）：" + line);
        return;
      }
      rows.push({ host, port: portNum, user });
    });
    return { rows, errors };
  }
  async function addNodesBulk() {
    if (state.nodeEditing != null) {
      const ok0 = await finishNodeEdit();
      if (!ok0) return;
    }
    if (!nodeGroupById(state.nodeGroupId)) { setMsg("nodeMsg", "请先创建或选择节点组。", "err"); return; }
    if (state.nodeSaving) return;
    const text = $("nodeBulkText") ? ($("nodeBulkText").value || "") : "";
    if (!text.trim()) {
      setMsg("nodeBulkMsg", "请粘贴目标节点，每行一个（如 10.0.0.11、10.0.0.12:2222、root@10.0.0.13）。", "err");
      return;
    }
    const portRaw = (($("nodeDefaultPort") && $("nodeDefaultPort").value) || "22").trim();
    const defPort = /^\d+$/.test(portRaw) ? Number(portRaw) : NaN;
    if (!Number.isInteger(defPort) || defPort < 1 || defPort > 65535) {
      setMsg("nodeBulkMsg", "默认 SSH 端口需为 1-65535 的数字。", "err");
      return;
    }
    const defUser = ((($("nodeDefaultUser") && $("nodeDefaultUser").value) || "root").trim()) || "root";
    if (!INSTALL_USER_RE.test(defUser)) { setMsg("nodeBulkMsg", "默认用户名格式无效。", "err"); return; }
    const parsed = parseNodeLines(text, { port: defPort, user: defUser });
    if (parsed.errors.length) {
      setMsg("nodeBulkMsg", parsed.errors.join("；") + "。请修正后重试（本次未添加任何节点）。", "err");
      return;
    }
    const seen = new Set((state.nodeNodes || []).map((n) => installTargetKey(n.host, n.port).toLowerCase()));
    const add = [];
    const dup = [];
    parsed.rows.forEach((n) => {
      const key = installTargetKey(n.host, n.port).toLowerCase();
      if (seen.has(key)) { dup.push(n.host + ":" + n.port); return; }
      seen.add(key);
      add.push(n);
    });
    if (!add.length) {
      setMsg("nodeBulkMsg", dup.length ? "节点均已存在，已跳过：" + dup.slice(0, 5).join("、") + (dup.length > 5 ? " 等" : "") + "。" : "没有可添加的新节点。", "warn");
      return;
    }
    if ((state.nodeNodes || []).length + add.length > INSTALL_NODE_MAX) {
      setMsg("nodeBulkMsg", "节点组最多 " + INSTALL_NODE_MAX + " 个节点（当前 " + state.nodeNodes.length +
        " 个，本次解析 " + add.length + " 个）；请减少后重试。", "err");
      return;
    }
    const oldNodes = state.nodeNodes.slice();
    state.nodeNodes = oldNodes.concat(add);
    const ok = await saveNodeGroup();
    if (ok) {
      if ($("nodeBulkText")) $("nodeBulkText").value = "";
      setMsg("nodeBulkMsg", "");
      setMsg("nodeMsg", "已添加 " + add.length + " 个节点" +
        (dup.length ? "（跳过已存在 " + dup.length + " 个）" : "") + "，已保存。", dup.length ? "warn" : "ok");
    }
  }
  function resetScriptResult() {
    state.installScript = "";
    if ($("scriptResult")) $("scriptResult").hidden = true;
    if ($("scriptEmpty")) $("scriptEmpty").hidden = false;
    if ($("scriptActions")) $("scriptActions").hidden = true;
    if ($("scriptYaml")) $("scriptYaml").textContent = "";
    if ($("scriptContent")) $("scriptContent").textContent = "";
    if ($("scriptNotes")) $("scriptNotes").textContent = "";
  }
  function clearInstallSecrets() {
    ["installPassword", "installSudoPassword"].forEach((id) => {
      const el = $(id);
      if (el) el.value = "";
    });
    state.installPassword = "";
    state.installSudoPassword = "";
  }
  async function selectInstallTab(name, opts) {
    opts = opts || {};
    if (!INSTALL_TABS.includes(name)) name = "nodes";
    // 离开节点页（包括再次点击当前「节点」标签）前先保存/校验未完成的编辑，避免输入被覆盖。
    if (state.installTab === "nodes" && state.nodeEditing != null) {
      const ok = await flushNodeEdit();
      if (!ok) return;
    }
    state.installTab = name;
    document.querySelectorAll("#instTabs .ot-tab").forEach((b) => {
      const on = b.dataset.itab === name;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    ["nodes", "install", "reports", "scripts"].forEach((t) => {
      const p = $("instPane" + t.charAt(0).toUpperCase() + t.slice(1));
      if (p) p.hidden = t !== name;
    });
    if (!opts.initial) {
      try { history.replaceState(null, "", "#" + name); } catch (e) {}
    }
    if (name === "nodes") {
      if (!(state.nodeGroups || []).length) await loadNodeGroups();
      else { renderNodeGroups(); renderNodes(); }
      fillInstallNodeGroupOptions();
    } else if (name === "install") {
      if (!state.installJob) resetInstallLogView();
      fillInstallNodeGroupOptions();
      updateInstallHints();
      if (state.envId && !state.installPkgs) loadInstallPackages().catch(() => {});
      if (state.envId && !state.agents) {
        try { await loadAgentsData(); renderInstallControls(); } catch (e) {}
      }
      // 切回安装页时顺便发现其它会话 / 其它标签页发起的运行中任务（不阻塞标签切换）。
      if (state.envId) refreshInstallJob();
    } else if (name === "reports") {
      await loadInstallReports(opts.recordId || "");
    } else if (name === "scripts") {
      await ensureScriptControls();
      updateInstallButtons();
    }
  }
  function renderScriptControls() {
    const d = state.agents;
    const gsel = $("scriptGroup");
    if (!gsel) return;
    const prev = gsel.value;
    const groups = ((d && d.groups) || []).slice();
    const isDefault = (g) => String(g.name || "").trim().toLowerCase() === "default";
    const defGroup = groups.find(isDefault) || null;
    const others = groups.filter((g) => g !== defGroup);
    const defLabel = "Default（默认组）" + (defGroup && defGroup.short_uuid ? " · " + defGroup.short_uuid : "");
    gsel.innerHTML = '<option value="">' + esc(defLabel) + "</option>" +
      others.map((g) => '<option value="' + esc(g.short_uuid || "") + '">' + esc(g.name) + " · " +
        esc(g.short_uuid || "") + (g.count != null ? " · " + g.count + " 个" : "") + "</option>").join("");
    gsel.value = (prev && others.some((g) => String(g.short_uuid || "") === String(prev))) ? prev : "";
    const cin = $("scriptControllers");
    if (cin && cin.dataset.env !== state.envId) {
      cin.dataset.env = state.envId;
      cin.value = ((d && d.controllers) || []).filter((c) => c.ip).map((c) => c.ip).join(",");
    }
    const pin = $("scriptPort");
    if (pin && !pin.value) pin.value = String(INSTALL_PORT_DEFAULT);
  }
  async function ensureScriptControls() {
    if (state.envId && !state.agents) {
      try { await loadAgentsData(); renderInstallControls(); } catch (e) {}
    }
    renderScriptControls();
  }

  // ---- 上传 / 删除安装包 ----
  function validateInstallPkg(file) {
    const lim = installLimits();
    const maxBytes = Number(lim.max_bytes || 200 * 1024 * 1024);
    const totalMax = Number(lim.total_max_bytes || 2 * 1024 * 1024 * 1024);
    if (!file) return "请选择要上传的安装包文件（.rpm / .deb / 官方 deepflow-agent-*.zip）。";
    const name = String(file.name || "");
    const low = name.toLowerCase();
    if (!name) return "文件名无效，请重命名后重试。";
    if (/\.(tar\.gz|tgz|tar)$/.test(low)) {
      return "暂不支持二进制 tar.gz / tar 安装包；请上传官方 rpm / deb 文件，或包含它们的 deepflow-agent-rpm.zip / deepflow-agent-deb.zip。";
    }
    if (!/\.(rpm|deb|zip)$/.test(low)) {
      return "仅支持 .rpm / .deb 安装包，或官方 deepflow-agent-rpm.zip / deepflow-agent-deb.zip；不支持该文件类型。";
    }
    if (low.endsWith(".deb") && low.indexOf("upstart") >= 0) {
      return "该 .deb 是 upstart 版本；当前仅支持 systemd 主机，请上传 *.systemd.deb 或官方 deepflow-agent-deb.zip。";
    }
    if (file.size <= 0) return "安装包文件为空，请重新选择。";
    if (file.size > maxBytes) {
      return "安装包 " + fmtBytes(file.size) + " 超过单包上限 " + fmtBytes(maxBytes) + "，请压缩后重试。";
    }
    const used = Number((state.installPkgs && state.installPkgs.summary &&
      state.installPkgs.summary.total_bytes) || 0);
    if (used + file.size > totalMax) {
      return "安装包存储空间不足：总上限 " + fmtBytes(totalMax) + "，当前已用约 " +
        fmtBytes(used) + "；请先删除旧安装包。";
    }
    return "";
  }
  function setInstallUploadProgress(pct, loaded, total, text) {
    const wrap = $("installPkgProgress");
    const bar = $("installPkgProgressBar");
    const txt = $("installPkgProgressText");
    if (!wrap || !bar || !txt) return;
    wrap.hidden = false;
    const p = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
    bar.style.width = p + "%";
    txt.textContent = text || ("上传中 " + p + "% · " + fmtBytes(loaded) + " / " + fmtBytes(total));
  }
  function hideInstallUploadProgress() {
    const wrap = $("installPkgProgress");
    if (!wrap) return;
    wrap.hidden = true;
    const bar = $("installPkgProgressBar");
    const txt = $("installPkgProgressText");
    if (bar) bar.style.width = "0%";
    if (txt) txt.textContent = "";
  }
  function uploadInstallPkgXhr(file, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      let lastLoaded = 0;
      const url = "/api/ops-tools/agent-packages/upload?filename=" + enc(file.name);
      xhr.open("POST", url, true);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.upload.onprogress = (ev) => {
        lastLoaded = ev.loaded || 0;
        if (onProgress) onProgress(ev.lengthComputable ? (ev.loaded / ev.total * 100) : 0, lastLoaded, file.size, false);
      };
      xhr.upload.onload = () => {
        lastLoaded = file.size;
        if (onProgress) onProgress(100, file.size, file.size, true);
      };
      xhr.onload = () => {
        let j = null;
        try { j = JSON.parse(xhr.responseText || "{}"); } catch (e) {}
        if (xhr.status === 401) {
          location.href = "/?login=1";
          reject(new Error("登录已失效，请重新登录后重试。"));
          return;
        }
        if (xhr.status >= 200 && xhr.status < 300 && j && j.ok !== false) {
          resolve(j);
          return;
        }
        let msg = (j && (j.error || j.message)) || "";
        if (!msg) {
          if (xhr.status === 413) {
            msg = "安装包超过服务器允许的上传大小（HTTP 413），已发送 " +
              fmtBytes(lastLoaded) + " / " + fmtBytes(file.size);
          } else if (xhr.status === 0) {
            msg = "上传中断：网络连接失败或服务器提前关闭连接，已发送 " +
              fmtBytes(lastLoaded) + " / " + fmtBytes(file.size);
          } else {
            msg = "上传失败（HTTP " + xhr.status + "），已发送 " + fmtBytes(lastLoaded) +
              " / " + fmtBytes(file.size) + "；请检查服务端日志后重试。";
          }
        }
        reject(new Error(msg));
      };
      xhr.onerror = () => {
        reject(new Error("上传中断：网络连接失败或服务器提前关闭连接（已发送 " +
          fmtBytes(lastLoaded) + " / " + fmtBytes(file.size) +
          "）；大文件请检查网络、反向代理超时或上传大小限制后重试。"));
      };
      xhr.onabort = () => reject(new Error("上传已取消（已发送 " + fmtBytes(lastLoaded) + " / " + fmtBytes(file.size) + "）。"));
      xhr.ontimeout = () => reject(new Error("上传超时（已发送 " + fmtBytes(lastLoaded) + " / " + fmtBytes(file.size) + "），请检查网络后重试。"));
      xhr.send(file);
    });
  }
  async function uploadInstallPackageFiles(files) {
    const list = Array.prototype.slice.call(files || []).filter(Boolean);
    if (!list.length) return;
    if (state.installUploading || state.installPkgBusy) return;
    state.installUploading = true;
    setMsg("installPkgMsg", "");
    updateInstallButtons();
    let okCount = 0;
    const failed = [];
    const uploadedNames = [];
    const totalFiles = list.length;
    try {
      for (let i = 0; i < totalFiles; i++) {
        const file = list[i];
        const tag = "第 " + (i + 1) + " / " + totalFiles + " 个";
        const pre = validateInstallPkg(file);
        if (pre) {
          failed.push((file && file.name ? file.name : "未命名文件") + "：" + pre);
          continue;
        }
        setInstallUploadProgress(0, 0, file.size,
          tag + " · " + file.name + " · 0% · 0 B / " + fmtBytes(file.size));
        try {
          const r = await uploadInstallPkgXhr(file, (pct, loaded, total, processing) => {
            if (processing) {
              setInstallUploadProgress(100, file.size, file.size,
                tag + " · " + file.name + " · 上传完成，正在解析安装包… 100%");
            } else {
              const p = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
              setInstallUploadProgress(p, loaded, total,
                tag + " · " + file.name + " · " + p + "% · " + fmtBytes(loaded) + " / " + fmtBytes(total));
            }
          });
          if (!r || r.ok === false) {
            throw new Error((r && (r.error || r.message)) || "上传失败：服务端返回了无法识别的结果。");
          }
          okCount++;
          uploadedNames.push((r.package && r.package.filename) || file.name);
          applyInstallPkgView(r);
        } catch (e) {
          failed.push(file.name + "：" + ((e && e.message) ? e.message : "未知错误"));
        }
      }
      // 全部结束后再刷新一次视图，保持与后端一致（部分失败也刷新）。
      try { await loadInstallPackages(); } catch (e) {}
      const msgParts = [];
      if (okCount) {
        msgParts.push("已上传 " + okCount + " 个安装包" +
          (uploadedNames.length ? "（" + uploadedNames.slice(0, 4).join("、") +
            (uploadedNames.length > 4 ? " 等" : "") + "）" : ""));
      }
      // 失败原因来自前端校验或后端 error，可能自带句号 / 分号；拼接前去掉尾部标点，避免出现「。。」「。；」。
      const stripTail = (s) => String(s == null ? "" : s).replace(/[。；;.，,\s]+$/, "");
      if (failed.length) {
        msgParts.push("失败 " + failed.length + " 个：" + failed.map(stripTail).join("；"));
      }
      const kind = failed.length ? (okCount ? "warn" : "err") : "ok";
      setMsg("installPkgMsg", stripTail(msgParts.join("；")) + "。", kind);
    } finally {
      state.installUploading = false;
      hideInstallUploadProgress();
      updateInstallHints();
      updateInstallButtons();
    }
  }
  async function deleteInstallPackage(id, btn) {
    if (state.installPkgBusy || state.installUploading) return;
    const pkg = installAllPackages().find((p) => String(p.id) === String(id));
    if (!pkg) {
      setMsg("installPkgMsg", "安装包不存在或列表已刷新，请重试。", "err");
      return;
    }
    const label = pkg.pkg_version || pkg.build_label || "—";
    const ok = await confirmAction("删除安装包",
      "将删除安装包：\n" +
      "包内版本：" + label + (pkg.rev != null && pkg.rev !== "" ? "（rev " + pkg.rev + "）" : "") + "\n" +
      "架构 / 格式：" + (pkg.arch || "—") + " / " + (pkg.format || "—") + "\n" +
      "文件名：" + (pkg.filename || pkg.source || "—") + "\n" +
      "大小：" + fmtBytes(pkg.size) + "\n\n" +
      "删除后无法恢复；正在被检测 / 安装任务使用的安装包不能删除。",
      "删除");
    if (!ok) return;
    state.installPkgBusy = true;
    if (btn) btn.disabled = true;
    updateInstallButtons();
    setMsg("installPkgMsg", "");
    try {
      const r = await postJSON("/api/ops-tools/agent-packages/delete", { id: pkg.id });
      applyInstallPkgView(r);
      setMsg("installPkgMsg", "已删除安装包：" + label + " · " +
        (pkg.arch || "—") + " / " + (pkg.format || "—") + "。", "ok");
    } catch (e) {
      setMsg("installPkgMsg", (e && e.message) || "删除安装包失败。", "err");
      if (btn && btn.isConnected) btn.disabled = false;
    } finally {
      state.installPkgBusy = false;
      updateInstallButtons();
    }
  }
  function openInstallPkgModal() {
    const modal = $("installPkgModal");
    if (!modal) return;
    state.installPkgModalOpen = true;
    modal.hidden = false;
    updateInstallButtons();
    // 打开时刷新一次列表，避免与其它页面 / 期间变更不一致；上传成功会递增 seq 使旧响应失效。
    loadInstallPackages().catch(() => {});
    setTimeout(() => {
      const drop = $("installPkgDrop");
      if (drop && !state.installUploading) drop.focus();
      else { const x = $("installPkgModalX"); if (x) x.focus(); }
    }, 30);
  }
  function closeInstallPkgModal() {
    const modal = $("installPkgModal");
    if (!modal || modal.hidden) return;
    if (state.installUploading) {
      setMsg("installPkgMsg", "正在上传安装包，请等待上传完成后再关闭。", "warn");
      return;
    }
    if (state.installPkgBusy) {
      setMsg("installPkgMsg", "正在处理安装包操作，请稍候再关闭。", "warn");
      return;
    }
    modal.hidden = true;
    state.installPkgModalOpen = false;
    const btn = $("installPkgManageBtn");
    if (btn && btn.focus) btn.focus();
  }

  // ---- 实时日志 / 安装记录与报告 / 安装提交 / 脚本 ----
  function setInstallLogStatus(text, cls) {
    const el = $("installLogStatus");
    if (!el) return;
    el.textContent = text || "待开始";
    el.className = "ot-pill inst-status " + (cls || "is-idle");
  }
  function installLogLineHtml(l) {
    const lvl = ["info", "ok", "warn", "error"].includes(l && l.level) ? l.level : "info";
    const node = (l && l.node) ? String(l.node) : "";
    return '<div class="inst-log-line is-' + lvl + '">' +
      '<span class="inst-log-ts">' + esc(fmtClock(l && l.ts)) + "</span>" +
      '<span class="inst-log-node" title="' + esc(node || "任务") + '">' + esc(node || "任务") + "</span>" +
      '<span class="inst-log-text">' + esc((l && l.text) || "") + "</span></div>";
  }
  function renderInstallLogs(grew) {
    const box = $("installLogList");
    if (!box) return;
    const logs = state.installLogs || [];
    const btnNew = $("installLogNew");
    if (!logs.length) {
      box.innerHTML = '<div class="inst-log-empty">还没有日志：在左侧选择节点组、安装包并填写本次登录密码后，点击「检测节点组」或「开始安装」。</div>';
      state.installLogAutoScroll = true;
      if (btnNew) btnNew.hidden = true;
      return;
    }
    const auto = state.installLogAutoScroll !== false;
    const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
    const prevScroll = box.scrollTop;
    const shown = logs.slice(-INSTALL_LOG_RENDER_MAX);
    let html = "";
    if (logs.length > shown.length) {
      html += '<div class="inst-log-more">仅显示最后 ' + shown.length + " 条，共 " + logs.length +
        " 条；完整日志见安装报告。</div>";
    }
    html += shown.map(installLogLineHtml).join("");
    box.innerHTML = html;
    if (auto || nearBottom) {
      box.scrollTop = box.scrollHeight;
      state.installLogAutoScroll = true;
      if (btnNew) btnNew.hidden = true;
    } else {
      // 用户上滚查看历史时保持原滚动位置（重建 DOM 后恢复），有新日志只提示不跳转。
      box.scrollTop = prevScroll;
      if (grew && btnNew) btnNew.hidden = false;
    }
  }
  function resetInstallLogView() {
    state.installLogs = [];
    state.installLogSeq = -1;
    state.installLogAutoScroll = true;
    state.installJob = null;
    state.installJobRecordId = "";
    setInstallLogStatus("待开始", "is-idle");
    if ($("installLogMeta")) $("installLogMeta").textContent = "尚未开始任务";
    if ($("installLogBar")) $("installLogBar").style.width = "0%";
    if ($("installLogCounts")) $("installLogCounts").textContent = "进度 0 / 0 · 成功 0 · 跳过 0 · 失败 0";
    if ($("installLogSummary")) { $("installLogSummary").textContent = ""; $("installLogSummary").className = "inst-log-summary"; }
    if ($("installLogNew")) $("installLogNew").hidden = true;
    if ($("installReportBtn")) $("installReportBtn").hidden = true;
    const box = $("installLogList");
    if (box) box.innerHTML = '<div class="inst-log-empty">还没有日志：在左侧选择节点组、安装包并填写本次登录密码后，点击「检测节点组」或「开始安装」。</div>';
  }
  function installReportStatus(rec) {
    const st = String((rec && rec.status) || "");
    // 报告详情用 counts，列表 summary 把计数放在顶层（success/skipped/failed），两者都兼容。
    const c = (rec && rec.counts) || rec || {};
    const success = Number(c.success || 0);
    const skipped = Number(c.skipped || 0);
    const failed = Number(c.failed || 0);
    if (st === "running") return { text: "执行中", cls: "is-running" };
    if (st === "interrupted") return { text: "已中断", cls: "is-warn" };
    if (st === "error") return { text: "失败", cls: "is-bad" };
    if (failed <= 0) return { text: "成功", cls: "is-ok" };
    if (success + skipped > 0) return { text: "部分失败", cls: "is-warn" };
    return { text: "失败", cls: "is-bad" };
  }
  function installReportResultRows(rec) {
    const results = Array.isArray(rec && rec.results) ? rec.results : [];
    const targets = Array.isArray(rec && rec.targets) ? rec.targets : [];
    const used = new Set();
    const byKey = {};
    results.forEach((r) => {
      if (!r || r.object == null) return;
      byKey[String(r.object)] = r;
      byKey[String(r.object).replace(/^\[|\]$/g, "")] = r;
    });
    const rows = [];
    targets.forEach((t) => {
      const raw = String(t.host || "").replace(/^\[|\]$/g, "") + ":" + Number(t.port || 22);
      const r = byKey[raw] || byKey[installTargetKey(t.host, t.port)] || null;
      if (r) used.add(r);
      rows.push({ object: installTargetLabel(t), user: t.user || "root", result: r });
    });
    results.forEach((r) => {
      if (used.has(r) || rows.some((x) => x.result === r)) return;
      rows.push({ object: (r && r.object) || "—", user: "—", result: r });
    });
    return rows;
  }
  function installReportSummaryText(rec) {
    const st = installReportStatus(rec);
    const ng = rec.node_group || {};
    const pkg = rec.package || {};
    const vg = rec.vtap_group || {};
    const lines = [
      "安装报告" + (rec.id ? "（" + rec.id + "）" : ""),
      "标题：" + (rec.title || "—"),
      "状态：" + st.text,
      "开始：" + fmtTime(rec.started_at) + (rec.finished_at ? " · 结束：" + fmtTime(rec.finished_at) : "") +
        (rec.duration_ms ? " · 耗时：" + fmtDuration(rec.duration_ms) : ""),
      "环境：" + (rec.env_name || rec.env || "—") + " · 操作人：" + (rec.operator || "—"),
      "节点组：" + (ng.name || "手动目标") + " · " + (rec.counts && rec.counts.total != null ? rec.counts.total : (rec.targets || []).length) + " 台",
      "安装包：" + (pkg.label || "—") + (pkg.build ? "（" + pkg.build + "）" : ""),
      "采集器组：" + (vg.default ? "Default（默认组）" : (vg.name || "—")) + (vg.short_uuid ? " · " + vg.short_uuid : ""),
      "控制器：" + ((rec.controllers || []).join(", ") || "—") + " · 端口 " + (rec.controller_port || INSTALL_PORT_DEFAULT),
      "选项：" + (rec.force ? "强制重装" : "普通安装") + " · " + (rec.overwrite_config ? "覆盖已有配置" : "保留已有配置"),
      "结果：成功 " + Number((rec.counts && rec.counts.success) || 0) +
        "，跳过 " + Number((rec.counts && rec.counts.skipped) || 0) +
        "，失败 " + Number((rec.counts && rec.counts.failed) || 0),
    ];
    if (rec.message) lines.push("说明：" + rec.message);
    lines.push("逐节点结果：");
    const rows = installReportResultRows(rec);
    if (!rows.length) lines.push("  （无）");
    rows.forEach((row) => {
      const r = row.result || {};
      const t = r.status === "ok" ? "成功" : (r.status === "skip" ? "跳过" : (r.status ? "失败" : "无结果"));
      lines.push("  " + row.object + " [" + row.user + "] " + t + (r.message ? "：" + r.message : ""));
    });
    return lines.join("\n");
  }
  function resetInstallReportView() {
    state.installReports = [];
    state.installReportId = "";
    state.installReport = null;
    if ($("reportCount")) $("reportCount").textContent = "0 条";
    if ($("reportList")) $("reportList").innerHTML = "";
    if ($("reportEmpty")) $("reportEmpty").hidden = false;
    if ($("reportDetail")) $("reportDetail").hidden = true;
    if ($("reportTitle")) $("reportTitle").textContent = "";
    if ($("reportMeta")) $("reportMeta").textContent = "";
    if ($("reportStatus")) { $("reportStatus").textContent = "—"; $("reportStatus").className = "ot-pill inst-status is-idle"; }
    if ($("reportOverview")) $("reportOverview").innerHTML = "";
    if ($("reportResultsTable")) $("reportResultsTable").querySelector("tbody").innerHTML = "";
    if ($("reportLogsSummary")) $("reportLogsSummary").textContent = "安装日志（0 条）";
    if ($("reportLogs")) $("reportLogs").innerHTML = "";
    ["reportDetailRefresh", "reportCopyBtn", "reportDownloadBtn"].forEach((id) => { const el = $(id); if (el) el.disabled = true; });
  }
  function renderInstallReportList() {
    const box = $("reportList");
    if (!box) return;
    const list = state.installReports || [];
    if (!list.length) {
      box.innerHTML = '<div class="inst-empty">还没有安装记录。开始一次安装后，记录会永久保存在这里（检测不产生记录）。</div>';
      return;
    }
    box.innerHTML = list.map((rec) => {
      const on = String(rec.id) === String(state.installReportId || "");
      const st = installReportStatus(rec);
      const ng = rec.node_group || {};
      const time = fmtTime(rec.started_at);
      const title = rec.title || ((ng.name || "手动目标") + " · " + (rec.package_label || "—"));
      const failed = Number(rec.failed || 0);
      return '<div class="report-item' + (on ? " is-active" : "") + '" data-report-id="' + esc(rec.id) +
        '" role="button" tabindex="0">' +
        '<div class="report-item-head"><span class="inst-status ' + st.cls + '">' + esc(st.text) + "</span>" +
        '<span class="report-item-meta">' + esc(time) + "</span></div>" +
        '<div class="report-item-title">' + esc(title) + "</div>" +
        '<div class="report-item-meta">' + esc(ng.name || "手动目标") + " · " + esc(rec.package_label || "—") + "</div>" +
        '<div class="report-item-counts"><span class="is-ok">成功 ' + Number(rec.success || 0) +
        '</span><span>跳过 ' + Number(rec.skipped || 0) + "</span>" +
        '<span class="' + (failed ? "is-bad" : "") + '">失败 ' + failed + "</span></div>" +
        (failed && rec.message ? '<div class="report-item-msg ' + (st.cls === "is-bad" ? "is-bad" : "is-warn") + '">' + esc(rec.message) + "</div>" : "") +
        "</div>";
    }).join("");
  }
  function renderInstallReportDetail(rec) {
    const empty = $("reportEmpty");
    const det = $("reportDetail");
    if (!empty || !det) return;
    if (!rec) {
      empty.hidden = false;
      det.hidden = true;
      ["reportDetailRefresh", "reportCopyBtn", "reportDownloadBtn"].forEach((id) => { const el = $(id); if (el) el.disabled = true; });
      return;
    }
    empty.hidden = true;
    det.hidden = false;
    ["reportDetailRefresh", "reportCopyBtn", "reportDownloadBtn"].forEach((id) => { const el = $(id); if (el) el.disabled = false; });
    const st = installReportStatus(rec);
    const ng = rec.node_group || {};
    const pkg = rec.package || {};
    const vg = rec.vtap_group || {};
    const count = (rec.counts && rec.counts.total != null) ? rec.counts.total : (rec.targets || []).length;
    if ($("reportTitle")) $("reportTitle").textContent = rec.title || ((ng.name || "手动目标") + " · " + (pkg.label || "—"));
    if ($("reportStatus")) { $("reportStatus").textContent = st.text; $("reportStatus").className = "ot-pill inst-status " + st.cls; }
    if ($("reportMeta")) {
      const parts = [];
      if (rec.started_at) parts.push("开始 " + fmtTime(rec.started_at));
      if (rec.finished_at) parts.push("结束 " + fmtTime(rec.finished_at));
      if (rec.duration_ms != null) parts.push("耗时 " + fmtDuration(rec.duration_ms));
      parts.push("操作人 " + (rec.operator || "—"));
      parts.push("环境 " + (rec.env_name || rec.env || "—"));
      $("reportMeta").textContent = parts.join(" · ");
    }
    const kv = [];
    const addKv = (k, v, wide) => { kv.push('<div class="report-kv' + (wide ? " is-wide" : "") + '"><span class="k">' + esc(k) + '</span><span class="v">' + v + "</span></div>"); };
    addKv("节点组", esc(ng.name || "手动目标") + " · " + esc(String(count)) + " 台" + (ng.note ? " · " + esc(ng.note) : ""));
    const pkgRows = (pkg.packages || []).map((p) =>
      "<div>" + esc(p.arch || "—") + " / " + esc(p.format || "—") + " · " + esc(p.filename || "—") +
      (p.rev != null && p.rev !== "" ? " · rev " + esc(p.rev) : "") + "</div>").join("");
    addKv("安装包", '<div class="report-pkg"><div>' + esc(pkg.label || "—") +
      (pkg.build ? "（" + esc(pkg.build) + "）" : "") + "</div>" + pkgRows + "</div>", true);
    addKv("DeepFlow 采集器组", esc(vg.default ? "Default（默认组）" : (vg.name || "—")) +
      (vg.short_uuid ? " · " + esc(vg.short_uuid) : ""));
    addKv("控制器 / 端口", esc((rec.controllers || []).join(", ") || "—") + " · 端口 " + esc(String(rec.controller_port || INSTALL_PORT_DEFAULT)));
    addKv("选项", (rec.force ? "强制重装" : "普通安装") + " · " + (rec.overwrite_config ? "覆盖已有 /etc/deepflow-agent.yaml（先备份）" : "保留已有 /etc/deepflow-agent.yaml"));
    const c = rec.counts || {};
    addKv("结果统计", "成功 " + Number(c.success || 0) + " · 跳过 " + Number(c.skipped || 0) +
      " · 失败 " + Number(c.failed || 0) + " · 共 " + Number(c.total != null ? c.total : count) + " 台");
    if (rec.message) addKv("说明", esc(rec.message), true);
    if (rec.warnings && rec.warnings.length) addKv("告警", esc(rec.warnings.join("；")), true);
    if ($("reportOverview")) $("reportOverview").innerHTML = kv.join("");
    const tbody = $("reportResultsTable") ? $("reportResultsTable").querySelector("tbody") : null;
    if (tbody) {
      const rows = installReportResultRows(rec);
      if (!rows.length) {
        tbody.innerHTML = '<tr><td colspan="4" class="ot-empty">暂无逐节点结果</td></tr>';
      } else {
        tbody.innerHTML = rows.map((row) => {
          const r = row.result || {};
          const s = r.status === "ok" ? "ok" : (r.status === "skip" ? "skip" : (r.status ? "fail" : "none"));
          const stTxt = s === "ok" ? "成功" : (s === "skip" ? "跳过" : (s === "fail" ? "失败" : "无结果"));
          const cls = s === "fail" ? "ot-down" : (s === "ok" ? "ot-up" : "ot-unknown");
          return "<tr><td class=\"name\">" + esc(row.object) + "</td><td>" + esc(row.user) + "</td>" +
            '<td class="' + cls + '"><span class="ot-badge"><i class="ot-dot"></i>' + stTxt + "</span></td>" +
            '<td class="wrap">' + esc(r.message || (s === "none" ? "—" : "")) + "</td></tr>";
        }).join("");
      }
    }
    const logs = Array.isArray(rec.logs) ? rec.logs : [];
    if ($("reportLogsSummary")) $("reportLogsSummary").textContent = "安装日志（" + logs.length + " 条" + (rec.logs_truncated ? "，已截断" : "") + "）";
    const box = $("reportLogs");
    if (box) {
      if (!logs.length) {
        box.innerHTML = '<div class="inst-log-empty">该记录没有保存日志。</div>';
      } else {
        const shown = logs.slice(-INSTALL_REPORT_LOG_RENDER_MAX);
        let html = "";
        if (rec.logs_truncated || logs.length > shown.length) {
          html += '<div class="inst-log-more">' +
            (rec.logs_truncated ? "记录日志超过上限，已截断；" : "") +
            "仅显示最后 " + shown.length + " 条，共 " + logs.length + " 条；完整内容以 JSON 下载为准。</div>";
        }
        html += shown.map(installLogLineHtml).join("");
        box.innerHTML = html;
      }
    }
  }
  async function loadInstallReportDetail(id) {
    const rid = String(id || "");
    if (!rid) { state.installReport = null; renderInstallReportDetail(null); return; }
    const seq = ++state.installReportSeq;
    try {
      const d = await api("/api/ops-tools/install-records?id=" + enc(rid));
      if (seq !== state.installReportSeq) return;
      state.installReport = d.record || null;
      state.installReportId = rid;
      renderInstallReportList();
      renderInstallReportDetail(state.installReport);
    } catch (e) {
      if (seq !== state.installReportSeq) return;
      state.installReport = null;
      renderInstallReportDetail(null);
      setMsg("reportMsg", "读取安装报告失败：" + ((e && e.message) || "未知错误"), "err");
    }
  }
  async function loadInstallReports(selectId) {
    const seq = ++state.installReportSeq;
    try {
      const d = await api("/api/ops-tools/install-records");
      if (seq !== state.installReportSeq) return;
      state.installReports = d.records || [];
      if ($("reportCount")) $("reportCount").textContent = String(state.installReports.length) + " 条";
      let id = selectId != null ? String(selectId) : String(state.installReportId || "");
      if (!id || !state.installReports.some((r) => String(r.id) === id)) {
        id = state.installReports[0] ? String(state.installReports[0].id) : "";
      }
      state.installReportId = id;
      setMsg("reportMsg", "");
      renderInstallReportList();
      if (id) await loadInstallReportDetail(id);
      else { state.installReport = null; renderInstallReportDetail(null); }
    } catch (e) {
      if (seq !== state.installReportSeq) return;
      setMsg("reportMsg", "读取安装记录失败：" + ((e && e.message) || "未知错误"), "err");
      renderInstallReportList();
    }
  }
  async function selectInstallReport(id) {
    state.installReportId = String(id || "");
    renderInstallReportList();
    await loadInstallReportDetail(state.installReportId);
  }
  function renderInstallLogView(job, flags) {
    flags = flags || {};
    if (!job) { resetInstallLogView(); return; }
    const st = installJobStatus(job);
    setInstallLogStatus(st.text, st.cls);
    const meta = [
      job.title || "采集器安装",
      job.env_name || state.envName || "",
      job.dry_run ? "检测（不安装）" : "实际安装",
      "开始 " + fmtTime(job.created_at),
    ];
    if (job.finished_at) meta.push("结束 " + fmtTime(job.finished_at));
    if ($("installLogMeta")) $("installLogMeta").textContent = meta.filter(Boolean).join(" · ");
    const total = Number(job.total || 0);
    const done = Number(job.done || 0);
    const pct = job.status === "running" ? Math.max(total ? Math.round(done / total * 100) : 4, 4) : 100;
    if ($("installLogBar")) $("installLogBar").style.width = pct + "%";
    if ($("installLogCounts")) {
      $("installLogCounts").textContent = "进度 " + done + " / " + total +
        " · 成功 " + Number(job.success || 0) + " · 跳过 " + Number(job.skipped || 0) +
        " · 失败 " + Number(job.failed || 0);
    }
    const sumEl = $("installLogSummary");
    if (sumEl) {
      let text = "";
      let cls = "inst-log-summary";
      if (job.status === "running") {
        text = "任务执行中：日志与结果实时更新，完成后自动刷新安装报告。";
      } else {
        const failed = Number(job.failed || 0);
        const prefix = job.status === "interrupted" ? "任务已中断" :
          (job.status === "error" ? "任务失败" : (job.dry_run ? "检测完成" : "安装完成"));
        text = prefix + "：成功 " + Number(job.success || 0) + "，跳过 " + Number(job.skipped || 0) +
          "，失败 " + failed;
        if (job.error) text += "；" + job.error;
        else if (failed > 0) text += "；失败原因见日志" + (job.dry_run ? "" : "与安装报告");
        cls += failed || job.status !== "done" ? (failed > 0 ? " is-warn" : " is-bad") : " is-ok";
      }
      sumEl.textContent = text;
      sumEl.className = cls;
    }
    const reportBtn = $("installReportBtn");
    if (reportBtn) {
      const canReport = !job.dry_run && ["done", "error", "interrupted"].includes(job.status);
      reportBtn.hidden = !canReport;
      reportBtn.disabled = !canReport;
    }
    const logs = Array.isArray(job.logs) ? job.logs : [];
    if (flags.logsChanged) {
      state.installLogs = logs;
      renderInstallLogs(!!flags.logsGrew);
    } else if (!state.installLogs.length && logs.length) {
      state.installLogs = logs;
      renderInstallLogs(true);
    }
  }
  function installJobStatus(job) {
    const st = String((job && job.status) || "running");
    if (st === "running") return { text: "执行中", cls: "is-running" };
    if (st === "interrupted") return { text: "已中断", cls: "is-warn" };
    if (st === "error") return { text: "失败", cls: "is-bad" };
    const failed = Number(job.failed || 0);
    const succ = Number(job.success || 0);
    const skip = Number(job.skipped || 0);
    if (failed <= 0) return { text: "已完成", cls: "is-ok" };
    if (succ + skip > 0) return { text: "部分失败", cls: "is-warn" };
    return { text: "失败", cls: "is-bad" };
  }
  function applyInstallJob(job) {
    if (!isInstallJob(job)) return;
    if (job.env != null && String(job.env) !== String(state.envId || "")) return;
    state.installJob = job;
    const logs = Array.isArray(job.logs) ? job.logs : [];
    const oldLen = state.installLogs.length;
    const oldLast = oldLen ? state.installLogs[oldLen - 1].seq : null;
    const newLast = logs.length ? logs[logs.length - 1].seq : null;
    const changed = logs.length !== oldLen || oldLast !== newLast;
    const grew = logs.length > oldLen;
    renderInstallLogView(job, { logsChanged: changed, logsGrew: grew });
    updateInstallButtons();
  }
  async function refreshInstallJob() {
    if (!state.envId) return;
    try {
      const d = await api("/api/ops-tools/jobs?env=" + enc(state.envId) + "&limit=20&light=1");
      const running = (d.jobs || []).filter((j) => j.kind === "agent_install" && j.status === "running");
      if (!running.length) return;
      if (state.installJob && state.installJob.status === "running") return;
      const job = running[0];
      state.jobDone = async (j) => { await handleInstallFinished(j); };
      state.installJob = job;
      await trackJob(job);
    } catch (e) {}
  }
  async function handleInstallFinished(job) {
    state.installStarting = false;
    if (!job || !isInstallJob(job)) { updateInstallButtons(); return; }
    state.installJob = job;
    if (job.dry_run) {
      state.installJobRecordId = "";
      const failed = Number(job.failed || 0);
      setMsg("installMsg", "检测完成：成功 " + Number(job.success || 0) + "，跳过 " +
        Number(job.skipped || 0) + "，失败 " + failed +
        (failed ? "；失败原因见实时日志。" : "。"), failed ? "warn" : "ok");
      renderInstallLogView(job, { logsChanged: false });
      updateInstallButtons();
      return;
    }
    state.installJobRecordId = job.id || "";
    const failed = Number(job.failed || 0);
    const doneWord = job.status === "interrupted" ? "安装已中断" :
      (job.status === "error" ? "安装任务失败" : "安装完成");
    setMsg("installMsg", doneWord + "：成功 " + Number(job.success || 0) + "，跳过 " +
      Number(job.skipped || 0) + "，失败 " + failed +
      (failed || job.error ? "；已生成安装报告，原因见报告。" : "；已生成安装报告。"),
      (failed || job.status !== "done") ? "warn" : "ok");
    await loadInstallReports(job.id || "");
    if (state.installTab === "install") {
      await selectInstallTab("reports", { recordId: job.id || "" });
    } else if (state.installTab === "reports" && job.id) {
      state.installReportId = String(job.id);
      await loadInstallReports(job.id);
    }
    updateInstallButtons();
  }
  function installControllersFromInput() {
    const el = $("installControllers");
    return splitControllers(el ? el.value : "");
  }
  function fillInstallNodeGroupOptions() {
    const sel = $("installNodeGroup");
    if (!sel) return;
    const gs = state.nodeGroups || [];
    if (!gs.length) {
      sel.innerHTML = '<option value="">还没有节点组</option>';
      sel.value = "";
      state.installNodeGroupId = "";
    } else {
      if (!state.installNodeGroupId || !nodeGroupById(state.installNodeGroupId)) {
        state.installNodeGroupId = String(gs[0].id);
      }
      sel.innerHTML = gs.map((g) => '<option value="' + esc(g.id) + '">' + esc(g.name || "未命名") +
        " · " + String((g.nodes || []).length) + " 台</option>").join("");
      sel.value = state.installNodeGroupId;
    }
    const hint = $("installNoGroupHint");
    if (hint) hint.hidden = gs.length > 0;
    renderInstallNodeGroupInfo();
  }
  function renderInstallNodeGroupInfo() {
    const box = $("installNodeGroupInfo");
    if (!box) return;
    const g = currentInstallNodeGroup();
    if (!g) { box.hidden = true; box.innerHTML = ""; return; }
    const nodes = g.nodes || [];
    box.hidden = false;
    const shown = nodes.slice(0, 8).map((n) => '<span class="inst-chip">' + esc(installTargetLabel(n)) + "</span>").join("");
    const more = nodes.length > 8 ? '<span class="inst-chip is-more">+' + (nodes.length - 8) + " 台</span>" : "";
    box.innerHTML = '<span class="inst-chip is-count">' + esc(g.name || "未命名") + " · " + nodes.length + " 台</span>" + shown + more;
  }
  function installLockReason() {
    if (!state.envId) return "请先选择 DeepFlow 环境。";
    if (!(state.nodeGroups || []).length) return "还没有节点组：请先到「节点」标签页创建节点组并添加节点。";
    const g = currentInstallNodeGroup();
    if (!g) return "请选择目标节点组。";
    if (!(g.nodes || []).length) return "所选节点组还没有节点：请先到「节点」标签页添加节点。";
    if (!selectedInstallBuild()) return "请先上传并选择安装包。";
    const pwEl = $("installPassword");
    if (!pwEl || !pwEl.value) return "请填写本次登录密码（节点组不保存密码）。";
    const ctrls = installControllersFromInput();
    if (!ctrls.length) return "请填写至少一个控制器地址（IP / 域名）。";
    const port = installControllerPort();
    if (!Number.isInteger(port) || port < 1 || port > 65535) return "控制器端口需为 1-65535 的数字。";
    const caps = state.installPkgs && state.installPkgs.capabilities;
    if (!caps) return "正在读取平台 SSH 能力，请稍候…";
    if (!caps.ready) return "当前平台无法远程执行：" + (caps.reason || "SSH 不可用") + "；请改用「脚本」标签页生成手动安装脚本。";
    if (installBusy()) return "任务执行中，请等待完成。";
    return "";
  }
  function updateInstallHints() {
    updateInstallCoverageHint();
    updateInstallEnvHint();
    updateInstallCapHint();
    renderInstallNodeGroupInfo();
    updateInstallButtons();
  }
  function updateInstallButtons() {
    const busy = installBusy();
    const pkgSel = $("installPackage");
    if (pkgSel) pkgSel.disabled = busy || !installBuilds().length;
    ["installNodeGroup", "installGroup", "installPort", "installControllers",
     "installForce", "installOverwrite", "installPassword", "installSudoPassword"].forEach((id) => {
      const el = $(id);
      if (el) el.disabled = busy;
    });
    const ngSel = $("installNodeGroup");
    if (ngSel) ngSel.disabled = busy || !(state.nodeGroups || []).length;
    const gss = $("installGroupSS");
    if (gss) {
      const ssBtn = gss.querySelector(".ss-btn");
      if (ssBtn) ssBtn.disabled = busy;
    }
    const pkgBtn = $("installPkgManageBtn");
    if (pkgBtn) pkgBtn.disabled = busy;
    const reason = installLockReason();
    const chk = $("installCheckBtn");
    const run = $("installRunBtn");
    if (chk) chk.disabled = !!reason;
    if (run) run.disabled = !!reason;
    const hint = $("installLockHint");
    if (hint) {
      hint.hidden = !reason;
      hint.textContent = reason || "";
      hint.className = "inst-lock-hint" + (reason ? " is-warn" : "");
    }
  }
  async function installSubmit(mode) {
    if (installBusy()) return;
    const reason = installLockReason();
    if (reason) { setMsg("installMsg", reason, "err"); updateInstallButtons(); return; }
    const dry = mode !== "run";
    const g = currentInstallNodeGroup();
    const pkgInfo = selectedInstallBuildInfo();
    const buildLabel = (pkgInfo.info && (pkgInfo.info.label || pkgInfo.info.build)) || selectedInstallBuild() || "所选安装包";
    const ctrls = installControllersFromInput();
    const port = installControllerPort();
    const force = !!($("installForce") && $("installForce").checked);
    const overwrite = !!($("installOverwrite") && $("installOverwrite").checked);
    if (!dry) {
      const nodes = g.nodes || [];
      const preview = nodes.slice(0, 5).map((n) => "  · " + ((n.user || "root") + "@" + installTargetLabel(n))).join("\n") +
        (nodes.length > 5 ? "\n  · … 共 " + nodes.length + " 台" : "");
      const ok = await confirmAction("确认安装采集器",
        "环境：" + (state.envName || state.envId) + "\n" +
        "节点组：" + (g.name || "未命名") + "（" + nodes.length + " 台）\n" + preview + "\n" +
        "安装包：deepflow-agent " + buildLabel + "（按目标架构与包管理器自动匹配同一构建的 rpm / deb 包；缺对应包的目标会逐条失败并提示）\n" +
        "DeepFlow 采集器组：" + installGroupDisplay() + "\n" +
        "控制器：" + ctrls.join(", ") + " · 端口 " + port + "\n" +
        "安装模式：" + (force ? "强制重装（已安装同版本也重新安装）" : "普通安装（已安装同版本且服务运行中则跳过）") + "\n" +
        "配置文件：" + (overwrite ? "覆盖已有 /etc/deepflow-agent.yaml（原配置会先备份）" : "保留已有 /etc/deepflow-agent.yaml") + "\n" +
        "提示：目标主机必须能访问所填控制器地址与端口；平台运行环境需能 SSH 到目标主机；仅支持非容器 systemd 主机（rpm / dpkg）。\n" +
        "密码只随本次请求发送；平台不持久化保存密码（SSH 认证时临时写入一次性 0600 askpass 文件，用后立即删除），不写入平台数据文件、任务记录与安装记录或日志。\n" +
        "将向 " + nodes.length + " 个目标执行真实安装，请确认。", "开始安装");
      if (!ok) return;
    }
    const payload = {
      env: state.envId,
      node_group: state.installNodeGroupId,
      password: $("installPassword").value || "",
      sudo_password: ($("installSudoPassword") && $("installSudoPassword").value) || "",
      build: selectedInstallBuild(),
      group: ($("installGroup") && $("installGroup").value) || "",
      controllers: ctrls,
      controller_port: port,
      force: force,
      overwrite_config: overwrite,
    };
    state.installStarting = true;
    setMsg("installMsg", "");
    resetInstallLogView();
    setInstallLogStatus("执行中", "is-running");
    if ($("installLogMeta")) $("installLogMeta").textContent = (dry ? "正在启动检测任务…" : "正在提交安装任务…");
    updateInstallButtons();
    try {
      const r = await postJSON("/api/ops-tools/agents/install/" + (dry ? "check" : "run"), payload);
      state.installStarting = false;
      const warnings = Array.isArray(r.warnings) ? r.warnings : [];
      if (warnings.length) setMsg("installMsg", "注意：" + warnings.join("；"), "warn");
      state.installJob = r.job || null;
      state.jobDone = async (j) => { await handleInstallFinished(j); };
      if (r.job) {
        applyInstallJob(r.job);
        await trackJob(r.job);
      }
    } catch (e) {
      state.installStarting = false;
      setMsg("installMsg", (e && e.message) || "提交任务失败", "err");
      if (state.installLogStatus) setInstallLogStatus("待开始", "is-idle");
      if ($("installLogMeta")) $("installLogMeta").textContent = "尚未开始任务";
      updateInstallButtons();
    }
  }
  function renderInstallControls() {
    const d = state.agents;
    if (!d) return;
    const gsel = $("installGroup");
    if (gsel && $("installControllerInfo") && $("installControllers")) {
      const prev = gsel.value;
      const groups = (d.groups || []).slice();
      const isDefault = (g) => String(g.name || "").trim().toLowerCase() === "default";
      const defGroup = groups.find(isDefault) || null;
      const others = groups.filter((g) => g !== defGroup);
      const defLabel = "Default（默认组）" + (defGroup && defGroup.short_uuid ? " · " + defGroup.short_uuid : "");
      gsel.innerHTML = '<option value="">' + esc(defLabel) + "</option>" +
        others.map((g) => '<option value="' + esc(g.short_uuid || "") + '">' +
          esc(g.name) + " · " + esc(g.short_uuid || "") +
          (g.count != null ? " · " + g.count + " 个" : "") + "</option>").join("");
      if (prev && others.some((g) => String(g.short_uuid || "") === String(prev))) gsel.value = prev;
      else gsel.value = "";
      const info = $("installControllerInfo");
      info.innerHTML = (d.controllers || []).map((c) => (
        "<div><b>" + esc(c.name || c.ip) + "</b> · 主地址 " + esc(c.ip) +
        (c.nat_ip ? " · NAT " + esc(c.nat_ip) + (c.nat_ip_enabled ? "（已启用）" : "") : "") +
        "</div>"
      )).join("") || "<div>未读取到控制器地址，可手动填写</div>";
      const cin = $("installControllers");
      if (cin.dataset.env !== state.envId) {
        cin.dataset.env = state.envId;
        cin.value = (d.controllers || []).filter((c) => c.ip).map((c) => c.ip).join(",");
      }
      if (d.errors && d.errors.controllers) {
        setMsg("installMsg", "控制器列表读取失败：" + d.errors.controllers, "warn");
      }
    }
    renderScriptControls();
    updateInstallHints();
    updateInstallButtons();
  }
  function renderScriptResult(r) {
    state.installScript = r.script || "";
    if ($("scriptYaml")) $("scriptYaml").textContent = r.yaml || "";
    if ($("scriptContent")) $("scriptContent").textContent = r.script || "";
    if ($("scriptNotes")) $("scriptNotes").textContent = (r.notes || []).map((x) => "· " + x).join("\n");
    if ($("scriptResult")) $("scriptResult").hidden = false;
    if ($("scriptEmpty")) $("scriptEmpty").hidden = true;
    if ($("scriptActions")) $("scriptActions").hidden = false;
  }
  async function generateScript() {
    const btn = $("scriptGenBtn");
    if (!state.envId) { setMsg("scriptMsg", "请先配置 DeepFlow 环境。", "err"); return; }
    const ctrls = splitControllers($("scriptControllers") ? $("scriptControllers").value : "");
    const portRaw = $("scriptPort") ? String($("scriptPort").value || "").trim() : "";
    const port = portRaw === "" ? INSTALL_PORT_DEFAULT : Number(portRaw);
    if (!ctrls.length) { setMsg("scriptMsg", "请填写至少一个控制器地址（IP / 域名）。", "err"); return; }
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      setMsg("scriptMsg", "控制器端口无效，请填写 1-65535 之间的数字。", "err");
      return;
    }
    const body = {
      env: state.envId,
      group: ($("scriptGroup") && $("scriptGroup").value) || "",
      controllers: ctrls,
      controller_port: port,
    };
    if (btn) btn.disabled = true;
    setMsg("scriptMsg", "");
    try {
      const r = await postJSON("/api/ops-tools/agents/install", body);
      renderScriptResult(r);
      const warnings = Array.isArray(r.warnings) ? r.warnings : [];
      const baseMsg = "安装脚本已生成：仅用于非容器主机（systemd + rpm / dpkg），安装包需自行上传到目标主机；未指定采集器组时写入 Default 组。";
      setMsg("scriptMsg", baseMsg + (warnings.length ? " 注意：" + warnings.join("；") : ""), warnings.length ? "warn" : "ok");
    } catch (e) {
      setMsg("scriptMsg", (e && e.message) || "生成脚本失败", "err");
      resetScriptResult();
    } finally {
      if (btn) btn.disabled = false;
    }
  }
  function resetInstallForEnvChange() {
    state.installStarting = false;
    state.installJob = null;
    state.installJobRecordId = "";
    state.jobSeq++;
    state.jobDone = null;
    state.installReportSeq++;
    resetInstallLogView();
    resetInstallReportView();
    resetScriptResult();
    clearInstallSecrets();
    setMsg("installMsg", "");
    setMsg("reportMsg", "");
    setMsg("scriptMsg", "");
    const cin = $("installControllers");
    if (cin) { cin.dataset.env = ""; cin.value = ""; }
    if ($("installControllerInfo")) $("installControllerInfo").innerHTML = "";
    const gsel = $("installGroup");
    if (gsel) { gsel.innerHTML = '<option value="">Default（默认组）</option>'; gsel.value = ""; }
    const scin = $("scriptControllers");
    if (scin) { scin.dataset.env = ""; scin.value = ""; }
    const sgsel = $("scriptGroup");
    if (sgsel) { sgsel.innerHTML = '<option value="">Default（默认组）</option>'; sgsel.value = ""; }
  }

  // ---------------- ClickHouse capacity ----------------
  const CK_COLORS = ["#4f8cff", "#2fbf9b", "#f0a03c", "#e25d6a", "#a77bf3", "#3ba7d1", "#d4c14a", "#d47ac2", "#7dbf54", "#c98b62"];
  function ckNum(v) { const n = Number(v); return isFinite(n) ? n : 0; }
  function ckPct(v, digits) {
    const n = Number(v);
    if (!isFinite(n)) return "—";
    return n.toFixed(digits == null ? 1 : digits) + "%";
  }
  function ckFmtDate(ts) {
    const n = Number(ts);
    if (!isFinite(n) || n <= 0) return "—";
    const d = new Date(n);
    const p = (x) => String(x).padStart(2, "0");
    return p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
  }
  function ckDateShort(s) {
    const t = String(s || "");
    return /^\d{4}-\d{2}-\d{2}/.test(t) ? t.slice(0, 10) : (t || "—");
  }
  function ckNodeName(key) {
    const names = state.ckNodeNames || {};
    return names[key] || key || "—";
  }
  function ckNodeColor(key) {
    const m = state.ckNodeColors || {};
    return m[key] || CK_COLORS[0];
  }
  function ckDurationText(hours) {
    const h = Number(hours);
    if (hours == null || hours === "" || !isFinite(h)) return "—";
    if (h <= 0) return "0 分钟";
    if (h < 1) return Math.max(1, Math.round(h * 60)) + " 分钟";
    if (h < 24) {
      const x = Math.round(h * 10) / 10;
      return (x >= 24 ? "1 天" : x + " 小时");
    }
    return (Math.round(h / 24 * 10) / 10) + " 天";
  }
  // ----- config form -----
  function ckSelectedWeekdays() {
    const out = [];
    document.querySelectorAll("#ckWeekdays input[type=checkbox]:checked").forEach((el) => {
      const v = Number(el.value);
      if (isFinite(v) && v >= 0 && v <= 6) out.push(v);
    });
    out.sort((a, b) => a - b);
    return out;
  }
  function ckWeekdayLabel(days) {
    const names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
    return (days || []).filter((x) => x >= 0 && x <= 6).map((x) => names[x]).filter(Boolean).join("、");
  }
  function ckScheduleSummary(c) {
    c = c || {};
    if (c.schedule_enabled === false) return "定时采集：未启用";
    const mode = c.schedule_mode || "interval";
    const time = c.schedule_time || "02:00";
    if (mode === "daily") return "定时采集：每天 " + time;
    if (mode === "weekly") {
      const wd = c.schedule_weekdays || [];
      const label = wd.length === 7 ? "每天" : (ckWeekdayLabel(wd) || "未选择星期");
      return "定时采集：" + label + " " + time;
    }
    return "定时采集：每 " + (c.interval_minutes || 60) + " 分钟";
  }
  function syncCkScheduleMode() {
    const mode = ($("ckScheduleMode") && $("ckScheduleMode").value) || "interval";
    if ($("ckIntervalWrap")) $("ckIntervalWrap").hidden = mode !== "interval";
    if ($("ckTimeWrap")) $("ckTimeWrap").hidden = mode === "interval";
    if ($("ckWeekdaysWrap")) $("ckWeekdaysWrap").hidden = mode !== "weekly";
  }
  function ckBody() {
    const weekdays = ckSelectedWeekdays();
    if ($("ckScheduleMode").value === "weekly" && !weekdays.length) {
      throw new Error("每周定时采集至少选择一天");
    }
    const body = {
      env: state.envId,
      access_mode: "cluster",
      include_system: $("ckIncludeSystem").checked,
      schedule_enabled: $("ckSchedule").checked,
      schedule_mode: $("ckScheduleMode").value,
      schedule_time: $("ckTime").value || "02:00",
      schedule_weekdays: weekdays,
      interval_minutes: Number($("ckInterval").value || 60),
      retention_days: Number($("ckRetention").value || 30),
    };
    return body;
  }
  function ckConnSummary(view) {
    const conn = (view && view.connection) || {};
    if (!conn.configured) {
      return "连接来源：开源组件监控 → ClickHouse（尚未配置，请先到开源组件监控页配置 ClickHouse 连接）";
    }
    const bits = [];
    bits.push("执行方式 " + (conn.mode_label || "自动"));
    if (conn.mode === "kubectl_exec" || !conn.mode) {
      bits.push("Pod " + (conn.pod || "自动发现"));
      if (conn.namespace) bits.push("Namespace " + conn.namespace);
    } else if (conn.mode === "ssh") {
      bits.push(conn.ssh_host ? ("SSH " + conn.ssh_host) : "本机执行");
      if (conn.ssh_user) bits.push("用户 " + conn.ssh_user);
    }
    if (conn.conn && conn.conn.user) bits.push("ClickHouse 用户 " + conn.conn.user);
    return "连接来源：开源组件监控 → ClickHouse · " + bits.join(" · ");
  }
  function renderCkConfig(view) {
    const c = (view && view.config) || {};
    if ($("ckConnNote")) $("ckConnNote").textContent = ckConnSummary(view);
    $("ckIncludeSystem").checked = !!c.include_system;
    $("ckSchedule").checked = c.schedule_enabled !== false;
    $("ckScheduleMode").value = c.schedule_mode || "interval";
    $("ckTime").value = c.schedule_time || "02:00";
    const weekdays = (c.schedule_weekdays && c.schedule_weekdays.length) ? c.schedule_weekdays : [0];
    document.querySelectorAll("#ckWeekdays input[type=checkbox]").forEach((el) => {
      el.checked = weekdays.indexOf(Number(el.value)) >= 0;
    });
    $("ckInterval").value = c.interval_minutes || 60;
    $("ckRetention").value = c.retention_days || 30;
    syncCkScheduleMode();
    const meta = (view && view.meta) || {};
    const hints = [];
    hints.push(view.connection && view.connection.configured ? "连接：开源组件监控" : "ClickHouse 连接未配置");
    if (view.latest && view.latest.cluster) hints.push("集群 " + view.latest.cluster);
    hints.push(ckScheduleSummary(c));
    if (meta.last_collect_at) hints.push("上次采集 " + fmtTime(meta.last_collect_at));
    $("ckHint").textContent = hints.join(" · ");
  }

  // ----- tabs -----
  const CK_TABS = ["overview", "tables", "slow", "config"];
  const CK_TAB_ALIASES = { nodes: "overview", partitions: "tables" };
  function ckTabFromHash() {
    const h = (location.hash || "").replace(/^#/, "");
    const t = CK_TAB_ALIASES[h] || h;
    return CK_TABS.includes(t) ? t : "";
  }
  function setCkRunMsg(text, kind) {
    const el = $("ckRunMsg");
    if (!el) return;
    el.textContent = text || "";
    el.className = "ot-msg ck-run-msg" + (kind ? " " + kind : "");
    el.hidden = !text || state.ckTab === "config";
  }
  function ckNotify(text, kind) {
    setMsg("ckMsg", text, kind);
    setCkRunMsg(text, kind);
  }
  function refreshCkPane(name) {
    const view = state.ck || {};
    const hasLatest = !!view.latest;
    if (name === "overview") {
      // 趋势图在隐藏的标签页中不绘制 / 不测量宽度，切回总览时重绘一次。
      if (hasLatest) renderCkTrendChart();
    } else if (name === "tables") {
      if (hasLatest) {
        renderCkDatabases(view);
        renderCkTables(view);
      }
    } else if (name === "slow") {
      // 慢查询分析独立于容量快照：打开标签时按当前条件自动加载一次（同条件不重复请求）。
      if (state.envId) loadCkSlow(false);
      else showCkSlowEmpty("请先在页面顶部选择 DeepFlow 环境。", false);
      updateCkSlowHint();
    }
  }
  function selectCkTab(name, opts) {
    opts = opts || {};
    if (CK_TAB_ALIASES[name]) name = CK_TAB_ALIASES[name];
    if (!CK_TABS.includes(name)) name = "overview";
    state.ckTab = name;
    document.querySelectorAll("#ckTabs .df-tab").forEach((b) => {
      const on = b.dataset.ckTab === name;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    const paneIds = { overview: "ckPaneOverview", tables: "ckPaneTables", slow: "ckPaneSlow", config: "ckPaneConfig" };
    CK_TABS.forEach((t) => {
      const p = $(paneIds[t]);
      if (p) p.hidden = t !== name;
    });
    // 采集 / 刷新等全局动作结果在页面顶部常驻提示；配置页本身有 #ckMsg，避免重复。
    const rm = $("ckRunMsg");
    if (rm) rm.hidden = !rm.textContent || name === "config";
    if (!opts.initial) {
      try { history.replaceState(null, "", "#" + name); } catch (e) {}
    }
    refreshCkPane(name);
  }

  // ----- loading / rendering -----
  function resetCkPartitionView() {
    const title = $("ckPartitionTitle");
    if (title) title.textContent = "分区分布";
    if ($("ckPartitionMeta")) {
      $("ckPartitionMeta").textContent = "";
      $("ckPartitionMeta").title = "";
    }
    if ($("ckPartitionEmpty")) $("ckPartitionEmpty").hidden = true;
    if ($("ckPartitionBody")) $("ckPartitionBody").hidden = true;
    if ($("ckPartitionChart")) $("ckPartitionChart").innerHTML = "";
    const pt = $("ckPartitionTable");
    if (pt) {
      const tb = pt.querySelector("tbody");
      if (tb) tb.innerHTML = "";
    }
  }
  function closeCkPartitionModal() {
    const m = $("ckPartModal");
    if (m) m.hidden = true;
    state.ckPartition = null;
    state.ckPartitionSeq++;
    resetCkPartitionView();
  }
  function clearCkResultPanes() {
    closeCkPartitionModal();
    ["ckNodeTable", "ckDbTable", "ckTable"].forEach((id) => {
      const t = $(id);
      if (!t) return;
      const tb = t.querySelector("tbody");
      if (tb) tb.innerHTML = "";
    });
    if ($("ckNodeMeta")) $("ckNodeMeta").textContent = "";
    if ($("ckTableCount")) $("ckTableCount").textContent = "";
    if ($("ckDbFilter")) $("ckDbFilter").innerHTML = '<option value="">全部数据库</option>';
    if ($("ckNodeEmpty")) $("ckNodeEmpty").hidden = false;
    if ($("ckNodeBody")) $("ckNodeBody").hidden = true;
    if ($("ckTablesEmpty")) $("ckTablesEmpty").hidden = false;
    if ($("ckTablesBody")) $("ckTablesBody").hidden = true;
  }
  async function loadCk(opts) {
    const autoSlow = !!(opts && opts.autoSlow);
    const resultEl = $("ckResult");
    const emptyEl = $("ckEmpty");
    const loadingEl = $("ckLoading");
    if (!state.envId) {
      clearCkResultPanes();
      if (loadingEl) loadingEl.hidden = true;
      if (resultEl) resultEl.hidden = true;
      if (emptyEl) {
        emptyEl.hidden = false;
        $("ckEmptyText").textContent = "请先在页面顶部选择 DeepFlow 环境，再采集 ClickHouse 容量。";
      }
      ckNotify("请先配置 DeepFlow 环境", "err");
      return;
    }
    const seq = ++state.ckSeq;
    setMsg("ckMsg", "");
    setCkRunMsg("");
    const firstLoad = !state.ck;
    if (firstLoad) {
      if (loadingEl) loadingEl.hidden = false;
      if (resultEl) resultEl.hidden = true;
      if (emptyEl) emptyEl.hidden = true;
    }
    try {
      const d = await api("/api/ops-tools/clickhouse?env=" + enc(state.envId));
      if (seq !== state.ckSeq) return;
      state.ck = d;
      state.ckDb = "";
      renderCk();
    } catch (e) {
      if (seq !== state.ckSeq) return;
      state.ck = null;
      clearCkResultPanes();
      if (loadingEl) loadingEl.hidden = true;
      if (resultEl) resultEl.hidden = true;
      if (emptyEl) { emptyEl.hidden = false; $("ckEmptyText").textContent = "加载 ClickHouse 容量配置失败：" + e.message; }
      ckNotify(e.message, "err");
    }
    // 慢查询分析独立请求：容量加载完成后，若慢查询标签可见且当前条件尚未加载，补触发一次。
    if (autoSlow && state.envId && state.capMode === "clickhouse" && state.ckTab === "slow") {
      loadCkSlow(false);
    }
  }
  function renderCk() {
    const view = state.ck || {};
    renderCkConfig(view);
    const latest = view.latest;
    const hasLatest = !!latest;
    if ($("ckLoading")) $("ckLoading").hidden = true;
    $("ckResult").hidden = !hasLatest;
    if (!hasLatest) {
      clearCkResultPanes();
      $("ckEmpty").hidden = false;
      if (!view.configured) {
        $("ckEmptyText").textContent = "尚未配置开源组件监控的 ClickHouse 连接。请先到「开源组件监控 → ClickHouse」或「连接管理 → ClickHouse」完成连接；平台容量分析会复用该连接。";
      } else {
        const err = (view.meta && view.meta.last_error) ? "上次采集失败：" + view.meta.last_error : "";
        $("ckEmptyText").textContent = "使用开源组件监控的 ClickHouse 连接，尚未采集。" + (err || "点击「立即采集」开始采集。");
      }
      return;
    }
    $("ckEmpty").hidden = true;
    if ($("ckNodeEmpty")) $("ckNodeEmpty").hidden = true;
    if ($("ckNodeBody")) $("ckNodeBody").hidden = false;
    if ($("ckTablesEmpty")) $("ckTablesEmpty").hidden = true;
    if ($("ckTablesBody")) $("ckTablesBody").hidden = false;
    state.ckNodeColors = {};
    state.ckNodeNames = {};
    (latest.nodes || []).forEach((n, i) => {
      state.ckNodeColors[n.key] = CK_COLORS[i % CK_COLORS.length];
      state.ckNodeNames[n.key] = n.name || n.host || n.key;
    });
    renderCkOverview(view);
    renderCkTrend(view);
    renderCkNodes(view);
    renderCkDatabases(view);
    renderCkTables(view);
    if (state.ckPartition && state.ckPartition.database) {
      if ($("ckPartModal") && !$("ckPartModal").hidden) renderCkPartitions();
    } else {
      resetCkPartitionView();
    }
  }

  function ckCapSegs(dataBytes, usedBytes, totalBytes) {
    const total = ckNum(totalBytes);
    if (!total) return "";
    const used = Math.min(total, Math.max(0, ckNum(usedBytes)));
    const data = Math.min(used, Math.max(0, ckNum(dataBytes)));
    const other = Math.max(0, used - data);
    const free = Math.max(0, total - used);
    return [
      ["data", data, "ClickHouse 数据总量 " + fmtBytes(data)],
      ["other", other, "其他占用 " + fmtBytes(other)],
      ["free", free, "剩余 " + fmtBytes(free)],
    ].filter((x) => x[1] > 0).map((x) => (
      '<span class="ck-cap-seg is-' + x[0] + '" style="width:' + (x[1] * 100 / total).toFixed(2) +
      '%" title="' + esc(x[2]) + '"></span>'
    )).join("");
  }
  function ckCapLegendItem(cls, label, value, total, title) {
    return '<span class="ck-cap-key"' + (title ? ' title="' + esc(title) + '"' : '') +
      '><i class="ck-cap-dot is-' + cls + '"></i>' + esc(label) +
      ' <b>' + esc(fmtBytes(value)) + '</b> ' + esc(total ? ckPct(value * 100 / total) : "—") + '</span>';
  }
  function ckScopeData(summary, fallback) {
    const s = summary || {};
    if (s.system_included) {
      if (s.disk_active_bytes != null) return ckNum(s.disk_active_bytes);
      return ckNum(fallback);
    }
    if (s.disk_data_bytes != null) return ckNum(s.disk_data_bytes);
    return ckNum(fallback);
  }
  function renderCkOverview(view) {
    const latest = view.latest || {};
    const s = latest.summary || {};
    const meta = view.meta || {};
    const g = latest.growth || s.growth || {};
    const diskTotal = ckNum(s.disk_total_bytes);
    const diskUsed = ckNum(s.disk_used_bytes);
    const diskFree = ckNum(s.disk_free_bytes);
    const scopeData = ckScopeData(s, s.total_bytes);
    const otherUsed = Math.max(0, diskUsed - scopeData);
    const merged = ckNum(s.disk_merged_count);
    const excluded = ckNum(s.disk_excluded_count);
    const scopeMonitor = s.disk_scope === "monitor";
    const diskPct = s.disk_use_pct;
    const heroCls = diskTotal ? ((diskPct || 0) >= 90 ? "is-bad" : ((diskPct || 0) >= 80 ? "is-warn" : "")) : "";
    const heroValue = $("ckHeroValue");
    if (heroValue) {
      heroValue.textContent = diskTotal ? ckPct(diskPct) : "—";
      heroValue.className = "ck-hero-value" + (heroCls ? " " + heroCls : "");
    }
    const heroSub = $("ckHeroSub");
    if (heroSub) {
      if (!diskTotal) {
        heroSub.textContent = "未读取到 system.disks";
      } else {
        let text = "已用 " + fmtBytes(diskUsed) + " / " + fmtBytes(diskTotal) + " · 剩余 " + fmtBytes(diskFree);
        if (g.days_left != null) text += " · 预计 " + g.days_left + " 天用满";
        else if (g.avg_daily != null && g.avg_daily <= 0) text += " · 净增长不为正";
        heroSub.textContent = text;
      }
    }
    const chips = [];
    if (s.node_count) {
      const failed = ckNum(s.failed_node_count);
      chips.push('<span class="ck-chip ' + (failed ? "is-bad" : "is-ok") + '">节点 ' +
        esc((s.ok_node_count || 0) + "/" + s.node_count) + "</span>");
    }
    if (scopeMonitor && excluded) {
      chips.push('<span class="ck-chip is-dim">未计入 ' + esc(String(excluded)) + " 个磁盘</span>");
    }
    if (g.basis) {
      const d24 = g.delta_24h;
      const d7 = g.delta_7d;
      let growth = "";
      if (d24 != null) growth = "24h " + (d24 >= 0 ? "+" : "-") + fmtBytes(Math.abs(d24));
      else if (d7 != null) growth = "7d " + (d7 >= 0 ? "+" : "-") + fmtBytes(Math.abs(d7));
      if (growth) chips.push('<span class="ck-chip">净增长 ' + esc(growth) + "</span>");
    } else {
      chips.push('<span class="ck-chip">净增长 积累中</span>');
    }
    if (merged) chips.push('<span class="ck-chip is-dim">同文件系统去重 ' + esc(String(merged)) + "</span>");
    if ($("ckHeroChips")) $("ckHeroChips").innerHTML = chips.join("");
    // 容量构成：ClickHouse 活跃数据 / 其他已用 / 剩余
    const cap = $("ckCap");
    if (cap) {
      cap.hidden = !diskTotal;
      if (diskTotal) {
        $("ckCapBar").innerHTML = ckCapSegs(scopeData, diskUsed, diskTotal);
        $("ckCapLegend").innerHTML =
          ckCapLegendItem("data", "ClickHouse 数据总量", scopeData, diskTotal,
            "ClickHouse 活跃 part 合计（system.parts active=1）") +
          ckCapLegendItem("other", "其他占用", otherUsed, diskTotal,
            "磁盘已用 - ClickHouse 数据总量；包含 system 库、非活跃 part、日志或其他应用文件") +
          ckCapLegendItem("free", "剩余", diskFree, diskTotal, "文件系统剩余可用空间");
      }
    }
    // 生成时间 / 触发
    const t = meta.last_collect_at || latest.generated_at;
    const trig = meta.last_trigger === "schedule" ? "定时采集" : (meta.last_trigger === "manual" ? "手动采集" : "");
    let gen = t ? "上次采集 " + fmtTime(t) + (trig ? " · " + trig : "") : "";
    if (latest.config_stale) gen += " · 节点配置已变更，请重新采集";
    if (meta.last_error) gen += " · " + meta.last_error;
    $("ckGenerated").textContent = gen;
  }

  // ----- trend -----
  function renderCkTrend(view) {
    const history = view.history || {};
    const latest = view.latest || {};
    const sel = $("ckTrendSelect");
    const prev = sel.value;
    const items = (latest.tables || []).slice(0, 16);
    const opts = ['<option value="">全部表合计</option>'];
    items.forEach((t) => {
      opts.push('<option value="' + esc(t.key) + '">' + esc(t.key) + " · " + esc(fmtBytes(t.bytes)) + "</option>");
    });
    sel.innerHTML = opts.join("");
    if (prev && items.some((t) => t.key === prev)) sel.value = prev;
    const pts = history.points || [];
    const meta = [];
    if (history.count) meta.push("历史 " + history.count + " 个快照");
    if (history.from && history.to) meta.push(fmtTime(history.from) + " → " + fmtTime(history.to));
    if (history.note) meta.push(history.note);
    $("ckTrendMeta").textContent = meta.join(" · ");
    renderCkTrendChart();
    renderCkHistoryTable(view);
  }
  function renderCkTrendChart() {
    const view = state.ck || {};
    const history = view.history || {};
    const pts = history.points || [];
    const wrap = $("ckTrendWrap");
    const key = $("ckTrendSelect").value || "";
    if (pts.length < 2) {
      wrap.innerHTML = '<div class="ot-empty">' +
        esc(history.note || "趋势数据积累中：已采集 " + pts.length + " 次，至少需要 2 次采集。默认每 60 分钟自动采集一次，启用定时采集或多次「立即采集」后显示曲线。") +
        "</div>";
      return;
    }
    const series = pts.map((p) => ({
      ts: p.ts,
      v: key ? ckNum((p.tables || {})[key]) : ckNum(p.total_bytes),
      complete: p.complete !== false,
      label: key || "全部表合计",
    }));
    wrap.innerHTML = ckLineChart(series);
  }
  function renderCkHistoryTable(view) {
    const pts = ((view.history || {}).points || []).slice(-24).reverse();
    const body = $("ckHistoryTable").querySelector("tbody");
    body.innerHTML = pts.length ? pts.map((p) => (
      "<tr" + (p.complete === false ? ' class="is-bad"' : "") + ">" +
      '<td class="name">' + esc(fmtTime(p.ts)) + "</td>" +
      '<td class="num">' + esc(fmtBytes(p.total_bytes)) + "</td>" +
      '<td class="num">' + esc(fmtBytes(p.disk_free_bytes)) + "</td>" +
      "<td>" + esc((p.ok_nodes || 0) + " / " + (p.total_nodes || 0)) + "</td>" +
      "<td>" + esc(p.trigger === "schedule" ? "定时" : (p.trigger === "manual" ? "手动" : "—")) + "</td>" +
      "<td>" + (p.complete === false ? '<span class="ot-badge ot-warn"><i class="ot-dot"></i>不完整</span>' : '<span class="ot-badge ot-up"><i class="ot-dot"></i>完整</span>') + "</td>" +
      "</tr>"
    )).join("") : '<tr><td colspan="6" class="ot-empty">暂无历史快照</td></tr>';
  }
  function ckLineChart(series) {
    const w = 920, h = 150;
    const pad = { l: 66, r: 18, t: 14, b: 28 };
    const vals = series.map((x) => x.v);
    let max = Math.max.apply(null, vals.concat([1]));
    max = max * 1.08;
    const t0 = series[0].ts, t1 = series[series.length - 1].ts;
    const span = Math.max(1, t1 - t0);
    const x = (ts) => pad.l + (ts - t0) / span * (w - pad.l - pad.r);
    const y = (v) => pad.t + (1 - v / max) * (h - pad.t - pad.b);
    const base = h - pad.b;
    let g = "";
    for (let i = 0; i <= 4; i++) {
      const yy = pad.t + (h - pad.t - pad.b) * i / 4;
      const v = max * (1 - i / 4);
      g += '<line class="ck-chart-grid" x1="' + pad.l + '" y1="' + yy.toFixed(1) + '" x2="' + (w - pad.r) + '" y2="' + yy.toFixed(1) + '"/>' +
        '<text class="ck-chart-label" x="' + (pad.l - 6) + '" y="' + (yy + 3).toFixed(1) + '" text-anchor="end">' + esc(fmtBytes(v)) + "</text>";
    }
    const coords = series.map((s) => [x(s.ts), y(s.v), s]);
    let line = "", area = "";
    coords.forEach((c, i) => {
      line += (i ? "L" : "M") + c[0].toFixed(1) + "," + c[1].toFixed(1) + " ";
    });
    area = "M" + coords[0][0].toFixed(1) + "," + base + " " + line.replace(/^M/, "L") +
      "L" + coords[coords.length - 1][0].toFixed(1) + "," + base + " Z";
    const showPts = $("ckTrendPoints") && $("ckTrendPoints").checked;
    let dots = "";
    coords.forEach((c, i) => {
      if (!showPts && i !== coords.length - 1) return;
      const s = c[2];
      const tip = fmtTime(s.ts) + " · " + fmtBytes(s.v) + (s.complete ? "" : " · 不完整快照");
      dots += '<circle class="ck-chart-dot' + (s.complete ? "" : " is-partial") + '" cx="' + c[0].toFixed(1) +
        '" cy="' + c[1].toFixed(1) + '" r="' + (i === coords.length - 1 ? 3.4 : 2.4) + '"><title>' + esc(tip) + "</title></circle>";
    });
    // x labels: up to 6 ticks
    let xl = "";
    const ticks = Math.min(6, series.length);
    for (let i = 0; i < ticks; i++) {
      const idx = Math.round(i * (series.length - 1) / Math.max(1, ticks - 1));
      const s = series[idx];
      xl += '<text class="ck-chart-label" x="' + x(s.ts).toFixed(1) + '" y="' + (h - 10) + '" text-anchor="' +
        (i === 0 ? "start" : (i === ticks - 1 ? "end" : "middle")) + '">' + esc(ckFmtDate(s.ts)) + "</text>";
    }
    return '<svg class="ck-chart" viewBox="0 0 ' + w + " " + h + '" role="img" aria-label="容量趋势图">' +
      g + '<path class="ck-chart-area" d="' + area + '"/>' +
      '<path class="ck-chart-line" d="' + line + '"/>' + dots + xl +
      "</svg>";
  }

  // ----- nodes -----
  function renderCkNodes(view) {
    const latest = view.latest || {};
    const nodes = latest.nodes || [];
    const summary = latest.summary || {};
    const total = summary.total_bytes || 0;
    const merged = ckNum(summary.disk_merged_count);
    const excluded = ckNum(summary.disk_excluded_count);
    const systemIncluded = !!summary.system_included;
    const unit = view.access_mode === "cluster" ? "分片" : "节点";
    $("ckNodeMeta").textContent = unit + " " + (latest.ok_node_count || 0) + "/" + nodes.length +
      (latest.partial ? " · 部分失败" : "") +
      (excluded ? " · 未计入 " + excluded + " 个磁盘" : "") +
      (merged ? " · 同文件系统去重 " + merged : "");
    const body = $("ckNodeTable").querySelector("tbody");
    if (!nodes.length) {
      body.innerHTML = '<tr><td colspan="7" class="ot-empty">没有' + unit + '数据</td></tr>';
      return;
    }
    body.innerHTML = nodes.map((n) => {
      const ok = !!n.ok;
      const share = total && ok ? (ckNum(n.data_bytes) / total * 100) : 0;
      const pct = n.disk_use_pct;
      const diskTotal = ckNum(n.disk_total_bytes);
      const diskUsed = ckNum(n.disk_used_bytes);
      const dataBytes = ckNum(n.data_bytes);
      const scopeData = systemIncluded
        ? (n.disk_active_bytes != null ? ckNum(n.disk_active_bytes) : dataBytes)
        : (n.disk_data_bytes != null ? ckNum(n.disk_data_bytes) : dataBytes);
      const other = Math.max(0, diskUsed - scopeData);
      const dups = ckNum(n.disk_merged_count);
      const nodeExcluded = ckNum(n.disk_excluded_count);
      const mounts = (n.disks || []).map((d) => {
        let label = d.path || d.name || "";
        if (d.capacity_selected === false) label += "（未存放监控数据，未计入容量）";
        else if (d.duplicate_of) label += "（与 " + d.duplicate_of + " 同文件系统）";
        return label;
      }).filter(Boolean).join("\n");
      return '<tr' + (ok ? "" : ' class="is-bad"') + ">" +
        '<td class="name"><b>' + esc(n.name || n.host || n.key) + '</b><div class="ck-sub">' +
          esc(n.scheme === "cluster" ? ("ClickHouse 分片 · " + (n.host || "")) :
              ((n.scheme || "http") + "://" + n.host + ":" + n.port)) + "</div>" +
          (ok ? "" : '<div class="ck-node-err">' + esc(n.error || "查询失败") + "</div>") + "</td>" +
        "<td>" + (ok ? '<span class="ot-badge ot-up"><i class="ot-dot"></i>正常</span>' :
          '<span class="ot-badge ot-down"><i class="ot-dot"></i>失败</span>') + "</td>" +
        '<td class="mono">' + esc(n.version || "—") + '<div class="ck-sub">' + esc(n.hostname || "") + "</div></td>" +
        "<td>" + esc(n.shard_label || "—") + "</td>" +
        '<td class="num">' + (ok ? '<div class="ck-size">' + esc(fmtBytes(dataBytes)) + "</div>" +
          '<div class="ck-share"><div class="ck-share-track"><i style="width:' +
          Math.max(0, Math.min(100, share)).toFixed(1) + '%"></i></div><span>' +
          esc(ckPct(share)) + "</span></div>" : "—") + "</td>" +
        "<td>" + (diskTotal ? (
          '<div class="ck-node-disk"' + (mounts ? ' title="' + esc(mounts) + '"' : '') + ">" +
            '<div class="ck-disk-line">已用 ' + esc(fmtBytes(diskUsed)) + " / " + esc(fmtBytes(diskTotal)) +
              " · " + esc(ckPct(pct)) + "</div>" +
            '<div class="ck-cap-bar is-sm">' + ckCapSegs(scopeData, diskUsed, diskTotal) + "</div>" +
            '<div class="ck-sub">数据 ' + esc(fmtBytes(scopeData)) + " · 其他 " + esc(fmtBytes(other)) +
              (dups ? " · 去重 " + esc(dups) + " 个挂载点" : "") +
              (nodeExcluded ? " · 未计入 " + esc(nodeExcluded) + " 个" : "") + "</div>" +
          "</div>"
        ) : '<span class="ck-dim">—</span>') + "</td>" +
        '<td class="num">' + (n.elapsed_ms != null ? esc(fmtInt(n.elapsed_ms)) + " ms" : "—") + "</td>" +
        "</tr>";
    }).join("");
  }

  // ----- databases -----
  function renderCkDatabases(view) {
    const latest = view.latest || {};
    const dbs = latest.databases || [];
    if (state.ckDb && !dbs.some((d) => d.database === state.ckDb)) state.ckDb = "";
    const sel = $("ckDbFilter");
    sel.innerHTML = '<option value="">全部数据库</option>' + dbs.map((d) => (
      '<option value="' + esc(d.database) + '">' + esc(d.database) + " · " + esc(fmtBytes(d.bytes)) + "</option>"
    )).join("");
    sel.value = state.ckDb || "";
    const body = $("ckDbTable").querySelector("tbody");
    body.innerHTML = dbs.length ? dbs.map((d) => (
      '<tr data-ck-db="' + esc(d.database) + '"' + (state.ckDb === d.database ? ' class="ck-row-active"' : "") + ">" +
      '<td class="name">' + esc(d.database) + (d.is_system ? ' <span class="ot-pill">system</span>' : "") + "</td>" +
      '<td class="num">' + esc(fmtInt(d.table_count)) + "</td>" +
      '<td class="num">' + esc(fmtBytes(d.bytes)) + "</td>" +
      '<td><div class="ck-share"><div class="ck-share-track"><i style="width:' + Math.max(0, Math.min(100, ckNum(d.share))).toFixed(1) + '%"></i></div><span>' + esc(ckPct(d.share)) + "</span></div></td>" +
      '<td class="num">' + esc(fmtInt(d.rows)) + "</td>" +
      "</tr>"
    )).join("") : '<tr><td colspan="5" class="ot-empty">没有数据库数据</td></tr>';
  }

  // ----- tables -----
  function ckSparkline(key) {
    const pts = ((state.ck && state.ck.history && state.ck.history.points) || []);
    const vals = pts.map((p) => ckNum((p.tables || {})[key])).filter((v, i) => {
      const p = pts[i];
      return p && Object.prototype.hasOwnProperty.call((p.tables || {}), key);
    });
    if (vals.length < 2) return '<span class="ck-dim">—</span>';
    const w = 96, h = 26, pad = 2;
    let max = Math.max.apply(null, vals.concat([1]));
    let min = Math.min.apply(null, vals);
    if (max === min) max = min + 1;
    const coords = vals.map((v, i) => [
      pad + (w - 2 * pad) * (i / (vals.length - 1)),
      h - pad - (h - 2 * pad) * ((v - min) / (max - min)),
    ]);
    const d = coords.map((c, i) => (i ? "L" : "M") + c[0].toFixed(1) + "," + c[1].toFixed(1)).join(" ");
    const last = coords[coords.length - 1];
    const tip = key + " · " + fmtTime(pts[0].ts) + " → " + fmtTime(pts[pts.length - 1].ts) +
      " · " + fmtBytes(vals[0]) + " → " + fmtBytes(vals[vals.length - 1]);
    return '<svg class="ck-spark" viewBox="0 0 ' + w + " " + h + '" width="' + w + '" height="' + h + '" role="img" aria-label="增长趋势">' +
      '<title>' + esc(tip) + "</title>" +
      '<path class="ck-spark-line" d="' + d + '"/>' +
      '<circle class="ck-spark-dot" cx="' + last[0].toFixed(1) + '" cy="' + last[1].toFixed(1) + '" r="2"/>' +
      "</svg>";
  }
  function ckNodeBar(nodeBytes, total) {
    const nb = nodeBytes || {};
    const keys = Object.keys(nb).filter((k) => ckNum(nb[k]) > 0);
    if (!keys.length || !total) return '<span class="ck-dim">—</span>';
    const segs = keys.map((k) => {
      const v = ckNum(nb[k]);
      const pct = Math.max(0.8, v * 100 / total);
      const name = ckNodeName(k);
      return '<span class="ck-node-seg" style="width:' + pct.toFixed(2) + "%;background:" + ckNodeColor(k) +
        '" title="' + esc(name + "：" + fmtBytes(v) + "（" + ckPct(v * 100 / total) + "）") + '"></span>';
    }).join("");
    const tips = keys.map((k) => ckNodeName(k) + " " + fmtBytes(nb[k]) + "（" + ckPct(nb[k] * 100 / total) + "）").join("；");
    return '<div class="ck-nodebar" title="' + esc(tips) + '">' + segs + "</div>" +
      '<div class="ck-sub">' + esc(keys.length) + " 个节点</div>";
  }
  function ckKeepDelta(t) {
    const cmp = t.retention_compare || "";
    const diff = t.retention_diff_hours;
    if (!cmp || diff == null) return "";
    if (cmp === "within") return '<span class="ck-keep-delta is-ok">与配置基本一致</span>';
    const text = "较配置 " + (diff > 0 ? "+" : "-") + ckDurationText(Math.abs(diff));
    return '<span class="ck-keep-delta ' + (cmp === "exceeds" ? "is-bad" : "is-dim") + '">' + esc(text) + "</span>";
  }
  function ckKeepActual(t) {
    const actual = t.actual_retention_hours;
    if (actual == null) {
      return '<div class="ck-keep-actual"><span class="ck-dim">实际保存 —</span></div>';
    }
    const latest = (state.ck && state.ck.latest) || {};
    const tips = [];
    if (t.data_min) tips.push("最早数据 " + t.data_min);
    if (t.data_max) tips.push("最晚数据 " + t.data_max);
    if (t.data_span_hours != null) tips.push("数据跨度 " + ckDurationText(t.data_span_hours));
    if (latest.generated_at) tips.push("采集时间 " + fmtTime(latest.generated_at));
    tips.push("实际保存时长 = 采集时间 − 最早数据时间");
    return '<div class="ck-keep-actual" title="' + esc(tips.join(" · ")) + '">实际保存 <b>' +
      esc(ckDurationText(actual)) + "</b> " + ckKeepDelta(t) + "</div>";
  }
  function ckTtlCell(t) {
    const ttl = t.ttl || {};
    const status = t.ttl_status || "none";
    const actualHtml = ckKeepActual(t);
    if (status === "unknown") {
      const raw = ttl.text || "";
      const sub = t.ttl_known === false || !raw
        ? "未读取到表 DDL（请检查 system.tables 读取权限）"
        : "TTL 规则无法换算为固定保留时长";
      return '<span class="ck-ttl-badge ck-dim">TTL 未知</span>' + actualHtml +
        (raw ? '<div class="ck-ttl-raw" title="' + esc(raw) + '">' + esc(raw) + "</div>" : "") +
        '<div class="ck-ttl-sub">' + esc(sub) + "</div>";
    }
    if (status === "none") {
      return '<span class="ck-ttl-badge ck-bad">未配置 TTL</span>' + actualHtml +
        '<div class="ck-ttl-raw" title="无 TTL / 老化策略">无 TTL / 老化策略</div>' +
        '<div class="ck-ttl-sub">数据会持续增长，请关注扩容</div>';
    }
    if (status === "move_only") {
      const moveTxt = ttl.move_hours != null ? ckDurationText(ttl.move_hours) : "";
      const sub = [];
      if (moveTxt) sub.push(moveTxt + "后转冷存");
      if (ttl.move_to) sub.push("转入 " + ttl.move_to);
      return '<span class="ck-ttl-badge ck-warn">仅迁移冷存</span>' + actualHtml +
        '<div class="ck-ttl-raw" title="' + esc(ttl.text || "") + '">' + esc(ttl.text || "") + "</div>" +
        '<div class="ck-ttl-sub">' + esc(sub.join(" · ") || "未设置删除规则") + "</div>";
    }
    const cfg = t.configured_retention_hours != null ? t.configured_retention_hours :
      (t.retention_days != null ? t.retention_days * 24 : (ttl.delete_hours != null ? ttl.delete_hours : null));
    const badgeCls = status === "overdue" ? "ck-bad" : (status === "stale" ? "ck-warn" : "ck-ok");
    const badge = cfg != null ? "配置 " + ckDurationText(cfg) : "配置 TTL";
    let head = '<span class="ck-ttl-badge ' + badgeCls + '">' + esc(badge) + "</span>";
    if (t.ttl_oldest_exceeds || status === "stale") {
      head += ' <span class="ck-ttl-badge ck-warn">超出保留期</span>';
    }
    if (t.ttl_delete_overdue || status === "overdue") {
      head += ' <span class="ck-ttl-badge ck-bad">TTL 清理滞后</span>';
    }
    const sub = [];
    if (t.data_min) sub.push("最早 " + ckDateShort(t.data_min));
    if (t.delete_ttl_min) {
      const delMin = ckDateShort(t.delete_ttl_min);
      const delMax = t.delete_ttl_max ? ckDateShort(t.delete_ttl_max) : "";
      sub.push("预计删除 " + delMin + (delMax && delMax !== delMin ? " ~ " + delMax : ""));
    }
    return head + actualHtml +
      '<div class="ck-ttl-raw" title="' + esc(ttl.text || "") + '">' + esc(ttl.text || "") + "</div>" +
      (sub.length ? '<div class="ck-ttl-sub">' + esc(sub.join(" · ")) + "</div>" : "");
  }
  function ckTimeRangeCell(t) {
    const hasRange = !!(t.data_min || t.data_max);
    const range = hasRange ? (ckDateShort(t.data_min || "—") + " → " + ckDateShort(t.data_max || "—")) : "—";
    const tips = [];
    if (t.data_min) tips.push("最早数据 " + t.data_min);
    if (t.data_max) tips.push("最晚数据 " + t.data_max);
    if (t.data_span_hours != null) tips.push("数据跨度 " + ckDurationText(t.data_span_hours));
    const meta = [];
    if (t.data_span_hours != null) meta.push("数据跨度 " + ckDurationText(t.data_span_hours));
    meta.push((t.partition_count || 0) + " 个分区");
    const partBits = [];
    if (t.partition_key) partBits.push(t.partition_key);
    if (t.min_partition) {
      partBits.push("分区 " + t.min_partition +
        (t.max_partition && t.max_partition !== t.min_partition ? " ~ " + t.max_partition : ""));
    }
    return '<td><div class="ck-time-range"' + (tips.length ? ' title="' + esc(tips.join(" · ")) + '"' : "") +
      ">" + esc(range) + "</div>" +
      '<div class="ck-sub">' + esc(meta.join(" · ")) + "</div>" +
      (partBits.length ? '<div class="ck-sub">' + esc(partBits.join(" · ")) + "</div>" : "") + "</td>";
  }
  function ckGrowthCell(t) {
    const g = t.growth || {};
    const lines = [];
    if (g.delta_24h != null) {
      const v = g.delta_24h;
      lines.push('<span class="ck-delta ' + (v >= 0 ? "is-up" : "is-down") + '">' +
        (v >= 0 ? "+" : "-") + esc(fmtBytes(Math.abs(v))) + " / 24h</span>");
    }
    if (g.delta_7d != null) {
      const v = g.delta_7d;
      lines.push('<span class="ck-delta ' + (v >= 0 ? "is-up" : "is-down") + '">' +
        (v >= 0 ? "+" : "-") + esc(fmtBytes(Math.abs(v))) + " / 7d</span>");
    }
    if (!lines.length && t.est_daily_bytes != null) {
      lines.push('<span class="ck-dim">日均估算 ' + esc(fmtBytes(t.est_daily_bytes)) + "</span>");
    }
    if (!lines.length) lines.push('<span class="ck-dim">趋势积累中</span>');
    return '<div class="ck-growth"><div class="ck-growth-text">' + lines.join("") + "</div>" + ckSparkline(t.key) + "</div>";
  }
  function ckSortRows(rows, sort) {
    if (sort === "name") return rows.slice().sort((a, b) => String(a.key).localeCompare(String(b.key)));
    if (sort === "growth") return rows.slice().sort((a, b) => {
      const av = (a.growth && a.growth.delta_24h != null) ? a.growth.delta_24h : -Infinity;
      const bv = (b.growth && b.growth.delta_24h != null) ? b.growth.delta_24h : -Infinity;
      return bv - av || (b.bytes || 0) - (a.bytes || 0);
    });
    if (sort === "ttl") return rows.slice().sort((a, b) => {
      const av = a.configured_retention_hours != null ? a.configured_retention_hours :
        (a.retention_days != null ? a.retention_days * 24 : Infinity);
      const bv = b.configured_retention_hours != null ? b.configured_retention_hours :
        (b.retention_days != null ? b.retention_days * 24 : Infinity);
      return av - bv || (b.bytes || 0) - (a.bytes || 0);
    });
    if (sort === "actual") return rows.slice().sort((a, b) => {
      const av = a.actual_retention_hours == null ? -Infinity : a.actual_retention_hours;
      const bv = b.actual_retention_hours == null ? -Infinity : b.actual_retention_hours;
      return bv - av || (b.bytes || 0) - (a.bytes || 0);
    });
    return rows.slice().sort((a, b) => (b.bytes || 0) - (a.bytes || 0) || String(a.key).localeCompare(String(b.key)));
  }
  function renderCkTables(view) {
    const latest = view.latest || {};
    const all = latest.tables || [];
    const q = (state.ckSearch || "").trim().toLowerCase();
    const db = state.ckDb || "";
    const sort = $("ckTableSort").value || "size";
    const onlyNoTtl = $("ckOnlyNoTtl").checked;
    const filtered = all.filter((t) => {
      if (db && t.database !== db) return false;
      if (onlyNoTtl && !["none", "stale", "overdue", "unknown"].includes(t.ttl_status)) return false;
      if (q) {
        const hay = [t.database, t.table, t.engine, t.key].join(" ").toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      return true;
    });
    const rows = ckSortRows(filtered, sort);
    const sum = rows.reduce((a, t) => a + (t.bytes || 0), 0);
    $("ckTableCount").textContent = "显示 " + rows.length + " / " + all.length + " 个表" + (rows.length ? " · 合计 " + fmtBytes(sum) : "");
    const body = $("ckTable").querySelector("tbody");
    if (!rows.length) {
      body.innerHTML = '<tr><td colspan="8" class="ot-empty">' +
        (all.length ? "没有匹配的表；请调整搜索或数据库筛选。" : "暂无表数据；请确认 ClickHouse 节点可查询。") +
        "</td></tr>";
      return;
    }
    body.innerHTML = rows.map((t) => {
      return '<tr data-ck-table="' + esc(t.key) + '">' +
        '<td class="name" title="' + esc(t.key) + '"><div class="ck-tbl-name">' + esc(t.database) + ".<b>" + esc(t.table) + "</b></div>" +
          '<div class="ck-sub">' + esc(t.engine || "—") +
            (t.is_system ? ' <span class="ot-pill">system</span>' : "") +
            (t.replicated ? ' <span class="ot-pill">Replicated</span>' : "") +
            (t.compression_ratio ? " · 压缩比 " + esc(t.compression_ratio) + "x" : "") + "</div></td>" +
        '<td class="num"><div class="ck-size">' + esc(fmtBytes(t.bytes)) + "</div>" +
          '<div class="ck-share"><div class="ck-share-track"><i style="width:' + Math.max(0, Math.min(100, ckNum(t.share))).toFixed(1) + '%"></i></div><span>' + esc(ckPct(t.share)) + "</span></div></td>" +
        '<td class="num">' + esc(fmtInt(t.rows)) + '<div class="ck-sub">' + esc(fmtInt(t.parts)) + " parts</div></td>" +
        ckTimeRangeCell(t) +
        "<td>" + ckTtlCell(t) + "</td>" +
        "<td>" + ckGrowthCell(t) + "</td>" +
        "<td>" + ckNodeBar(t.node_bytes, t.bytes) + "</td>" +
        '<td><button type="button" class="ot-btn small" data-ck-part data-db="' + esc(t.database) + '" data-table="' + esc(t.table) + '">分区</button></td>' +
        "</tr>";
    }).join("");
  }

  // ----- actions -----
  async function saveCk() {
    const btn = $("ckSaveBtn");
    btn.disabled = true;
    setMsg("ckMsg", "");
    setCkRunMsg("");
    try {
      const r = await postJSON("/api/ops-tools/clickhouse/save", ckBody());
      state.ck = r.view || state.ck;
      renderCk();
      setMsg("ckMsg", "ClickHouse 采集设置已保存。可切换到「容量总览」点击页面顶部「立即采集」。", "ok");
    } catch (e) {
      setMsg("ckMsg", e.message, "err");
    } finally {
      btn.disabled = false;
    }
  }
  function renderCkTestResult(data, headline) {
    const box = $("ckTestResult");
    if (!data || !data.nodes || !data.nodes.length) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    box.hidden = false;
    box.innerHTML = '<div class="ck-test-head">' + esc(headline || "连接测试结果") + "</div>" +
      data.nodes.map((n) => (
        '<div class="ck-test-item ' + (n.ok ? "is-ok" : "is-bad") + '">' +
        '<span class="ot-badge ' + (n.ok ? "ot-up" : "ot-down") + '"><i class="ot-dot"></i>' + (n.ok ? "连接成功" : "连接失败") + "</span>" +
        '<b>' + esc(n.name || n.host || n.key) + "</b>" +
        '<span class="ck-sub">' + esc(n.scheme === "cluster" ? ("ClickHouse 分片 · " + (n.host || "")) :
          ((n.scheme || "http") + "://" + n.host + ":" + n.port)) + "</span>" +
        (n.ok ? '<span class="ck-sub">版本 ' + esc(n.version || "?") + " · 主机 " + esc(n.hostname || "?") + " · 磁盘 " + esc(ckPct(n.disk_use_pct)) + " · " + esc(fmtInt(n.elapsed_ms)) + " ms</span>" :
          '<span class="ck-node-err">' + esc(n.error || "连接失败") + "</span>") +
        "</div>"
      )).join("");
  }
  async function testCk() {
    const btn = $("ckTestBtn");
    btn.disabled = true;
    setMsg("ckMsg", "");
    setCkRunMsg("");
    $("ckTestResult").hidden = true;
    loading(true, "正在测试 ClickHouse 集群连接…");
    try {
      const r = await postJSON("/api/ops-tools/clickhouse/test", ckBody());
      renderCkTestResult(r, "连接测试结果：" + (r.ok_count || 0) + " / " + (r.node_count || 0) + " 个分片可用");
      if (r.ok) setMsg("ckMsg", "连接测试完成：" + (r.ok_count || 0) + " / " + (r.node_count || 0) + " 个分片可用。", r.ok_count === r.node_count ? "ok" : "warn");
      else setMsg("ckMsg", "所有 ClickHouse 分片连接失败，请检查组件监控的 ClickHouse 连接、K8s/SSH 执行通道和账号权限。", "err");
    } catch (e) {
      setMsg("ckMsg", e.message, "err");
    } finally {
      btn.disabled = false;
      loading(false);
    }
  }
  async function runCk() {
    const btn = $("ckRunBtn");
    btn.disabled = true;
    setMsg("ckMsg", "");
    setCkRunMsg("");
    $("ckTestResult").hidden = true;
    loading(true, "正在采集 ClickHouse 集群容量（通过 cluster() 汇总分片）…");
    try {
      const r = await postJSON("/api/ops-tools/clickhouse/run", ckBody());
      if (r.view) {
        state.ck = r.view;
        renderCk();
      }
      // 从采集配置页发起采集成功后，直接切到总览查看结果；其它标签页保持当前位置并就地更新。
      if (r.ok && r.view && r.view.latest && state.ckTab === "config") selectCkTab("overview");
      if (r.ok) {
        const partial = !!(r.result && r.result.partial);
        ckNotify(partial ? "采集完成，但部分分片失败；合计为部分分片数据。" : "采集完成。", partial ? "warn" : "ok");
      } else {
        const errs = (r.result && r.result.errors) || [];
        const text = errs.length ? errs.map((e) => (e.host || e.key) + "：" + e.error).join("；") : "所有分片查询失败";
        ckNotify("采集失败：" + text, "err");
        if (r.result && r.result.nodes) renderCkTestResult({ nodes: r.result.nodes }, "本次采集分片结果");
        else renderCkTestResult({ nodes: [] });
      }
    } catch (e) {
      ckNotify(e.message, "err");
    } finally {
      btn.disabled = false;
      loading(false);
    }
  }

  // ----- partitions -----
  function openCkPartitionModal() {
    const m = $("ckPartModal");
    if (!m) return;
    m.hidden = false;
    const close = $("ckPartitionClose");
    if (close) setTimeout(() => close.focus(), 30);
  }
  async function loadCkPartitions(db, table) {
    const seq = ++state.ckPartitionSeq;
    state.ckPartition = null;
    // 在弹窗中展示，不切换当前标签页；请求返回前弹窗内显示加载态。
    openCkPartitionModal();
    if ($("ckPartitionEmpty")) $("ckPartitionEmpty").hidden = true;
    if ($("ckPartitionBody")) $("ckPartitionBody").hidden = false;
    $("ckPartitionTitle").textContent = "分区分布 · " + db + "." + table;
    $("ckPartitionMeta").textContent = "正在读取 " + db + "." + table + " 的分区…";
    $("ckPartitionChart").innerHTML = '<div class="ot-empty">正在读取分区数据…</div>';
    $("ckPartitionTable").querySelector("tbody").innerHTML = "";
    try {
      const d = await api("/api/ops-tools/clickhouse/partitions?env=" + enc(state.envId) +
        "&database=" + enc(db) + "&table=" + enc(table));
      if (seq !== state.ckPartitionSeq) return;
      state.ckPartition = d;
      renderCkPartitions();
    } catch (e) {
      if (seq !== state.ckPartitionSeq) return;
      state.ckPartition = { ok: false, error: e.message, database: db, table: table };
      renderCkPartitions();
    }
  }
  function renderCkPartitions() {
    const d = state.ckPartition || {};
    if (!d.database) {
      resetCkPartitionView();
      return;
    }
    if ($("ckPartitionEmpty")) $("ckPartitionEmpty").hidden = true;
    if ($("ckPartitionBody")) $("ckPartitionBody").hidden = false;
    $("ckPartitionTitle").textContent = "分区分布 · " + d.database + "." + d.table;
    if (!d.ok && !(d.partitions || []).length) {
      $("ckPartitionMeta").textContent = "";
      $("ckPartitionChart").innerHTML = '<div class="ot-empty">读取分区失败：' + esc(d.error || "未知错误") + "</div>";
      $("ckPartitionTable").querySelector("tbody").innerHTML = "";
      return;
    }
    const byDay = $("ckPartitionByDay").checked;
    const days = d.days || [];
    const parts = d.partitions || [];
    const useDays = byDay && days.length >= 2;
    let items = useDays ? days : parts;
    let labelFn, titleFn;
    if (useDays) {
      labelFn = (x) => String(x.date || "").slice(5);
      titleFn = (x) => x.date + " · " + fmtBytes(x.bytes) + " · " + fmtInt(x.rows) + " 行";
    } else {
      const limited = items.length > 60 ? items.slice(-60) : items;
      items = limited;
      labelFn = (x) => {
        const p = String(x.partition || "");
        return p.length >= 10 ? p.slice(5, 16) : p;
      };
      titleFn = (x) => (x.partition || "") + " · " + fmtBytes(x.bytes) + " · " + fmtInt(x.rows) + " 行";
    }
    const table = d.table_meta || {};
    const ttlText = table.ttl ? table.ttl.text : "";
    const meta = [];
    meta.push("共 " + (d.partition_count || 0) + " 个分区");
    meta.push("合计 " + fmtBytes(d.total_bytes || 0));
    if (d.time_from || d.time_to) {
      let tr = ckDateShort(d.time_from) + " → " + ckDateShort(d.time_to);
      if (table.data_span_hours != null) tr += "（数据跨度 " + ckDurationText(table.data_span_hours) + "）";
      meta.push(tr);
    }
    if (table.configured_retention_hours != null) {
      meta.push("配置保存 " + ckDurationText(table.configured_retention_hours));
    } else if (table.ttl && table.ttl.has_ttl && table.ttl.has_move) {
      meta.push("仅迁移冷存");
    } else if (table.ttl_known === false || table.ttl_status === "unknown") {
      meta.push("TTL 未知");
    } else if (table.ttl_known) {
      meta.push("未配置 TTL");
    }
    if (table.actual_retention_hours != null) {
      meta.push("实际保存 " + ckDurationText(table.actual_retention_hours));
    }
    if (ttlText) meta.push("TTL " + ttlText);
    if (d.partial) meta.push("部分节点失败");
    if (items.length < (useDays ? days.length : parts.length)) meta.push("图表仅显示最近 " + items.length + " 项");
    $("ckPartitionMeta").textContent = meta.join(" · ");
    $("ckPartitionMeta").title = ttlText ? "TTL " + ttlText : "";
    $("ckPartitionChart").innerHTML = items.length ? ckBarChart(items, labelFn, titleFn) :
      '<div class="ot-empty">没有分区数据</div>';
    const rows = parts.slice().reverse();
    const body = $("ckPartitionTable").querySelector("tbody");
    body.innerHTML = rows.length ? rows.map((p) => (
      "<tr>" +
      '<td class="name">' + esc(p.partition || "—") + "</td>" +
      '<td class="mono">' + esc((p.min_time || "—") + (p.max_time && p.max_time !== p.min_time ? " → " + p.max_time : "")) + "</td>" +
      '<td class="num">' + esc(fmtBytes(p.bytes)) + "</td>" +
      '<td class="num">' + esc(fmtInt(p.rows)) + "</td>" +
      '<td class="num">' + esc(fmtInt(p.parts)) + "</td>" +
      "<td>" + ckNodeBar(p.node_bytes, p.bytes) + "</td>" +
      "</tr>"
    )).join("") : '<tr><td colspan="6" class="ot-empty">没有分区数据</td></tr>';
  }
  function ckBarChart(items, labelFn, titleFn) {
    const w = 920, h = 220;
    const pad = { l: 66, r: 18, t: 16, b: 34 };
    const n = items.length;
    const vals = items.map((x) => ckNum(x.bytes));
    let max = Math.max.apply(null, vals.concat([1]));
    max = max * 1.08;
    const plotW = w - pad.l - pad.r;
    const plotH = h - pad.t - pad.b;
    const step = plotW / Math.max(1, n);
    const bw = Math.max(2, step * 0.68);
    let g = "";
    for (let i = 0; i <= 4; i++) {
      const yy = pad.t + plotH * i / 4;
      const v = max * (1 - i / 4);
      g += '<line class="ck-chart-grid" x1="' + pad.l + '" y1="' + yy.toFixed(1) + '" x2="' + (w - pad.r) + '" y2="' + yy.toFixed(1) + '"/>' +
        '<text class="ck-chart-label" x="' + (pad.l - 6) + '" y="' + (yy + 3).toFixed(1) + '" text-anchor="end">' + esc(fmtBytes(v)) + "</text>";
    }
    let bars = "", labels = "";
    const every = Math.max(1, Math.ceil(n / 10));
    items.forEach((x, i) => {
      const v = ckNum(x.bytes);
      const bh = Math.max(0, plotH * v / max);
      const x0 = pad.l + i * step + (step - bw) / 2;
      const y0 = pad.t + plotH - bh;
      bars += '<rect class="ck-bar" x="' + x0.toFixed(1) + '" y="' + y0.toFixed(1) + '" width="' + bw.toFixed(1) +
        '" height="' + bh.toFixed(1) + '"><title>' + esc(titleFn(x)) + "</title></rect>";
      if (i % every === 0 || i === n - 1) {
        labels += '<text class="ck-chart-label" x="' + (x0 + bw / 2).toFixed(1) + '" y="' + (h - 10) +
          '" text-anchor="middle">' + esc(labelFn(x)) + "</text>";
      }
    });
    return '<svg class="ck-chart" viewBox="0 0 ' + w + " " + h + '" role="img" aria-label="分区分布图">' + g + bars + labels + "</svg>";
  }

  // ----- events -----
  function bindCkEvents() {
    if (!$("ckSaveBtn")) return;
    // 页面内标签页：容量总览 / 节点 / 库表排行 / 分区分布 / 采集配置
    document.querySelectorAll("#ckTabs .df-tab").forEach((b) => {
      b.addEventListener("click", () => selectCkTab(b.dataset.ckTab));
    });
    if ($("ckTabs")) {
      $("ckTabs").addEventListener("keydown", (e) => {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        const tabs = [...document.querySelectorAll("#ckTabs .df-tab")];
        const i = tabs.findIndex((x) => x.classList.contains("active"));
        if (i < 0) return;
        const n = (i + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        tabs[n].focus();
        selectCkTab(tabs[n].dataset.ckTab);
        e.preventDefault();
      });
    }
    window.addEventListener("hashchange", () => {
      // 顶层模式切换由 bindCapEvents 统一处理；仅当当前确在 ClickHouse 模式时同步页内标签。
      if (state.capMode && state.capMode !== "clickhouse") return;
      const h = ckTabFromHash();
      if (h && h !== state.ckTab) selectCkTab(h);
    });
    // 初始标签页：hash 优先，无 hash 默认「容量总览」。
    const rawHash = (location.hash || "").replace(/^#/, "");
    if (CK_TAB_ALIASES[rawHash]) {
      // 兼容旧书签：原「节点」「分区分布」标签已合并 / 改为弹窗。
      try { history.replaceState(null, "", "#" + CK_TAB_ALIASES[rawHash]); } catch (e) {}
    }
    if (!state.ckTab) state.ckTab = ckTabFromHash() || "overview";
    selectCkTab(state.ckTab, { initial: true });
    if ($("ckGoConfig")) $("ckGoConfig").addEventListener("click", () => selectCkTab("config"));
    if ($("ckScheduleMode")) {
      $("ckScheduleMode").addEventListener("change", syncCkScheduleMode);
    }
    $("ckSaveBtn").addEventListener("click", saveCk);
    $("ckTestBtn").addEventListener("click", testCk);
    $("ckRunBtn").addEventListener("click", runCk);
    $("ckRefreshBtn").addEventListener("click", () => loadCk());
    if ($("ckSlowRunBtn")) $("ckSlowRunBtn").addEventListener("click", () => loadCkSlow(true));
    if ($("ckSlowRange")) {
      $("ckSlowRange").value = String(state.ckSlowRange || 1440);
      $("ckSlowRange").addEventListener("change", (e) => {
        state.ckSlowRange = Number(e.target.value) || 1440;
        updateCkSlowHint();
      });
    }
    if ($("ckSlowThreshold")) {
      $("ckSlowThreshold").value = String(state.ckSlowThreshold || 1000);
      $("ckSlowThreshold").addEventListener("change", (e) => {
        state.ckSlowThreshold = Number(e.target.value) || 1000;
        updateCkSlowHint();
      });
    }
    if ($("ckSlowSearch")) {
      $("ckSlowSearch").addEventListener("input", (e) => {
        state.ckSlowSearch = e.target.value || "";
        renderCkSlowPatterns();
      });
    }
    if ($("ckSlowGoConfig")) $("ckSlowGoConfig").addEventListener("click", () => selectCkTab("config"));
    $("ckSearch").addEventListener("input", (e) => {
      state.ckSearch = e.target.value || "";
      renderCkTables(state.ck || {});
    });
    $("ckDbFilter").addEventListener("change", (e) => {
      state.ckDb = e.target.value || "";
      renderCkDatabases(state.ck || {});
      renderCkTables(state.ck || {});
    });
    $("ckTableSort").addEventListener("change", () => renderCkTables(state.ck || {}));
    $("ckOnlyNoTtl").addEventListener("change", () => renderCkTables(state.ck || {}));
    $("ckDbTable").addEventListener("click", (e) => {
      const tr = e.target.closest("tr[data-ck-db]");
      if (!tr) return;
      state.ckDb = (tr.dataset.ckDb === state.ckDb) ? "" : tr.dataset.ckDb;
      renderCkDatabases(state.ck || {});
      renderCkTables(state.ck || {});
    });
    $("ckTable").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-ck-part]");
      if (!btn) return;
      loadCkPartitions(btn.dataset.db, btn.dataset.table);
    });
    $("ckTrendSelect").addEventListener("change", renderCkTrendChart);
    $("ckTrendPoints").addEventListener("change", renderCkTrendChart);
    $("ckPartitionByDay").addEventListener("change", renderCkPartitions);
    $("ckPartitionClose").addEventListener("click", closeCkPartitionModal);
    if ($("ckPartModal")) {
      $("ckPartModal").addEventListener("click", (e) => {
        if (e.target === $("ckPartModal")) closeCkPartitionModal();
      });
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape" && !$("ckPartModal").hidden) closeCkPartitionModal();
      });
    }
  }

  // ---------------- 平台容量分析：Server / MySQL ----------------
  const CAP_MODE_PANES = { server: "capPaneServer", clickhouse: "capPaneClickhouse", mysql: "capPaneMysql" };
  const CAP_DEFAULT_MODE = "server";

  function capNum(v) {
    const n = Number(v);
    return isFinite(n) ? n : null;
  }
  function capFixed(v, nd) {
    const n = capNum(v);
    if (n == null) return "—";
    return n.toFixed(nd == null ? 1 : nd);
  }
  function capPct(v, nd) {
    const s = capFixed(v, nd);
    return s === "—" ? s : s + "%";
  }
  function capGb(v) {
    const s = capFixed(v, 2);
    return s === "—" ? s : s + " GB";
  }
  function capMs(ms) {
    const n = capNum(ms);
    if (n == null) return "—";
    return n >= 1000 ? (n / 1000).toFixed(2) + " s" : n.toFixed(1) + " ms";
  }
  function capElapsed(ms) {
    const n = capNum(ms);
    if (n == null) return "—";
    return n >= 1000 ? (n / 1000).toFixed(2) + " s" : Math.round(n) + " ms";
  }
  function capRangeLabel(minutes) {
    const m = Number(minutes) || 60;
    if (m === 60) return "最近 1 小时";
    if (m === 360) return "最近 6 小时";
    if (m === 1440) return "最近 24 小时";
    if (m === 10080) return "最近 7 天";
    return "最近 " + m + " 分钟";
  }
  function capChip(text, cls) {
    return '<span class="ck-chip' + (cls ? " " + cls : "") + '">' + esc(text) + "</span>";
  }
  function capMiniBar(pct, cls) {
    const n = capNum(pct);
    const w = Math.max(0, Math.min(100, n == null ? 0 : n));
    return '<div class="cap-mini"><i' + (cls ? ' class="' + cls + '"' : "") +
      ' style="width:' + w.toFixed(1) + '%"></i></div>';
  }
  function capPost(url, body) {
    return fetch(url, {
      method: "POST", cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    }).then(async (r) => {
      let j = null;
      try { j = await r.json(); } catch (e) {}
      if (r.status === 401) {
        location.href = "/?login=1";
        throw new Error("登录已失效");
      }
      if (!r.ok) throw new Error((j && (j.error || j.message)) || ("HTTP " + r.status));
      return j || {};
    });
  }

  // 数字列点击排序（SKILL §4.6）：TopN 表格先按全量候选排序，再截取展示。
  const CAP_SORT_DEFAULTS = {
    server: { key: "cpu_max", dir: "desc" },
    ingesterQueues: { key: "pending_max", dir: "desc" },
    serverQueues: { key: "pending_max", dir: "desc" },
    pipeline: { key: "decoder_drop", dir: "desc" },
    mysqlDb: { key: "total", dir: "desc" },
    mysqlTable: { key: "total", dir: "desc" },
    ckSlowPatterns: { key: "total_ms", dir: "desc" },
    mysqlSlowPatterns: { key: "total_ms", dir: "desc" },
  };
  function capSortState(tableKey) {
    if (!state.capSort[tableKey]) {
      const d = CAP_SORT_DEFAULTS[tableKey] || { key: "", dir: "desc" };
      state.capSort[tableKey] = { key: d.key, dir: d.dir };
    }
    return state.capSort[tableKey];
  }
  function capSortValue(tableKey, key, row) {
    if (!row) return null;
    if (tableKey === "server") {
      const map = {
        cpu_max: "cpu_max", lpc_max: "lpc_max", mem_max_gb: "mem_max_gb",
        host_mem_avail_pct: "host_mem_avail_pct", disk_pct: "disk_pct",
        queue_pending_max: "queue_pending_max",
      };
      return row[map[key] || key];
    }
    if (tableKey === "ingesterQueues" || tableKey === "serverQueues") {
      return row[key];
    }
    if (tableKey === "pipeline") {
      return row[key];
    }
    if (tableKey === "mysqlDb") {
      const map = {
        tables: "tables", rows: "rows", data: "data_bytes", index: "index_bytes",
        total: "total_bytes", free: "free_bytes", share: "share_pct",
      };
      return row[map[key] || key];
    }
    if (tableKey === "mysqlTable") {
      if (key === "name") return (row.database || "") + "." + (row.table || "");
      const map = {
        rows: "rows", data: "data_bytes", index: "index_bytes",
        total: "total_bytes", free: "free_bytes",
      };
      return row[map[key] || key];
    }
    if (tableKey === "ckSlowPatterns") {
      if (key === "read_bytes") {
        const bytes = slowNum(row.read_bytes);
        return bytes != null ? bytes : slowNum(row.read_rows);
      }
      return row[key];
    }
    if (tableKey === "mysqlSlowPatterns") {
      return row[key];
    }
    return row[key];
  }
  function capSortTie(tableKey, a, b) {
    if (tableKey === "server") return String(a.host || "").localeCompare(String(b.host || ""));
    if (tableKey === "ingesterQueues" || tableKey === "serverQueues") {
      return (String(a.host || "") + "\u0000" + String(a.module || "") + "\u0000" + String(a.index || ""))
        .localeCompare(String(b.host || "") + "\u0000" + String(b.module || "") + "\u0000" + String(b.index || ""));
    }
    if (tableKey === "pipeline") return String(a.host || "").localeCompare(String(b.host || ""));
    if (tableKey === "mysqlDb") return String(a.name || "").localeCompare(String(b.name || ""));
    if (tableKey === "mysqlTable") {
      return (String(a.database || "") + "\u0000" + String(a.table || ""))
        .localeCompare(String(b.database || "") + "\u0000" + String(b.table || ""));
    }
    if (tableKey === "ckSlowPatterns") {
      return String(a.hash || a.sql || "").localeCompare(String(b.hash || b.sql || ""));
    }
    if (tableKey === "mysqlSlowPatterns") {
      return String(a.digest || a.sql || "").localeCompare(String(b.digest || b.sql || ""));
    }
    return 0;
  }
  function capSortedRows(tableKey, rows) {
    const st = capSortState(tableKey);
    const list = (rows || []).slice();
    const dir = st.dir === "asc" ? 1 : -1;
    list.sort((a, b) => {
      const av = capSortValue(tableKey, st.key, a);
      const bv = capSortValue(tableKey, st.key, b);
      const aMissing = av === null || av === undefined || av === "" ||
        (typeof av === "number" && !isFinite(av));
      const bMissing = bv === null || bv === undefined || bv === "" ||
        (typeof bv === "number" && !isFinite(bv));
      if (aMissing !== bMissing) return aMissing ? 1 : -1;
      let c = 0;
      if (typeof av === "number" && typeof bv === "number") c = av - bv;
      else if (!aMissing && !bMissing) c = String(av).localeCompare(String(bv));
      if (c === 0) c = capSortTie(tableKey, a, b);
      return c * dir;
    });
    return list;
  }
  function capSortToggle(tableKey, key) {
    if (!key) return;
    const st = capSortState(tableKey);
    if (st.key === key) st.dir = st.dir === "desc" ? "asc" : "desc";
    else { st.key = key; st.dir = "desc"; }
    if (tableKey === "mysqlTable") {
      state.capMysqlSort = key;
      const sel = $("capMysqlSort");
      if (sel) sel.value = key;
      renderCapMysqlTables();
    } else if (tableKey === "mysqlDb") {
      renderCapMysql();
    } else if (tableKey === "ckSlowPatterns") {
      renderCkSlowPatterns();
    } else if (tableKey === "mysqlSlowPatterns") {
      renderCapMysqlSlowPatterns();
    } else {
      renderCapServer();
    }
    capUpdateSortHeaders();
  }

  // 队列表 Server / 队列 module 列筛选：勾选即排除（默认全选），支持搜索与单选 / 多选。
  function capQueueFilterTableLabel(tableKey) {
    return tableKey === "ingesterQueues" ? "Ingester 队列" : "Server 队列";
  }
  function capQueueFilterFieldLabel(field) {
    return field === "host" ? "Server" : "队列 module";
  }
  function capQueueFilterRowsFor(view, tableKey) {
    if (!view) return [];
    return (tableKey === "ingesterQueues" ? view.ingester_queues : view.server_queues) || [];
  }
  function capQueueFieldValue(row, field) {
    const v = field === "host" ? row.host : row.module;
    return v == null || v === "" ? "—" : String(v);
  }
  function capQueueFilterExcluded(tableKey, field) {
    const t = state.capQueueFilters && state.capQueueFilters[tableKey];
    if (!t) return new Set();
    if (!t[field]) t[field] = new Set();
    return t[field];
  }
  function capQueueFilterOptions(tableKey, rows) {
    const sets = { host: new Set(), module: new Set() };
    (rows || []).forEach((r) => {
      sets.host.add(capQueueFieldValue(r, "host"));
      sets.module.add(capQueueFieldValue(r, "module"));
    });
    const sortValues = (set) => Array.from(set).sort((a, b) => (
      a.localeCompare(b, undefined, { numeric: true })
    ));
    return { host: sortValues(sets.host), module: sortValues(sets.module) };
  }
  function capQueueFilteredRows(tableKey, rows) {
    const exHost = capQueueFilterExcluded(tableKey, "host");
    const exModule = capQueueFilterExcluded(tableKey, "module");
    return (rows || []).filter((r) => (
      !exHost.has(capQueueFieldValue(r, "host")) &&
      !exModule.has(capQueueFieldValue(r, "module"))
    ));
  }
  function capQueueFilterButtonSync(btn) {
    if (!btn) return;
    const tableKey = btn.dataset.capFilterTable;
    const field = btn.dataset.capFilterField;
    if (!tableKey || !field) return;
    const values = capQueueFilterOptions(tableKey, capQueueFilterRowsFor(state.capServer, tableKey))[field] || [];
    const excluded = capQueueFilterExcluded(tableKey, field);
    const selected = values.filter((v) => !excluded.has(v)).length;
    const active = selected !== values.length;
    btn.classList.toggle("is-active", active);
    const count = btn.querySelector(".cap-filter-count");
    if (count) {
      count.hidden = !active;
      count.textContent = active ? selected + "/" + values.length : "";
    }
    btn.setAttribute("aria-label", "按 " + capQueueFilterFieldLabel(field) + " 筛选：" +
      (active ? "已选 " + selected + " / " + values.length : "全部 " + values.length) +
      "，默认全选，可单选 / 多选");
  }
  function capQueueFilterButtonsSync() {
    document.querySelectorAll(".cap-filter-btn[data-cap-filter-table]").forEach(capQueueFilterButtonSync);
  }
  function capFilterPopStatus() {
    const ctx = state.capFilterPop;
    if (!ctx) return;
    const values = capQueueFilterOptions(ctx.tableKey, capQueueFilterRowsFor(state.capServer, ctx.tableKey))[ctx.field] || [];
    const excluded = capQueueFilterExcluded(ctx.tableKey, ctx.field);
    const selected = values.filter((v) => !excluded.has(v)).length;
    const all = $("capFilterAll");
    if (all) {
      all.checked = values.length > 0 && selected === values.length;
      all.indeterminate = selected > 0 && selected < values.length;
      all.disabled = values.length === 0;
    }
    if ($("capFilterAllText")) $("capFilterAllText").textContent = "全选（共 " + values.length + " 项）";
    if ($("capFilterCount")) $("capFilterCount").textContent = "已选 " + selected + " / " + values.length;
    if ($("capFilterPopTitle")) {
      $("capFilterPopTitle").textContent = capQueueFilterTableLabel(ctx.tableKey) + " · " +
        capQueueFilterFieldLabel(ctx.field);
    }
  }
  function capFilterPopRenderList() {
    const ctx = state.capFilterPop;
    const list = $("capFilterList");
    if (!ctx || !list) return;
    const values = capQueueFilterOptions(ctx.tableKey, capQueueFilterRowsFor(state.capServer, ctx.tableKey))[ctx.field] || [];
    const excluded = capQueueFilterExcluded(ctx.tableKey, ctx.field);
    const q = (($("capFilterSearch") && $("capFilterSearch").value) || "").trim().toLowerCase();
    const shown = values.filter((v) => !q || v.toLowerCase().includes(q));
    list.innerHTML = shown.length ? shown.map((v) => (
      '<label class="cap-filter-item"><input type="checkbox" data-v="' + esc(v) + '"' +
      (excluded.has(v) ? "" : " checked") + '><span>' + esc(v) + "</span></label>"
    )).join("") : '<div class="cap-filter-empty">' +
      (values.length ? "无匹配项" : "暂无筛选项") + "</div>";
    capFilterPopStatus();
  }
  function capFilterPopClose() {
    const pop = $("capFilterPop");
    if (pop) pop.hidden = true;
    state.capFilterPop = null;
    document.querySelectorAll(".cap-filter-btn[aria-expanded]").forEach((btn) => {
      btn.setAttribute("aria-expanded", "false");
    });
    if ($("capFilterSearch")) $("capFilterSearch").value = "";
  }
  function capFilterPopPosition() {
    const pop = $("capFilterPop");
    const ctx = state.capFilterPop;
    if (!pop || !ctx || !ctx.btn) return;
    const margin = 8;
    const gap = 6;
    const r = ctx.btn.getBoundingClientRect();
    const w = pop.offsetWidth;
    const h = pop.offsetHeight;
    let left = Math.min(r.left, window.innerWidth - w - margin);
    left = Math.max(margin, left);
    let top = r.bottom + gap;
    if (top + h > window.innerHeight - margin) top = Math.max(margin, r.top - h - gap);
    pop.style.left = left + "px";
    pop.style.top = top + "px";
  }
  function capFilterPopOpen(btn) {
    const pop = $("capFilterPop");
    const tableKey = btn && btn.dataset.capFilterTable;
    const field = btn && btn.dataset.capFilterField;
    if (!pop || !tableKey || !field) return;
    if (state.capFilterPop && state.capFilterPop.btn === btn && !pop.hidden) {
      capFilterPopClose();
      return;
    }
    capFilterPopClose();
    state.capFilterPop = { tableKey, field, btn };
    btn.setAttribute("aria-expanded", "true");
    if ($("capFilterSearch")) $("capFilterSearch").value = "";
    pop.hidden = false;
    capFilterPopRenderList();
    capFilterPopPosition();
    if ($("capFilterSearch")) $("capFilterSearch").focus();
  }
  function capFilterPopSetAll(checked) {
    const ctx = state.capFilterPop;
    if (!ctx) return;
    const values = capQueueFilterOptions(ctx.tableKey, capQueueFilterRowsFor(state.capServer, ctx.tableKey))[ctx.field] || [];
    const excluded = capQueueFilterExcluded(ctx.tableKey, ctx.field);
    if (checked) excluded.clear();
    else values.forEach((v) => excluded.add(v));
    capFilterPopRenderList();
    renderCapServer();
  }
  function resetCapQueueFilters() {
    state.capQueueFilters = {
      ingesterQueues: { host: new Set(), module: new Set() },
      serverQueues: { host: new Set(), module: new Set() },
    };
    capFilterPopClose();
  }

  function capUpdateSortHeaders() {
    document.querySelectorAll("table[data-cap-sort-table]").forEach((table) => {
      const tableKey = table.dataset.capSortTable;
      if (!tableKey) return;
      const st = capSortState(tableKey);
      table.querySelectorAll("th").forEach((th) => {
        const btn = th.querySelector("[data-cap-sort-key]");
        if (!btn) {
          th.removeAttribute("aria-sort");
          return;
        }
        const active = btn.dataset.capSortKey === st.key;
        th.setAttribute("aria-sort", active ? (st.dir === "asc" ? "ascending" : "descending") : "none");
        const ind = btn.querySelector(".cap-sort-ind");
        if (ind) ind.textContent = active ? (st.dir === "asc" ? "▲" : "▼") : "↕";
      });
    });
  }

  // hash 路由：顶层 #server / #clickhouse / #mysql（#mysql-overview 为旧别名）；
  // ClickHouse 子标签 #overview / #tables / #slow / #config（兼容 #nodes / #partitions）；
  // MySQL 子标签 #mysql（容量总览）/ #mysql-slow（慢查询分析）；清空 hash 回默认 Server。
  function capModeFromHash() {
    const h = (location.hash || "").replace(/^#/, "");
    if (h === "server") return "server";
    if (h === "mysql" || h === "mysql-slow" || h === "mysql-overview") return "mysql";
    if (h === "clickhouse" || CK_TABS.includes(CK_TAB_ALIASES[h] || h)) return "clickhouse";
    return "";
  }
  function capSetHash(hash) {
    if (!hash) return;
    const target = "#" + hash;
    if (location.hash !== target) {
      try { history.replaceState(null, "", target); } catch (e) {}
    }
  }
  function capApplyMode(mode) {
    state.capMode = mode;
    document.querySelectorAll("#capModes .cap-mode-btn").forEach((b) => {
      const on = b.dataset.capMode === mode;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    Object.keys(CAP_MODE_PANES).forEach((key) => {
      const el = $(CAP_MODE_PANES[key]);
      if (el) el.hidden = key !== mode;
    });
  }
  function capSelectMode(mode, opts) {
    opts = opts || {};
    if (!CAP_MODE_PANES[mode]) mode = CAP_DEFAULT_MODE;
    if (opts.initial) {
      capApplyMode(mode);
      return;
    }
    if (mode === "clickhouse") {
      if (opts.ckTab) state.ckTab = opts.ckTab;
      else if (opts.keepHash) {
        const h = ckTabFromHash();
        if (h) state.ckTab = h;
      }
      if (!state.ckTab) state.ckTab = "overview";
      capApplyMode("clickhouse");
      selectCkTab(state.ckTab, { initial: true });
      if (!opts.keepHash) capSetHash(state.ckTab);
    } else if (mode === "mysql") {
      if (opts.mysqlTab) state.mysqlTab = opts.mysqlTab;
      else {
        const mt = mysqlTabFromHash();
        if (mt) state.mysqlTab = mt;
      }
      if (!MYSQL_TABS.includes(state.mysqlTab)) state.mysqlTab = "overview";
      capApplyMode("mysql");
      syncMysqlPanes(state.mysqlTab);
      if (!opts.keepHash) capSetHash(state.mysqlTab === "slow" ? "mysql-slow" : "mysql");
    } else {
      capApplyMode(mode);
      if (!opts.keepHash) capSetHash(mode);
    }
    if (opts.load !== false) loadCapActive();
  }
  function initCapMode() {
    const mode = capModeFromHash() || CAP_DEFAULT_MODE;
    const rawHash = (location.hash || "").replace(/^#/, "");
    if (rawHash === "mysql-overview") {
      // 兼容旧 / 手工链接：#mysql-overview 归一化为 #mysql。
      try { history.replaceState(null, "", "#mysql"); } catch (e) {}
    }
    capApplyMode(mode);
    if (mode === "clickhouse") {
      const h = ckTabFromHash();
      if (h) state.ckTab = h;
      if (!state.ckTab) state.ckTab = "overview";
      selectCkTab(state.ckTab, { initial: true });
    }
    initMysqlTab();
  }
  function syncCapLinks() {
    const href = "/component-monitor.html" + (state.envId ? ("?env=" + enc(state.envId)) : "") + "#config";
    ["capMysqlConfigLink", "capMysqlConfigLink2", "capMysqlSlowConfigLink"].forEach((id) => {
      const a = $(id);
      if (a) a.href = href;
    });
  }
  function loadCapActive(force) {
    if (!state.envId) {
      if (state.capMode === "server") showCapServerEmpty("请先在页面顶部选择 DeepFlow 环境。");
      else if (state.capMode === "mysql") {
        if (state.mysqlTab === "slow") showCapMysqlSlowEmpty("请先在页面顶部选择 DeepFlow 环境。", false);
        else showCapMysqlEmpty("请先在页面顶部选择 DeepFlow 环境。");
      } else {
        loadCk();
        if (state.ckTab === "slow") showCkSlowEmpty("请先在页面顶部选择 DeepFlow 环境。", false);
      }
      return;
    }
    if (state.capMode === "server") loadCapServer(!!force);
    else if (state.capMode === "mysql") {
      if (state.mysqlTab === "slow") loadCapMysqlSlow(!!force);
      else loadCapMysql(!!force);
    } else {
      loadCk({ autoSlow: true });
      if (state.ckTab === "slow") loadCkSlow(!!force);
    }
  }

  // ----- MySQL 二级标签（容量总览 / 慢查询分析） -----
  const MYSQL_TABS = ["overview", "slow"];
  function mysqlTabFromHash() {
    const h = (location.hash || "").replace(/^#/, "");
    if (h === "mysql-slow") return "slow";
    if (h === "mysql" || h === "mysql-overview") return "overview";
    return "";
  }
  function syncMysqlPanes(tab) {
    const name = MYSQL_TABS.includes(tab) ? tab : (MYSQL_TABS.includes(state.mysqlTab) ? state.mysqlTab : "overview");
    state.mysqlTab = name;
    document.querySelectorAll("#capMysqlTabs .df-tab").forEach((b) => {
      const on = b.dataset.mysqlTab === name;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    const panes = { overview: "capMysqlPaneOverview", slow: "capMysqlPaneSlow" };
    MYSQL_TABS.forEach((t) => {
      const p = $(panes[t]);
      if (p) p.hidden = t !== name;
    });
  }
  function initMysqlTab() {
    const h = mysqlTabFromHash();
    const tab = MYSQL_TABS.includes(h) ? h : (MYSQL_TABS.includes(state.mysqlTab) ? state.mysqlTab : "overview");
    state.mysqlTab = tab;
    syncMysqlPanes(tab);
  }
  function selectMysqlTab(name, opts) {
    opts = opts || {};
    if (!MYSQL_TABS.includes(name)) name = "overview";
    state.mysqlTab = name;
    syncMysqlPanes(name);
    if (!opts.initial) capSetHash(name === "slow" ? "mysql-slow" : "mysql");
    updateCapMysqlSlowHint();
    if (opts.load === false) return;
    if (!state.envId) {
      if (name === "slow") showCapMysqlSlowEmpty("请先在页面顶部选择 DeepFlow 环境。", false);
      else showCapMysqlEmpty("请先在页面顶部选择 DeepFlow 环境。");
      return;
    }
    if (name === "slow") loadCapMysqlSlow(!!opts.force);
    else loadCapMysql(!!opts.force);
  }

  // ----- Server 容量分析 -----
  function showCapServerEmpty(text) {
    if ($("capServerLoading")) $("capServerLoading").hidden = true;
    if ($("capServerResult")) $("capServerResult").hidden = true;
    if ($("capServerEmpty")) $("capServerEmpty").hidden = false;
    if ($("capServerEmptyText")) $("capServerEmptyText").textContent = text || "未获取到 Server 监控数据。";
  }
  async function loadCapServer(force) {
    if (!state.envId) {
      showCapServerEmpty("请先在页面顶部选择 DeepFlow 环境。");
      return;
    }
    capFilterPopClose();
    if (!force && state.capServer) {
      renderCapServer();
      return;
    }
    const seq = ++state.capServerSeq;
    state.capServerLoading = true;
    setMsg("capServerMsg", "");
    if ($("capServerLoading")) $("capServerLoading").hidden = false;
    if ($("capServerEmpty")) $("capServerEmpty").hidden = true;
    if ($("capServerResult")) $("capServerResult").hidden = true;
    try {
      const d = await api("/api/ops-tools/capacity/server?env=" + enc(state.envId) +
        "&minutes=" + enc(String(state.capServerRange || "60")));
      if (seq !== state.capServerSeq) return;
      state.capServer = d;
      renderCapServer();
    } catch (e) {
      if (seq !== state.capServerSeq) return;
      state.capServer = null;
      showCapServerEmpty("Server 容量分析失败：" + e.message);
      setMsg("capServerMsg", e.message, "warn");
    } finally {
      if (seq === state.capServerSeq) {
        state.capServerLoading = false;
        if ($("capServerLoading")) $("capServerLoading").hidden = true;
      }
    }
  }
  function capServerStatusTitle(summary) {
    const s = summary || {};
    if (s.risks) return "发现 " + s.risks + " 项需处理";
    if (s.warns) return "发现 " + s.warns + " 项需关注";
    if (s.infos) return "无硬瓶颈，" + s.infos + " 项接近阈值";
    return "未发现容量瓶颈";
  }
  function renderCapQueueTables(view) {
    const qs = view.queue_summary || {};
    if ($("capQueueMeta")) {
      const ingRows = view.ingester_queues || [];
      const srvRows = view.server_queues || [];
      const ingFiltered = capQueueFilteredRows("ingesterQueues", ingRows).length;
      const srvFiltered = capQueueFilteredRows("serverQueues", srvRows).length;
      let meta = "共 " + fmtInt(qs.total || 0) + " 个队列（Ingester " +
        fmtInt(qs.ingester || 0) + " / Server " + fmtInt(qs.server || 0) + "）· 最高 pending " +
        fmtInt(qs.max_pending || 0) + " · 丢弃（覆盖） " + fmtInt(qs.overwritten || 0);
      if (ingFiltered !== ingRows.length || srvFiltered !== srvRows.length) {
        meta += " · 当前筛选 Ingester " + fmtInt(ingFiltered) + " / Server " + fmtInt(srvFiltered);
      }
      $("capQueueMeta").textContent = meta;
    }
    function renderQueueTable(tableId, tableKey, rows) {
      const tb = $(tableId) && $(tableId).querySelector("tbody");
      if (!tb) return;
      const all = rows || [];
      const filtered = capQueueFilteredRows(tableKey, all);
      // 筛选后先排序再截取 Top 20（SKILL §4.6 对 TopN 排序的要求）。
      const list = capSortedRows(tableKey, filtered).slice(0, 20);
      tb.innerHTML = list.length ? list.map((q) => {
        const bad = (q.overwritten || 0) > 0;
        const warn = !bad && (q.pending_max || 0) >= 5000;
        return "<tr>" +
          '<td><div class="cap-host">' + esc(q.host || "—") + "</div></td>" +
          '<td><div class="cap-queue-module">' + esc(q.module || "—") + "</div></td>" +
          '<td class="num">' + esc(q.index === "" || q.index == null ? "—" : String(q.index)) + "</td>" +
          '<td class="num ' + (bad || warn ? "cap-flag-warn" : "") + '">' + esc(fmtInt(q.pending_max)) + "</td>" +
          '<td class="num">' + esc(capFixed(q.pending_avg, 1)) + "</td>" +
          '<td class="num">' + esc(fmtInt(q.in_sum)) + "</td>" +
          '<td class="num">' + esc(fmtInt(q.out_sum)) + "</td>" +
          '<td class="num ' + (bad ? "cap-flag-bad" : "") + '">' + esc(fmtInt(q.overwritten)) + "</td>" +
          "</tr>";
      }).join("") : '<tr><td colspan="8" class="ot-empty">' +
        (all.length ? "当前筛选没有队列；请调整 Server / 队列 module 筛选。" : "暂无队列上报") +
        "</td></tr>";
    }
    renderQueueTable("capIngesterQueueTable", "ingesterQueues", view.ingester_queues);
    renderQueueTable("capServerQueueTable", "serverQueues", view.server_queues);
    capQueueFilterButtonsSync();
  }
  function renderCapServer() {
    const view = state.capServer;
    if (!view || !view.ok) {
      const errs = (view && view.errors) || [];
      const detail = errs.map((x) => x.query + "：" + x.error).join("；");
      showCapServerEmpty("未获取到 Server 监控数据。" + (detail ? " " + detail : ""));
      return;
    }
    if ($("capServerLoading")) $("capServerLoading").hidden = true;
    if ($("capServerEmpty")) $("capServerEmpty").hidden = true;
    if ($("capServerResult")) $("capServerResult").hidden = false;
    const s = view.summary || {};
    const title = capServerStatusTitle(s);
    const tcls = s.risks ? "is-bad" : ((s.warns || s.infos) ? "is-warn" : "is-ok");
    const titleEl = $("capServerHeroTitle");
    if (titleEl) {
      titleEl.textContent = title;
      titleEl.className = "cap-hero-title " + tcls;
    }
    if ($("capServerHeadline")) $("capServerHeadline").textContent = s.headline || "";
    if ($("capServerGenerated")) {
      $("capServerGenerated").textContent = "生成于 " + fmtTime(view.generated_at) +
        " · " + capRangeLabel(view.range && view.range.minutes);
    }
    const chips = [];
    chips.push(capChip("Server " + fmtInt(s.servers)));
    if (s.max_cpu != null) {
      chips.push(capChip("最大 CPU " + capPct(s.max_cpu) +
        (s.max_cpu_host ? " · " + s.max_cpu_host : ""), s.max_cpu >= 80 ? "is-warn" : ""));
    }
    if (s.max_lpc != null) chips.push(capChip("最高 load/核 " + capFixed(s.max_lpc, 2)));
    if (s.max_disk_pct != null) {
      chips.push(capChip("最高磁盘 " + capPct(s.max_disk_pct), s.max_disk_pct >= 80 ? "is-warn" : ""));
    }
    chips.push(capChip("队列丢弃（覆盖） " + fmtInt(s.queue_overwritten), s.queue_overwritten > 0 ? "is-bad" : "is-ok"));
    chips.push(capChip("最高 pending " + fmtInt(s.max_pending)));
    if ($("capServerChips")) $("capServerChips").innerHTML = chips.join("");

    const lvLabel = { risk: "需处理", warn: "需关注", info: "接近阈值", ok: "正常" };
    const lvChip = { risk: "is-bad", warn: "is-warn", info: "is-info", ok: "is-ok" };
    const findings = view.findings || [];
    if ($("capServerFindingsMeta")) {
      const meta = [s.risks ? s.risks + " 项需处理" : "", s.warns ? s.warns + " 项需关注" : "",
        s.infos ? s.infos + " 项接近阈值" : ""].filter(Boolean).join(" · ");
      $("capServerFindingsMeta").textContent = meta || "全部检查正常";
    }
    if ($("capServerFindings")) {
      $("capServerFindings").innerHTML = findings.length ? findings.map((f) => {
        const lv = f.level || "ok";
        return '<div class="cap-finding is-' + esc(lv) + '">' +
          '<div class="cap-finding-head"><span class="ck-chip ' + (lvChip[lv] || "is-dim") + '">' +
          esc(lvLabel[lv] || lv) + '</span><b>' + esc(f.title || "") + "</b></div>" +
          '<div class="cap-finding-detail">' + esc(f.detail || "") + "</div></div>";
      }).join("") : '<div class="ot-empty">暂无判断结果</div>';
    }
    const adv = view.advice || [];
    const advEl = $("capServerAdvice");
    if (advEl) {
      if (adv.length) {
        advEl.hidden = false;
        advEl.innerHTML = "<h4>扩容 / 处理建议</h4><ol>" +
          adv.map((x) => "<li>" + esc(x) + "</li>").join("") + "</ol>";
      } else {
        advEl.hidden = true;
        advEl.innerHTML = "";
      }
    }

    // 资源表
    const body = $("capServerTable") && $("capServerTable").querySelector("tbody");
    if (body) {
      const servers = capSortedRows("server", view.servers || []);
      body.innerHTML = servers.length ? servers.map((h) => {
        const cpuMax = capNum(h.cpu_max);
        const lpcMax = capNum(h.lpc_max);
        const diskPct = capNum(h.disk_pct);
        const avail = capNum(h.host_mem_avail_pct);
        const cpuCls = cpuMax == null ? "" : (cpuMax >= 80 ? "is-bad" : (cpuMax >= 60 ? "is-warn" : ""));
        const loadCls = lpcMax == null ? "" : (lpcMax >= 2 ? "is-bad" : (lpcMax >= 1 ? "is-warn" : ""));
        const diskCls = diskPct == null ? "" : (diskPct >= 90 ? "is-bad" : (diskPct >= 80 ? "is-warn" : ""));
        const availCls = avail == null ? "" : (avail <= 10 ? "is-bad" : (avail <= 20 ? "is-warn" : ""));
        const diskTitle = (h.disks || []).map((d) => (d.path || "/") + " " + capPct(d.pct)).join(" / ");
        return "<tr>" +
          '<td><div class="cap-host">' + esc(h.host || h.ip || "—") + '</div><div class="cap-host-sub">' +
          esc(h.ip || "—") + " · " + (h.cores ? esc(String(h.cores)) + " 核" : "核数未知") + "</div></td>" +
          '<td><div class="cap-cell-main">均值 ' + esc(capPct(h.cpu_avg)) + " · 峰值 " + esc(capPct(h.cpu_max)) +
          "</div>" + capMiniBar(cpuMax, cpuCls) + "</td>" +
          '<td><div class="cap-cell-main">均值 ' + esc(capFixed(h.load_avg, 2)) + " · 峰值 " + esc(capFixed(h.load_max, 2)) +
          '</div><div class="cap-cell-sub ' + loadCls + '">峰值 ' + esc(capFixed(h.lpc_max, 2)) + "/核</div></td>" +
          '<td><div class="cap-cell-main">均值 ' + esc(capGb(h.mem_avg_gb)) + " · 峰值 " + esc(capGb(h.mem_max_gb)) + "</div></td>" +
          '<td><div class="cap-cell-main">' + esc(capPct(avail)) + '</div><div class="cap-cell-sub ' + availCls + '">' +
          (avail == null ? "未采集" : (avail <= 10 ? "内存紧张" : (avail <= 20 ? "偏低" : "同机 agent 上报"))) + "</div></td>" +
          '<td title="' + esc(diskTitle) + '"><div class="cap-cell-main">' + esc(capPct(h.disk_pct)) + " · " +
          esc(h.disk_path || "—") + "</div>" + capMiniBar(diskPct, diskCls) +
          '<div class="cap-cell-sub">已用 ' + esc(capGb(h.disk_used_gb)) + "</div></td>" +
          '<td><div class="cap-cell-main">峰值 ' + esc(fmtInt(h.queue_pending_max)) + "</div>" +
          '<div class="cap-cell-sub ' + ((h.queue_overwritten || 0) > 0 ? "is-bad" : "") + '">丢弃（覆盖） ' +
          esc(fmtInt(h.queue_overwritten || 0)) + " · " + esc(fmtInt(h.queue_count || 0)) + " 个队列</div></td>" +
          "</tr>";
      }).join("") : '<tr><td colspan="7" class="ot-empty">暂无 server 数据</td></tr>';
    }

    // 队列（Server / 队列 module 列头筛选后先排序再截取 Top 20）
    renderCapQueueTables(view);

    // 数据管道
    const ps = view.pipeline_summary || {};
    if ($("capPipelineMeta")) {
      const errs = (ps.decoder_drop || 0) + (ps.decoder_err || 0) + (ps.ckwriter_failed || 0) +
        (ps.ckwriter_retry_failed || 0) + (ps.ckwriter_invalid || 0) + (ps.unmarshaller_drop || 0) +
        (ps.unmarshaller_err || 0) + (ps.unmarshaller_expired || 0) + (ps.receiver_dropped || 0) +
        (ps.receiver_invalid || 0);
      $("capPipelineMeta").textContent = (errs ? "存在错误 / 丢弃计数 " + fmtInt(errs) : "错误 / 丢弃计数为 0") +
        " · 查询平均最高 " + capMs(ps.max_query_avg_ms) + " / 峰值最高 " + capMs(ps.max_query_max_ms);
    }
    const pbody = $("capPipelineTable") && $("capPipelineTable").querySelector("tbody");
    if (pbody) {
      const rows = capSortedRows("pipeline", view.pipeline || []);
      pbody.innerHTML = rows.length ? rows.map((p) => {
        const decBad = (p.decoder_drop || 0) + (p.decoder_err || 0) > 0;
        const ckBad = (p.ckwriter_failed || 0) + (p.ckwriter_retry_failed || 0) + (p.ckwriter_invalid || 0) > 0;
        const ckWarn = !ckBad && (p.ckwriter_retry || 0) > 0;
        const unBad = (p.unmarshaller_drop || 0) + (p.unmarshaller_err || 0) > 0;
        const unWarn = !unBad && (p.unmarshaller_expired || 0) > 0;
        const rxBad = (p.receiver_dropped || 0) + (p.receiver_invalid || 0) > 0;
        const rxWarn = !rxBad && (p.receiver_disorder || 0) > 0;
        const qBad = (p.querier_avg_ms || 0) >= 3000 || (p.querier_max_ms || 0) >= 15000;
        const qWarn = !qBad && ((p.querier_avg_ms || 0) >= 1000 || (p.querier_max_ms || 0) >= 5000);
        function cell(main, sub, cls) {
          return '<td><div class="cap-cell-main ' + (cls || "") + '">' + main +
            '</div><div class="cap-cell-sub">' + sub + "</div></td>";
        }
        return "<tr>" +
          '<td><div class="cap-host">' + esc(p.host || "—") + "</div></td>" +
          cell("drop " + fmtInt(p.decoder_drop) + " / err " + fmtInt(p.decoder_err),
            "处理 " + fmtInt(p.decoder_count), decBad ? "cap-flag-bad" : "") +
          cell("失败 " + fmtInt(p.ckwriter_failed) + " / 重试 " + fmtInt(p.ckwriter_retry),
            "非法 " + fmtInt(p.ckwriter_invalid) + " · 成功 " + fmtInt(p.ckwriter_ok),
            ckBad ? "cap-flag-bad" : (ckWarn ? "cap-flag-warn" : "")) +
          cell("丢弃 " + fmtInt(p.unmarshaller_drop) + " / 错误 " + fmtInt(p.unmarshaller_err),
            "过期 " + fmtInt(p.unmarshaller_expired) + " · 文档 " + fmtInt(p.unmarshaller_docs),
            unBad ? "cap-flag-bad" : (unWarn ? "cap-flag-warn" : "")) +
          cell("丢弃 " + fmtInt(p.receiver_dropped) + " / 非法 " + fmtInt(p.receiver_invalid),
            "乱序 " + fmtInt(p.receiver_disorder) + " · 收包 " + fmtInt(p.receiver_rx),
            rxBad ? "cap-flag-bad" : (rxWarn ? "cap-flag-warn" : "")) +
          cell(capMs(p.querier_avg_ms) + " / " + capMs(p.querier_max_ms),
            "API 峰值 " + capMs(p.api_max_ms), qBad ? "cap-flag-bad" : (qWarn ? "cap-flag-warn" : "")) +
          '<td class="num">' + esc(fmtInt(p.querier_count)) + "</td>" +
          '<td class="num">' + esc(fmtBytes(p.pool_bytes)) + "</td>" +
          "</tr>";
      }).join("") : '<tr><td colspan="8" class="ot-empty">暂无管道 / 查询指标</td></tr>';
    }

    // 口径 / 错误
    if ($("capServerNotesBody")) {
      const items = [];
      const errs = view.errors || [];
      if (errs.length) {
        items.push("部分指标查询失败：" + errs.map((x) => x.query + "：" + x.error).join("；"));
      }
      (view.notes || []).forEach((x) => items.push(x));
      $("capServerNotesBody").innerHTML = items.map((x) => "<li>" + esc(x) + "</li>").join("");
    }
    setMsg("capServerMsg", (view.errors && view.errors.length) ? "部分监控指标查询失败，结果可能不完整。" : "");
    capUpdateSortHeaders();
  }

  // ----- MySQL 容量分析 -----
  function showCapMysqlEmpty(text) {
    if ($("capMysqlLoading")) $("capMysqlLoading").hidden = true;
    if ($("capMysqlResult")) $("capMysqlResult").hidden = true;
    if ($("capMysqlEmpty")) $("capMysqlEmpty").hidden = false;
    if ($("capMysqlEmptyText")) $("capMysqlEmptyText").textContent = text || "尚未配置 MySQL 或查询失败。";
  }
  async function loadCapMysql(force) {
    if (!state.envId) {
      showCapMysqlEmpty("请先在页面顶部选择 DeepFlow 环境。");
      return;
    }
    if (!force && state.capMysql) {
      renderCapMysql();
      return;
    }
    const seq = ++state.capMysqlSeq;
    state.capMysqlLoading = true;
    setMsg("capMysqlMsg", "");
    if ($("capMysqlLoading")) $("capMysqlLoading").hidden = false;
    if ($("capMysqlEmpty")) $("capMysqlEmpty").hidden = true;
    if ($("capMysqlResult")) $("capMysqlResult").hidden = true;
    try {
      const d = await capPost("/api/ops-tools/capacity/mysql/run", { env: state.envId });
      if (seq !== state.capMysqlSeq) return;
      state.capMysql = d;
      renderCapMysql();
    } catch (e) {
      if (seq !== state.capMysqlSeq) return;
      state.capMysql = null;
      showCapMysqlEmpty("MySQL 容量查询失败：" + e.message);
      setMsg("capMysqlMsg", e.message, "warn");
    } finally {
      if (seq === state.capMysqlSeq) {
        state.capMysqlLoading = false;
        if ($("capMysqlLoading")) $("capMysqlLoading").hidden = true;
      }
    }
  }
  function renderCapMysql() {
    const view = state.capMysql;
    if (!view || !view.ok) {
      if (view && view.configured === false) {
        showCapMysqlEmpty(view.error || "未找到 MySQL 配置；请先在开源组件监控中配置 MySQL 连接。");
      } else {
        showCapMysqlEmpty("MySQL 容量查询失败：" + ((view && view.error) || "未知错误"));
      }
      if (view && view.error) setMsg("capMysqlMsg", view.error, "warn");
      return;
    }
    if ($("capMysqlLoading")) $("capMysqlLoading").hidden = true;
    if ($("capMysqlEmpty")) $("capMysqlEmpty").hidden = true;
    if ($("capMysqlResult")) $("capMysqlResult").hidden = false;
    const s = view.summary || {};
    const meta = view.meta || {};
    const conn = view.connection || {};
    if ($("capMysqlGenerated")) {
      $("capMysqlGenerated").textContent = "查询于 " + fmtTime(view.generated_at) +
        " · 耗时 " + capElapsed(view.elapsed_ms);
    }
    if ($("capMysqlTotal")) $("capMysqlTotal").textContent = fmtBytes(s.total_bytes || 0);
    if ($("capMysqlSub")) {
      $("capMysqlSub").textContent = fmtInt(s.databases || 0) + " 个业务库 · " +
        fmtInt(s.tables || 0) + " 张表 · 数据 " + fmtBytes(s.data_bytes || 0) +
        " + 索引 " + fmtBytes(s.index_bytes || 0) + " + 空闲 " + fmtBytes(s.free_bytes || 0);
    }
    const chips = [];
    chips.push(capChip("估算行数 " + fmtInt(s.rows || 0)));
    if (s.top_database) chips.push(capChip("最大库 " + s.top_database + " · " + fmtBytes(s.top_database_bytes)));
    if (s.top_table) chips.push(capChip("最大表 " + s.top_table + " · " + fmtBytes(s.top_table_bytes)));
    chips.push(capChip("数据 " + fmtBytes(s.data_bytes || 0)));
    chips.push(capChip("索引 " + fmtBytes(s.index_bytes || 0)));
    if ($("capMysqlChips")) $("capMysqlChips").innerHTML = chips.join("");
    if ($("capMysqlMeta")) {
      const parts = [];
      if (meta.version) parts.push("MySQL " + meta.version + (meta.hostname ? " @ " + meta.hostname + (meta.port ? ":" + meta.port : "") : ""));
      if (view.mode_label) parts.push("访问方式 " + view.mode_label);
      if (conn.host) parts.push("连接 " + conn.user + "@" + conn.host + ":" + conn.port + (conn.db ? "/" + conn.db : ""));
      if (view.target) parts.push("目标 " + view.target);
      $("capMysqlMeta").textContent = parts.join(" · ");
    }

    // 数据库汇总
    const dbBody = $("capMysqlDbTable") && $("capMysqlDbTable").querySelector("tbody");
    const dbs = capSortedRows("mysqlDb", view.databases || []);
    if ($("capMysqlDbMeta")) {
      $("capMysqlDbMeta").textContent = fmtInt(dbs.length) + " 个业务库 · 合计 " +
        fmtBytes(s.total_bytes || 0);
    }
    if (dbBody) {
      dbBody.innerHTML = dbs.length ? dbs.map((d) => {
        const share = capNum(d.share_pct) || 0;
        return "<tr>" +
          '<td><div class="cap-host">' + esc(d.name) + "</div></td>" +
          '<td class="num">' + esc(fmtInt(d.tables)) + "</td>" +
          '<td class="num">' + esc(fmtInt(d.rows)) + "</td>" +
          '<td class="num">' + esc(fmtBytes(d.data_bytes)) + "</td>" +
          '<td class="num">' + esc(fmtBytes(d.index_bytes)) + "</td>" +
          '<td class="num">' + esc(fmtBytes(d.total_bytes)) + "</td>" +
          '<td class="num">' + esc(fmtBytes(d.free_bytes)) + "</td>" +
          '<td><div class="ck-share"><div class="ck-share-track"><i style="width:' +
          Math.max(0, Math.min(100, share)).toFixed(1) + '%"></i></div><span>' +
          esc(share.toFixed(2)) + "%</span></div></td>" +
          "</tr>";
      }).join("") : '<tr><td colspan="8" class="ot-empty">未查询到业务库</td></tr>';
    }

    // 数据库筛选
    const sel = $("capMysqlDbFilter");
    if (sel) {
      const keep = state.capMysqlDb;
      const names = dbs.map((d) => d.name);
      if (!names.includes(keep)) state.capMysqlDb = "";
      sel.innerHTML = '<option value="">全部数据库</option>' +
        names.map((n) => '<option value="' + esc(n) + '">' + esc(n) + "</option>").join("");
      sel.value = state.capMysqlDb || "";
    }
    if ($("capMysqlSearch")) $("capMysqlSearch").value = state.capMysqlSearch || "";
    if ($("capMysqlSort")) $("capMysqlSort").value = state.capMysqlSort || "total";
    renderCapMysqlTables();
    if ($("capMysqlNote")) {
      const notes = [];
      if (view.tables_truncated) notes.push("表明细仅显示 Top 1000，数据库汇总仍按全部表统计。");
      notes.push("行数为 information_schema 估算值；容量 = 数据量 + 索引量。");
      notes.push("点击数字列头或使用上方下拉可排序。");
      $("capMysqlNote").textContent = notes.join(" ");
    }
    if ($("capMysqlNotesBody")) {
      const items = [];
      if (view.error) items.push("查询错误：" + view.error);
      (view.notes || []).forEach((x) => items.push(x));
      $("capMysqlNotesBody").innerHTML = items.map((x) => "<li>" + esc(x) + "</li>").join("");
    }
    setMsg("capMysqlMsg", "");
    capUpdateSortHeaders();
  }
  function renderCapMysqlTables() {
    const view = state.capMysql;
    if (!view || !view.ok) return;
    const all = view.tables || [];
    const q = (state.capMysqlSearch || "").trim().toLowerCase();
    const db = state.capMysqlDb || "";
    const st = capSortState("mysqlTable");
    const sort = state.capMysqlSort || st.key || "total";
    if (st.key !== sort) {
      st.key = sort;
      st.dir = sort === "name" ? "asc" : "desc";
    }
    let rows = all.filter((t) => {
      if (db && t.database !== db) return false;
      if (!q) return true;
      return (String(t.database || "") + "." + String(t.table || "")).toLowerCase().includes(q);
    });
    rows = capSortedRows("mysqlTable", rows);
    if ($("capMysqlTableCount")) {
      const sum = rows.reduce((acc, t) => acc + (t.total_bytes || 0), 0);
      $("capMysqlTableCount").textContent = "显示 " + fmtInt(rows.length) + " / " +
        fmtInt(all.length) + " 张表 · 合计 " + fmtBytes(sum);
    }
    if ($("capMysqlTableMeta")) {
      const sortLabel = {
        total: "按合计大小", data: "按数据量", index: "按索引量",
        rows: "按估算行数", free: "按空闲空间", name: "按数据库 / 表名",
      }[sort] || "按合计大小";
      $("capMysqlTableMeta").textContent = fmtInt(all.length) + " 张表 · " + sortLabel;
    }
    const body = $("capMysqlTable") && $("capMysqlTable").querySelector("tbody");
    if (!body) return;
    body.innerHTML = rows.length ? rows.map((t) => {
      return "<tr>" +
        '<td><div class="cap-host">' + esc(t.database) + "</div></td>" +
        '<td><div class="cap-host">' + esc(t.table) + "</div></td>" +
        '<td class="cap-mono">' + esc(t.engine || "—") + "</td>" +
        '<td class="num">' + esc(fmtInt(t.rows)) + "</td>" +
        '<td class="num">' + esc(fmtBytes(t.data_bytes)) + "</td>" +
        '<td class="num">' + esc(fmtBytes(t.index_bytes)) + "</td>" +
        '<td class="num">' + esc(fmtBytes(t.total_bytes)) + "</td>" +
        '<td class="num">' + esc(fmtBytes(t.free_bytes)) + "</td>" +
        '<td class="cap-mono">' + esc(t.collation || "—") + "</td>" +
        "</tr>";
    }).join("") : '<tr><td colspan="9" class="ot-empty">没有匹配的表</td></tr>';
    capUpdateSortHeaders();
  }

  // ==================== 慢查询分析（ClickHouse / MySQL） ====================
  const CAP_SLOW_LEVEL_LABELS = { risk: "需处理", warn: "需关注", info: "提示", ok: "正常" };
  const CAP_SLOW_LEVEL_CHIPS = { risk: "is-bad", warn: "is-warn", info: "is-info", ok: "is-ok" };
  const CAP_SLOW_CATEGORY_LABELS = {
    slow: "慢查询", tail: "长尾", failure: "失败", active: "当前活动", memory: "内存",
    top: "热点 SQL", peak: "峰值", config: "配置", conn: "连接", connection: "连接",
    scan: "扫描", tmp: "临时表", lock: "锁等待", index: "索引", error: "错误",
    buffer: "缓冲池", kind: "查询类型", client: "客户端", database: "数据库", table: "表",
  };
  const CAP_SLOW_FLAG_LABELS = {
    slow: "慢", slow_avg: "平均慢", slow_p95: "P95 慢", slow_max: "最大慢",
    very_slow: "长尾", extreme: "极慢", failed: "失败", failure: "失败",
    high_freq: "高频", heavy_read: "大读取", high_memory: "高内存", high_mem: "高内存",
    no_index: "无索引", full_scan: "全表扫描", heavy_scan: "大扫描",
    tmp_disk: "磁盘临时表", sort_spill: "排序溢出", lock: "锁等待", error: "报错",
  };
  const CAP_SLOW_FLAG_BAD = ["failed", "failure", "error", "extreme"];
  const CAP_SLOW_CK_BUCKETS = { 60: "5 分钟", 360: "15 分钟", 1440: "1 小时", 10080: "6 小时" };
  const CAP_SLOW_CK_SORT_LABELS = {
    calls: "按调用次数", avg_ms: "按平均耗时", max_ms: "按最大耗时",
    total_ms: "按总耗时", read_bytes: "按读取量", max_memory_bytes: "按峰值内存",
  };
  const CAP_SLOW_MYSQL_SORT_LABELS = {
    calls: "按调用次数", avg_ms: "按平均耗时", total_ms: "按总耗时",
    rows_examined: "按扫描行数", no_index_used: "按无索引扫描", lock_time_ms: "按锁耗时",
  };

  function slowNum(v) {
    if (v === null || v === undefined || v === "") return null;
    const n = Number(v);
    return isFinite(n) ? n : null;
  }
  function slowInt(v) { const n = slowNum(v); return n == null ? "—" : fmtInt(n); }
  function slowFixed(v, nd) { const n = slowNum(v); return n == null ? "—" : n.toFixed(nd == null ? 1 : nd); }
  function slowPct(v, nd) { const n = slowNum(v); return n == null ? "—" : capPct(n, nd); }
  function slowMs(v) { const n = slowNum(v); return n == null ? "—" : capMs(n); }
  function slowBytes(v) { const n = slowNum(v); return n == null ? "—" : fmtBytes(n); }
  function slowSec(v) {
    const n = slowNum(v);
    if (n == null) return "—";
    if (n >= 3600) return capFixed(n / 3600, 2) + " h";
    if (n >= 60) return capFixed(n / 60, 1) + " min";
    return capFixed(n, 1) + " s";
  }
  function slowRatioText(v) { const n = slowNum(v); return n == null ? "—" : capFixed(n, 1); }
  function slowClip(s, n) {
    const text = String(s == null ? "" : s).replace(/\s+/g, " ").trim();
    if (!text) return "";
    return text.length > n ? text.slice(0, n - 1) + "…" : text;
  }
  function slowErrText(e) {
    if (e == null) return "";
    if (typeof e === "string") return e;
    if (typeof e === "object") {
      const bits = [];
      if (e.query || e.step || e.name) bits.push(String(e.query || e.step || e.name));
      if (e.error || e.message) bits.push(String(e.error || e.message));
      if (bits.length) return bits.join("：");
      try { return JSON.stringify(e); } catch (err) { return String(e); }
    }
    return String(e);
  }
  function slowChip(text, cls) { return capChip(text, cls); }
  function slowFlagLabel(flag) {
    const key = String(flag == null ? "" : flag);
    return CAP_SLOW_FLAG_LABELS[key] || "";
  }
  function slowFlagChip(flag) {
    const key = String(flag == null ? "" : flag);
    const label = slowFlagLabel(key);
    if (!label) return "";
    const cls = CAP_SLOW_FLAG_BAD.includes(key) ? "is-bad" : "is-warn";
    return '<span class="ck-chip cap-slow-flag ' + cls + '" title="' + esc(key) + '">' + esc(label) + "</span>";
  }
  function slowFlagsHtml(row) {
    const flags = Array.isArray(row && row.flags) ? row.flags.slice() : [];
    if (row && row.is_slow && !flags.includes("slow")) flags.unshift("slow");
    if (row && row.has_failure && !flags.includes("failed") && !flags.includes("failure")) flags.push("failed");
    const chips = flags.map(slowFlagChip).filter(Boolean);
    if (!chips.length) return "";
    return '<div class="cap-slow-flags">' + chips.join("") + "</div>";
  }
  function slowStatusOf(summary, findings) {
    const s = summary || {};
    const raw = String(s.status || "").toLowerCase();
    if (["risk", "warn", "info", "ok", "unknown"].includes(raw)) return raw;
    const list = Array.isArray(findings) ? findings : [];
    if (list.some((f) => f && f.level === "risk")) return "risk";
    if (list.some((f) => f && f.level === "warn")) return "warn";
    if (list.some((f) => f && f.level === "info")) return "info";
    return list.length ? "ok" : "unknown";
  }
  function slowStatusCls(status) {
    if (status === "risk") return "is-bad";
    if (status === "warn") return "is-warn";
    if (status === "ok" || status === "info") return "is-ok";
    return "";
  }
  function slowStatusTitle(summary, findings) {
    const s = summary || {};
    const status = slowStatusOf(s, findings);
    const risks = slowNum(s.risks);
    const warns = slowNum(s.warns);
    const infos = slowNum(s.infos);
    if (status === "risk") return risks ? ("需处理 · 发现 " + risks + " 项") : "需处理";
    if (status === "warn") return warns ? ("需关注 · 发现 " + warns + " 项") : "需关注";
    if (status === "info") return infos ? ("正常 · " + infos + " 项提示") : "正常";
    if (status === "ok") return "正常 · 未发现明显慢查询风险";
    return "数据不足";
  }
  function slowErrSentence(msg, tail) {
    let text = String(msg == null ? "" : msg).trim();
    if (!text) text = "未知错误";
    if (!/[。！？.!?]$/.test(text)) text += "。";
    return text + (tail || "");
  }
  function slowTimeText(v) {
    if (v == null || v === "") return "—";
    if (typeof v === "number" || /^\d+$/.test(String(v))) return fmtTime(Number(v));
    return String(v);
  }
  function slowKpiHtml(label, value, sub, cls, title) {
    return '<div class="cap-slow-kpi' + (cls ? " " + cls : "") + '"' + (title ? ' title="' + esc(title) + '"' : "") + ">" +
      '<div class="cap-slow-kpi-label">' + esc(label) + "</div>" +
      '<div class="cap-slow-kpi-value">' + esc(value == null || value === "" ? "—" : value) + "</div>" +
      (sub ? '<div class="cap-slow-kpi-sub">' + esc(sub) + "</div>" : "") +
      "</div>";
  }
  function slowNoticeHtml(items) {
    const seen = new Set();
    const list = [];
    (items || []).forEach((x) => {
      const t = String(x == null ? "" : x).trim();
      if (t && !seen.has(t)) { seen.add(t); list.push(t); }
    });
    if (!list.length) return { hidden: true, html: "" };
    return {
      hidden: false,
      html: '<b class="cap-slow-notice-title">提示</b><ul class="cap-slow-notice-list">' +
        list.map((x) => "<li>" + esc(x) + "</li>").join("") + "</ul>",
    };
  }
  function renderSlowFindings(prefix, view) {
    const findings = Array.isArray(view && view.findings) ? view.findings : [];
    const s = (view && view.summary) || {};
    const counts = { risk: 0, warn: 0, info: 0, ok: 0 };
    findings.forEach((f) => {
      const lv = f && ["risk", "warn", "info", "ok"].includes(f.level) ? f.level : "info";
      counts[lv] = (counts[lv] || 0) + 1;
    });
    const metaBits = [];
    const risks = slowNum(s.risks);
    const warns = slowNum(s.warns);
    const infos = slowNum(s.infos);
    if ((risks || 0) > 0 || counts.risk > 0) metaBits.push((risks || counts.risk) + " 项需处理");
    if ((warns || 0) > 0 || counts.warn > 0) metaBits.push((warns || counts.warn) + " 项需关注");
    if ((infos || 0) > 0 || counts.info > 0) metaBits.push((infos || counts.info) + " 项提示");
    const metaEl = $(prefix + "FindingsMeta");
    if (metaEl) metaEl.textContent = metaBits.length ? metaBits.join(" · ") : (findings.length ? "未发现需处理问题" : "暂无判断结果");
    const listEl = $(prefix + "Findings");
    if (listEl) {
      listEl.innerHTML = findings.length ? findings.map((f) => {
        const lv = f && ["risk", "warn", "info", "ok"].includes(f.level) ? f.level : "info";
        const cat = f && f.category ? (CAP_SLOW_CATEGORY_LABELS[f.category] || f.category) : "";
        const title = (f && f.title) || "";
        const brief = (f && f.brief) || "";
        const detail = (f && f.detail) || "";
        const advice = (f && f.advice) || "";
        return '<div class="cap-finding is-' + esc(lv) + '">' +
          '<div class="cap-finding-head"><span class="ck-chip ' + (CAP_SLOW_LEVEL_CHIPS[lv] || "is-dim") + '">' +
          esc(CAP_SLOW_LEVEL_LABELS[lv] || lv) + "</span><b>" + esc(title || brief || "判断项") + "</b>" +
          (cat ? '<span class="cap-slow-cat">' + esc(cat) + "</span>" : "") + "</div>" +
          (brief && brief !== title ? '<div class="cap-slow-finding-brief">' + esc(brief) + "</div>" : "") +
          (detail ? '<div class="cap-finding-detail">' + esc(detail) + "</div>" : "") +
          (advice ? '<div class="cap-slow-finding-advice"><b>建议</b>' + esc(advice) + "</div>" : "") +
          "</div>";
      }).join("") : '<div class="ot-empty">暂无判断结果</div>';
    }
    const adv = Array.isArray(view && view.advice) ? view.advice : [];
    const advEl = $(prefix + "Advice");
    if (advEl) {
      if (adv.length) {
        advEl.hidden = false;
        advEl.innerHTML = "<h4>优化 / 扩容建议</h4><ol>" +
          adv.map((x) => "<li>" + esc(x) + "</li>").join("") + "</ol>";
      } else {
        advEl.hidden = true;
        advEl.innerHTML = "";
      }
    }
  }
  function slowSqlCell(opts) {
    // opts: {copyId, sql, badges, flagsHtml, tables, preview}
    const sql = String(opts.sql == null ? "" : opts.sql);
    const preview = slowClip(sql, opts.preview || 110);
    const badges = opts.badges || [];
    const tables = Array.isArray(opts.tables) ? opts.tables.filter(Boolean) : [];
    const tablesHtml = tables.length
      ? '<div class="cap-slow-tables" title="' + esc(tables.join(", ")) + '">表：' +
        esc(slowClip(tables.join(", "), 120)) + "</div>"
      : "";
    return '<td class="cap-slow-sqlcell">' +
      '<div class="cap-slow-sql-head">' +
      badges.map((b) => '<span class="ck-chip ' + esc(b.cls || "is-dim") + '">' + esc(b.text) + "</span>").join("") +
      (sql ? '<button type="button" class="ot-btn small cap-slow-copy" data-copy="' + esc(opts.copyId) + '" title="复制完整 SQL">复制</button>' : "") +
      "</div>" +
      (sql
        ? '<details class="cap-slow-sql-details"><summary><span class="cap-slow-sql-preview">' +
          esc(preview || "（SQL 为空）") + "</span></summary>" +
          '<pre class="cap-slow-sql" id="' + esc(opts.copyId) + '">' + esc(sql) + "</pre></details>"
        : '<div class="cap-slow-sql-empty">—</div>') +
      (opts.flagsHtml || "") + tablesHtml + "</td>";
  }
  function slowEmptyRow(colspan, text) {
    return '<tr><td colspan="' + (colspan || 8) + '" class="ot-empty">' + esc(text || "无数据") + "</td></tr>";
  }
  function slowActiveEmptyState(tableId, emptyId, isEmpty) {
    const table = $(tableId);
    const wrap = table && table.closest(".ot-table-wrap");
    if (wrap) wrap.hidden = !!isEmpty;
    const emptyEl = $(emptyId);
    if (emptyEl) emptyEl.hidden = !isEmpty;
  }

  // ----- ClickHouse 慢查询分析 -----
  function ckSlowKey() {
    return [state.envId || "", state.ckSlowRange || 1440, state.ckSlowThreshold || 1000].join("|");
  }
  function ckSlowBucketLabel(minutes) {
    return CAP_SLOW_CK_BUCKETS[Number(minutes)] || "";
  }
  function showCkSlowEmpty(text, showConfig) {
    if ($("ckSlowLoading")) $("ckSlowLoading").hidden = true;
    if ($("ckSlowResult")) $("ckSlowResult").hidden = true;
    if ($("ckSlowEmpty")) $("ckSlowEmpty").hidden = false;
    if ($("ckSlowEmptyText")) $("ckSlowEmptyText").textContent = text || "";
    const go = $("ckSlowGoConfig");
    if (go) {
      go.hidden = showConfig === false;
      if (go.parentElement) go.parentElement.hidden = showConfig === false;
    }
  }
  function updateCkSlowHint() {
    const el = $("ckSlowHint");
    if (!el) return;
    const bits = [];
    bits.push("环境：" + (state.envName || state.envId || "未选择"));
    if (state.ckSlowLoading) bits.push("正在分析…");
    else if (state.ckSlow && state.ckSlow.ok) {
      if (state.ckSlow.mode_label) bits.push("连接：" + state.ckSlow.mode_label);
      if (state.ckSlow.target) bits.push("目标：" + state.ckSlow.target);
      if (state.ckSlow.generated_at) bits.push("上次分析 " + fmtTime(state.ckSlow.generated_at));
    } else if (state.envId) {
      bits.push("点击「开始分析」实时查询");
    }
    bits.push("条件：" + capRangeLabel(state.ckSlowRange) + " / ≥ " + (state.ckSlowThreshold || 1000) + " ms");
    if (state.envId && state.ckSlowLoadedKey && state.ckSlowLoadedKey !== ckSlowKey()) bits.push("条件已修改，点击「开始分析」更新");
    el.textContent = bits.join(" · ");
  }
  async function loadCkSlow(force) {
    if (!state.envId) {
      setMsg("ckSlowMsg", "");
      showCkSlowEmpty("请先在页面顶部选择 DeepFlow 环境。", false);
      updateCkSlowHint();
      return;
    }
    const key = ckSlowKey();
    if (!force && state.ckSlowLoadedKey === key) {
      if (state.ckSlow) renderCkSlow();
      updateCkSlowHint();
      return;
    }
    const seq = ++state.ckSlowSeq;
    state.ckSlowLoading = true;
    state.ckSlowLoadedKey = key;
    state.ckSlow = null;
    setMsg("ckSlowMsg", "");
    if ($("ckSlowLoading")) $("ckSlowLoading").hidden = false;
    if ($("ckSlowEmpty")) $("ckSlowEmpty").hidden = true;
    if ($("ckSlowResult")) $("ckSlowResult").hidden = true;
    updateCkSlowHint();
    try {
      const d = await capPost("/api/ops-tools/capacity/clickhouse/slow", {
        env: state.envId,
        minutes: Number(state.ckSlowRange) || 1440,
        threshold_ms: Number(state.ckSlowThreshold) || 1000,
      });
      if (seq !== state.ckSlowSeq) return;
      state.ckSlow = d || {};
      renderCkSlow();
    } catch (e) {
      if (seq !== state.ckSlowSeq) return;
      state.ckSlow = null;
      state.ckSlowLoadedKey = key;
      const msg = "ClickHouse 慢查询分析失败：" + e.message;
      setMsg("ckSlowMsg", msg, "warn");
      showCkSlowEmpty(slowErrSentence(msg, "可点击「开始分析」重试，或前往采集配置检查 ClickHouse 连接。"), !!state.envId);
      updateCkSlowHint();
    } finally {
      if (seq === state.ckSlowSeq) {
        state.ckSlowLoading = false;
        if ($("ckSlowLoading")) $("ckSlowLoading").hidden = true;
        updateCkSlowHint();
      }
    }
  }
  function renderCkSlow() {
    const view = state.ckSlow;
    if (!view) return;
    if (view.ok === false) {
      const msg = view.error || "ClickHouse 慢查询分析失败";
      if ($("ckSlowLoading")) $("ckSlowLoading").hidden = true;
      setMsg("ckSlowMsg", msg, "warn");
      showCkSlowEmpty(slowErrSentence(msg, "可点击「开始分析」重试，或前往采集配置检查 ClickHouse 连接。"), !!state.envId);
      updateCkSlowHint();
      return;
    }
    if ($("ckSlowLoading")) $("ckSlowLoading").hidden = true;
    if ($("ckSlowEmpty")) $("ckSlowEmpty").hidden = true;
    if ($("ckSlowResult")) $("ckSlowResult").hidden = false;
    const s = view.summary || {};
    const meta = view.meta || {};
    const win = view.window || {};
    const source = view.source || {};
    const findings = Array.isArray(view.findings) ? view.findings : [];
    const available = view.available !== false;
    const degraded = !!view.degraded || !available;
    const status = slowStatusOf(s, findings);
    const threshold = slowNum(view.threshold_ms) != null ? slowNum(view.threshold_ms) : (Number(state.ckSlowThreshold) || 1000);
    const rangeMinutes = slowNum(win.minutes) != null ? slowNum(win.minutes) : (Number(state.ckSlowRange) || 1440);
    const ratioNote = "受日志过滤影响，仅供参考";

    const genEl = $("ckSlowGenerated");
    if (genEl) {
      const bits = ["生成于 " + (view.generated_at ? fmtTime(view.generated_at) : "—")];
      if (view.elapsed_ms != null) bits.push("耗时 " + capElapsed(view.elapsed_ms));
      bits.push("窗口 " + (win.label || capRangeLabel(rangeMinutes)));
      bits.push("阈值 ≥ " + fmtInt(threshold) + " ms");
      genEl.textContent = bits.join(" · ");
    }

    const titleEl = $("ckSlowHeroTitle");
    if (titleEl) {
      titleEl.textContent = slowStatusTitle(s, findings);
      titleEl.className = "cap-hero-title" + (slowStatusCls(status) ? " " + slowStatusCls(status) : "");
    }
    if ($("ckSlowHeadline")) {
      let headline = s.headline || "";
      if (!headline) {
        if (!available) headline = source.reason || "system.query_log 不可用，当前仅展示 system.processes 与配置检查结果。";
        else {
          headline = "共执行 " + slowInt(s.total_queries) + " 次查询，慢查询 " + slowInt(s.slow_queries) + " 次" +
            (s.ratio_reliable === false ? "（占比" + ratioNote + "）" : "（占比 " + slowPct(s.slow_ratio_pct, 2) + "）");
        }
      }
      $("ckSlowHeadline").textContent = headline;
    }
    const heroValEl = $("ckSlowHeroValue");
    if (heroValEl) {
      heroValEl.textContent = available
        ? (slowNum(s.slow_queries) == null ? "—" : fmtInt(s.slow_queries) + " 次")
        : "—";
      heroValEl.className = "ck-hero-value cap-slow-hero-value" +
        (status === "risk" ? " is-bad" : (status === "warn" ? " is-warn" : ""));
    }
    const heroSubEl = $("ckSlowHeroSub");
    if (heroSubEl) {
      if (!available) {
        heroSubEl.textContent = "query_log 不可用，无法统计慢查询占比与耗时分布；当前运行查询来自 system.processes。";
      } else {
        heroSubEl.textContent = "慢查询占比 " + slowPct(s.slow_ratio_pct, 2) +
          (s.ratio_reliable === false ? "（" + ratioNote + "）" : "") +
          " · 慢查询耗时占比 " + slowPct(s.slow_duration_ratio_pct, 1) +
          " · P95 " + slowMs(s.p95_ms) + " · 最大 " + slowMs(s.max_ms);
      }
    }
    const chips = [];
    chips.push(slowChip("窗口 " + (win.label || capRangeLabel(rangeMinutes))));
    chips.push(slowChip("阈值 ≥ " + fmtInt(threshold) + " ms"));
    if (available) {
      chips.push(slowChip("总查询 " + slowInt(s.total_queries)));
      const ratio = slowNum(s.slow_ratio_pct);
      if (s.ratio_reliable === false) chips.push(slowChip("慢查询占比" + ratioNote, "is-warn"));
      else chips.push(slowChip("慢查询占比 " + slowPct(s.slow_ratio_pct, 2), ratio != null && ratio >= 10 ? "is-bad" : (ratio != null && ratio > 0 ? "is-warn" : "")));
      const failed = slowNum(s.failed_queries);
      if (failed != null) chips.push(slowChip("失败 " + fmtInt(failed) + " 次", failed > 0 ? "is-bad" : "is-ok"));
      const verySlow = slowNum(s.very_slow_queries);
      if (verySlow != null && verySlow > 0) chips.push(slowChip("长尾（≥2×阈值）" + fmtInt(verySlow) + " 次", "is-warn"));
      const extreme = slowNum(s.extreme_queries);
      if (extreme != null && extreme > 0) chips.push(slowChip("极端慢查询（≥5×阈值）" + fmtInt(extreme) + " 次", "is-bad"));
      const highMem = slowNum(s.high_memory_queries);
      if (highMem != null && highMem > 0) chips.push(slowChip("高内存查询 " + fmtInt(highMem) + " 次", "is-warn"));
    } else {
      chips.push(slowChip("query_log 不可用", "is-warn"));
    }
    const activeQs = slowNum(s.active_queries);
    if (activeQs != null) chips.push(slowChip("当前运行 " + fmtInt(activeQs) + " 个", activeQs > 0 ? "" : "is-ok"));
    const slowActiveQs = slowNum(s.slow_active_queries);
    if (slowActiveQs != null) chips.push(slowChip("当前慢查询 " + fmtInt(slowActiveQs) + " 个", slowActiveQs > 0 ? "is-warn" : ""));
    if ($("ckSlowChips")) $("ckSlowChips").innerHTML = chips.join("");

    // 提示条：query_log 降级 / 日志过滤 / 部分查询失败
    const noticeItems = [];
    if (!available) {
      noticeItems.push("query_log 不可用：" + (source.reason || "system.query_log 未启用或不可读取") + "。");
      noticeItems.push("启用提示：在 ClickHouse 配置中开启 log_queries（写入 system.query_log），并确认 log_queries_min_query_duration_ms / log_queries_min_type 未过滤掉慢查询。");
      if (Array.isArray(view.notes)) view.notes.forEach((n) => {
        if (typeof n === "string" && /启用|开启|enable|log_queries\s*[=:]/i.test(n)) noticeItems.push(n);
      });
    } else if (degraded || s.ratio_reliable === false || meta.logging_filtered || (slowNum(meta.log_min_duration_ms) || 0) > 0 || meta.log_queries === false) {
      let text = "query_log 可能经过过滤";
      if (meta.log_queries === false) text = "system.query_log 未开启（log_queries=0）";
      else if ((slowNum(meta.log_min_duration_ms) || 0) > 0) text += "（log_queries_min_query_duration_ms=" + fmtInt(meta.log_min_duration_ms) + " ms）";
      else if (meta.logging_filtered) text += "（log_queries_min_type / 最小耗时）";
      text += "，慢查询占比" + ratioNote + "，请以绝对次数 / 耗时为主。";
      noticeItems.push(text);
    }
    const ckErrs = Array.isArray(view.errors) ? view.errors.map(slowErrText).filter(Boolean) : [];
    if (ckErrs.length) noticeItems.push("部分查询失败：" + ckErrs.join("；"));
    if (view.truncated) noticeItems.push("部分查询结果被截断，统计可能不完整。");
    const notice = slowNoticeHtml(noticeItems);
    const noticeEl = $("ckSlowNotice");
    if (noticeEl) {
      noticeEl.hidden = notice.hidden;
      noticeEl.innerHTML = notice.html;
    }

    // KPI
    const kpis = [];
    const slowCount = slowNum(s.slow_queries);
    const slowRatio = slowNum(s.slow_ratio_pct);
    kpis.push(slowKpiHtml("总查询", available ? slowInt(s.total_queries) : "—",
      available ? ("读取 " + slowInt(s.read_rows) + " 行 · " + slowBytes(s.read_bytes) + " · 返回 " + slowInt(s.result_rows) + " 行") : "query_log 不可用",
      "", win.label || capRangeLabel(rangeMinutes)));
    kpis.push(slowKpiHtml("慢查询 / 占比",
      available ? (slowCount == null ? "—" : fmtInt(slowCount) + " 次") : "—",
      available
        ? (s.ratio_reliable === false ? ("占比" + ratioNote) : ("占比 " + slowPct(slowRatio, 2))) +
          " · 耗时占比 " + slowPct(s.slow_duration_ratio_pct, 1)
        : "query_log 不可用",
      available && slowCount > 0
        ? (s.ratio_reliable !== false && slowRatio != null && slowRatio >= 10 ? "is-bad" : "is-warn")
        : (available ? "is-ok" : "")));
    kpis.push(slowKpiHtml("P95 / P99",
      available ? (slowMs(s.p95_ms) + " / " + slowMs(s.p99_ms)) : "—",
      available ? ("平均 " + slowMs(s.avg_ms) + " · P50 " + slowMs(s.p50_ms)) : "query_log 不可用", ""));
    kpis.push(slowKpiHtml("最大耗时", available ? slowMs(s.max_ms) : "—",
      available
        ? ("长尾（≥2×阈值）" + slowInt(s.very_slow_queries) + " 次 · 极端（≥5×阈值）" + slowInt(s.extreme_queries) + " 次")
        : "query_log 不可用",
      available && (slowNum(s.extreme_queries) || 0) >= 3
        ? "is-bad"
        : (available && ((slowNum(s.extreme_queries) || 0) > 0 || (slowNum(s.very_slow_queries) || 0) > 0) ? "is-warn" : "")));
    const failedCount = slowNum(s.failed_queries);
    kpis.push(slowKpiHtml("失败 / 超时",
      available ? (failedCount == null ? "—" : fmtInt(failedCount) + " 次") : "—",
      available
        ? "失败占比 " + slowPct(s.failed_ratio_pct, 2) + " · 超时 " + slowInt(s.timeout_queries) +
          " / 内存 " + slowInt(s.memory_limit_queries) + " / 并发 " + slowInt(s.concurrency_limit_queries)
        : "query_log 不可用",
      available ? (failedCount > 0 ? "is-bad" : "is-ok") : ""));
    const slowActive = slowNum(s.slow_active_queries);
    kpis.push(slowKpiHtml("当前慢查询",
      slowActive == null ? "—" : fmtInt(slowActive) + " 个",
      "当前运行 " + slowInt(s.active_queries) + " 个 · 最长 " + slowSec(s.longest_active_seconds),
      slowActive > 0 ? "is-warn" : ""));
    kpis.push(slowKpiHtml("峰值内存", available ? slowBytes(s.max_memory_bytes) : "—",
      available ? ("P95 内存 " + slowBytes(s.p95_memory_bytes) + " · 高内存 " + slowInt(s.high_memory_queries) + " 次") : "query_log 不可用",
      available && (slowNum(s.high_memory_queries) || 0) > 0 ? "is-warn" : ""));
    if ($("ckSlowKpis")) $("ckSlowKpis").innerHTML = kpis.join("");

    renderSlowFindings("ckSlow", view);
    renderCkSlowTrend(view);
    if ($("ckSlowSearch")) $("ckSlowSearch").value = state.ckSlowSearch || "";
    renderCkSlowPatterns();
    renderCkSlowDims(view);
    renderCkSlowActive(view);
    renderCkSlowNotes(view);
    setMsg("ckSlowMsg", "");
    capUpdateSortHeaders();
    updateCkSlowHint();
  }
  function ckSlowAxisNum(v) {
    const n = Number(v);
    if (!isFinite(n)) return "0";
    if (Math.abs(n) >= 1000000) return (n / 1000000).toFixed(1).replace(/\.0$/, "") + "M";
    if (Math.abs(n) >= 1000) return (n / 1000).toFixed(1).replace(/\.0$/, "") + "k";
    return String(Math.round(n));
  }
  function ckSlowChart(trend) {
    const rows = (Array.isArray(trend) ? trend : []).filter((r) => r && typeof r === "object");
    if (!rows.length) return "";
    const w = 760, h = 230;
    const pad = { l: 54, r: 14, t: 16, b: 34 };
    const n = rows.length;
    const vals = rows.map((r) => Math.max(slowNum(r.total) || 0, slowNum(r.slow) || 0));
    const maxVal = Math.max.apply(null, vals.concat([1])) * 1.08;
    const plotW = w - pad.l - pad.r;
    const plotH = h - pad.t - pad.b;
    const slot = plotW / n;
    const bw = Math.max(4, Math.min(24, slot * 0.62));
    let grid = "";
    for (let i = 0; i <= 4; i++) {
      const gy = pad.t + plotH * i / 4;
      const val = maxVal * (1 - i / 4);
      grid += '<line class="ck-chart-grid" x1="' + pad.l + '" y1="' + gy.toFixed(1) + '" x2="' + (w - pad.r) + '" y2="' + gy.toFixed(1) + '"/>' +
        '<text class="ck-chart-label" x="' + (pad.l - 6) + '" y="' + (gy + 3).toFixed(1) + '" text-anchor="end">' + esc(ckSlowAxisNum(val)) + "</text>";
    }
    let bars = "", labels = "";
    const every = Math.max(1, Math.ceil(n / 9));
    rows.forEach((r, i) => {
      const cx = pad.l + slot * (i + 0.5);
      const total = Math.max(0, slowNum(r.total) || 0);
      const slow = Math.max(0, slowNum(r.slow) || 0);
      const failed = Math.max(0, slowNum(r.failed) || 0);
      const tip = [
        r.label || "",
        "总查询 " + fmtInt(total),
        "慢查询 " + fmtInt(slow),
        "失败 " + fmtInt(failed),
        "平均 " + slowMs(r.avg_ms),
        "P95 " + slowMs(r.p95_ms),
        "最大 " + slowMs(r.max_ms),
      ].filter(Boolean).join(" · ");
      const th = total > 0 ? Math.max(2, plotH * total / maxVal) : 0;
      if (th > 0) {
        bars += '<rect class="cap-slow-bar-total" x="' + (cx - bw / 2).toFixed(1) + '" y="' + (pad.t + plotH - th).toFixed(1) +
          '" width="' + bw.toFixed(1) + '" height="' + th.toFixed(1) + '" rx="1"><title>' + esc(tip) + "</title></rect>";
      }
      const sw = Math.max(2, bw * 0.62);
      const sh = slow > 0 ? Math.max(2, plotH * slow / maxVal) : 0;
      if (sh > 0) {
        bars += '<rect class="cap-slow-bar-slow" x="' + (cx - sw / 2).toFixed(1) + '" y="' + (pad.t + plotH - sh).toFixed(1) +
          '" width="' + sw.toFixed(1) + '" height="' + sh.toFixed(1) + '" rx="1"><title>' + esc(tip) + "</title></rect>";
      }
      if (failed > 0) {
        bars += '<circle class="cap-slow-dot-failed" cx="' + cx.toFixed(1) + '" cy="' + (pad.t + 5) +
          '" r="3"><title>' + esc((r.label || "") + " · 失败 " + fmtInt(failed)) + "</title></circle>";
      }
      if (i % every === 0 || i === n - 1) {
        labels += '<text class="ck-chart-label" x="' + cx.toFixed(1) + '" y="' + (h - 10) +
          '" text-anchor="middle">' + esc(r.label || "") + "</text>";
      }
    });
    return '<svg class="ck-chart cap-slow-chart" viewBox="0 0 ' + w + " " + h + '" role="img" aria-label="慢查询趋势图">' +
      grid + bars + labels + "</svg>";
  }
  function renderCkSlowTrend(view) {
    const wrap = $("ckSlowTrendWrap");
    const metaEl = $("ckSlowTrendMeta");
    if (!wrap) return;
    const win = view.window || {};
    const available = view.available !== false;
    const trend = Array.isArray(view.trend) ? view.trend.filter((r) => r && typeof r === "object") : [];
    const rangeMinutes = slowNum(win.minutes) != null ? slowNum(win.minutes) : (Number(state.ckSlowRange) || 1440);
    const bucket = ckSlowBucketLabel(rangeMinutes);
    if (!available) {
      if (metaEl) metaEl.textContent = "query_log 不可用，暂无趋势数据";
      wrap.innerHTML = '<div class="ot-empty">query_log 不可用，无法生成慢查询趋势。</div>';
      return;
    }
    if (!trend.length) {
      if (metaEl) metaEl.textContent = "所选时间窗口内暂无趋势数据";
      wrap.innerHTML = '<div class="ot-empty">所选时间窗口内暂无查询日志，无法生成趋势。</div>';
      return;
    }
    let peakSlow = 0, peakLabel = "";
    trend.forEach((r) => {
      const v = slowNum(r.slow) || 0;
      if (v > peakSlow) { peakSlow = v; peakLabel = r.label || ""; }
    });
    if (metaEl) {
      metaEl.textContent = "窗口 " + (win.label || capRangeLabel(rangeMinutes)) +
        (bucket ? " · " + bucket + "分桶" : "") + " · 共 " + trend.length + " 桶" +
        (peakSlow > 0 ? " · 慢查询峰值 " + fmtInt(peakSlow) + " 次" + (peakLabel ? "（" + peakLabel + "）" : "") : " · 窗口内无慢查询");
    }
    wrap.innerHTML = ckSlowChart(trend) +
      '<div class="cap-slow-trend-legend"><span><i class="cap-slow-legend-dot is-total"></i>总查询</span>' +
      '<span><i class="cap-slow-legend-dot is-slow"></i>慢查询</span>' +
      '<span><i class="cap-slow-legend-dot is-failed"></i>失败（顶部标记）</span></div>';
  }
  function renderCkSlowPatterns() {
    const view = state.ckSlow;
    const body = $("ckSlowPatterns") && $("ckSlowPatterns").querySelector("tbody");
    if (!body) return;
    if (!view || view.ok === false) {
      body.innerHTML = slowEmptyRow(8, "暂无慢查询模式数据");
      if ($("ckSlowPatternMeta")) $("ckSlowPatternMeta").textContent = "";
      return;
    }
    const available = view.available !== false;
    const all = Array.isArray(view.patterns) ? view.patterns.filter((p) => p && typeof p === "object") : [];
    const q = (state.ckSlowSearch || "").trim().toLowerCase();
    const filtered = !q ? all.slice() : all.filter((p) => {
      const flags = Array.isArray(p.flags) ? p.flags : [];
      const users = Array.isArray(p.users) ? p.users : [];
      const tables = Array.isArray(p.tables) ? p.tables : [];
      const clients = Array.isArray(p.clients) ? p.clients : [];
      const hay = [
        p.sql, p.hash, p.query_kind, p.database,
        users.join(" "), tables.join(" "), clients.join(" "),
        flags.join(" "), flags.map(slowFlagLabel).join(" "),
      ].join(" ").toLowerCase();
      return hay.includes(q);
    });
    const rows = capSortedRows("ckSlowPatterns", filtered);
    const st = capSortState("ckSlowPatterns");
    if ($("ckSlowPatternMeta")) {
      let meta = "共 " + fmtInt(all.length) + " 个模式" +
        (q ? " · 匹配 " + fmtInt(rows.length) + " 个" : "") +
        " · " + (CAP_SLOW_CK_SORT_LABELS[st.key] || "按总耗时") + (st.dir === "asc" ? "升序" : "降序");
      if (!available) meta = "query_log 不可用，暂无 SQL 模式";
      $("ckSlowPatternMeta").textContent = meta;
    }
    if (!rows.length) {
      let emptyText = "没有匹配的 SQL 模式";
      if (!all.length) emptyText = available ? "所选窗口内没有捕获到 SQL 模式" : "query_log 不可用，暂无 SQL 模式";
      body.innerHTML = slowEmptyRow(8, emptyText);
      capUpdateSortHeaders();
      return;
    }
    const threshold = slowNum(view.threshold_ms) != null ? slowNum(view.threshold_ms) : (Number(state.ckSlowThreshold) || 1000);
    body.innerHTML = rows.map((p, i) => {
      const copyId = "ckSlowSql" + i;
      const users = Array.isArray(p.users) ? p.users.filter(Boolean) : [];
      const tables = Array.isArray(p.tables) ? p.tables.filter(Boolean) : [];
      const calls = slowNum(p.calls);
      const slowCalls = slowNum(p.slow_calls);
      const failedCalls = slowNum(p.failed_calls);
      const share = slowNum(p.time_share_pct);
      const shareCls = share != null && share >= 30 ? "is-bad" : (share != null && share >= 10 ? "is-warn" : "");
      const slowShare = slowCalls != null && calls ? slowCalls * 100 / calls : null;
      const badges = [];
      if (p.query_kind) badges.push({ text: p.query_kind, cls: "is-dim" });
      if (p.database) badges.push({ text: p.database, cls: "is-dim" });
      return "<tr>" +
        slowSqlCell({
          copyId, sql: p.sql || "", badges,
          flagsHtml: slowFlagsHtml(p),
          tables,
        }) +
        '<td class="num"><div class="cap-cell-main">' + esc(slowInt(calls)) + '</div><div class="cap-cell-sub">' +
          (slowCalls != null ? "慢 " + fmtInt(slowCalls) : "慢 —") +
          (failedCalls ? " · 失败 " + fmtInt(failedCalls) : "") +
          (slowShare != null ? " · 慢占比 " + capPct(slowShare, 1) : "") + "</div></td>" +
        '<td class="num"><div class="cap-cell-main">' + esc(slowMs(p.avg_ms)) + " / " + esc(slowMs(p.p95_ms)) + "</div>" +
          '<div class="cap-cell-sub">平均 / P95</div></td>' +
        '<td class="num"><div class="cap-cell-main">' + esc(slowMs(p.max_ms)) + "</div>" +
          '<div class="cap-cell-sub">阈值 ≥ ' + esc(fmtInt(threshold)) + " ms</div></td>" +
        '<td class="num"><div class="cap-cell-main">' + esc(slowMs(p.total_ms)) + "</div>" +
          '<div class="cap-cell-sub">' + (share != null ? "占比 " + capPct(share, 1) : "占比 —") + "</div>" +
          capMiniBar(share, shareCls) + "</td>" +
        '<td class="num"><div class="cap-cell-main">读 ' + esc(slowBytes(p.read_bytes)) + "</div>" +
          '<div class="cap-cell-sub">' + esc(slowInt(p.read_rows)) + " 行 · 写 " + esc(slowInt(p.written_rows)) + " 行</div></td>" +
        '<td class="num"><div class="cap-cell-main">' + esc(slowBytes(p.max_memory_bytes)) + "</div>" +
          '<div class="cap-cell-sub">' + (slowNum(p.max_memory_bytes) != null && slowNum(p.max_memory_bytes) >= 1073741824 ? "≥ 1 GiB" : "单查询峰值") + "</div></td>" +
        '<td><div class="cap-cell-main">' + esc(users.length ? slowClip(users.join(", "), 60) : "—") + "</div>" +
          '<div class="cap-cell-sub">最近 ' + esc(p.last_seen || "—") + (p.first_seen ? " · 首次 " + esc(p.first_seen) : "") + "</div>" +
          (p.exception || p.exception_code ? '<div class="cap-cell-sub is-bad">异常 ' + esc(String(p.exception_code || "")) + " " + esc(slowClip(p.exception || "", 60)) + "</div>" : "") +
        "</td></tr>";
    }).join("");
    capUpdateSortHeaders();
  }
  function renderCkSlowDims(view) {
    function dimRows(tableId, rows) {
      const tb = $(tableId) && $(tableId).querySelector("tbody");
      if (!tb) return;
      const list = Array.isArray(rows) ? rows.filter((r) => r && typeof r === "object") : [];
      if (!list.length) {
        tb.innerHTML = slowEmptyRow(8, "无数据");
        return;
      }
      tb.innerHTML = list.map((r) => {
        const share = slowNum(r.time_share_pct);
        return "<tr>" +
          '<td><div class="cap-host">' + esc(r.name || "—") + "</div></td>" +
          '<td class="num">' + esc(slowInt(r.calls)) + "</td>" +
          '<td class="num"><div class="cap-cell-main">' + esc(slowInt(r.slow_calls)) + '</div><div class="cap-cell-sub">失败 ' + esc(slowInt(r.failed_calls)) + "</div></td>" +
          '<td class="num"><div class="cap-cell-main">' + esc(slowMs(r.total_ms)) + '</div><div class="cap-cell-sub">' + (share != null ? "占比 " + capPct(share, 1) : "占比 —") + "</div></td>" +
          '<td class="num">' + esc(slowMs(r.avg_ms)) + "</td>" +
          '<td class="num">' + esc(slowMs(r.p95_ms)) + "</td>" +
          '<td class="num">' + esc(slowMs(r.max_ms)) + "</td>" +
          '<td class="num">' + esc(slowBytes(r.read_bytes)) + "</td>" +
          "</tr>";
      }).join("");
    }
    dimRows("ckSlowByKindTable", view.by_kind);
    dimRows("ckSlowByUserTable", view.by_user);
    dimRows("ckSlowByClientTable", view.by_client);
    dimRows("ckSlowByDbTable", view.by_database);
    dimRows("ckSlowByTableTable", view.by_table);
  }
  function renderCkSlowActive(view) {
    const s = view.summary || {};
    const active = Array.isArray(view.active) ? view.active.filter((a) => a && typeof a === "object") : [];
    const slowActive = slowNum(s.slow_active_queries);
    const longest = slowNum(s.longest_active_seconds);
    if ($("ckSlowActiveMeta")) {
      if (!active.length) $("ckSlowActiveMeta").textContent = "当前无运行中的查询";
      else {
        const bits = ["当前运行 " + fmtInt(active.length) + " 个"];
        if (slowActive != null) bits.push("慢查询 " + fmtInt(slowActive) + " 个");
        if (longest != null) bits.push("最长已运行 " + slowSec(longest));
        $("ckSlowActiveMeta").textContent = bits.join(" · ");
      }
    }
    const body = $("ckSlowActiveTable") && $("ckSlowActiveTable").querySelector("tbody");
    if (!body) return;
    if (!active.length) {
      body.innerHTML = "";
      slowActiveEmptyState("ckSlowActiveTable", "ckSlowActiveEmpty", true);
      return;
    }
    slowActiveEmptyState("ckSlowActiveTable", "ckSlowActiveEmpty", false);
    const threshold = slowNum(view.threshold_ms) != null ? slowNum(view.threshold_ms) : (Number(state.ckSlowThreshold) || 1000);
    body.innerHTML = active.map((a, i) => {
      const elapsed = slowNum(a.elapsed_s);
      const isSlow = elapsed != null && elapsed * 1000 >= threshold;
      const copyId = "ckSlowActiveSql" + i;
      const badges = [];
      if (a.query_kind) badges.push({ text: a.query_kind, cls: "is-dim" });
      if (a.query_id) badges.push({ text: "id " + slowClip(a.query_id, 18), cls: "is-dim" });
      return "<tr>" +
        '<td><div class="cap-host">' + esc(a.node || "—") + "</div></td>" +
        "<td>" + esc(a.user || "—") + "</td>" +
        '<td><div class="cap-cell-main">' + esc(a.client || "—") + "</div></td>" +
        '<td class="num"><div class="cap-cell-main' + (isSlow ? " is-warn" : "") + '">' + esc(slowSec(elapsed)) + "</div>" +
          '<div class="cap-cell-sub">' + (isSlow ? "≥ 阈值" : "低于阈值") + "</div></td>" +
        '<td class="num">' + esc(slowBytes(a.memory_bytes)) + "</td>" +
        '<td class="num"><div class="cap-cell-main">' + esc(slowBytes(a.read_bytes)) + '</div><div class="cap-cell-sub">' + esc(slowInt(a.read_rows)) + " 行</div></td>" +
        slowSqlCell({ copyId, sql: a.query || "", badges, preview: 80 }) +
        "</tr>";
    }).join("");
  }
  function renderCkSlowNotes(view) {
    const body = $("ckSlowNotesBody");
    if (!body) return;
    const s = view.summary || {};
    const meta = view.meta || {};
    const win = view.window || {};
    const source = view.source || {};
    const threshold = slowNum(view.threshold_ms) != null ? slowNum(view.threshold_ms) : 1000;
    const rangeMinutes = slowNum(win.minutes) != null ? slowNum(win.minutes) : 1440;
    const items = [];
    const add = (x) => {
      const t = String(x == null ? "" : x).trim();
      if (t && !items.includes(t)) items.push(t);
    };
    add("慢查询阈值：耗时 ≥ " + fmtInt(threshold) + " ms；统计窗口：" + (win.label || capRangeLabel(rangeMinutes)) +
      (win.from || win.to ? "（" + slowTimeText(win.from) + " ~ " + slowTimeText(win.to) + "）" : "") + "。");
    add("长尾 / 极端慢查询口径：耗时 ≥ 2×阈值（长尾，very_slow_queries）与 ≥ 5×阈值（极端，extreme_queries）；当前阈值 " + fmtInt(threshold) + " ms。");
    add("数据来自 system.query_log（clusterAllReplicas 读取全部副本）与 system.processes；分析查询自身通过 log_comment='df_slow_query_analysis' 排除。");
    if (view.available === false) add("query_log 不可用：" + (source.reason || "未启用或不可读取") + "；当前仅展示 system.processes 与配置检查结果。");
    if (s.ratio_reliable === false) add("慢查询占比受日志过滤影响，仅供参考；不要单独依据占比判断风险，请结合慢查询次数、耗时与失败数。");
    if (meta.log_queries === false) add("system.query_log 未开启（log_queries=0）。");
    if (meta.logging_filtered || (slowNum(meta.log_min_duration_ms) || 0) > 0) {
      add("query_log 存在过滤：log_queries_min_query_duration_ms=" +
        (meta.log_min_duration_ms != null ? meta.log_min_duration_ms : "?") + " ms，log_queries_min_type=" +
        (meta.log_min_type || "?") + "；窗口内仅记录符合条件的查询。");
    }
    if (meta.log_cover_from || meta.log_cover_to) {
      add("query_log 覆盖范围：" + (meta.log_cover_from || "—") + " ~ " + (meta.log_cover_to || "—") + "。");
    }
    add("Top SQL 按总耗时取前 100 条，SQL 截断至 4000 字符；各维度分布每类最多 20 条。");
    add("当前运行查询来自 system.processes（运行 ≥0.2 秒的初始查询，最多 50 条），排除分析查询自身；趋势分桶：60 分钟窗口 5 分钟、6 小时窗口 15 分钟、24 小时窗口 1 小时、7 天窗口 6 小时。");
    (Array.isArray(view.notes) ? view.notes : []).forEach(add);
    (Array.isArray(view.errors) ? view.errors : []).forEach((e) => {
      const t = slowErrText(e);
      if (t) add("部分查询失败：" + t);
    });
    body.innerHTML = items.map((x) => "<li>" + esc(x) + "</li>").join("");
  }

  // ----- MySQL 慢查询分析 -----
  function capMysqlSlowKey() {
    return [state.envId || "", state.capMysqlSlowThreshold || 1000].join("|");
  }
  function updateCapMysqlSlowHint() {
    const el = $("capMysqlSlowHint");
    if (!el) return;
    const bits = [];
    bits.push("环境：" + (state.envName || state.envId || "未选择"));
    if (state.capMysqlSlowLoading) bits.push("正在分析…");
    else if (state.capMysqlSlow && state.capMysqlSlow.ok) {
      if (state.capMysqlSlow.mode_label) bits.push("连接：" + state.capMysqlSlow.mode_label);
      if (state.capMysqlSlow.target) bits.push("目标：" + state.capMysqlSlow.target);
      if (state.capMysqlSlow.generated_at) bits.push("上次分析 " + fmtTime(state.capMysqlSlow.generated_at));
    } else if (state.envId) {
      bits.push("点击「开始分析」查询 performance_schema / processlist");
    }
    bits.push("阈值 ≥ " + (state.capMysqlSlowThreshold || 1000) + " ms");
    if (state.envId && state.capMysqlSlowLoadedKey && state.capMysqlSlowLoadedKey !== capMysqlSlowKey()) bits.push("阈值已修改，点击「开始分析」更新");
    el.textContent = bits.join(" · ");
  }
  function showCapMysqlSlowEmpty(text, showConfig) {
    if ($("capMysqlSlowLoading")) $("capMysqlSlowLoading").hidden = true;
    if ($("capMysqlSlowResult")) $("capMysqlSlowResult").hidden = true;
    if ($("capMysqlSlowEmpty")) $("capMysqlSlowEmpty").hidden = false;
    if ($("capMysqlSlowEmptyText")) $("capMysqlSlowEmptyText").textContent = text || "";
    const link = $("capMysqlSlowConfigLink");
    if (link) {
      link.hidden = showConfig === false;
      if (link.parentElement) link.parentElement.hidden = showConfig === false;
    }
  }
  async function loadCapMysqlSlow(force) {
    if (!state.envId) {
      setMsg("capMysqlSlowMsg", "");
      showCapMysqlSlowEmpty("请先在页面顶部选择 DeepFlow 环境。", false);
      updateCapMysqlSlowHint();
      return;
    }
    const key = capMysqlSlowKey();
    if (!force && state.capMysqlSlowLoadedKey === key) {
      if (state.capMysqlSlow) renderCapMysqlSlow();
      updateCapMysqlSlowHint();
      return;
    }
    const seq = ++state.capMysqlSlowSeq;
    state.capMysqlSlowLoading = true;
    state.capMysqlSlowLoadedKey = key;
    state.capMysqlSlow = null;
    setMsg("capMysqlSlowMsg", "");
    if ($("capMysqlSlowLoading")) $("capMysqlSlowLoading").hidden = false;
    if ($("capMysqlSlowEmpty")) $("capMysqlSlowEmpty").hidden = true;
    if ($("capMysqlSlowResult")) $("capMysqlSlowResult").hidden = true;
    updateCapMysqlSlowHint();
    try {
      const d = await capPost("/api/ops-tools/capacity/mysql/slow", {
        env: state.envId,
        threshold_ms: Number(state.capMysqlSlowThreshold) || 1000,
      });
      if (seq !== state.capMysqlSlowSeq) return;
      state.capMysqlSlow = d || {};
      renderCapMysqlSlow();
    } catch (e) {
      if (seq !== state.capMysqlSlowSeq) return;
      state.capMysqlSlow = null;
      state.capMysqlSlowLoadedKey = key;
      const msg = "MySQL 慢查询分析失败：" + e.message;
      setMsg("capMysqlSlowMsg", msg, "warn");
      showCapMysqlSlowEmpty(slowErrSentence(msg, "可点击「开始分析」重试，或前往开源组件监控检查 MySQL 连接。"), !!state.envId);
      updateCapMysqlSlowHint();
    } finally {
      if (seq === state.capMysqlSlowSeq) {
        state.capMysqlSlowLoading = false;
        if ($("capMysqlSlowLoading")) $("capMysqlSlowLoading").hidden = true;
        updateCapMysqlSlowHint();
      }
    }
  }
  function renderCapMysqlSlow() {
    const view = state.capMysqlSlow;
    if (!view) return;
    if (view.ok === false) {
      let msg = view.error || "MySQL 慢查询分析失败";
      if (view.configured === false && !view.error) msg = "未找到 MySQL 配置；请先在开源组件监控中配置 MySQL 连接。";
      if ($("capMysqlSlowLoading")) $("capMysqlSlowLoading").hidden = true;
      setMsg("capMysqlSlowMsg", msg, "warn");
      showCapMysqlSlowEmpty(slowErrSentence(msg, "可点击「开始分析」重试，或前往开源组件监控检查 MySQL 连接。"), !!state.envId);
      updateCapMysqlSlowHint();
      return;
    }
    if ($("capMysqlSlowLoading")) $("capMysqlSlowLoading").hidden = true;
    if ($("capMysqlSlowEmpty")) $("capMysqlSlowEmpty").hidden = true;
    if ($("capMysqlSlowResult")) $("capMysqlSlowResult").hidden = false;
    const s = view.summary || {};
    const meta = view.meta || {};
    const win = view.window || {};
    const findings = Array.isArray(view.findings) ? view.findings : [];
    const available = view.available !== false;
    const digestAvailable = available && s.digest_available !== false;
    const degraded = !!view.degraded || !available || !digestAvailable;
    const status = slowStatusOf(s, findings);
    const threshold = slowNum(view.threshold_ms) != null ? slowNum(view.threshold_ms) : (Number(state.capMysqlSlowThreshold) || 1000);
    const uptimeText = win.uptime_text || (s.uptime_seconds != null ? slowSec(s.uptime_seconds) : "");

    const genEl = $("capMysqlSlowGenerated");
    if (genEl) {
      const bits = ["生成于 " + (view.generated_at ? fmtTime(view.generated_at) : "—")];
      if (view.elapsed_ms != null) bits.push("耗时 " + capElapsed(view.elapsed_ms));
      bits.push("统计窗口 " + (win.label || "累计"));
      if (uptimeText) bits.push("已运行 " + uptimeText);
      bits.push("阈值 ≥ " + fmtInt(threshold) + " ms");
      genEl.textContent = bits.join(" · ");
    }

    const titleEl = $("capMysqlSlowHeroTitle");
    if (titleEl) {
      titleEl.textContent = slowStatusTitle(s, findings);
      titleEl.className = "cap-hero-title" + (slowStatusCls(status) ? " " + slowStatusCls(status) : "");
    }
    if ($("capMysqlSlowHeadline")) {
      let headline = s.headline || "";
      if (!headline) {
        if (!digestAvailable) headline = "performance_schema digest 不可用，当前仅展示 Slow_queries、连接与当前会话。";
        else headline = "慢 SQL 模式 " + slowInt(s.slow_patterns) + " 个，慢模式调用 " + slowInt(s.slow_pattern_calls) + " 次，耗时占比 " + slowPct(s.slow_pattern_time_share_pct, 1);
      }
      $("capMysqlSlowHeadline").textContent = headline;
    }
    const heroValEl = $("capMysqlSlowHeroValue");
    if (heroValEl) {
      let heroVal = "—";
      if (digestAvailable) heroVal = slowNum(s.slow_patterns) == null ? "—" : fmtInt(s.slow_patterns) + " 个";
      else heroVal = slowNum(s.slow_queries) == null ? "—" : fmtInt(s.slow_queries) + " 次";
      heroValEl.textContent = heroVal;
      heroValEl.className = "ck-hero-value cap-slow-hero-value" +
        (status === "risk" ? " is-bad" : (status === "warn" ? " is-warn" : ""));
    }
    const heroSubEl = $("capMysqlSlowHeroSub");
    if (heroSubEl) {
      if (digestAvailable) {
        heroSubEl.textContent = "慢 SQL 模式 · 调用 " + slowInt(s.slow_pattern_calls) + " 次 · 慢模式耗时占比 " +
          slowPct(s.slow_pattern_time_share_pct, 1) + " · digest 共 " + slowInt(s.digest_patterns) + " 个模式";
      } else {
        heroSubEl.textContent = "Slow_queries（long_query_time " + slowFixed(s.long_query_time_s, 3) +
          " s）· performance_schema digest 不可用，无法按 SQL 模式统计";
      }
    }
    const chips = [];
    chips.push(slowChip("阈值 ≥ " + fmtInt(threshold) + " ms"));
    const slowQueries = slowNum(s.slow_queries);
    chips.push(slowChip("Slow_queries " + slowInt(slowQueries) + " 次（long_query_time " + slowFixed(s.long_query_time_s, 3) + " s）", slowQueries > 0 ? "is-warn" : ""));
    if (digestAvailable) {
      const share = slowNum(s.slow_pattern_time_share_pct);
      chips.push(slowChip("慢模式 " + slowInt(s.slow_patterns) + " 个", (slowNum(s.slow_patterns) || 0) > 0 ? "is-warn" : ""));
      chips.push(slowChip("慢模式耗时占比 " + slowPct(share, 1), share != null && share >= 50 ? "is-bad" : (share != null && share >= 20 ? "is-warn" : "")));
    } else {
      chips.push(slowChip("performance_schema digest 不可用", "is-warn"));
    }
    const connUse = slowNum(s.connection_usage_pct);
    chips.push(slowChip("连接 " + slowInt(s.threads_connected) + " / " + slowInt(s.max_connections) + "（" + slowPct(connUse, 1) + "）",
      connUse != null && connUse >= 90 ? "is-bad" : (connUse != null && connUse >= 70 ? "is-warn" : "")));
    chips.push(slowChip("运行中 " + slowInt(s.threads_running)));
    const activeQs = slowNum(s.active_queries);
    chips.push(slowChip("活动查询 " + slowInt(activeQs), (slowNum(s.slow_active_queries) || 0) > 0 ? "is-warn" : ""));
    if ((slowNum(s.slow_active_queries) || 0) > 0) chips.push(slowChip("慢会话 " + slowInt(s.slow_active_queries) + " 个", "is-warn"));
    if (digestAvailable) {
      chips.push(slowChip("无索引扫描 " + slowInt(s.no_index_used), (slowNum(s.no_index_used) || 0) > 0 ? "is-warn" : ""));
      chips.push(slowChip("全表扫描 " + slowInt(s.full_scan), (slowNum(s.full_scan) || 0) > 0 ? "is-warn" : ""));
      chips.push(slowChip("磁盘临时表 " + slowInt(s.tmp_disk_tables), (slowNum(s.tmp_disk_tables) || 0) > 0 ? "is-warn" : ""));
    }
    if (s.buffer_pool_hit_pct != null) chips.push(slowChip("Buffer Pool 命中 " + slowPct(s.buffer_pool_hit_pct, 1)));
    chips.push(slowChip("QPS " + slowFixed(s.qps, 2)));
    if ($("capMysqlSlowChips")) $("capMysqlSlowChips").innerHTML = chips.join("");

    const noticeItems = [];
    if (!digestAvailable) {
      let reason = "performance_schema digest 汇总（events_statements_summary_by_digest）不可用";
      if (meta.performance_schema === false) reason = "实例 performance_schema 未开启（@@performance_schema=0）";
      else if (view.available === false) reason = "未能读取 performance_schema.events_statements_summary_by_digest";
      noticeItems.push(reason + "。");
      noticeItems.push("当前仅展示 Slow_queries（long_query_time 口径）、连接与当前会话；请开启 performance_schema 并确认 statements_digest 消费者与账号 SELECT 权限。");
      if (degraded && Array.isArray(view.notes)) view.notes.forEach((n) => {
        if (typeof n === "string" && /启用|开启|enable|权限|无法读取|未开启/i.test(n)) noticeItems.push(n);
      });
    }
    if (meta.slow_query_log === false) {
      noticeItems.push("慢查询日志（slow_query_log）未开启，Slow_queries 可能为 0；如需按 long_query_time 统计慢查询，请在 MySQL 配置中开启 slow_query_log。");
    }
    const mysqlErrs = Array.isArray(view.errors) ? view.errors.map(slowErrText).filter(Boolean) : [];
    if (mysqlErrs.length) noticeItems.push("部分查询失败：" + mysqlErrs.join("；"));
    if (view.truncated) noticeItems.push("命令输出达到上限，部分慢查询统计可能未返回。");
    const notice = slowNoticeHtml(noticeItems);
    const noticeEl = $("capMysqlSlowNotice");
    if (noticeEl) {
      noticeEl.hidden = notice.hidden;
      noticeEl.innerHTML = notice.html;
    }

    // KPI
    const kpis = [];
    kpis.push(slowKpiHtml("慢 SQL 模式",
      digestAvailable ? (slowNum(s.slow_patterns) == null ? "—" : fmtInt(s.slow_patterns) + " 个") : "—",
      digestAvailable ? ("慢模式调用 " + slowInt(s.slow_pattern_calls) + " 次 · 耗时占比 " + slowPct(s.slow_pattern_time_share_pct, 1)) : "digest 不可用",
      digestAvailable ? ((slowNum(s.slow_patterns) || 0) > 0 ? "is-warn" : "is-ok") : ""));
    kpis.push(slowKpiHtml("Slow_queries", slowQueries == null ? "—" : fmtInt(slowQueries) + " 次",
      "long_query_time " + slowFixed(s.long_query_time_s, 3) + " s · 约 " + slowFixed(s.slow_queries_per_hour, 2) + " 次/小时",
      slowQueries > 0 ? "is-warn" : (meta.slow_query_log === false ? "" : "is-ok")));
    const slowActive = slowNum(s.slow_active_queries);
    kpis.push(slowKpiHtml("当前活动会话", activeQs == null ? "—" : fmtInt(activeQs) + " 个",
      "慢会话 " + slowInt(slowActive) + " 个 · 最长 " + slowSec(s.longest_active_seconds),
      slowActive > 0 ? "is-warn" : ""));
    kpis.push(slowKpiHtml("连接使用率", slowPct(connUse, 1),
      "Threads_connected " + slowInt(s.threads_connected) + " / max_connections " + slowInt(s.max_connections) +
      " · 峰值 " + slowInt(s.max_used_connections),
      connUse != null && connUse >= 90 ? "is-bad" : (connUse != null && connUse >= 70 ? "is-warn" : "")));
    kpis.push(slowKpiHtml("模式平均 / 最大耗时",
      digestAvailable ? (slowMs(s.digest_avg_ms) + " / " + slowMs(s.digest_max_ms)) : "—",
      digestAvailable ? ("digest 调用 " + slowInt(s.digest_calls) + " 次 · 总耗时 " + slowMs(s.digest_total_ms)) : "digest 不可用", ""));
    const scanRatio = slowNum(s.rows_examined_per_sent);
    kpis.push(slowKpiHtml("扫描 / 返回行",
      digestAvailable ? (slowInt(s.rows_examined) + " / " + slowInt(s.rows_sent)) : "—",
      digestAvailable ? ("扫描/返回比 " + slowRatioText(scanRatio)) : "digest 不可用",
      digestAvailable && scanRatio != null && scanRatio >= 1000 ? "is-warn" : ""));
    kpis.push(slowKpiHtml("无索引 / 全表扫描",
      digestAvailable ? (slowInt(s.no_index_used) + " / " + slowInt(s.full_scan)) : "—",
      digestAvailable ? ("无有效索引 " + slowInt(s.no_good_index_used) + " · 全连接 " + slowInt(s.full_join)) : "digest 不可用",
      digestAvailable && ((slowNum(s.no_index_used) || 0) + (slowNum(s.full_scan) || 0)) > 0 ? "is-warn" : ""));
    const tmpDisk = slowNum(s.tmp_disk_tables);
    const sortSpill = slowNum(s.sort_merge_passes);
    kpis.push(slowKpiHtml("临时表 / 排序 / 缓冲池",
      digestAvailable ? (slowInt(tmpDisk) + " / " + slowInt(sortSpill)) : "—",
      (digestAvailable ? ("临时表 " + slowInt(s.tmp_tables) + " · ") : "digest 不可用 · ") +
      "锁等待 " + slowInt(s.innodb_row_lock_waits) + " 次（均 " + slowMs(s.innodb_row_lock_time_avg_ms) + "）· BP 命中 " + slowPct(s.buffer_pool_hit_pct, 1),
      digestAvailable && ((tmpDisk || 0) > 0 || (sortSpill || 0) > 0) ? "is-warn" : ""));
    if ($("capMysqlSlowKpis")) $("capMysqlSlowKpis").innerHTML = kpis.join("");

    renderSlowFindings("capMysqlSlow", view);
    if ($("capMysqlSlowSearch")) $("capMysqlSlowSearch").value = state.capMysqlSlowSearch || "";
    renderCapMysqlSlowPatterns();
    renderCapMysqlSlowDims(view);
    renderCapMysqlSlowActive(view);
    renderCapMysqlSlowNotes(view);
    setMsg("capMysqlSlowMsg", "");
    capUpdateSortHeaders();
    updateCapMysqlSlowHint();
  }
  function renderCapMysqlSlowPatterns() {
    const view = state.capMysqlSlow;
    const body = $("capMysqlSlowPatterns") && $("capMysqlSlowPatterns").querySelector("tbody");
    if (!body) return;
    if (!view || view.ok === false) {
      body.innerHTML = slowEmptyRow(8, "暂无慢查询 SQL 模式数据");
      if ($("capMysqlSlowPatternMeta")) $("capMysqlSlowPatternMeta").textContent = "";
      return;
    }
    const s = view.summary || {};
    const digestAvailable = view.available !== false && s.digest_available !== false;
    const all = Array.isArray(view.patterns) ? view.patterns.filter((p) => p && typeof p === "object") : [];
    const q = (state.capMysqlSlowSearch || "").trim().toLowerCase();
    const filtered = !q ? all.slice() : all.filter((p) => {
      const flags = Array.isArray(p.flags) ? p.flags : [];
      const hay = [p.sql, p.schema, p.digest, flags.join(" "), flags.map(slowFlagLabel).join(" ")]
        .join(" ").toLowerCase();
      return hay.includes(q);
    });
    const rows = capSortedRows("mysqlSlowPatterns", filtered);
    const st = capSortState("mysqlSlowPatterns");
    if ($("capMysqlSlowPatternMeta")) {
      let meta = "共 " + fmtInt(all.length) + " 个模式" +
        (q ? " · 匹配 " + fmtInt(rows.length) + " 个" : "") +
        (s.slow_patterns != null ? " · 慢模式 " + slowInt(s.slow_patterns) + " 个" : "") +
        " · " + (CAP_SLOW_MYSQL_SORT_LABELS[st.key] || "按总耗时") + (st.dir === "asc" ? "升序" : "降序");
      if (!digestAvailable) meta = "performance_schema digest 不可用，暂无 SQL 模式";
      $("capMysqlSlowPatternMeta").textContent = meta;
    }
    if (!rows.length) {
      let emptyText = "没有匹配的 SQL 模式";
      if (!all.length) emptyText = digestAvailable ? "performance_schema digest 中暂无 SQL 模式" : "performance_schema digest 不可用，暂无 SQL 模式";
      body.innerHTML = slowEmptyRow(8, emptyText);
      capUpdateSortHeaders();
      return;
    }
    const threshold = slowNum(view.threshold_ms) != null ? slowNum(view.threshold_ms) : (Number(state.capMysqlSlowThreshold) || 1000);
    body.innerHTML = rows.map((p, i) => {
      const copyId = "capMysqlSlowSql" + i;
      const schema = p.schema || "";
      const calls = slowNum(p.calls);
      const share = slowNum(p.time_share_pct);
      const shareCls = share != null && share >= 30 ? "is-bad" : (share != null && share >= 10 ? "is-warn" : "");
      const ratio = slowNum(p.rows_examined_per_sent);
      const badges = [];
      if (schema) badges.push({ text: schema, cls: "is-dim" });
      if (!digestAvailable) badges.push({ text: "digest 不可用", cls: "is-warn" });
      return "<tr>" +
        slowSqlCell({ copyId, sql: p.sql || "", badges, flagsHtml: slowFlagsHtml(p) }) +
        '<td class="num"><div class="cap-cell-main">' + esc(slowInt(calls)) + "</div>" +
          '<div class="cap-cell-sub">调用占比 ' + esc(slowPct(p.call_share_pct, 2)) + "</div></td>" +
        '<td class="num"><div class="cap-cell-main">平均 ' + esc(slowMs(p.avg_ms)) + "</div>" +
          '<div class="cap-cell-sub">P95 ' + esc(slowMs(p.p95_ms)) + " · 最大 " + esc(slowMs(p.max_ms)) + "</div></td>" +
        '<td class="num"><div class="cap-cell-main">' + esc(slowMs(p.total_ms)) + "</div>" +
          '<div class="cap-cell-sub">' + (share != null ? "占比 " + capPct(share, 1) : "占比 —") + "</div>" +
          capMiniBar(share, shareCls) + "</td>" +
        '<td class="num"><div class="cap-cell-main">扫描 ' + esc(slowInt(p.rows_examined)) + "</div>" +
          '<div class="cap-cell-sub">返回 ' + esc(slowInt(p.rows_sent)) + " 行 · 比 " + esc(slowRatioText(ratio)) + "</div></td>" +
        '<td class="num" title="无有效索引 ' + esc(slowInt(p.no_good_index_used)) + ' · 全连接 ' + esc(slowInt(p.full_join)) + '"><div class="cap-cell-main">无索引 ' + esc(slowInt(p.no_index_used)) + "</div>" +
          '<div class="cap-cell-sub">全表 ' + esc(slowInt(p.full_scan)) + " · 磁盘临时表 " + esc(slowInt(p.tmp_disk_tables)) + " · 排序 " + esc(slowInt(p.sort_merge_passes)) + "</div></td>" +
        '<td class="num"><div class="cap-cell-main">锁 ' + esc(slowMs(p.lock_time_ms)) + "</div>" +
          '<div class="cap-cell-sub">错误 ' + esc(slowInt(p.errors)) + " · 告警 " + esc(slowInt(p.warnings)) + "</div></td>" +
        '<td><div class="cap-cell-main">' + esc(p.last_seen || "—") + "</div>" +
          '<div class="cap-cell-sub">首次 ' + esc(p.first_seen || "—") + "</div>" +
          (p.is_slow ? '<div class="cap-cell-sub is-warn">阈值 ≥ ' + esc(fmtInt(threshold)) + " ms</div>" : "") +
        "</td></tr>";
    }).join("");
    capUpdateSortHeaders();
  }
  function renderCapMysqlSlowDims(view) {
    const schemaTb = $("capMysqlSlowSchemaTable") && $("capMysqlSlowSchemaTable").querySelector("tbody");
    if (schemaTb) {
      const rows = Array.isArray(view.by_schema) ? view.by_schema.filter((r) => r && typeof r === "object") : [];
      schemaTb.innerHTML = rows.length ? rows.map((r) => {
        const share = slowNum(r.time_share_pct);
        return "<tr>" +
          '<td><div class="cap-host">' + esc(r.name || "—") + "</div></td>" +
          '<td class="num"><div class="cap-cell-main">' + esc(slowInt(r.calls)) + '</div><div class="cap-cell-sub">模式 ' + esc(slowInt(r.patterns)) + "</div></td>" +
          '<td class="num"><div class="cap-cell-main">' + esc(slowMs(r.total_ms)) + '</div><div class="cap-cell-sub">' + (share != null ? "占比 " + capPct(share, 1) : "占比 —") + "</div></td>" +
          '<td class="num">' + esc(slowMs(r.avg_ms)) + "</td>" +
          '<td class="num">' + esc(slowInt(r.rows_examined)) + "</td>" +
          '<td class="num">' + esc(slowInt(r.no_index_used)) + "</td>" +
          '<td class="num"><div class="cap-cell-main">' + esc(slowMs(r.lock_time_ms)) + '</div><div class="cap-cell-sub">错误 ' + esc(slowInt(r.errors)) + "</div></td>" +
          "</tr>";
      }).join("") : slowEmptyRow(7, "无数据");
    }
    const userTb = $("capMysqlSlowUserTable") && $("capMysqlSlowUserTable").querySelector("tbody");
    if (userTb) {
      const rows = Array.isArray(view.by_user) ? view.by_user.filter((r) => r && typeof r === "object") : [];
      userTb.innerHTML = rows.length ? rows.map((r) => {
        const share = slowNum(r.time_share_pct);
        return "<tr>" +
          '<td><div class="cap-host">' + esc(r.name || "—") + "</div></td>" +
          '<td class="num">' + esc(slowInt(r.calls)) + "</td>" +
          '<td class="num"><div class="cap-cell-main">' + esc(slowMs(r.total_ms)) + '</div><div class="cap-cell-sub">' + (share != null ? "占比 " + capPct(share, 1) : "占比 —") + "</div></td>" +
          '<td class="num">' + esc(slowMs(r.avg_ms)) + "</td>" +
          '<td class="num">' + esc(slowMs(r.max_ms)) + "</td>" +
          "</tr>";
      }).join("") : slowEmptyRow(5, "无数据");
    }
  }
  function renderCapMysqlSlowActive(view) {
    const s = view.summary || {};
    const active = Array.isArray(view.active) ? view.active.filter((a) => a && typeof a === "object") : [];
    const slowActive = slowNum(s.slow_active_queries);
    const longest = slowNum(s.longest_active_seconds);
    if ($("capMysqlSlowActiveMeta")) {
      if (!active.length) $("capMysqlSlowActiveMeta").textContent = "当前无运行中的查询";
      else {
        const bits = ["当前会话 " + fmtInt(active.length) + " 个"];
        if (slowActive != null) bits.push("慢会话 " + fmtInt(slowActive) + " 个");
        if (longest != null) bits.push("最长已运行 " + slowSec(longest));
        $("capMysqlSlowActiveMeta").textContent = bits.join(" · ");
      }
    }
    const body = $("capMysqlSlowActiveTable") && $("capMysqlSlowActiveTable").querySelector("tbody");
    if (!body) return;
    if (!active.length) {
      body.innerHTML = "";
      slowActiveEmptyState("capMysqlSlowActiveTable", "capMysqlSlowActiveEmpty", true);
      return;
    }
    slowActiveEmptyState("capMysqlSlowActiveTable", "capMysqlSlowActiveEmpty", false);
    const threshold = slowNum(view.threshold_ms) != null ? slowNum(view.threshold_ms) : (Number(state.capMysqlSlowThreshold) || 1000);
    body.innerHTML = active.map((a, i) => {
      const t = slowNum(a.time_s);
      const isSlow = t != null && t * 1000 >= threshold;
      const copyId = "capMysqlSlowActiveSql" + i;
      return "<tr>" +
        '<td class="num">' + esc(slowInt(a.id)) + "</td>" +
        "<td>" + esc(a.user || "—") + "</td>" +
        '<td><div class="cap-cell-main">' + esc(a.host || "—") + "</div></td>" +
        "<td>" + esc(a.db || "—") + "</td>" +
        "<td>" + esc(a.command || "—") + "</td>" +
        '<td class="cap-cell-sub' + (isSlow ? " is-warn" : "") + '">' + esc(a.state || "—") + "</td>" +
        '<td class="num"><div class="cap-cell-main' + (isSlow ? " is-warn" : "") + '">' + esc(slowSec(t)) + "</div>" +
          '<div class="cap-cell-sub">' + (isSlow ? "≥ 阈值" : "低于阈值") + "</div></td>" +
        slowSqlCell({ copyId, sql: a.query || "", preview: 80 }) +
        "</tr>";
    }).join("");
  }
  function renderCapMysqlSlowNotes(view) {
    const body = $("capMysqlSlowNotesBody");
    if (!body) return;
    const s = view.summary || {};
    const meta = view.meta || {};
    const win = view.window || {};
    const threshold = slowNum(view.threshold_ms) != null ? slowNum(view.threshold_ms) : 1000;
    const items = [];
    const add = (x) => {
      const t = String(x == null ? "" : x).trim();
      if (t && !items.includes(t)) items.push(t);
    };
    add("慢 SQL 模式判定：平均耗时 / P95 / 最大耗时 ≥ " + fmtInt(threshold) +
      " ms；Slow_queries 来自 SHOW GLOBAL STATUS，为 long_query_time = " + slowFixed(s.long_query_time_s, 3) +
      " s 口径的累计值，与页面阈值口径不同。");
    add("performance_schema 为累计统计（实例启动 / performance_schema 重置以来），无时间窗口筛选；digest 最早 / 最晚出现：" +
      (s.digest_from || win.from || "—") + " ~ " + (s.digest_to || win.to || "—") +
      (win.uptime_text || s.uptime_seconds != null ? "；实例已运行 " + (win.uptime_text || slowSec(s.uptime_seconds)) : "") + "。");
    if (s.p95_available === false) add("当前 MySQL 版本未提供 QUANTILE_95 / QUANTILE_99 分位数（需要 MySQL 8.0.2+），P95 列显示 —。");
    else add("P95 / P99 来自 MySQL 8.0.2+ 的 QUANTILE_95 / QUANTILE_99 列（直方图估算值，已钳到最大耗时）；缺失时显示 —。");
    add("当前会话来自 information_schema.processlist（运行 ≥1 秒的非 Sleep 会话，最多 50 条）；已排除 event_scheduler 等后台线程。");
    if (view.available === false || s.digest_available === false || meta.performance_schema === false) {
      add("performance_schema digest 汇总不可用；慢 SQL 模式、扫描、临时表等统计为空，因此趋势/模式按空态展示，不伪造 0。");
    }
    add("复用开源组件监控的 MySQL 连接，在后台只读执行；不保存密码、不写入数据库、不生成运行时文件。");
    (Array.isArray(view.notes) ? view.notes : []).forEach(add);
    (Array.isArray(view.errors) ? view.errors : []).forEach((e) => {
      const t = slowErrText(e);
      if (t) add("部分查询失败：" + t);
    });
    body.innerHTML = items.map((x) => "<li>" + esc(x) + "</li>").join("");
  }
  function resetSlowQueryStateForEnv() {
    state.ckSlow = null;
    state.ckSlowSeq++;
    state.ckSlowLoading = false;
    state.ckSlowLoadedKey = "";
    state.ckSlowSearch = "";
    if ($("ckSlowSearch")) $("ckSlowSearch").value = "";
    if ($("ckSlowLoading")) $("ckSlowLoading").hidden = true;
    if ($("ckSlowResult")) $("ckSlowResult").hidden = true;
    if ($("ckSlowEmpty")) $("ckSlowEmpty").hidden = true;
    setMsg("ckSlowMsg", "");
    updateCkSlowHint();
    state.capMysqlSlow = null;
    state.capMysqlSlowSeq++;
    state.capMysqlSlowLoading = false;
    state.capMysqlSlowLoadedKey = "";
    state.capMysqlSlowSearch = "";
    if ($("capMysqlSlowSearch")) $("capMysqlSlowSearch").value = "";
    if ($("capMysqlSlowLoading")) $("capMysqlSlowLoading").hidden = true;
    if ($("capMysqlSlowResult")) $("capMysqlSlowResult").hidden = true;
    if ($("capMysqlSlowEmpty")) $("capMysqlSlowEmpty").hidden = true;
    setMsg("capMysqlSlowMsg", "");
    updateCapMysqlSlowHint();
    state.capSort.ckSlowPatterns = { key: "total_ms", dir: "desc" };
    state.capSort.mysqlSlowPatterns = { key: "total_ms", dir: "desc" };
  }

  function bindCapEvents() {
    if (!$("capModes")) return;
    document.querySelectorAll("#capModes .cap-mode-btn").forEach((b) => {
      b.addEventListener("click", () => {
        const mode = b.dataset.capMode;
        if (!mode || mode === state.capMode) return;
        capSelectMode(mode, { load: true });
      });
    });
    $("capModes").addEventListener("keydown", (e) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      const tabs = [...document.querySelectorAll("#capModes .cap-mode-btn")];
      const i = tabs.findIndex((x) => x.getAttribute("aria-selected") === "true");
      if (i < 0) return;
      const n = (i + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
      tabs[n].focus();
      tabs[n].click();
      e.preventDefault();
    });
    // MySQL 二级标签：容量总览 / 慢查询分析（点击与 ←/→ 切换）。
    document.querySelectorAll("#capMysqlTabs .df-tab").forEach((b) => {
      b.addEventListener("click", () => {
        const tab = b.dataset.mysqlTab;
        if (!tab || tab === state.mysqlTab) return;
        selectMysqlTab(tab, { load: true });
      });
    });
    if ($("capMysqlTabs")) {
      $("capMysqlTabs").addEventListener("keydown", (e) => {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        const tabs = [...document.querySelectorAll("#capMysqlTabs .df-tab")];
        const i = tabs.findIndex((x) => x.classList.contains("active"));
        if (i < 0) return;
        const n = (i + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        tabs[n].focus();
        tabs[n].click();
        e.preventDefault();
      });
    }
    if ($("capServerRange")) {
      $("capServerRange").value = String(state.capServerRange || 60);
      $("capServerRange").addEventListener("change", (e) => {
        state.capServerRange = Number(e.target.value) || 60;
        loadCapServer(true);
      });
    }
    if ($("capServerRunBtn")) {
      $("capServerRunBtn").addEventListener("click", () => loadCapServer(true));
    }
    if ($("capMysqlRunBtn")) {
      $("capMysqlRunBtn").addEventListener("click", () => loadCapMysql(true));
    }
    if ($("capMysqlSearch")) {
      $("capMysqlSearch").addEventListener("input", (e) => {
        state.capMysqlSearch = e.target.value || "";
        renderCapMysqlTables();
      });
    }
    if ($("capMysqlDbFilter")) {
      $("capMysqlDbFilter").addEventListener("change", (e) => {
        state.capMysqlDb = e.target.value || "";
        renderCapMysqlTables();
      });
    }
    if ($("capMysqlSort")) {
      $("capMysqlSort").addEventListener("change", (e) => {
        state.capMysqlSort = e.target.value || "total";
        const st = capSortState("mysqlTable");
        st.key = state.capMysqlSort;
        st.dir = state.capMysqlSort === "name" ? "asc" : "desc";
        renderCapMysqlTables();
        capUpdateSortHeaders();
      });
    }
    if ($("capMysqlSlowRunBtn")) {
      $("capMysqlSlowRunBtn").addEventListener("click", () => loadCapMysqlSlow(true));
    }
    if ($("capMysqlSlowThreshold")) {
      $("capMysqlSlowThreshold").value = String(state.capMysqlSlowThreshold || 1000);
      $("capMysqlSlowThreshold").addEventListener("change", (e) => {
        state.capMysqlSlowThreshold = Number(e.target.value) || 1000;
        updateCapMysqlSlowHint();
      });
    }
    if ($("capMysqlSlowSearch")) {
      $("capMysqlSlowSearch").addEventListener("input", (e) => {
        state.capMysqlSlowSearch = e.target.value || "";
        renderCapMysqlSlowPatterns();
      });
    }
    // 队列表列头筛选：默认全选，弹出列表勾选（单选 / 多选）后即时生效。
    document.querySelectorAll(".cap-filter-btn[data-cap-filter-table]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        capFilterPopOpen(btn);
      });
    });
    if ($("capFilterList")) {
      $("capFilterList").addEventListener("change", (e) => {
        const cb = e.target.closest('input[type="checkbox"][data-v]');
        const ctx = state.capFilterPop;
        if (!cb || !ctx) return;
        const excluded = capQueueFilterExcluded(ctx.tableKey, ctx.field);
        if (cb.checked) excluded.delete(cb.dataset.v);
        else excluded.add(cb.dataset.v);
        capFilterPopStatus();
        renderCapServer();
      });
    }
    if ($("capFilterAll")) {
      $("capFilterAll").addEventListener("change", (e) => capFilterPopSetAll(e.target.checked));
    }
    if ($("capFilterNone")) {
      $("capFilterNone").addEventListener("click", () => capFilterPopSetAll(false));
    }
    if ($("capFilterSearch")) {
      $("capFilterSearch").addEventListener("input", capFilterPopRenderList);
    }
    if ($("capFilterClose")) $("capFilterClose").addEventListener("click", capFilterPopClose);
    document.addEventListener("click", (e) => {
      const pop = $("capFilterPop");
      if (!pop || pop.hidden) return;
      if (pop.contains(e.target)) return;
      if (e.target.closest && e.target.closest(".cap-filter-btn")) return;
      capFilterPopClose();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      const pop = $("capFilterPop");
      if (!pop || pop.hidden) return;
      const btn = state.capFilterPop && state.capFilterPop.btn;
      e.preventDefault();
      capFilterPopClose();
      if (btn && btn.focus) btn.focus();
    });
    window.addEventListener("resize", capFilterPopClose);
    document.addEventListener("scroll", (e) => {
      const pop = $("capFilterPop");
      if (!pop || pop.hidden) return;
      if (pop.contains(e.target)) return;
      capFilterPopClose();
    }, true);
    // 列头排序：按钮是原生 button，Enter / 空格会触发 click；不重新请求接口。
    document.addEventListener("click", (e) => {
      const btn = e.target.closest("#pane-storage .cap-sort-btn");
      if (!btn) return;
      const table = btn.closest("table[data-cap-sort-table]");
      if (!table) return;
      e.preventDefault();
      capSortToggle(table.dataset.capSortTable, btn.dataset.capSortKey);
    });
    window.addEventListener("hashchange", () => {
      let raw = (location.hash || "").replace(/^#/, "");
      if (CK_TAB_ALIASES[raw]) {
        raw = CK_TAB_ALIASES[raw];
        try { history.replaceState(null, "", "#" + raw); } catch (e) {}
      }
      if (raw === "server") {
        if (state.capMode !== "server") capSelectMode("server", { keepHash: true, load: true });
        return;
      }
      if (raw === "mysql" || raw === "mysql-slow" || raw === "mysql-overview") {
        if (raw === "mysql-overview") {
          try { history.replaceState(null, "", "#mysql"); } catch (e) {}
        }
        const wantTab = raw === "mysql-slow" ? "slow" : "overview";
        if (state.capMode === "mysql" && state.mysqlTab === wantTab) {
          syncMysqlPanes(wantTab);
          return;
        }
        capSelectMode("mysql", { keepHash: true, load: true, mysqlTab: wantTab });
        return;
      }
      if (!raw) {
        if (state.capMode !== CAP_DEFAULT_MODE) {
          capSelectMode(CAP_DEFAULT_MODE, { keepHash: true, load: true });
        }
        return;
      }
      if (raw === "clickhouse") {
        if (state.capMode === "clickhouse") {
          if (state.ckTab !== "overview") selectCkTab("overview", { initial: true });
          return;
        }
        state.ckTab = "overview";
        capSelectMode("clickhouse", { keepHash: true, load: true, ckTab: "overview" });
        return;
      }
      const ck = ckTabFromHash();
      if (ck) {
        if (state.capMode === "clickhouse") {
          if (state.ckTab !== ck) selectCkTab(ck, { initial: true });
          return;
        }
        state.ckTab = ck;
        capSelectMode("clickhouse", { keepHash: true, load: true, ckTab: ck });
      }
    });
    syncCapLinks();
    initCapMode();
  }

  // ---------------- cloud platform key decrypt ----------------
  async function loadKeyInfo() {
    try {
      const d = await api("/api/ops-tools/cloud-key");
      state.keyInfo = d;
      const info = $("keyCaInfo");
      const cands = Array.isArray(d.candidates) ? d.candidates : [];
      const available = cands.filter((c) => c.available);
      const sel = $("keyCaSelect");
      if (sel) {
        sel.innerHTML = "";
        cands.forEach((c) => {
          const opt = document.createElement("option");
          opt.value = String(c.index);
          opt.disabled = !c.available;
          opt.textContent = (c.available ? "" : "不可用 · ") + c.path +
            (c.available && c.size ? "（" + fmtInt(c.size) + " 字节）" : "");
          sel.appendChild(opt);
        });
        if (available[0]) sel.value = String(available[0].index);
      }
      info.textContent = d.available
        ? "检测到本机 CA 候选：" + d.default_path + "（" + fmtInt(d.size) + " 字节）" +
          (available.length > 1 ? "，共 " + available.length + " 个可用候选" : "") +
          "。只有与 DeepFlow 控制器处于同一集群 / 主机环境时才匹配；否则请上传控制器实际使用的 ca.crt。"
        : "未检测到可用的本机 CA 文件（已检查：" +
          ((d.default_paths || [d.default_path]).join("、")) +
          "）。请上传或粘贴 DeepFlow 控制器使用的 ca.crt。";
      info.className = "ot-note " + (d.available ? "key-ca-ok" : "key-ca-warn");
      const defaultRadio = document.querySelector('input[name="keyCaMode"][value="default"]');
      if (defaultRadio) defaultRadio.disabled = !d.available;
      if (!d.available) {
        const up = document.querySelector('input[name="keyCaMode"][value="upload"]');
        if (up) up.checked = true;
      }
      const st = d.self_test || {};
      if (typeof st.ok === "boolean") {
        $("keyAlgoInfo").textContent = st.ok
          ? "AES-256 算法自检通过（" + (st.vector || "FIPS-197 C.3") + "）。"
          : "AES-256 算法自检未通过（" + (st.vector || "FIPS-197 C.3") + "），请检查服务端 Python 运行环境。";
      }
      syncKeyMode();
    } catch (e) {
      $("keyCaInfo").textContent = e.message;
      $("keyCaInfo").className = "ot-note key-ca-warn";
    }
  }
  function keyMode() {
    const el = document.querySelector('input[name="keyCaMode"]:checked');
    return el ? el.value : "default";
  }
  function syncKeyMode() {
    const mode = keyMode();
    $("keyUploadWrap").hidden = mode !== "upload";
    const dw = $("keyDefaultWrap");
    if (dw) {
      const cands = (state.keyInfo && Array.isArray(state.keyInfo.candidates))
        ? state.keyInfo.candidates : [];
      dw.hidden = mode !== "default" || !cands.length;
    }
    document.querySelectorAll(".key-source").forEach((el) => {
      const r = el.querySelector('input[name="keyCaMode"]');
      el.classList.toggle("is-active", !!(r && r.checked));
    });
  }
  function clearKeyResult() {
    $("keyResult").textContent = "";
    $("keyResultMeta").textContent = "";
    $("keyResultWrap").hidden = true;
    const empty = $("keyResultEmpty");
    if (empty) empty.hidden = false;
    const cb = $("keyCopyBtn");
    if (cb) cb.textContent = "复制明文";
  }
  function clearKeyAll() {
    $("keyCipher").value = "";
    $("keyCaText").value = "";
    $("keyCaFile").value = "";
    syncUploadDisplay($("keyCaFile"));
    clearKeyResult();
    setMsg("keyMsg", "");
  }
  async function decryptKey() {
    const btn = $("keyDecryptBtn");
    const cipher = $("keyCipher").value.trim();
    if (!cipher) { setMsg("keyMsg", "请输入密文。", "err"); return; }
    const body = { ciphertext: cipher };
    if (keyMode() === "upload") {
      const file = $("keyCaFile").files && $("keyCaFile").files[0];
      if (file) {
        try { body.ca_b64 = await readFileBase64(file); }
        catch (e) { setMsg("keyMsg", e.message, "err"); return; }
      } else if ($("keyCaText").value.trim()) {
        body.ca_content = $("keyCaText").value;
      } else {
        setMsg("keyMsg", "请选择 CA 文件或粘贴 CA 内容。", "err");
        return;
      }
    } else {
      const sel = $("keyCaSelect");
      if (sel && sel.value !== "") body.ca_candidate = Number(sel.value);
    }
    btn.disabled = true;
    setMsg("keyMsg", "");
    clearKeyResult();
    try {
      const r = await postJSON("/api/ops-tools/cloud-key/decrypt", body);
      const label = r.key_source_label || r.key_source || "";
      const bytes = typeof r.byte_length === "number" ? fmtInt(r.byte_length) : "";
      let meta = "CA 来源：" + label + (r.ca_path ? "（" + r.ca_path + "）" : "") +
        (bytes ? " · 明文 " + bytes + " 字节" : "");
      if (r.utf8 === false) {
        $("keyResult").textContent = r.plaintext_b64 || "";
        $("keyCopyBtn").textContent = "复制 Base64";
        meta += "。原始明文不是合法 UTF-8，下面显示 Base64，复制后需要先 Base64 解码。";
      } else {
        const text = r.plaintext || "";
        $("keyResult").textContent = text;
        $("keyCopyBtn").textContent = "复制明文";
        if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(text)) {
          meta += "。明文包含不可见控制字符，请留意复制时是否丢失内容。";
        }
      }
      $("keyResultMeta").textContent = meta;
      $("keyResultWrap").hidden = false;
      const empty = $("keyResultEmpty");
      if (empty) empty.hidden = true;
      setMsg("keyMsg", "解密成功（CA 来源：" + label + "）。", "ok");
    } catch (e) {
      setMsg("keyMsg", e.message, "err");
    } finally {
      btn.disabled = false;
    }
  }

  // ---------------- events / init ----------------
  function bindInstallEvents() {
    // 标签页
    document.querySelectorAll("#instTabs .ot-tab").forEach((b) => {
      b.addEventListener("click", () => { selectInstallTab(b.dataset.itab); });
    });
    window.addEventListener("hashchange", () => {
      const h = installTabFromHash();
      if (h && h !== state.installTab) selectInstallTab(h);
    });
    // 节点组
    if ($("nodeGroupCreate")) $("nodeGroupCreate").addEventListener("click", createNodeGroup);
    if ($("nodeGroupName")) {
      $("nodeGroupName").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); createNodeGroup(); }
      });
    }
    if ($("nodeGroupList")) {
      $("nodeGroupList").addEventListener("click", (e) => {
        const del = e.target.closest("[data-ng-delete]");
        if (del) { e.stopPropagation(); deleteNodeGroup(del.dataset.ngDelete); return; }
        const pick = e.target.closest("[data-ng-pick]");
        if (pick) selectNodeGroup(pick.dataset.ngPick);
      });
      $("nodeGroupList").addEventListener("keydown", (e) => {
        if (e.key !== "Enter" && e.key !== " ") return;
        const pick = e.target.closest("[data-ng-pick]");
        if (pick) { e.preventDefault(); selectNodeGroup(pick.dataset.ngPick); }
      });
    }
    if ($("nodeGroupTitle")) {
      $("nodeGroupTitle").addEventListener("change", renameNodeGroup);
      $("nodeGroupTitle").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); $("nodeGroupTitle").blur(); }
      });
    }
    if ($("nodeBulkAdd")) $("nodeBulkAdd").addEventListener("click", addNodesBulk);
    if ($("nodeList")) {
      $("nodeList").addEventListener("click", (e) => {
        if (e.target.closest("[data-ndone]")) { finishNodeEdit(); return; }
        const rm = e.target.closest("[data-nremove]");
        if (rm) { removeNode(Number(rm.dataset.nremove)); return; }
        const ed = e.target.closest("[data-nedit]");
        if (ed) openNodeEdit(Number(ed.dataset.nedit));
      });
      $("nodeList").addEventListener("keydown", (e) => {
        if (state.nodeEditing == null) return;
        if (!e.target || !e.target.matches || !e.target.matches("input")) return;
        if (e.key === "Escape" || e.key === "Enter") {
          e.preventDefault();
          finishNodeEdit();
        }
      });
    }
    // 安装配置
    if ($("installNodeGroup")) {
      $("installNodeGroup").addEventListener("change", () => {
        state.installNodeGroupId = $("installNodeGroup").value || "";
        renderInstallNodeGroupInfo();
        updateInstallHints();
      });
    }
    if ($("installGoNodes")) $("installGoNodes").addEventListener("click", () => { selectInstallTab("nodes"); });
    if ($("installPackage")) {
      $("installPackage").addEventListener("change", () => {
        state.installBuild = $("installPackage").value || "";
        updateInstallHints();
      });
    }
    if ($("installGroup")) $("installGroup").addEventListener("change", () => { updateInstallButtons(); });
    if ($("installPort")) $("installPort").addEventListener("input", () => { state.installPortTouched = true; updateInstallButtons(); });
    if ($("installControllers")) $("installControllers").addEventListener("input", () => { updateInstallButtons(); });
    ["installForce", "installOverwrite"].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener("change", () => { updateInstallButtons(); });
    });
    ["installPassword", "installSudoPassword"].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener("input", () => { updateInstallButtons(); });
    });
    if ($("installCheckBtn")) $("installCheckBtn").addEventListener("click", () => installSubmit("check"));
    if ($("installRunBtn")) $("installRunBtn").addEventListener("click", () => installSubmit("run"));
    if ($("installReportBtn")) {
      $("installReportBtn").addEventListener("click", () => {
        const rid = state.installJobRecordId || (state.installJob && state.installJob.id) || "";
        selectInstallTab("reports", { recordId: rid });
      });
    }
    if ($("installLogList")) {
      $("installLogList").addEventListener("scroll", () => {
        const box = $("installLogList");
        const near = box.scrollHeight - box.scrollTop - box.clientHeight < 24;
        state.installLogAutoScroll = near;
        if (near && $("installLogNew")) $("installLogNew").hidden = true;
      });
    }
    if ($("installLogNew")) {
      $("installLogNew").addEventListener("click", () => {
        const box = $("installLogList");
        if (box) box.scrollTop = box.scrollHeight;
        state.installLogAutoScroll = true;
        $("installLogNew").hidden = true;
      });
    }
    // 安装包弹窗（保留多文件拖拽上传 / 删除）
    if ($("installPkgManageBtn")) $("installPkgManageBtn").addEventListener("click", openInstallPkgModal);
    if ($("installPkgModalX")) $("installPkgModalX").addEventListener("click", closeInstallPkgModal);
    if ($("installPkgModalClose")) $("installPkgModalClose").addEventListener("click", closeInstallPkgModal);
    if ($("installPkgModal")) {
      $("installPkgModal").addEventListener("click", (e) => {
        if (e.target === $("installPkgModal")) closeInstallPkgModal();
      });
    }
    const drop = $("installPkgDrop");
    const fileInput = $("installPkgFile");
    if (drop && fileInput) {
      drop.addEventListener("click", (e) => {
        if (state.installUploading || state.installPkgBusy) return;
        if (e.target === fileInput) return;
        fileInput.click();
      });
      drop.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" && e.key !== " ") return;
        e.preventDefault();
        if (state.installUploading || state.installPkgBusy) return;
        fileInput.click();
      });
      ["dragenter", "dragover"].forEach((evt) => {
        drop.addEventListener(evt, (e) => {
          e.preventDefault();
          e.stopPropagation();
          if (state.installUploading || state.installPkgBusy) return;
          drop.classList.add("is-drag");
        });
      });
      ["dragleave", "dragend"].forEach((evt) => {
        drop.addEventListener(evt, (e) => {
          e.preventDefault();
          drop.classList.remove("is-drag");
        });
      });
      drop.addEventListener("drop", (e) => {
        e.preventDefault();
        e.stopPropagation();
        drop.classList.remove("is-drag");
        if (state.installUploading || state.installPkgBusy) return;
        const files = e.dataTransfer && e.dataTransfer.files ? e.dataTransfer.files : [];
        uploadInstallPackageFiles(files);
      });
      fileInput.addEventListener("change", () => {
        const files = fileInput.files ? Array.prototype.slice.call(fileInput.files) : [];
        fileInput.value = "";
        if (files.length) uploadInstallPackageFiles(files);
      });
    }
    window.addEventListener("dragover", (e) => { if (state.installPkgModalOpen) e.preventDefault(); });
    window.addEventListener("drop", (e) => { if (state.installPkgModalOpen) e.preventDefault(); });
    if ($("installPkgTable")) {
      $("installPkgTable").addEventListener("click", (e) => {
        const btn = e.target.closest("[data-pkg-delete]");
        if (!btn || btn.disabled) return;
        deleteInstallPackage(btn.dataset.pkgDelete, btn);
      });
    }
    // 报告
    if ($("reportList")) {
      $("reportList").addEventListener("click", (e) => {
        const item = e.target.closest("[data-report-id]");
        if (item) selectInstallReport(item.dataset.reportId);
      });
      $("reportList").addEventListener("keydown", (e) => {
        if (e.key !== "Enter" && e.key !== " ") return;
        const item = e.target.closest("[data-report-id]");
        if (item) { e.preventDefault(); selectInstallReport(item.dataset.reportId); }
      });
    }
    if ($("reportRefreshBtn")) {
      $("reportRefreshBtn").addEventListener("click", () => { loadInstallReports(state.installReportId || ""); });
    }
    if ($("reportDetailRefresh")) {
      $("reportDetailRefresh").addEventListener("click", async () => {
        if (!state.installReportId) return;
        const btn = $("reportDetailRefresh");
        if (btn) btn.disabled = true;
        try {
          await loadInstallReports(state.installReportId);
          setMsg("reportMsg", "已刷新报告与安装记录列表。", "ok");
        } finally {
          if (btn) btn.disabled = false;
        }
      });
    }
    if ($("reportCopyBtn")) {
      $("reportCopyBtn").addEventListener("click", () => {
        const rec = state.installReport;
        if (!rec) return;
        copyText(installReportSummaryText(rec)).then(() => {
          setMsg("reportMsg", "已复制报告摘要。", "ok");
        }).catch(() => {
          setMsg("reportMsg", "复制失败，请手动选择报告内容复制。", "err");
        });
      });
    }
    if ($("reportDownloadBtn")) {
      $("reportDownloadBtn").addEventListener("click", () => {
        const rec = state.installReport;
        if (!rec) return;
        downloadText("install-report-" + (rec.id || "report") + ".json",
          JSON.stringify(rec, null, 2), "application/json;charset=utf-8");
      });
    }
    // 脚本
    if ($("scriptGenBtn")) $("scriptGenBtn").addEventListener("click", generateScript);
    if ($("scriptDownloadBtn")) {
      $("scriptDownloadBtn").addEventListener("click", () => {
        if (!state.installScript) { setMsg("scriptMsg", "请先生成安装脚本。", "warn"); return; }
        downloadText("install-deepflow-agent.sh", state.installScript, "text/x-shellscript;charset=utf-8");
      });
    }
    ["scriptGroup", "scriptControllers", "scriptPort"].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener("input", () => { setMsg("scriptMsg", ""); });
      if (el) el.addEventListener("change", () => { setMsg("scriptMsg", ""); });
    });
  }

  function bindEvents() {
    $("envSel").addEventListener("change", () => {
      state.envId = $("envSel").value;
      const _env = state.envs.find((e) => String(e.id) === state.envId);
      state.envName = (_env && (_env.name || _env.id)) || state.envId;
      try { localStorage.setItem("df_env_id", state.envId); } catch (e) {}
      state.agents = null;
      state.agentSeq++;
      state.agentJobSeq++;
      state.jobDone = null;
      resetAgentResults();
      resetAgentPlan();
      resetAgentSelection();
      state.agentFilters = readAgentFilters();
      AGENT_IMAGE_IDS.forEach((id) => {
        const sel = $(id);
        if (sel) delete sel.dataset.agentImageInit;
      });
      if (agentHasDom()) renderAgentPlan();
      state.ck = null;
      state.ckSeq++;
      state.ckPartition = null;
      state.ckPartitionSeq++;
      state.ckDb = "";
      state.ckSearch = "";
      state.capServer = null;
      state.capServerSeq++;
      state.capServerLoading = false;
      resetCapQueueFilters();
      state.capMysql = null;
      state.capMysqlSeq++;
      state.capMysqlLoading = false;
      state.capMysqlSearch = "";
      state.capMysqlDb = "";
      state.capMysqlSort = "total";
      state.capSort.mysqlTable = { key: "total", dir: "desc" };
      if ($("capMysqlSearch")) $("capMysqlSearch").value = "";
      resetSlowQueryStateForEnv();
      syncCapLinks();
      syncNpbLinks();
      if ($("ckTestResult")) { $("ckTestResult").hidden = true; $("ckTestResult").innerHTML = ""; }
      if ($("ckNodeEmpty")) clearCkResultPanes();
      setMsg("ckMsg", "");
      setCkRunMsg("");
      if ((isAgentJob(state.jobCurrent) || isInstallJob(state.jobCurrent)) &&
          String(state.jobCurrent.env || "") !== String(state.envId)) {
        state.jobCurrent = null;
        renderJob(null);
      }
      // 安装任务 / 日志 / 报告选中按环境隔离；节点组是全局的，保留当前节点组选择。
      // 控制器 / 采集器组 / 脚本内容 / 运行中任务由 loadInstall 按新环境刷新。
      if (PAGE_TOOL === "install") resetInstallForEnvChange();
      loadTab(state.tab);
      resumeRunningJob();
    });
    if (!PAGE_TOOL) {
      $("otTabs").addEventListener("keydown", (e) => {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        const tabs = [...document.querySelectorAll("#otTabs .ot-tab")];
        const i = tabs.findIndex((x) => x.classList.contains("active"));
        const n = (i + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        tabs[n].focus();
        selectTab(tabs[n].dataset.tab);
        e.preventDefault();
      });
      window.addEventListener("hashchange", () => {
        const h = (location.hash || "").replace(/^#/, "");
        if (h && h !== state.tab) selectTab(h);
      });
    }
    if (!PAGE_TOOL || PAGE_TOOL === "npb") {
      $("npbImportBtn").addEventListener("click", npbImport);
      $("npbFile").addEventListener("change", () => {
        const f = $("npbFile").files && $("npbFile").files[0];
        const ext = f ? npbFileExt(f.name) : "";
        if (f && (ext === ".xls" || ext === ".xlsm")) {
          setMsg("npbMsg", npbUnsupportedExcelMsg(), "err");
          return;
        }
        setMsg("npbMsg", f ? "已选择文件：" + f.name + "（" + fmtBytes(f.size) + "）" : "", "");
      });
    }
    if (!PAGE_TOOL || PAGE_TOOL === "cloud") {
      $("cloudCsvRunBtn").addEventListener("click", cloudCsvImport);
      $("cloudCsvText").addEventListener("input", updateCloudCsvPreview);
      $("cloudCsvFile").addEventListener("change", () => {
        const f = $("cloudCsvFile").files && $("cloudCsvFile").files[0];
        setMsg("cloudCsvMsg", f ? "已选择文件：" + f.name + "（" + fmtBytes(f.size) + "）" : "", "");
        updateCloudCsvPreview();
      });
    }
    if (!PAGE_TOOL || PAGE_TOOL === "agents") {
      const onAgentFilterChange = () => {
        state.agentFilters = readAgentFilters();
        state.agentSearch = state.agentFilters.q;
        state.agentPage = 1;
        loadAgentsPaged(false, { preview: false });
        scheduleAgentPreview(0, true);
      };
      ["agentScope", "agentArch", "agentStateScope"].forEach((id) => {
        $(id).addEventListener("change", () => {
          syncAgentImageGroups();
          onAgentFilterChange();
        });
      });
      ["agentImageX86", "agentImageArm", "agentImageK8sX86", "agentImageK8sArm"].forEach((id) => {
        $(id).addEventListener("change", () => {
          state.agentFilters = readAgentFilters();
          renderAgentTable();
          scheduleAgentPreview(0, true);
        });
      });
      $("agentDry").addEventListener("change", renderAgentPlan);
      $("agentSearch").addEventListener("input", (e) => {
        state.agentSearch = e.target.value || "";
        state.agentFilters = readAgentFilters();
        state.agentPage = 1;
        if (state.agentSearchTimer) clearTimeout(state.agentSearchTimer);
        state.agentSearchTimer = setTimeout(() => {
          state.agentSearchTimer = null;
          state.agentFilters = readAgentFilters();
          state.agentPage = 1;
          loadAgentsPaged(false, { preview: false });
        }, 300);
        scheduleAgentPreview(300, true);
      });
      $("agentSelectAll").addEventListener("change", (e) => {
        if (e.target.checked) {
          // 勾选“全选当前筛选”切换为全选模式（all）：不逐个枚举 10k 名单。
          state.agentSelectMode = "all";
          state.agentSelected = new Map();
          state.agentExcluded = new Map();
        } else {
          // 取消全选：转为自定义选择并清空。
          state.agentSelectMode = "custom";
          state.agentSelected = new Map();
          state.agentExcluded = new Map();
        }
        scheduleAgentPreview(250, true);
      });
      $("agentSelectClear").addEventListener("click", () => {
        state.agentSelectMode = "custom";
        state.agentSelected = new Map();
        state.agentExcluded = new Map();
        scheduleAgentPreview(250, true);
      });
      $("agentSelectDefault").addEventListener("click", () => {
        state.agentSelectMode = "all";
        state.agentSelected = new Map();
        state.agentExcluded = new Map();
        scheduleAgentPreview(250, true);
      });
      $("agentTable").addEventListener("change", (e) => {
        const cb = e.target.closest("input[data-agent-key]");
        if (!cb) return;
        const key = cb.dataset.agentKey;
        const pick = { id: cb.dataset.agentId || "", name: cb.dataset.agentName || "" };
        if (state.agentSelectMode === "all") {
          state.agentSelected = new Map();
          state.agentExcluded = new Map();
          if (!cb.checked) {
            state.agentSelectMode = "exclude";
            state.agentExcluded.set(key, pick);
          }
        } else if (state.agentSelectMode === "exclude") {
          if (cb.checked) {
            state.agentExcluded.delete(key);
            if (!state.agentExcluded.size) state.agentSelectMode = "all";
          } else {
            state.agentExcluded.set(key, pick);
          }
        } else {
          if (cb.checked) state.agentSelected.set(key, pick);
          else state.agentSelected.delete(key);
        }
        scheduleAgentPreview(250, true);
      });
      $("agentPrevBtn").addEventListener("click", () => {
        if (state.agentLoading || state.agentPage <= 1) return;
        state.agentPage--;
        loadAgentsPaged(false, { preview: false });
      });
      $("agentNextBtn").addEventListener("click", () => {
        if (state.agentLoading || state.agentPage >= state.agentPages) return;
        state.agentPage++;
        loadAgentsPaged(false, { preview: false });
      });
      $("agentPageSize").addEventListener("change", (e) => {
        state.agentPageSize = Number(e.target.value) || 100;
        state.agentPage = 1;
        loadAgentsPaged(false, { preview: false });
      });
      const jumpAgentPage = () => {
        const input = $("agentPageJump");
        const raw = Number(input ? input.value : NaN);
        if (!isFinite(raw)) {
          setMsg("agentMsg", "请输入有效页码。", "warn");
          renderAgentPager();
          return;
        }
        const pages = Math.max(1, Number(state.agentPages || 1));
        const page = Math.min(Math.max(1, Math.round(raw)), pages);
        if (input) input.value = String(page);
        if (page === state.agentPage) return;
        state.agentPage = page;
        loadAgentsPaged(false, { preview: false });
      };
      $("agentPageGo").addEventListener("click", jumpAgentPage);
      $("agentPageJump").addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); jumpAgentPage(); }
      });
      $("agentUpgradeBtn").addEventListener("click", agentUpgrade);
    }
    if (PAGE_TOOL === "install") bindInstallEvents();
    if (!PAGE_TOOL || PAGE_TOOL === "storage") {
      bindCkEvents();
      bindCapEvents();
    }
    if (!PAGE_TOOL || PAGE_TOOL === "key") {
      document.querySelectorAll('input[name="keyCaMode"]').forEach((r) => r.addEventListener("change", syncKeyMode));
      $("keyDecryptBtn").addEventListener("click", decryptKey);
      $("keyClearBtn").addEventListener("click", clearKeyAll);
    }
    window.addEventListener("pagehide", () => {
      if (!PAGE_TOOL || PAGE_TOOL === "key") {
        try { clearKeyAll(); } catch (e) {}
      }
      if (PAGE_TOOL === "install") {
        try { clearInstallSecrets(); } catch (e) {}
      }
    });
    document.addEventListener("click", (e) => {
      const b = e.target.closest("[data-copy]");
      if (!b) return;
      const source = $(b.dataset.copy);
      if (!source) return;
      copyText(source.textContent || "").then(() => {
        const old = b.textContent;
        b.textContent = "已复制";
        setTimeout(() => { b.textContent = old; }, 1200);
      }).catch(() => notice("复制失败", "请手动选中文本复制。"));
    });
    $("otModalOk").addEventListener("click", () => modalClose(true));
    $("otModalCancel").addEventListener("click", () => modalClose(false));
    $("otModalX").addEventListener("click", () => modalClose(false));
    $("otModal").addEventListener("click", (e) => {
      if (e.target === $("otModal")) modalClose(false);
    });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      // 确认框（#otModal 在 DOM 中位于安装包弹窗之后）优先关闭。
      if ($("otModal") && !$("otModal").hidden) { modalClose(false); return; }
      if (PAGE_TOOL === "install" && state.installPkgModalOpen) closeInstallPkgModal();
    });
  }
  function initSearchSelects() {
    if (!window.dfMakeSearchSelect) return;
    [
      ["installGroup", "搜索采集器组…"],
    ].forEach((x) => {
      const sel = $(x[0]);
      if (sel && !sel.dataset.dfSearchSelect) window.dfMakeSearchSelect(sel, { placeholder: x[1] });
    });
  }
  async function init() {
    bindTabs();
    bindEvents();
    initUploads();
    initSearchSelects();
    try {
      await loadEnvs();
    } catch (e) {
      $("envSel").innerHTML = '<option value="">环境加载失败</option>';
      $("envSel").disabled = true;
    }
    try {
      const hash = (location.hash || "").replace(/^#/, "");
      selectTab(PAGE_TOOL || hash || "npb");
    } catch (e) {
      selectTab(PAGE_TOOL || "npb");
    }
    resumeRunningJob();
  }

  init();
})();
