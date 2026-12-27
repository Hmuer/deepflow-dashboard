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
    cloud: null, cloudSeq: 0,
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
    ck: null, ckSeq: 0, ckPartition: null, ckPartitionSeq: 0,
    ckDb: "", ckSearch: "", ckNodeColors: {}, ckNodeNames: {},
    installPkgs: null, installPkgSeq: 0, installPkgBusy: false, installPkgError: "",
    installUploading: false, installStarting: false, installPortTouched: false,
    installVersion: "", installTargets: [], installResults: {},
    installJob: null, installJobSeq: 0, installScript: "",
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
  function readFileText(file) {
    return new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => resolve(String(fr.result || ""));
      fr.onerror = () => reject(new Error("读取文件失败"));
      fr.readAsText(file, "utf-8");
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
    } else if (name === "storage") {
      // 旧聚合页的 #storage 入口跳到独立的 ClickHouse 容量分析页
      location.href = "/ops-storage.html";
      return;
    } else if (!TOOL_IDS.includes(name)) {
      name = "npb";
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
    else if (name === "cloud") loadCloudOptions();
    else if (name === "agents") loadAgentsTab();
    else if (name === "install") loadInstall();
    else if (name === "storage") loadCk();
    else if (name === "key") loadKeyInfo();
  }
  function syncNpbLinks() {
    const link = $("npbExportLink");
    if (!link) return;
    if (!state.envId) {
      link.href = "#";
      link.setAttribute("aria-disabled", "true");
    } else {
      link.href = "/api/ops-tools/npb/export?env=" + enc(state.envId);
      link.removeAttribute("aria-disabled");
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
  }
  function pageJobKinds() {
    if (!PAGE_TOOL) return null;
    const kinds = {
      npb: ["npb_import"],
      cloud: ["cloud_import"],
      agents: ["agent_upgrade"],
      install: ["agent_install"],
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
  function npbImport() {
    const btn = $("npbImportBtn");
    (async () => {
      const file = $("npbFile").files && $("npbFile").files[0];
      if (!file) {
        setMsg("npbMsg", "请选择 CSV 文件。", "err");
        return;
      }
      let text;
      try { text = await readFileText(file); }
      catch (e) { setMsg("npbMsg", e.message, "err"); return; }
      if (!String(text || "").trim()) {
        setMsg("npbMsg", "CSV 文件内容为空。", "err");
        return;
      }
      const dry = $("npbDry").checked;
      const ok = await confirmAction(
        dry ? "演练导入分发策略" : "导入分发策略",
        (dry ? "将只校验名称与资源引用，不创建策略。" : "将创建 CSV 文件中的分发策略；目标环境已有同名策略会跳过。") +
          "\n\n环境：" + (state.envName || state.envId) +
          "\n文件：" + file.name + "（" + fmtBytes(file.size) + "）",
        dry ? "开始演练" : "开始导入");
      if (!ok) return;
      btn.disabled = true;
      setMsg("npbMsg", "");
      try {
        const r = await postJSON("/api/ops-tools/npb/import", {
          env: state.envId, data: text, dry_run: dry, delay_seconds: 0.2,
        });
        state.jobDone = () => loadNpb();
        await trackJob(r.job);
      } catch (e) {
        setMsg("npbMsg", e.message, "err");
      } finally {
        btn.disabled = false;
      }
    })();
  }

  // ---------------- cloud resources ----------------
  function fillSelect(sel, items, valueKey, labelFn, autoFirst) {
    const prev = sel.value;
    sel.innerHTML = '<option value="">请选择</option>' + (items || []).map((it) => (
      '<option value="' + esc(it[valueKey]) + '">' + esc(labelFn(it)) + "</option>"
    )).join("");
    const found = (items || []).some((it) => String(it[valueKey]) === String(prev));
    if (found && prev) sel.value = prev;
    else if (autoFirst && items && items.length) sel.value = String(items[0][valueKey]);
    else sel.value = "";
  }
  function cloudRegionsFor(data, did) {
    return (data.regions || []).filter((r) => (
      !did || !r.domains || !r.domains.length || r.domains.map(String).includes(String(did))
    ));
  }
  function cloudAzsFor(data, did, rid) {
    return (data.azs || []).filter((a) => (
      (!rid || !a.region || String(a.region) === String(rid)) &&
      (!did || !a.domain || String(a.domain) === String(did))
    ));
  }
  function cloudEpcsFor(data, did, rid) {
    return (data.epcs || []).filter((e) => (
      (!did || !e.domain || String(e.domain) === String(did)) &&
      (!rid || !e.region || String(e.region) === String(rid))
    ));
  }
  function preferCloudDefaults() {
    const data = state.cloud;
    if (!data) return;
    const domains = (data.domains || []).filter((d) => d.enabled !== false);
    let fallback = null;
    for (const d of domains) {
      const regs = cloudRegionsFor(data, d.id);
      if (!regs.length) continue;
      const r = regs[0];
      const azs = cloudAzsFor(data, d.id, r.id);
      if (!azs.length) continue;
      const epcs = cloudEpcsFor(data, d.id, r.id);
      if (!epcs.length) continue;
      fallback = fallback || d.id;
      for (const e of epcs) {
        const subs = (data.subnets || []).filter((s) => String(s.epc_id) === String(e.id));
        if (subs.length) {
          $("cloudDomain").value = String(d.id);
          return;
        }
      }
    }
    if (fallback) $("cloudDomain").value = String(fallback);
  }
  function refreshCloudSelects() {
    const data = state.cloud;
    if (!data) return;
    const domainSel = $("cloudDomain");
    const regionSel = $("cloudRegion");
    const azSel = $("cloudAz");
    const epcSel = $("cloudEpc");
    const subnetSel = $("cloudSubnet");
    const domains = (data.domains || []).filter((d) => d.enabled !== false);
    fillSelect(domainSel, domains, "id", (d) => d.name, true);
    const did = domainSel.value;
    const regions = cloudRegionsFor(data, did);
    fillSelect(regionSel, regions, "id", (r) => r.name, true);
    const rid = regionSel.value;
    const azs = cloudAzsFor(data, did, rid);
    fillSelect(azSel, azs, "id", (a) => a.name, true);
    const epcs = cloudEpcsFor(data, did, rid);
    fillSelect(epcSel, epcs, "id", (e) => e.name + (e.subnet_count != null ? "（" + e.subnet_count + " 子网）" : ""), true);
    const eid = epcSel.value;
    const subnets = (data.subnets || []).filter((s) => !eid || String(s.epc_id) === String(eid));
    fillSelect(subnetSel, subnets, "id", (s) => s.name + (s.cidr ? " · " + s.cidr : ""), true);
    updateCloudPreview();
  }
  function parseCloudRows() {
    const lines = ($("cloudRows").value || "").split(/\r?\n/);
    const rows = [];
    const errors = [];
    lines.forEach((raw, i) => {
      const line = raw.trim();
      if (!line || line.startsWith("#")) return;
      const parts = line.split(/\s+/);
      if (parts.length < 3) { errors.push(i + 1); return; }
      rows.push({ name: parts[0], ip: parts[1], mac: parts[2].toLowerCase() });
    });
    return { rows, errors };
  }
  function updateCloudPreview() {
    if (!state.cloud) {
      $("cloudPreview").textContent = "云平台选项尚未加载";
      $("cloudRunBtn").disabled = true;
      return;
    }
    const p = parseCloudRows();
    const misses = ["cloudDomain", "cloudRegion", "cloudAz", "cloudEpc", "cloudSubnet"]
      .filter((id) => !$(id).value);
    if (p.errors.length) {
      $("cloudPreview").textContent = p.rows.length + " 条有效，" + p.errors.length +
        " 行格式错误（第 " + p.errors.slice(0, 8).join("、") + " 行；每行需要 名称 IP MAC）";
    } else if (!p.rows.length) {
      $("cloudPreview").textContent = "尚未解析输入";
    } else {
      $("cloudPreview").textContent = "已解析 " + p.rows.length + " 条" +
        (misses.length ? "；还需选择 " + misses.length + " 个选项" : "，可以开始录入");
    }
    $("cloudRunBtn").disabled = !!(p.errors.length || !p.rows.length || misses.length);
  }
  async function loadCloudOptions() {
    if (!state.envId) {
      $("cloudRunBtn").disabled = true;
      $("cloudPreview").textContent = "请先配置 DeepFlow 环境";
      return;
    }
    const seq = ++state.cloudSeq;
    setMsg("cloudMsg", "");
    $("cloudPreview").textContent = "正在读取云平台 / 区域 / 可用区 / VPC / 子网…";
    try {
      const d = await api("/api/ops-tools/cloud-options?env=" + enc(state.envId));
      if (seq !== state.cloudSeq) return;
      state.cloud = d;
      refreshCloudSelects();
      preferCloudDefaults();
      refreshCloudSelects();
      if (d.errors && d.errors.length) {
        setMsg("cloudMsg", "部分资源列表读取失败：" +
          d.errors.map((x) => x.resource + "=" + x.error).join("；"), "warn");
      }
    } catch (e) {
      if (seq !== state.cloudSeq) return;
      state.cloud = null;
      $("cloudPreview").textContent = "云平台选项读取失败";
      $("cloudRunBtn").disabled = true;
      setMsg("cloudMsg", e.message, "err");
    }
  }
  function cloudRun() {
    const btn = $("cloudRunBtn");
    (async () => {
      if (!state.cloud) { setMsg("cloudMsg", "云平台选项尚未加载", "err"); return; }
      const p = parseCloudRows();
      if (p.errors.length) { setMsg("cloudMsg", "有格式错误的行，请修正后再提交。", "err"); return; }
      if (!p.rows.length) { setMsg("cloudMsg", "请输入云主机 / IP 列表。", "err"); return; }
      const dsel = $("cloudDomain"), rsel = $("cloudRegion"), asel = $("cloudAz"),
        esel = $("cloudEpc"), ssel = $("cloudSubnet");
      if (!dsel.value || !rsel.value || !asel.value || !esel.value || !ssel.value) {
        setMsg("cloudMsg", "请完整选择云平台、区域、可用区、VPC 和子网。", "err");
        return;
      }
      const opts = state.cloud;
      const label = (arr, id) => {
        const it = (arr || []).find((x) => String(x.id) === String(id));
        return it ? it.name : String(id);
      };
      const dry = $("cloudDry").checked;
      const reuse = $("cloudReuse").checked;
      const bodyText = "云平台：" + label(opts.domains, dsel.value) +
        "\n区域：" + label(opts.regions, rsel.value) +
        "\n可用区：" + label(opts.azs, asel.value) +
        "\nVPC / EPC：" + label(opts.epcs, esel.value) +
        "\n子网：" + label(opts.subnets, ssel.value) +
        "\n条数：" + p.rows.length +
        "\n已存在云主机：" + (reuse ? "复用" : "跳过") +
        "\n模式：" + (dry ? "仅演练（不创建）" : "实际创建云主机与网口");
      const ok = await confirmAction(dry ? "演练云资源录入" : "确认录入云资源", bodyText,
        dry ? "开始演练" : "开始录入");
      if (!ok) return;
      btn.disabled = true;
      setMsg("cloudMsg", "");
      try {
        const r = await postJSON("/api/ops-tools/cloud/import", {
          env: state.envId, domain_id: dsel.value, region_id: rsel.value,
          az_id: asel.value, epc_id: esel.value, subnet_id: ssel.value,
          ifname: $("cloudIfname").value || "eth0",
          reuse_existing_vm: reuse, dry_run: dry, delay_seconds: 0.2,
          rows: p.rows,
        });
        state.jobDone = () => loadCloudOptions();
        await trackJob(r.job);
      } catch (e) {
        setMsg("cloudMsg", e.message, "err");
      } finally {
        btn.disabled = false;
        updateCloudPreview();
      }
    })();
  }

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
        state.jobDone = () => loadCloudOptions();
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
  const INSTALL_VERSION_RE = /^[A-Za-z0-9][A-Za-z0-9._+-]{0,31}$/;
  const INSTALL_USER_RE = /^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$/;
  const INSTALL_HOST_RE = /^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/;
  const INSTALL_PORT_DEFAULT = 30035;
  const INSTALL_MAX_TARGETS_DEFAULT = 200;

  function installLimits() {
    return (state.installPkgs && state.installPkgs.limits) || {};
  }
  function installJobRunning() {
    return !!(state.installJob && state.installJob.status === "running");
  }
  // 与后端 result.object 口径一致：host:port，并在 key 中统一去掉 IPv6 方括号。
  function installTargetKey(host, port) {
    const h = String(host == null ? "" : host).trim().replace(/^\[|\]$/g, "");
    const p = Number(port);
    return h + ":" + (isFinite(p) ? p : 0);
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
  function installVersionMajor(v) {
    const m = String(v == null ? "" : v).match(/(\d+)/);
    return m ? Number(m[1]) : null;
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

  async function loadInstall() {
    renderInstallTargets();
    updateInstallHints();
    updateInstallButtons();
    await loadInstallPackages();
    if (!state.envId) {
      setMsg("installMsg", "请先配置 DeepFlow 环境", "warn");
      updateInstallButtons();
      return;
    }
    try {
      await loadAgentsData();
      renderInstallControls();
    } catch (e) {
      setMsg("installMsg", e.message, "err");
    }
    await refreshInstallJob();
    updateInstallHints();
    updateInstallButtons();
  }

  async function loadInstallPackages() {
    const seq = ++state.installPkgSeq;
    try {
      const d = await api("/api/ops-tools/agent-packages");
      if (seq !== state.installPkgSeq) return;
      state.installPkgs = d;
      state.installPkgError = "";
      applyInstallLimits();
      renderInstallPackages();
      renderInstallVersions();
      updateInstallHints();
      updateInstallButtons();
    } catch (e) {
      if (seq !== state.installPkgSeq) return;
      state.installPkgError = (e && e.message) || "未知错误";
      setMsg("installPkgMsg", e.message, "err");
      updateInstallHints();
      updateInstallButtons();
    }
  }

  function renderInstallPackages() {
    const d = state.installPkgs;
    const pkgs = (d && d.packages) || [];
    const s = (d && d.summary) || {};
    const lim = installLimits();
    const total = Number(s.total_bytes != null
      ? s.total_bytes
      : pkgs.reduce((a, p) => a + Number(p.size || 0), 0));
    const cap = Number(lim.total_max_bytes || 2 * 1024 * 1024 * 1024);
    const versionCount = Number(s.versions != null ? s.versions : ((d && d.versions) || []).length);
    const pkgCount = Number(s.packages != null ? s.packages : pkgs.length);
    $("installPkgSummary").textContent = "已上传 " + versionCount + " 个版本 / " +
      pkgCount + " 个安装包 · 占用 " + fmtBytes(total) + " / " + fmtBytes(cap);
    const body = $("installPkgTable").querySelector("tbody");
    if (!pkgs.length) {
      body.innerHTML = '<tr><td colspan="8" class="ot-empty install-pkg-empty">还没有安装包，请先上传</td></tr>';
      return;
    }
    const busy = state.installUploading || state.installPkgBusy;
    body.innerHTML = pkgs.map((p) => {
      const fname = p.filename || p.source || p.name || "";
      const rev = p.rev != null && p.rev !== "" ? "rev " + esc(p.rev) : "rev —";
      const pkgVer = p.pkg_version ? String(p.pkg_version) : "—";
      const sha = String(p.sha256 || "");
      const uploader = p.uploaded_by ? "上传人：" + p.uploaded_by : "";
      return "<tr>" +
        '<td class="install-pkg-ver" title="' + esc(fname) + '">' + esc(p.version || "—") +
          (fname ? '<div class="install-pkg-sub">' + esc(fname) + "</div>" : "") + "</td>" +
        "<td>" + esc(p.arch || "—") + "</td>" +
        "<td>" + esc(p.format || "—") + "</td>" +
        "<td>" + esc(pkgVer) + '<div class="install-pkg-sub">' + rev + "</div></td>" +
        '<td class="num">' + esc(fmtBytes(p.size)) + "</td>" +
        '<td class="install-pkg-sha">' + (sha
          ? '<code title="' + esc(sha) + '">' + esc(sha.slice(0, 12)) + "</code>"
          : "—") + "</td>" +
        '<td title="' + esc(uploader) + '">' + esc(fmtTime(p.uploaded_at)) + "</td>" +
        '<td class="install-pkg-op"><button type="button" class="ot-btn small danger" data-pkg-delete="' +
          esc(p.id) + '"' + (busy ? " disabled" : "") + ">删除</button></td>" +
        "</tr>";
    }).join("");
  }

  function installFormatList(formats) {
    const rank = (f) => (f === "rpm" ? 0 : (f === "deb" ? 1 : 2));
    return (formats || []).slice().sort((a, b) => rank(a) - rank(b) || String(a).localeCompare(String(b)));
  }
  function installVersionLabel(v) {
    const arches = (v && v.arches) || {};
    const known = (installLimits().arches && installLimits().arches.length)
      ? installLimits().arches : ["x86_64", "aarch64"];
    const order = [];
    known.forEach((a) => { if (arches[a]) order.push(a); });
    Object.keys(arches).forEach((a) => { if (order.indexOf(a) < 0) order.push(a); });
    if (!order.length) return "";
    return order.map((a) => a + ": " + (installFormatList(arches[a]).join(", ") || "—")).join(" · ");
  }
  function renderInstallVersions() {
    const sel = $("installVersion");
    const versions = (state.installPkgs && state.installPkgs.versions) || [];
    const prev = state.installVersion || sel.value;
    if (!versions.length) {
      sel.innerHTML = '<option value="">请先上传安装包</option>';
      sel.disabled = true;
      state.installVersion = "";
      updateInstallHints();
      updateInstallButtons();
      return;
    }
    sel.disabled = false;
    sel.innerHTML = versions.map((v) => (
      '<option value="' + esc(v.version) + '">' +
      esc((v.version || "") + " · " + installVersionLabel(v)) + "</option>"
    )).join("");
    let pick = "";
    if (prev && versions.some((v) => String(v.version) === String(prev))) pick = String(prev);
    else pick = String(versions[0].version || "");
    sel.value = pick;
    state.installVersion = pick;
    updateInstallHints();
    updateInstallButtons();
  }
  function selectedInstallVersionInfo() {
    const ver = state.installVersion || ($("installVersion") ? $("installVersion").value : "") || "";
    const versions = (state.installPkgs && state.installPkgs.versions) || [];
    return { ver, info: versions.find((v) => String(v.version) === String(ver)) || null };
  }
  function updateInstallCoverageHint() {
    const versions = (state.installPkgs && state.installPkgs.versions) || [];
    if (!state.installPkgs) { setMsg("installCoverageHint", ""); return; }
    if (!versions.length) {
      setMsg("installCoverageHint", "还没有安装包：请先在下方「安装包管理」上传；安装时会按目标节点架构自动选择对应的 rpm / deb 安装包。", "warn");
      return;
    }
    const cur = selectedInstallVersionInfo();
    if (!cur.ver || !cur.info) {
      setMsg("installCoverageHint", "请选择一个安装包版本。", "warn");
      return;
    }
    const lim = installLimits();
    const arches = (lim.arches && lim.arches.length) ? lim.arches : ["x86_64", "aarch64"];
    const have = cur.info.arches || {};
    const missing = arches.filter((a) => !((have[a] || []).length));
    if (missing.length) {
      setMsg("installCoverageHint",
        "所选版本 " + cur.ver + " 缺少 " + missing.join(" / ") +
        " 安装包；这些架构的目标节点在检测 / 安装时会失败并提示缺少安装包，请先上传对应架构的安装包（安装包仅支持 rpm / deb 组合）。",
        "warn");
      return;
    }
    const haveTxt = arches.map((a) => a + "（" + installFormatList(have[a]).join(", ") + "）").join("、");
    setMsg("installCoverageHint",
      "所选版本 " + cur.ver + " 已覆盖 " + haveTxt +
      "；安装包仅支持 rpm / deb 组合，目标节点需为 systemd 非容器主机。", "");
  }
  function updateInstallEnvHint() {
    const env = state.envs.find((e) => String(e.id) === String(state.envId)) || null;
    if (!state.envId || !env) {
      setMsg("installEnvHint", "请先配置 DeepFlow 环境，再检测 / 安装采集器；安装包管理仍可使用。", "warn");
      return;
    }
    const envVer = String(env.version || "");
    const envName = env.name || env.id || state.envId;
    const cur = selectedInstallVersionInfo();
    if (!cur.ver) {
      setMsg("installEnvHint", "当前环境 " + envName + " 配置的 DeepFlow 版本：" +
        (envVer || "未知") + "；请先上传并选择安装包版本。", "");
      return;
    }
    const sm = installVersionMajor(cur.ver);
    const em = installVersionMajor(envVer);
    if (sm != null && em != null && sm > em) {
      setMsg("installEnvHint", "所选采集器版本 " + cur.ver + " 高于环境配置的 DeepFlow 版本 " +
        envVer + "；采集器版本不得高于 Server 版本，否则可能注册失败。", "warn");
    } else {
      setMsg("installEnvHint", "当前环境 " + envName + " 配置的 DeepFlow 版本：" +
        (envVer || "未知") + "；所选采集器版本 " + cur.ver + " 不高于 Server 版本。", "");
    }
  }
  function updateInstallCapHint() {
    const caps = state.installPkgs && state.installPkgs.capabilities;
    if (!caps) {
      if (state.installPkgError) {
        setMsg("installCapHint", "读取安装包 / 平台 SSH 能力失败：" + state.installPkgError + "；请刷新页面重试。", "err");
      } else {
        setMsg("installCapHint", "正在检测平台 SSH 能力…（不影响安装包上传 / 管理）", "");
      }
      return;
    }
    if (caps.ready) {
      const sshTxt = caps.ssh
        ? "SSH 客户端 " + caps.ssh + (caps.ssh_version ? "（OpenSSH " + caps.ssh_version + "）" : "")
        : "SSH 客户端";
      setMsg("installCapHint", "远程安装能力可用：" + sshTxt + " · 平台 " + (caps.platform || "—") +
        "；检测 / 安装需平台能 SSH 到目标主机，目标主机需能访问所填控制器地址与端口。", "ok");
    } else {
      setMsg("installCapHint", "当前无法远程安装：" + (caps.reason || "运行环境不支持 SSH 密码登录") +
        "；仍可使用下方「生成手动安装脚本」在目标主机手动执行。", "err");
    }
  }
  function updateInstallHints() {
    updateInstallCoverageHint();
    updateInstallEnvHint();
    updateInstallCapHint();
  }
  function updateInstallButtons() {
    const noEnv = !state.envId;
    const running = installJobRunning();
    const starting = !!state.installStarting;
    const uploading = !!state.installUploading;
    const pkgBusy = !!state.installPkgBusy;
    const busy = uploading || pkgBusy;
    const caps = state.installPkgs && state.installPkgs.capabilities;
    const capsReady = !!(caps && caps.ready);
    const hasVersion = !!((($("installVersion") || {}).value) || state.installVersion);
    const lock = noEnv || running || starting || !capsReady || !hasVersion;

    const checkBtn = $("installCheckBtn");
    if (checkBtn) {
      checkBtn.disabled = lock;
      checkBtn.textContent = running && state.installJob && state.installJob.dry_run ? "检测中…" : "检测目标节点";
    }
    const runBtn = $("installRunBtn");
    if (runBtn) {
      runBtn.disabled = lock;
      runBtn.textContent = running && state.installJob && !state.installJob.dry_run ? "安装中…" : "开始安装";
    }
    const genBtn = $("installGenBtn");
    if (genBtn) genBtn.disabled = noEnv || running || starting;

    const pkgUpload = $("installPkgUpload");
    if (pkgUpload) {
      pkgUpload.disabled = busy;
      pkgUpload.textContent = uploading ? "上传中…" : "上传安装包";
    }
    const pkgFile = $("installPkgFile");
    if (pkgFile) pkgFile.disabled = busy;
    const pkgVer = $("installPkgVersion");
    if (pkgVer) pkgVer.disabled = busy;
    const pkgTable = $("installPkgTable");
    if (pkgTable) {
      pkgTable.querySelectorAll("[data-pkg-delete]").forEach((b) => { b.disabled = busy; });
    }

    const targets = state.installTargets || [];
    const hasTargets = targets.length > 0;
    const addBtn = $("installTargetAdd");
    if (addBtn) addBtn.disabled = running || starting;
    const applyBtn = $("installApplyDefaults");
    if (applyBtn) applyBtn.disabled = running || starting || !hasTargets;
    const pwBtn = $("installClearPasswords");
    if (pwBtn) pwBtn.disabled = running || starting;
    const clearBtn = $("installClearTargets");
    if (clearBtn) clearBtn.disabled = running || starting || !hasTargets;
    const tbody = $("installTargetTable") ? $("installTargetTable").querySelector("tbody") : null;
    if (tbody) {
      tbody.querySelectorAll("input").forEach((el) => { el.disabled = running || starting; });
      tbody.querySelectorAll("[data-target-remove]").forEach((el) => { el.disabled = running || starting; });
    }
    const countEl = $("installTargetCount");
    if (countEl) {
      const maxT = Number(installLimits().max_targets || INSTALL_MAX_TARGETS_DEFAULT);
      countEl.textContent = hasTargets
        ? "已添加 " + targets.length + " / " + maxT + " 个节点"
        : "尚未添加节点（最多 " + maxT + " 个）";
    }
  }

  function installResultCell(key) {
    const r = state.installResults && state.installResults[key];
    if (!r) return '<span class="install-result-none">—</span>';
    const st = r.status === "ok" ? "ok" : (r.status === "skip" ? "skip" : "fail");
    const stTxt = st === "ok" ? "成功" : (st === "skip" ? "跳过" : "失败");
    const cls = st === "ok" ? "ot-up" : (st === "skip" ? "ot-unknown" : "ot-down");
    return '<div class="install-result-head"><span class="ot-badge ' + cls + '"><i class="ot-dot"></i>' +
      stTxt + "</span>" +
      (r.action ? '<span class="install-result-action">' + esc(r.action) + "</span>" : "") + "</div>" +
      (r.message ? '<div class="install-result-msg">' + esc(r.message) + "</div>" : "");
  }
  function installTargetRowHtml(t, idx, running) {
    const key = installTargetKey(t.host, t.port);
    const r = state.installResults && state.installResults[key];
    const bad = !!(r && r.status !== "ok" && r.status !== "skip");
    const dis = running ? " disabled" : "";
    return "<tr" + (bad ? ' class="is-bad"' : "") + ' data-target-row="' + idx + '">' +
      '<td class="install-col-host"><input type="text" data-idx="' + idx + '" data-field="host" value="' +
        esc(t.host == null ? "" : t.host) + '" placeholder="10.0.0.1" autocomplete="off" spellcheck="false"' + dis + "></td>" +
      '<td class="install-col-port"><input type="number" data-idx="' + idx + '" data-field="port" min="1" max="65535" value="' +
        esc(t.port == null ? "" : t.port) + '"' + dis + "></td>" +
      '<td class="install-col-user"><input type="text" data-idx="' + idx + '" data-field="user" value="' +
        esc(t.user == null ? "" : t.user) + '" placeholder="root" autocomplete="off" spellcheck="false"' + dis + "></td>" +
      '<td class="install-col-pass"><input type="password" data-idx="' + idx + '" data-field="password" value="' +
        esc(t.password == null ? "" : t.password) + '" autocomplete="new-password"' + dis + "></td>" +
      '<td class="install-col-sudo"><input type="password" data-idx="' + idx + '" data-field="sudo_password" value="' +
        esc(t.sudo_password == null ? "" : t.sudo_password) + '" placeholder="未配置 NOPASSWD 时填写" autocomplete="new-password"' + dis + "></td>" +
      '<td class="install-col-result" data-result-for="' + esc(key) + '">' + installResultCell(key) + "</td>" +
      '<td class="install-col-op"><button type="button" class="ot-btn small danger" data-target-remove="' + idx + '"' + dis + ">移除</button></td>" +
      "</tr>";
  }
  function renderInstallTargets() {
    const table = $("installTargetTable");
    if (!table) return;
    const wrap = table.closest(".ot-table-wrap");
    const sc = wrap ? wrap.scrollTop : 0;
    const body = table.querySelector("tbody");
    const targets = state.installTargets || [];
    const running = installJobRunning() || !!state.installStarting;
    body.innerHTML = targets.length
      ? targets.map((t, i) => installTargetRowHtml(t, i, running)).join("")
      : '<tr><td colspan="7" class="ot-empty install-pkg-empty">还没有目标节点：在上方按每行一个填写后点击「解析并添加节点」。</td></tr>';
    if (wrap) wrap.scrollTop = sc;
    updateInstallButtons();
  }
  function updateInstallTargetRowResult(idx, empty) {
    const t = state.installTargets[idx];
    const table = $("installTargetTable");
    if (!t || !table) return;
    const tr = table.querySelector('tr[data-target-row="' + idx + '"]');
    if (!tr) return;
    const key = installTargetKey(t.host, t.port);
    const cell = tr.querySelector(".install-col-result");
    if (cell) {
      cell.innerHTML = empty ? '<span class="install-result-none">—</span>' : installResultCell(key);
      cell.dataset.resultFor = key;
    }
    if (empty) {
      tr.classList.remove("is-bad");
      return;
    }
    const r = state.installResults && state.installResults[key];
    tr.classList.toggle("is-bad", !!(r && r.status !== "ok" && r.status !== "skip"));
  }

  function parseInstallTargetLines(text, defs) {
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
  function readInstallDefaults() {
    const portNum = Number($("installTargetPort").value || 22);
    return {
      port: Number.isInteger(portNum) && portNum >= 1 && portNum <= 65535 ? portNum : NaN,
      user: ($("installTargetUser").value || "").trim() || "root",
      password: $("installTargetPassword").value || "",
      sudo: $("installTargetSudo").value || "",
    };
  }
  function addInstallTargets() {
    if (installJobRunning() || state.installStarting) {
      setMsg("installTargetMsg", "检测 / 安装任务执行中，暂时不能修改目标节点。", "warn");
      return;
    }
    const text = $("installTargetText").value || "";
    if (!text.trim()) {
      setMsg("installTargetMsg", "请输入目标节点，每行一个（如 10.0.0.11、10.0.0.12:2222、root@10.0.0.13）。", "err");
      return;
    }
    const defs = readInstallDefaults();
    if (!isFinite(defs.port)) {
      setMsg("installTargetMsg", "默认 SSH 端口无效，请填写 1-65535 之间的数字。", "err");
      return;
    }
    if (!INSTALL_USER_RE.test(defs.user)) {
      setMsg("installTargetMsg", "默认用户名格式无效：请填写 1-64 位字母 / 数字 / . _ -（如 root）。", "err");
      return;
    }
    const maxT = Number(installLimits().max_targets || INSTALL_MAX_TARGETS_DEFAULT);
    const existing = new Set(state.installTargets.map((t) => installTargetKey(t.host, t.port).toLowerCase()));
    const parsed = parseInstallTargetLines(text, defs);
    let added = 0, dup = 0, over = 0;
    const dups = [];
    parsed.rows.forEach((row) => {
      const k = installTargetKey(row.host, row.port).toLowerCase();
      if (existing.has(k)) {
        dup++;
        if (dups.length < 5) dups.push(row.host + ":" + row.port);
        return;
      }
      if (state.installTargets.length >= maxT) { over++; return; }
      existing.add(k);
      state.installTargets.push({
        host: row.host, port: row.port, user: row.user,
        password: defs.password, sudo_password: defs.sudo,
      });
      added++;
    });
    const missingPw = state.installTargets.filter((t) => !t.password).length;
    const parts = [];
    if (added) parts.push("已添加 " + added + " 个节点");
    if (dup) parts.push("跳过 " + dup + " 个重复主机端口" + (dups.length
      ? "（" + dups.join("、") + (dup > dups.length ? " 等" : "") + "）" : ""));
    if (over) parts.push("超过上限 " + maxT + " 个，已忽略 " + over + " 个");
    if (parsed.errors.length) {
      parts.push(parsed.errors.slice(0, 5).join("；") +
        (parsed.errors.length > 5 ? "；…共 " + parsed.errors.length + " 行格式错误" : ""));
    }
    if (missingPw) parts.push("当前有 " + missingPw + " 个节点缺少登录密码，请填写默认密码后应用或逐行填写");
    const hasWarn = !!(parsed.errors.length || dup || over || missingPw);
    if (added) {
      if (!parsed.errors.length) $("installTargetText").value = "";
      renderInstallTargets();
      setMsg("installTargetMsg", parts.join("；") + "。", hasWarn ? "warn" : "ok");
    } else {
      renderInstallTargets();
      setMsg("installTargetMsg", (parts.length ? parts.join("；") : "没有解析到有效节点") + "。", "err");
    }
  }
  function applyInstallDefaults() {
    if (installJobRunning() || state.installStarting) {
      setMsg("installTargetMsg", "检测 / 安装任务执行中，暂时不能修改目标节点。", "warn");
      return;
    }
    if (!state.installTargets.length) {
      setMsg("installTargetMsg", "还没有目标节点可应用默认凭据。", "err");
      return;
    }
    const defs = readInstallDefaults();
    if (!isFinite(defs.port)) {
      setMsg("installTargetMsg", "默认 SSH 端口无效，请填写 1-65535 之间的数字。", "err");
      return;
    }
    if (!INSTALL_USER_RE.test(defs.user)) {
      setMsg("installTargetMsg", "默认用户名格式无效：请填写 1-64 位字母 / 数字 / . _ -（如 root）。", "err");
      return;
    }
    if (!defs.password) {
      setMsg("installTargetMsg", "默认登录密码为空：请先填写默认登录密码，再应用到全部节点。", "err");
      return;
    }
    state.installTargets.forEach((t) => {
      t.user = defs.user;
      t.password = defs.password;
      t.sudo_password = defs.sudo;
    });
    state.installResults = {};
    renderInstallTargets();
    setMsg("installTargetMsg", "已将默认用户名 / 密码 / sudo 密码应用到全部 " + state.installTargets.length +
      " 个节点（未修改端口；默认 sudo 密码为空时各行 sudo 密码同步为空；旧检测 / 安装结果已清空，请重新检测）。", "ok");
  }
  function clearInstallSecrets() {
    (state.installTargets || []).forEach((t) => {
      t.password = "";
      t.sudo_password = "";
    });
    const p = $("installTargetPassword");
    const s = $("installTargetSudo");
    if (p) p.value = "";
    if (s) s.value = "";
  }
  function clearInstallPasswords() {
    if (installJobRunning() || state.installStarting) {
      setMsg("installTargetMsg", "检测 / 安装任务执行中，暂时不能修改目标节点。", "warn");
      return;
    }
    const n = state.installTargets.length;
    clearInstallSecrets();
    state.installResults = {};
    renderInstallTargets();
    setMsg("installTargetMsg", n
      ? "已清空所有节点与默认凭据中的密码（仅当前页面内存；旧检测 / 安装结果已清空，请重新检测）。"
      : "已清空默认凭据中的密码（当前没有目标节点）。", "ok");
  }
  function clearInstallTargets() {
    if (installJobRunning() || state.installStarting) {
      setMsg("installTargetMsg", "检测 / 安装任务执行中，暂时不能修改目标节点。", "warn");
      return;
    }
    if (!state.installTargets.length) {
      setMsg("installTargetMsg", "当前没有目标节点。", "");
      return;
    }
    const n = state.installTargets.length;
    state.installTargets = [];
    state.installResults = {};
    renderInstallTargets();
    setMsg("installTargetMsg", "已清空 " + n + " 个目标节点及其结果。", "ok");
  }

  function validateInstallPkg(file, version) {
    const lim = installLimits();
    const maxBytes = Number(lim.max_bytes || 200 * 1024 * 1024);
    const totalMax = Number(lim.total_max_bytes || 2 * 1024 * 1024 * 1024);
    if (!file) return "请选择要上传的安装包文件（.rpm / .deb / 官方 deepflow-agent-rpm.zip / deepflow-agent-deb.zip）。";
    const low = String(file.name || "").toLowerCase();
    if (!/\.(rpm|deb|zip)$/.test(low)) {
      if (/\.(tar\.gz|tgz|tar)$/.test(low)) {
        return "暂不支持二进制 tar.gz / tar 安装包；请上传官方 rpm / deb 文件，或包含它们的 deepflow-agent-rpm.zip / deepflow-agent-deb.zip。";
      }
      return "仅支持 .rpm / .deb 安装包，或官方 deepflow-agent-rpm.zip / deepflow-agent-deb.zip；不支持该文件类型。";
    }
    if (file.size <= 0) return "安装包文件为空，请重新选择。";
    if (file.size > maxBytes) {
      return "安装包 " + fmtBytes(file.size) + " 超过单包上限 " + fmtBytes(maxBytes) + "，请压缩后重试。";
    }
    if (!INSTALL_VERSION_RE.test(version)) {
      return "版本标签无效：请填写 1-32 位字母 / 数字 / . _ + -，例如 v7.0。";
    }
    const used = Number((state.installPkgs && state.installPkgs.summary && state.installPkgs.summary.total_bytes) || 0);
    if (used + file.size > totalMax) {
      return "安装包存储空间不足：总上限 " + fmtBytes(totalMax) + "，当前已用约 " + fmtBytes(used) + "；请先删除旧安装包。";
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
  function uploadInstallPkgXhr(file, version, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      let lastLoaded = 0;
      const url = "/api/ops-tools/agent-packages/upload?version=" + enc(version) +
        "&filename=" + enc(file.name);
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
          fmtBytes(lastLoaded) + " / " + fmtBytes(file.size) + "）；大文件请检查网络、反向代理超时或上传大小限制后重试。"));
      };
      xhr.onabort = () => reject(new Error("上传已取消（已发送 " + fmtBytes(lastLoaded) + " / " + fmtBytes(file.size) + "）。"));
      xhr.ontimeout = () => reject(new Error("上传超时（已发送 " + fmtBytes(lastLoaded) + " / " + fmtBytes(file.size) + "），请检查网络后重试。"));
      xhr.send(file);
    });
  }
  async function uploadInstallPackage() {
    if (state.installUploading || state.installPkgBusy) return;
    const fileInput = $("installPkgFile");
    const versionInput = $("installPkgVersion");
    const file = fileInput.files && fileInput.files[0];
    const version = (versionInput.value || "").trim();
    setMsg("installPkgMsg", "");
    const err = validateInstallPkg(file, version);
    if (err) {
      setMsg("installPkgMsg", err, "err");
      if (!file) fileInput.focus();
      else versionInput.focus();
      return;
    }
    state.installUploading = true;
    updateInstallButtons();
    setInstallUploadProgress(0, 0, file.size);
    try {
      const r = await uploadInstallPkgXhr(file, version, (pct, loaded, total, processing) => {
        if (processing) setInstallUploadProgress(100, file.size, file.size, "上传完成，正在解析安装包… 100%");
        else setInstallUploadProgress(pct, loaded, total);
      });
      if (!r || r.ok === false) {
        throw new Error((r && (r.error || r.message)) || "上传失败：服务端返回了无法识别的结果。");
      }
      state.installPkgs = r;
      applyInstallLimits();
      fileInput.value = "";
      renderInstallPackages();
      renderInstallVersions();
      updateInstallHints();
      updateInstallButtons();
      const pkg = r.package || {};
      setMsg("installPkgMsg", "安装包已上传：版本 " + (pkg.version || version) +
        " · " + (pkg.arch || "?") + " / " + (pkg.format || "?") +
        (pkg.rev != null ? " · rev " + pkg.rev : "") + " · " + fmtBytes(pkg.size || file.size) + "。", "ok");
    } catch (e) {
      setMsg("installPkgMsg", "上传失败：" + (e && e.message ? e.message : "未知错误"), "err");
    } finally {
      state.installUploading = false;
      hideInstallUploadProgress();
      updateInstallButtons();
    }
  }
  async function deleteInstallPackage(id, btn) {
    if (state.installPkgBusy || state.installUploading) return;
    const pkgs = (state.installPkgs && state.installPkgs.packages) || [];
    const pkg = pkgs.find((p) => String(p.id) === String(id));
    if (!pkg) {
      setMsg("installPkgMsg", "安装包不存在或列表已刷新，请重试。", "err");
      return;
    }
    const ok = await confirmAction("删除安装包",
      "将删除安装包：\n" +
      "版本：" + (pkg.version || "—") + "\n" +
      "架构 / 格式：" + (pkg.arch || "—") + " / " + (pkg.format || "—") + "\n" +
      "包内版本：" + (pkg.pkg_version || "—") + (pkg.rev != null ? "（rev " + pkg.rev + "）" : "") + "\n" +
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
      state.installPkgs = r;
      applyInstallLimits();
      renderInstallPackages();
      renderInstallVersions();
      updateInstallHints();
      updateInstallButtons();
      setMsg("installPkgMsg", "已删除安装包：版本 " + (pkg.version || "—") + " · " +
        (pkg.arch || "—") + " / " + (pkg.format || "—") + "。", "ok");
    } catch (e) {
      setMsg("installPkgMsg", (e && e.message) || "删除安装包失败。", "err");
      if (btn && btn.isConnected) btn.disabled = false;
    } finally {
      state.installPkgBusy = false;
      updateInstallButtons();
    }
  }

  function applyInstallJob(job) {
    if (!isInstallJob(job)) return;
    if (job.env != null && String(job.env) !== String(state.envId || "")) return;
    state.installJob = job;
    const map = {};
    (job.results || []).forEach((r) => {
      if (!r || r.object == null || r.object === "") return;
      map[String(r.object)] = r;
    });
    state.installResults = map;
    renderInstallTargets();
    updateInstallButtons();
  }
  async function refreshInstallJob() {
    if (!state.envId) return;
    const envId = state.envId;
    const seq = ++state.installJobSeq;
    try {
      const d = await api("/api/ops-tools/jobs?env=" + enc(envId) + "&limit=40&light=1");
      if (seq !== state.installJobSeq || envId !== state.envId) return;
      const jobs = d.jobs || [];
      const installJobs = jobs.filter((x) => isInstallJob(x));
      installJobs.sort((a, b) => Number(b.created_at || 0) - Number(a.created_at || 0));
      const job = installJobs[0] || null;
      if (!job) return;
      const otherRunning = jobs.some((x) => x.status === "running" && x.id !== job.id);
      if (job.status === "running") {
        const tracking = state.jobCurrent && state.jobCurrent.id === job.id && state.jobCurrent.status === "running";
        if (tracking || otherRunning) {
          applyInstallJob(job);
          return;
        }
        await trackJob(job);
        return;
      }
      // 已完成任务：有其他运行中任务时让运行中任务留在顶部任务卡；否则恢复最近一次安装任务结果。
      if (otherRunning) {
        applyInstallJob(job);
        return;
      }
      if (state.jobCurrent && state.jobCurrent.id !== job.id && state.jobCurrent.status !== "running") {
        // 保留当前已显示的其他类型任务卡，只回填结果；刷新后 jobCurrent 为空时会恢复安装任务卡。
        applyInstallJob(job);
        return;
      }
      state.jobCurrent = job;
      renderJob(job);
      applyInstallJob(job);
    } catch (e) {
      // 任务历史读取失败不影响安装包 / 目标节点操作
    }
  }

  function installControllersFromInput() {
    return ($("installControllers").value || "").split(/[\s,;，；]+/).filter(Boolean);
  }
  function collectInstallTargets() {
    const maxT = Number(installLimits().max_targets || INSTALL_MAX_TARGETS_DEFAULT);
    const targets = state.installTargets || [];
    if (!targets.length) return { error: "请至少添加一个目标节点（在「目标节点」区填写并解析）。" };
    if (targets.length > maxT) return { error: "目标节点最多 " + maxT + " 个，请分批执行。" };
    const out = [];
    const seen = new Set();
    for (let i = 0; i < targets.length; i++) {
      const t = targets[i] || {};
      const host = String(t.host == null ? "" : t.host).trim().replace(/^\[|\]$/g, "");
      const port = Number(t.port);
      const user = String(t.user == null ? "" : t.user).trim() || "root";
      const password = t.password == null ? "" : String(t.password);
      const sudoPw = t.sudo_password == null ? "" : String(t.sudo_password);
      const label = "第 " + (i + 1) + " 行目标节点";
      if (!host) return { error: label + "缺少 IP / 主机名。" };
      if (!installHostValid(host)) return { error: label + "主机格式无效：" + host + "。" };
      if (!Number.isInteger(port) || port < 1 || port > 65535) {
        return { error: label + " " + host + " 的 SSH 端口无效（需 1-65535）。" };
      }
      if (!INSTALL_USER_RE.test(user)) return { error: label + " " + host + " 的用户名格式无效。" };
      if (!password) return { error: label + " " + host + ":" + port + " 缺少登录密码；请填写密码后重试。" };
      if (password.length > 1024 || /\r|\n/.test(password)) {
        return { error: label + " " + host + ":" + port + " 的登录密码无效（过长或包含换行）。" };
      }
      if (sudoPw.length > 1024 || /\r|\n/.test(sudoPw)) {
        return { error: label + " " + host + ":" + port + " 的 sudo 密码无效（过长或包含换行）。" };
      }
      const key = (host + ":" + port).toLowerCase();
      if (seen.has(key)) {
        return { error: "目标节点重复：" + host + ":" + port + "（同一主机端口只需填写一次）。" };
      }
      seen.add(key);
      out.push({ host, port, user, password, sudo_password: sudoPw });
    }
    return { targets: out };
  }
  function installValidation() {
    if (!state.envId) return "请先配置 DeepFlow 环境，再检测 / 安装采集器。";
    const caps = state.installPkgs && state.installPkgs.capabilities;
    if (!caps) return "尚未读取到平台 SSH 能力信息，请刷新页面或检查安装包接口后重试。";
    if (!caps.ready) {
      return "当前无法远程安装：" + (caps.reason || "运行环境不支持 SSH 密码登录") +
        "；仍可使用「生成手动安装脚本」。";
    }
    const version = ($("installVersion").value || state.installVersion || "").trim();
    if (!version) return "请先上传安装包并选择安装包版本。";
    if (!INSTALL_VERSION_RE.test(version)) return "所选安装包版本标识无效。";
    const controllers = installControllersFromInput();
    if (!controllers.length) return "请填写至少一个控制器地址（IP / 域名）。";
    const port = installControllerPort();
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      return "控制器端口无效，请填写 1-65535 之间的数字。";
    }
    const collected = collectInstallTargets();
    if (collected.error) return collected.error;
    return "";
  }
  async function installSubmit(mode) {
    if (installJobRunning() || state.installStarting) {
      setMsg("installMsg", "已有采集器检测 / 安装任务在执行中，请等待完成后再发起。", "warn");
      return;
    }
    setMsg("installMsg", "");
    setMsg("installTargetMsg", "");
    const err = installValidation();
    if (err) {
      setMsg("installMsg", err, "err");
      if (/^(第 \d+ 行目标节点|请至少添加一个目标节点|目标节点重复|目标节点最多)/.test(err)) {
        setMsg("installTargetMsg", err, "err");
      }
      return;
    }
    const version = ($("installVersion").value || state.installVersion || "").trim();
    const controllers = installControllersFromInput();
    const port = installControllerPort();
    const group = $("installGroup").value || "";
    const groupOpt = $("installGroup").selectedOptions && $("installGroup").selectedOptions[0];
    const groupText = group ? ((groupOpt && groupOpt.textContent) || group) : "不指定（不自动入组）";
    const force = !!$("installForce").checked;
    const overwrite = !!$("installOverwrite").checked;
    const targets = collectInstallTargets().targets || [];
    if (mode === "run") {
      const targetLines = targets.slice(0, 10).map((t) => "  · " + t.user + "@" + t.host + ":" + t.port)
        .concat(targets.length > 10 ? ["  · …共 " + targets.length + " 个"] : []);
      const lines = [
        "环境：" + (state.envName || state.envId),
        "目标节点：" + targets.length + " 个",
      ].concat(targetLines).concat([
        "安装版本：" + version + "（按目标节点架构自动选择已上传的 rpm / deb 安装包；缺对应架构安装包的目标会逐条失败并提示）",
        "安装模式：" + (force ? "强制重装（已安装同版本也重新安装）" : "普通安装（已安装同版本且服务运行中则跳过）"),
        "配置文件：" + (overwrite ? "覆盖已有 /etc/deepflow-agent.yaml（原配置会先备份）" : "保留已有 /etc/deepflow-agent.yaml（不覆盖）"),
        "控制器：" + controllers.join(", ") + " · 端口 " + port,
        "采集器组：" + groupText,
        "提示：目标主机必须能访问所填控制器地址与端口；平台运行环境需能 SSH 到目标主机。",
        "密码只随本次请求发送；平台不持久化保存密码（SSH 认证时临时写入一次性 0600 askpass 文件，用后立即删除），不写入平台数据文件、任务记录或日志。",
        "将向 " + targets.length + " 个目标执行真实安装，请确认。",
      ]);
      const ok = await confirmAction("确认批量安装采集器", lines.join("\n"), "开始安装");
      if (!ok) return;
    }
    state.installStarting = true;
    updateInstallButtons();
    setMsg("installMsg", mode === "check" ? "正在启动检测任务…" : "正在启动安装任务…", "");
    const payload = {
      env: state.envId,
      group,
      controllers,
      controller_port: port,
      version,
      targets,
      force,
      overwrite_config: overwrite,
    };
    try {
      const r = await postJSON(mode === "check"
        ? "/api/ops-tools/agents/install/check"
        : "/api/ops-tools/agents/install/run", payload);
      const job = r.job;
      if (!job) throw new Error("服务端未返回任务信息");
      state.installResults = {};
      state.installJob = job;
      state.installJobSeq++;
      renderInstallTargets();
      updateInstallButtons();
      const warnings = (r.warnings || (job.meta && job.meta.warnings) || []).slice();
      const startMsg = mode === "check"
        ? "检测任务已启动：共 " + (job.total != null ? job.total : targets.length) + " 个目标（dry-run，不安装）。"
        : "安装任务已启动：版本 " + version + "，共 " + (job.total != null ? job.total : targets.length) + " 个目标。";
      setMsg("installMsg", startMsg + (warnings.length ? " 提示：" + warnings.join("；") : ""),
        warnings.length ? "warn" : "ok");
      state.jobDone = async (j) => {
        state.installJob = j;
        applyInstallJob(j);
        const isDry = j.dry_run != null ? !!j.dry_run : mode === "check";
        let text;
        if (j.status === "error") {
          text = "任务失败：成功 " + (j.success || 0) + "，跳过 " + (j.skipped || 0) + "，失败 " +
            (j.failed || 0) + (j.error ? "；错误：" + j.error : "");
        } else {
          text = (isDry ? "检测完成" : "安装完成") + "：成功 " + (j.success || 0) + "，跳过 " +
            (j.skipped || 0) + "，失败 " + (j.failed || 0);
        }
        if ((j.failed || 0) > 0 || j.status === "error") {
          text += "；失败原因见目标节点「结果」列或上方任务卡。";
        }
        if (!isDry && (j.skipped || 0) > 0) {
          text += "；跳过表示已安装同版本且服务运行中（可勾选「强制重装」重试）。";
        }
        setMsg("installMsg", text + (warnings.length ? " 提示：" + warnings.join("；") : ""),
          (j.failed || j.status === "error") ? "warn" : "ok");
        updateInstallButtons();
      };
      await trackJob(job);
    } catch (e) {
      setMsg("installMsg", (mode === "check" ? "检测任务启动失败：" : "安装任务启动失败：") +
        (e && e.message ? e.message : "未知错误"), "err");
    } finally {
      state.installStarting = false;
      updateInstallButtons();
    }
  }

  function renderInstallControls() {
    const d = state.agents;
    if (!d) return;
    const gsel = $("installGroup");
    if (!gsel) return;
    if (!$("installControllerInfo") || !$("installControllers")) return;
    const prev = gsel.value;
    gsel.innerHTML = '<option value="">不指定（不自动入组）</option>' +
      (d.groups || []).map((g) => (
        '<option value="' + esc(g.short_uuid || "") + '">' +
        esc(g.name) + " · " + esc(g.short_uuid || "") +
        (g.count != null ? " · " + g.count + " 个" : "") + "</option>"
      )).join("");
    if (prev && (d.groups || []).some((g) => g.short_uuid === prev)) gsel.value = prev;
    const info = $("installControllerInfo");
    info.innerHTML = (d.controllers || []).map((c) => (
      "<div><b>" + esc(c.name || c.ip) + "</b> · 主地址 " + esc(c.ip) +
      (c.nat_ip ? " · NAT " + esc(c.nat_ip) + (c.nat_ip_enabled ? "（已启用）" : "") : "") +
      "</div>"
    )).join("") || "未读取到控制器地址";
    const cin = $("installControllers");
    if (cin.dataset.env !== state.envId) {
      cin.dataset.env = state.envId;
      cin.value = (d.controllers || []).filter((c) => c.ip).map((c) => c.ip).join(",");
    }
    if (d.errors && d.errors.controllers) {
      setMsg("installMsg", "控制器列表读取失败：" + d.errors.controllers, "warn");
    }
    updateInstallHints();
    updateInstallButtons();
  }
  async function generateInstall() {
    const btn = $("installGenBtn");
    if (!state.envId) {
      setMsg("installScriptMsg", "请先配置 DeepFlow 环境。", "err");
      return;
    }
    const port = installControllerPort();
    const body = {
      env: state.envId,
      group: $("installGroup").value || "",
      controllers: installControllersFromInput(),
      controller_port: port,
    };
    if (!body.controllers.length) {
      setMsg("installScriptMsg", "请填写至少一个控制器地址（IP / 域名）。", "err");
      return;
    }
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      setMsg("installScriptMsg", "控制器端口无效，请填写 1-65535 之间的数字。", "err");
      return;
    }
    btn.disabled = true;
    setMsg("installScriptMsg", "");
    try {
      const r = await postJSON("/api/ops-tools/agents/install", body);
      $("installYaml").textContent = r.yaml || "";
      $("installScript").textContent = r.script || "";
      $("installNotes").textContent = (r.notes || []).map((x) => "· " + x).join("\n");
      $("installResult").hidden = false;
      state.installScript = r.script || "";
      setMsg("installScriptMsg", "安装脚本已生成：仅用于非容器主机（systemd + rpm / dpkg），安装包需自行上传到目标主机。", "ok");
    } catch (e) {
      setMsg("installScriptMsg", e.message, "err");
      $("installResult").hidden = true;
    } finally {
      updateInstallButtons();
    }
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
  function ckKpi(k, v, s, cls) {
    return '<div class="ot-kpi' + (cls ? " " + cls : "") + '"><div class="k">' + esc(k) +
      '</div><div class="v">' + esc(v) + '</div><div class="s" title="' + esc(s || "") + '">' +
      esc(s || "") + "</div></div>";
  }
  function ckRetentionText(t) {
    const h = (t && t.ttl && t.ttl.delete_hours);
    if (h == null) return "";
    if (h >= 24) return (Math.round(h / 24 * 10) / 10) + " 天";
    return (Math.round(h * 10) / 10) + " 小时";
  }

  // ----- config form -----
  function ckNodeRowHtml(n) {
    n = n || {};
    const scheme = n.scheme === "https" ? "https" : "http";
    const port = n.port || (scheme === "https" ? 8443 : 8123);
    return '<div class="ck-node-row">' +
      '<input type="text" class="ot-input ck-node-name" placeholder="名称（可选）" value="' + esc(n.name || "") + '">' +
      '<select class="ot-select ck-node-scheme"><option value="http"' + (scheme === "http" ? " selected" : "") + '>HTTP</option><option value="https"' + (scheme === "https" ? " selected" : "") + '>HTTPS</option></select>' +
      '<input type="text" class="ot-input ck-node-host" placeholder="10.0.0.1 / clickhouse-0" value="' + esc(n.host || "") + '">' +
      '<input type="number" class="ot-input ck-node-port" min="1" max="65535" placeholder="' + (scheme === "https" ? "8443" : "8123") + '" value="' + esc(port) + '">' +
      '<button type="button" class="ot-btn small danger" data-ck-remove title="移除节点">移除</button>' +
      "</div>";
  }
  function renderCkNodesConfig(nodes) {
    const box = $("ckNodes");
    const list = (nodes && nodes.length) ? nodes : [null];
    box.innerHTML = list.map(ckNodeRowHtml).join("");
  }
  function addCkNodeRow(n) {
    const box = $("ckNodes");
    box.insertAdjacentHTML("beforeend", ckNodeRowHtml(n));
    const rows = box.querySelectorAll(".ck-node-row");
    const last = rows[rows.length - 1];
    if (last) {
      const host = last.querySelector(".ck-node-host");
      if (host) host.focus();
    }
  }
  function ckNodesFromDom() {
    const out = [];
    document.querySelectorAll("#ckNodes .ck-node-row").forEach((row) => {
      const host = (row.querySelector(".ck-node-host").value || "").trim();
      if (!host) return;
      const scheme = row.querySelector(".ck-node-scheme").value || "http";
      const portRaw = (row.querySelector(".ck-node-port").value || "").trim();
      const port = portRaw ? Number(portRaw) : (scheme === "https" ? 8443 : 8123);
      const name = (row.querySelector(".ck-node-name").value || "").trim();
      out.push({ name: name, scheme: scheme, host: host, port: port });
    });
    return out;
  }
  function ckBody() {
    const nodes = ckNodesFromDom();
    if (!nodes.length) throw new Error("请至少填写一个 ClickHouse 节点（IP / 主机名和端口）");
    const body = {
      env: state.envId,
      username: ($("ckUser").value || "").trim() || "default",
      nodes: nodes,
      insecure: $("ckInsecure").checked,
      include_system: $("ckIncludeSystem").checked,
      schedule_enabled: $("ckSchedule").checked,
      interval_minutes: Number($("ckInterval").value || 60),
      retention_days: Number($("ckRetention").value || 30),
    };
    const pass = $("ckPass").value || "";
    if (pass) body.password = pass;
    if ($("ckClearPass").checked) body.clear_password = true;
    return body;
  }
  function renderCkConfig(view) {
    const c = (view && view.config) || {};
    $("ckUser").value = c.username || "default";
    $("ckPass").value = "";
    $("ckPass").placeholder = c.password_set ? "已保存，留空保持不变" : "未保存密码（默认用户可留空）";
    $("ckPass").disabled = false;
    $("ckClearPass").checked = false;
    $("ckClearPassWrap").hidden = !c.password_set;
    $("ckInsecure").checked = !!c.insecure;
    $("ckIncludeSystem").checked = !!c.include_system;
    $("ckSchedule").checked = c.schedule_enabled !== false;
    $("ckInterval").value = c.interval_minutes || 60;
    $("ckRetention").value = c.retention_days || 30;
    renderCkNodesConfig(c.nodes || []);
    const meta = (view && view.meta) || {};
    const hints = [];
    if ((c.nodes || []).length) hints.push("已配置 " + c.nodes.length + " 个节点");
    hints.push(c.schedule_enabled !== false ? "定时采集：每 " + (c.interval_minutes || 60) + " 分钟" : "定时采集：未启用");
    if (meta.last_collect_at) hints.push("上次采集 " + fmtTime(meta.last_collect_at));
    $("ckHint").textContent = hints.join(" · ");
  }

  // ----- loading / rendering -----
  async function loadCk() {
    const resultEl = $("ckResult");
    const emptyEl = $("ckEmpty");
    if (!state.envId) {
      setMsg("ckMsg", "请先配置 DeepFlow 环境", "err");
      if (resultEl) resultEl.hidden = true;
      if (emptyEl) emptyEl.hidden = true;
      return;
    }
    const seq = ++state.ckSeq;
    setMsg("ckMsg", "");
    try {
      const d = await api("/api/ops-tools/clickhouse?env=" + enc(state.envId));
      if (seq !== state.ckSeq) return;
      state.ck = d;
      state.ckDb = "";
      renderCk();
    } catch (e) {
      if (seq !== state.ckSeq) return;
      state.ck = null;
      if (resultEl) resultEl.hidden = true;
      if (emptyEl) { emptyEl.hidden = false; $("ckEmptyText").textContent = "加载 ClickHouse 容量配置失败：" + e.message; }
      setMsg("ckMsg", e.message, "err");
    }
  }
  function renderCk() {
    const view = state.ck || {};
    renderCkConfig(view);
    const latest = view.latest;
    const hasLatest = !!latest;
    $("ckResult").hidden = !hasLatest;
    if (!hasLatest) {
      $("ckEmpty").hidden = false;
      if (!view.configured) {
        $("ckEmptyText").textContent = "尚未配置 ClickHouse 节点。请填写用户名、密码并添加节点后保存，再点击「立即采集」。";
      } else {
        const n = (view.config.nodes || []).length;
        const err = (view.meta && view.meta.last_error) ? "上次采集失败：" + view.meta.last_error : "";
        $("ckEmptyText").textContent = "已配置 " + n + " 个 ClickHouse 节点，尚未采集。" + (err || "点击「立即采集」开始采集。");
      }
    } else {
      $("ckEmpty").hidden = true;
    }
    if (!hasLatest) return;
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
    if (state.ckPartition && state.ckPartition.ok) renderCkPartitions();
  }

  function renderCkOverview(view) {
    const latest = view.latest || {};
    const s = latest.summary || {};
    const meta = view.meta || {};
    const g = latest.growth || s.growth || {};
    const top = s.top_table || {};
    const topDb = s.top_database || {};
    const largest = s.largest_node || {};
    const kpis = [];
    kpis.push(ckKpi("数据总量", fmtBytes(s.total_bytes),
      (s.table_count || 0) + " 个表 / " + (s.database_count || 0) + " 个库" +
      (s.system_included ? " · 含 system" : "") + (latest.partial ? " · 部分节点" : "")));
    const nodeSub = (s.failed_node_count ? "失败 " + s.failed_node_count + " 个 · " : "") +
      (largest.key ? "最大节点 " + ckNodeName(largest.key) + " · " + ckPct(largest.share) : "—");
    kpis.push(ckKpi("节点", (s.ok_node_count || 0) + " / " + (s.node_count || 0), nodeSub,
      s.failed_node_count ? "ck-kpi-bad" : ""));
    const diskCls = (s.disk_use_pct || 0) >= 90 ? "ck-kpi-bad" : ((s.disk_use_pct || 0) >= 80 ? "ck-kpi-warn" : "");
    kpis.push(ckKpi("本地磁盘使用率",
      s.disk_total_bytes ? ckPct(s.disk_use_pct) : "—",
      s.disk_total_bytes ? ("已用 " + fmtBytes(s.disk_used_bytes) + " / " + fmtBytes(s.disk_total_bytes) + " · 剩余 " + fmtBytes(s.disk_free_bytes)) : "未读取到 system.disks",
      diskCls));
    const ttlSub = "无 TTL " + fmtBytes(s.no_ttl_bytes) +
      ((s.ttl_overdue_count || 0) + (s.ttl_stale_count || 0) ? " · 异常 " + ((s.ttl_overdue_count || 0) + (s.ttl_stale_count || 0)) : "") +
      (s.ttl_unknown_table_count ? " · 未知 " + s.ttl_unknown_table_count : "");
    kpis.push(ckKpi("TTL 覆盖", (s.ttl_table_count || 0) + " / " + (s.table_count || 0), ttlSub,
      (s.ttl_overdue_count || 0) ? "ck-kpi-bad" : ((s.ttl_stale_count || 0) ? "ck-kpi-warn" : "")));
    if (g.basis) {
      const d24 = g.delta_24h;
      const d7 = g.delta_7d;
      let val = "—";
      if (d24 != null) val = (d24 >= 0 ? "+" : "-") + fmtBytes(Math.abs(d24));
      else if (d7 != null) val = (d7 >= 0 ? "+" : "-") + fmtBytes(Math.abs(d7));
      const subs = [];
      if (d24 != null) subs.push("近 24h");
      if (d7 != null) subs.push("近 7 天 " + (d7 >= 0 ? "+" : "-") + fmtBytes(Math.abs(d7)));
      if (g.days_left != null) subs.push("预计 " + g.days_left + " 天用满");
      else if (g.avg_daily != null && g.avg_daily <= 0) subs.push("净增长不为正");
      kpis.push(ckKpi("净增长", val, subs.join(" · ") || "基于完整快照"));
    } else {
      kpis.push(ckKpi("净增长", "积累中", latest.history_note || "需至少 2 次完整采集"));
    }
    $("ckKpis").innerHTML = kpis.join("");
    // 生成时间 / 触发
    const t = meta.last_collect_at || latest.generated_at;
    const trig = meta.last_trigger === "schedule" ? "定时采集" : (meta.last_trigger === "manual" ? "手动采集" : "");
    let gen = t ? "上次采集 " + fmtTime(t) + (trig ? " · " + trig : "") : "";
    if (latest.config_stale) gen += " · 节点配置已变更，请重新采集";
    if (meta.last_error) gen += " · " + meta.last_error;
    $("ckGenerated").textContent = gen;
    // insights + warnings
    const ins = latest.insights || view.insights || [];
    $("ckInsights").innerHTML = ins.length ? ins.map((x) => (
      '<div class="ck-insight ck-' + esc(x.level || "info") + '"><i></i><span>' + esc(x.text || "") + "</span></div>"
    )).join("") : "";
    const warns = latest.warnings || [];
    $("ckWarnings").innerHTML = warns.length ? (
      '<div class="ck-warn-head">风险提示</div>' + warns.map((w) => (
        '<div class="ck-warning"><b>!</b><span>' + esc(w) + "</span></div>"
      )).join("")
    ) : "";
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
    const w = 920, h = 230;
    const pad = { l: 66, r: 18, t: 16, b: 34 };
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
    const total = (latest.summary || {}).total_bytes || 0;
    $("ckNodeMeta").textContent = "共 " + nodes.length + " 个节点，成功 " + (latest.ok_node_count || 0) + " 个" +
      (latest.partial ? " · 部分节点失败" : "");
    const body = $("ckNodeTable").querySelector("tbody");
    if (!nodes.length) {
      body.innerHTML = '<tr><td colspan="9" class="ot-empty">没有节点数据</td></tr>';
      return;
    }
    body.innerHTML = nodes.map((n) => {
      const ok = !!n.ok;
      const share = total ? (ckNum(n.data_bytes) / total * 100) : 0;
      const pct = n.disk_use_pct;
      const pctCls = pct == null ? "" : (pct >= 90 ? "ot-down" : (pct >= 80 ? "ot-warn" : "ot-up"));
      return '<tr' + (ok ? "" : ' class="is-bad"') + ">" +
        '<td class="name"><b>' + esc(n.name || n.host || n.key) + '</b><div class="ck-sub">' +
          esc((n.scheme || "http") + "://" + n.host + ":" + n.port) + "</div>" +
          (ok ? "" : '<div class="ck-node-err">' + esc(n.error || "查询失败") + "</div>") + "</td>" +
        "<td>" + (ok ? '<span class="ot-badge ot-up"><i class="ot-dot"></i>正常</span>' :
          '<span class="ot-badge ot-down"><i class="ot-dot"></i>失败</span>') + "</td>" +
        '<td class="mono">' + esc(n.version || "—") + '<div class="ck-sub">' + esc(n.hostname || "") + "</div></td>" +
        "<td>" + esc(n.shard_label || "—") + "</td>" +
        '<td class="num">' + (ok ? esc(fmtBytes(n.data_bytes)) : "—") + "</td>" +
        '<td class="num">' + (ok && total ? esc(ckPct(share)) : "—") + "</td>" +
        "<td>" + (n.disk_total_bytes ? (
          '<div class="ck-disk-line"><span>' + esc(fmtBytes(n.disk_used_bytes)) + " / " + esc(fmtBytes(n.disk_total_bytes)) + "</span></div>" +
          '<div class="ck-minibar"><i style="width:' + Math.min(100, ckNum(pct)).toFixed(1) + '%"></i></div>'
        ) : '<span class="ck-dim">—</span>') + "</td>" +
        '<td class="num ' + pctCls + '">' + (pct == null ? "—" : esc(ckPct(pct))) + "</td>" +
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
  function ckTtlCell(t) {
    const ttl = t.ttl || {};
    const status = t.ttl_status || "none";
    if (status === "unknown") {
      return '<span class="ck-ttl-badge ck-dim">TTL 未知</span><div class="ck-ttl-raw">未读取到表 DDL</div>' +
        '<div class="ck-ttl-sub">请检查 system.tables 读取权限</div>';
    }
    if (status === "none") {
      return '<span class="ck-ttl-badge ck-bad">未设置 TTL</span><div class="ck-ttl-raw">无 TTL / 老化策略</div>' +
        '<div class="ck-ttl-sub">数据会持续增长，请关注扩容</div>';
    }
    if (status === "move_only") {
      return '<span class="ck-ttl-badge ck-warn">仅迁移冷存</span><div class="ck-ttl-raw" title="' + esc(ttl.text || "") + '">' +
        esc(ttl.text || "") + "</div>" + (ttl.move_to ? '<div class="ck-ttl-sub">转入 ' + esc(ttl.move_to) + "</div>" : "");
    }
    const badgeCls = status === "overdue" ? "ck-bad" : (status === "stale" ? "ck-warn" : "ck-ok");
    const badge = status === "overdue" ? "TTL 清理滞后" : (status === "stale" ? "超出保留期" : "保留 " + ckRetentionText(t));
    const sub = [];
    if (t.data_min) sub.push("最早 " + ckDateShort(t.data_min));
    if (t.delete_ttl_min) {
      sub.push("预计删除 " + ckDateShort(t.delete_ttl_min) +
        (t.delete_ttl_max && t.delete_ttl_max !== t.delete_ttl_min ? " ~ " + ckDateShort(t.delete_ttl_max) : ""));
    }
    return '<span class="ck-ttl-badge ' + badgeCls + '">' + esc(badge) + "</span>" +
      '<div class="ck-ttl-raw" title="' + esc(ttl.text || "") + '">' + esc(ttl.text || "") + "</div>" +
      '<div class="ck-ttl-sub">' + esc(sub.join(" · ")) + "</div>";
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
      const av = a.retention_days == null ? Infinity : a.retention_days;
      const bv = b.retention_days == null ? Infinity : b.retention_days;
      return av - bv || (b.bytes || 0) - (a.bytes || 0);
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
      body.innerHTML = '<tr><td colspan="8" class="ot-empty">没有匹配的表；请调整搜索或数据库筛选。</td></tr>';
      return;
    }
    body.innerHTML = rows.map((t) => {
      const timeRange = (t.data_min || t.data_max) ?
        (ckDateShort(t.data_min) + " → " + ckDateShort(t.data_max)) : "—";
      const partLine = (t.partition_count || 0) + " 个分区" + (t.partition_key ? " · " + t.partition_key : "");
      return '<tr data-ck-table="' + esc(t.key) + '">' +
        '<td class="name"><div class="ck-tbl-name">' + esc(t.database) + ".<b>" + esc(t.table) + "</b></div>" +
          '<div class="ck-sub">' + esc(t.engine || "—") +
            (t.is_system ? ' <span class="ot-pill">system</span>' : "") +
            (t.replicated ? ' <span class="ot-pill">Replicated</span>' : "") +
            (t.compression_ratio ? " · 压缩比 " + esc(t.compression_ratio) + "x" : "") + "</div></td>" +
        '<td class="num"><div class="ck-size">' + esc(fmtBytes(t.bytes)) + "</div>" +
          '<div class="ck-share"><div class="ck-share-track"><i style="width:' + Math.max(0, Math.min(100, ckNum(t.share))).toFixed(1) + '%"></i></div><span>' + esc(ckPct(t.share)) + "</span></div></td>" +
        '<td class="num">' + esc(fmtInt(t.rows)) + '<div class="ck-sub">' + esc(fmtInt(t.parts)) + " parts</div></td>" +
        '<td><div class="ck-time-range">' + esc(timeRange) + "</div>" +
          '<div class="ck-sub">' + esc(partLine) + "</div>" +
          (t.min_partition ? '<div class="ck-sub">分区 ' + esc(t.min_partition) + (t.max_partition && t.max_partition !== t.min_partition ? " ~ " + esc(t.max_partition) : "") + "</div>" : "") + "</td>" +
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
    try {
      const r = await postJSON("/api/ops-tools/clickhouse/save", ckBody());
      state.ck = r.view || state.ck;
      renderCk();
      setMsg("ckMsg", "ClickHouse 配置已保存。", "ok");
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
        '<span class="ck-sub">' + esc((n.scheme || "http") + "://" + n.host + ":" + n.port) + "</span>" +
        (n.ok ? '<span class="ck-sub">版本 ' + esc(n.version || "?") + " · 主机 " + esc(n.hostname || "?") + " · 磁盘 " + esc(ckPct(n.disk_use_pct)) + " · " + esc(fmtInt(n.elapsed_ms)) + " ms</span>" :
          '<span class="ck-node-err">' + esc(n.error || "连接失败") + "</span>") +
        "</div>"
      )).join("");
  }
  async function testCk() {
    const btn = $("ckTestBtn");
    btn.disabled = true;
    setMsg("ckMsg", "");
    $("ckTestResult").hidden = true;
    loading(true, "正在测试 ClickHouse 节点连接…");
    try {
      const r = await postJSON("/api/ops-tools/clickhouse/test", ckBody());
      renderCkTestResult(r, "连接测试结果：" + (r.ok_count || 0) + " / " + (r.node_count || 0) + " 个节点可用");
      if (r.ok) setMsg("ckMsg", "连接测试完成：" + (r.ok_count || 0) + " / " + (r.node_count || 0) + " 个节点可用。", r.ok_count === r.node_count ? "ok" : "warn");
      else setMsg("ckMsg", "所有 ClickHouse 节点连接失败，请检查地址、端口、HTTP 接口与账号密码。", "err");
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
    $("ckTestResult").hidden = true;
    loading(true, "正在采集 ClickHouse 集群容量（多节点并行查询）…");
    try {
      const r = await postJSON("/api/ops-tools/clickhouse/run", ckBody());
      if (r.view) {
        state.ck = r.view;
        renderCk();
      }
      if (r.ok) {
        setMsg("ckMsg", r.result && r.result.partial ? "采集完成，但部分节点失败；合计为部分节点数据。" : "采集完成。", r.result && r.result.partial ? "warn" : "ok");
      } else {
        const errs = (r.result && r.result.errors) || [];
        const text = errs.length ? errs.map((e) => (e.host || e.key) + "：" + e.error).join("；") : "所有节点查询失败";
        setMsg("ckMsg", "采集失败：" + text, "err");
        if (r.result && r.result.nodes) renderCkTestResult({ nodes: r.result.nodes }, "本次采集节点结果");
        else renderCkTestResult({ nodes: [] });
      }
    } catch (e) {
      setMsg("ckMsg", e.message, "err");
    } finally {
      btn.disabled = false;
      loading(false);
    }
  }

  // ----- partitions -----
  async function loadCkPartitions(db, table) {
    const card = $("ckPartitionCard");
    const seq = ++state.ckPartitionSeq;
    state.ckPartition = null;
    card.hidden = false;
    $("ckPartitionTitle").textContent = "分区分布 · " + db + "." + table;
    $("ckPartitionMeta").textContent = "正在读取 " + db + "." + table + " 的分区…";
    $("ckPartitionChart").innerHTML = '<div class="ot-empty">正在读取分区数据…</div>';
    $("ckPartitionTable").querySelector("tbody").innerHTML = "";
    try { card.scrollIntoView({ behavior: "smooth", block: "start" }); } catch (e) {}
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
    if (!d.database) return;
    $("ckPartitionCard").hidden = false;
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
    if (d.time_from || d.time_to) meta.push(ckDateShort(d.time_from) + " → " + ckDateShort(d.time_to));
    if (ttlText) meta.push("TTL " + ttlText);
    if (d.partial) meta.push("部分节点失败");
    if (items.length < (useDays ? days.length : parts.length)) meta.push("图表仅显示最近 " + items.length + " 项");
    $("ckPartitionMeta").textContent = meta.join(" · ");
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
    $("ckAddNodeBtn").addEventListener("click", () => addCkNodeRow(null));
    $("ckNodes").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-ck-remove]");
      if (!btn) return;
      const row = btn.closest(".ck-node-row");
      if (!row) return;
      if (document.querySelectorAll("#ckNodes .ck-node-row").length <= 1) {
        row.querySelector(".ck-node-host").value = "";
        row.querySelector(".ck-node-name").value = "";
        row.querySelector(".ck-node-port").value = row.querySelector(".ck-node-scheme").value === "https" ? 8443 : 8123;
        return;
      }
      row.remove();
    });
    $("ckNodes").addEventListener("change", (e) => {
      const sel = e.target.closest(".ck-node-scheme");
      if (!sel) return;
      const row = sel.closest(".ck-node-row");
      const port = row.querySelector(".ck-node-port");
      if (!port) return;
      if (sel.value === "https" && String(port.value) === "8123") port.value = "8443";
      else if (sel.value === "http" && String(port.value) === "8443") port.value = "8123";
      port.placeholder = sel.value === "https" ? "8443" : "8123";
    });
    $("ckClearPass").addEventListener("change", () => {
      $("ckPass").disabled = $("ckClearPass").checked;
      if ($("ckClearPass").checked) $("ckPass").value = "";
    });
    $("ckSaveBtn").addEventListener("click", saveCk);
    $("ckTestBtn").addEventListener("click", testCk);
    $("ckRunBtn").addEventListener("click", runCk);
    $("ckRefreshBtn").addEventListener("click", () => loadCk());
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
    $("ckPartitionClose").addEventListener("click", () => {
      $("ckPartitionCard").hidden = true;
      state.ckPartition = null;
      state.ckPartitionSeq++;
    });
  }

  // ---------------- cloud platform key decrypt ----------------
  async function loadKeyInfo() {
    try {
      const d = await api("/api/ops-tools/cloud-key");
      state.keyInfo = d;
      const info = $("keyCaInfo");
      info.textContent = d.available
        ? "平台默认 CA 文件可用：" + d.default_path + "（" + fmtInt(d.size) + " 字节）。如果工作台与 DeepFlow 控制器不在同一集群 / 主机环境，请改用控制器实际使用的 ca.crt。"
        : "平台默认 CA 文件不可用：" + d.default_path + "。请上传或粘贴 DeepFlow 控制器使用的 ca.crt。";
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
    }
    btn.disabled = true;
    setMsg("keyMsg", "");
    clearKeyResult();
    try {
      const r = await postJSON("/api/ops-tools/cloud-key/decrypt", body);
      const label = r.key_source_label || r.key_source || "";
      const bytes = typeof r.byte_length === "number" ? fmtInt(r.byte_length) : "";
      let meta = "CA 来源：" + label + (bytes ? " · 明文 " + bytes + " 字节" : "");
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
  function bindEvents() {
    $("envSel").addEventListener("change", () => {
      state.envId = $("envSel").value;
      const _env = state.envs.find((e) => String(e.id) === state.envId);
      state.envName = (_env && (_env.name || _env.id)) || state.envId;
      try { localStorage.setItem("df_env_id", state.envId); } catch (e) {}
      state.cloud = null;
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
      if ($("ckTestResult")) { $("ckTestResult").hidden = true; $("ckTestResult").innerHTML = ""; }
      if ($("ckPartitionCard")) $("ckPartitionCard").hidden = true;
      setMsg("ckMsg", "");
      if ((isAgentJob(state.jobCurrent) || isInstallJob(state.jobCurrent)) &&
          String(state.jobCurrent.env || "") !== String(state.envId)) {
        state.jobCurrent = null;
        renderJob(null);
      }
      // 安装任务结果按环境隔离；目标节点与密码保留，控制器 / 采集器组 / 版本由 loadInstall 刷新。
      state.installJob = null;
      state.installJobSeq++;
      state.installResults = {};
      state.installStarting = false;
      state.installScript = "";
      const instResult = $("installResult");
      if (instResult) instResult.hidden = true;
      renderInstallTargets();
      setMsg("installMsg", "");
      setMsg("installTargetMsg", "");
      const installControllers = $("installControllers");
      if (installControllers) installControllers.dataset.env = "";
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
        setMsg("npbMsg", f ? "已选择文件：" + f.name + "（" + fmtBytes(f.size) + "）" : "", "");
      });
    }
    if (!PAGE_TOOL || PAGE_TOOL === "cloud") {
      $("cloudDomain").addEventListener("change", refreshCloudSelects);
      $("cloudRegion").addEventListener("change", refreshCloudSelects);
      $("cloudAz").addEventListener("change", refreshCloudSelects);
      $("cloudEpc").addEventListener("change", refreshCloudSelects);
      $("cloudSubnet").addEventListener("change", updateCloudPreview);
      $("cloudRows").addEventListener("input", updateCloudPreview);
      $("cloudRunBtn").addEventListener("click", cloudRun);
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
    // ---- 采集器安装（仅非容器主机） ----
    if (!PAGE_TOOL || PAGE_TOOL === "install") {
    $("installVersion").addEventListener("change", () => {
      state.installVersion = $("installVersion").value || "";
      updateInstallHints();
      updateInstallButtons();
    });
    $("installPort").addEventListener("input", () => { state.installPortTouched = true; });
    $("installPkgUpload").addEventListener("click", uploadInstallPackage);
    $("installPkgFile").addEventListener("change", () => {
      const f = $("installPkgFile").files && $("installPkgFile").files[0];
      setMsg("installPkgMsg", f
        ? "已选择文件：" + f.name + "（" + fmtBytes(f.size) + "）；请填写版本标签后上传。"
        : "", "");
    });
    $("installPkgTable").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-pkg-delete]");
      if (!btn || btn.disabled) return;
      deleteInstallPackage(btn.dataset.pkgDelete, btn);
    });
    $("installTargetAdd").addEventListener("click", addInstallTargets);
    $("installApplyDefaults").addEventListener("click", applyInstallDefaults);
    $("installClearPasswords").addEventListener("click", clearInstallPasswords);
    $("installClearTargets").addEventListener("click", clearInstallTargets);
    $("installTargetTable").addEventListener("input", (e) => {
      const inp = e.target.closest("input[data-idx][data-field]");
      if (!inp) return;
      const idx = Number(inp.dataset.idx);
      const t = state.installTargets[idx];
      if (!t) return;
      const field = inp.dataset.field;
      // 任意字段（含用户名 / 密码 / sudo 密码）变更后，该行旧的检测 / 安装结果不再可信，直接清除。
      const oldKey = installTargetKey(t.host, t.port);
      if (state.installResults && Object.prototype.hasOwnProperty.call(state.installResults, oldKey)) {
        delete state.installResults[oldKey];
      }
      if (field === "port") {
        t.port = inp.value === "" ? "" : Number(inp.value);
      } else {
        t[field] = inp.value;
      }
      updateInstallTargetRowResult(idx, true);
    });
    $("installTargetTable").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-target-remove]");
      if (!btn || btn.disabled) return;
      const idx = Number(btn.dataset.targetRemove);
      if (!Number.isInteger(idx) || idx < 0 || idx >= state.installTargets.length) return;
      state.installTargets.splice(idx, 1);
      renderInstallTargets();
      setMsg("installTargetMsg", "已移除节点；当前共 " + state.installTargets.length + " 个。", "");
    });
    $("installCheckBtn").addEventListener("click", () => installSubmit("check"));
    $("installRunBtn").addEventListener("click", () => installSubmit("run"));
    $("installGenBtn").addEventListener("click", generateInstall);
    $("installDownload").addEventListener("click", () => {
      downloadText("install-deepflow-agent.sh", state.installScript || "", "text/x-shellscript;charset=utf-8");
    });
    }
    if (!PAGE_TOOL || PAGE_TOOL === "storage") {
      bindCkEvents();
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
      if (!PAGE_TOOL || PAGE_TOOL === "install") {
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
      if (e.key === "Escape" && !$("otModal").hidden) modalClose(false);
    });
  }
  function initSearchSelects() {
    if (!window.dfMakeSearchSelect) return;
    [
      ["cloudDomain", "搜索云平台…"], ["cloudRegion", "搜索区域…"], ["cloudAz", "搜索可用区…"],
      ["cloudEpc", "搜索 VPC / EPC…"], ["cloudSubnet", "搜索子网…"],
      ["installGroup", "搜索采集器组…"],
    ].forEach((x) => {
      const sel = $(x[0]);
      if (sel && !sel.dataset.dfSearchSelect) window.dfMakeSearchSelect(sel, { placeholder: x[1] });
    });
  }
  async function init() {
    bindTabs();
    bindEvents();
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
