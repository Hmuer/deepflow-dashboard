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
    agentJob: null, agentJobSeq: 0,
    agentResults: { byId: {}, byName: {} },
    agentJobSelected: new Set(), agentJobSelectedId: "",
    agentSelectMode: "all", agentSelected: new Set(), agentSearch: "",
    storageResult: null, storageSeq: 0,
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
      if (job.status === "running") {
        $("jobMore").textContent = "执行结果会显示在「采集器批量升级」页签的采集器列表「执行结果」列，并随任务进度实时更新；任务卡只显示进度。";
      } else if (results.length) {
        $("jobMore").textContent = "执行结果见「采集器批量升级」页签的采集器列表「执行结果」列" +
          (job.results_total && job.results_total > results.length
            ? "（任务记录最多保留 2000 条逐条结果，本次共 " + job.results_total + " 条）" : "") + "。";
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
    state.jobCurrent = job;
    renderJob(job);
    if (isAgentJob(job)) applyAgentJob(job);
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
        const r = await api("/api/ops-tools/jobs?id=" + enc(job.id));
        if (seq !== state.jobSeq) return;
        const j = r.job;
        if (isAgentJob(j) && j.env && state.envId && String(j.env) !== String(state.envId)) return;
        if (isInstallJob(j) && j.env && state.envId && String(j.env) !== String(state.envId)) return;
        state.jobCurrent = j;
        renderJob(j);
        if (isAgentJob(j)) applyAgentJob(j);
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
    else if (name === "storage") loadStorage();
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
      const d = await api("/api/ops-tools/jobs?env=" + enc(state.envId) + "&limit=40");
      const runningList = (d.jobs || []).filter((x) => x.status === "running");
      runningList.sort((a, b) => Number(b.created_at || 0) - Number(a.created_at || 0));
      const running = allowed
        ? runningList.find((x) => allowed.includes(x.kind))
        : runningList[0];
      if (running && (!state.jobCurrent || state.jobCurrent.status !== "running" ||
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
  function agentSelection() {
    const d = state.agents;
    const all = (d && d.agents) || [];
    const scope = $("agentScope").value;
    const arch = $("agentArch").value;
    const stScope = $("agentStateScope").value;
    const matched = all.filter((a) => agentMatches(a, scope, arch, stScope, state.agentSearch || ""));
    const selected = state.agentSelectMode === "all"
      ? matched.slice()
      : matched.filter((a) => state.agentSelected.has(agentKey(a)));
    return { all, matched, selected };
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
  function applyAgentJob(job) {
    if (!isAgentJob(job)) return;
    if (job.env && state.envId && String(job.env) !== String(state.envId)) return;
    state.agentJob = job;
    state.agentResults = indexAgentResults(job.results);
    if (state.agentJobSelectedId !== job.id) {
      // 刷新后恢复运行中任务时并不知道当时的勾选集合，不显示“等待处理”。
      state.agentJobSelected = new Set();
      state.agentJobSelectedId = job.id;
    }
    if (job.status !== "running") state.agentJobSelected = new Set();
    if (state.agents) renderAgentPreview();
    renderAgentResultNote();
  }
  function resetAgentResults() {
    state.agentJob = null;
    state.agentResults = { byId: {}, byName: {} };
    state.agentJobSelected = new Set();
    state.agentJobSelectedId = "";
  }
  function resetAgentSelection() {
    state.agentSelectMode = "all";
    state.agentSelected = new Set();
    state.agentSearch = "";
    const input = $("agentSearch");
    if (input) input.value = "";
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
      if (state.agentJob && state.agentJob.status === "running" && a &&
          state.agentJobSelected.has(agentKey(a))) {
        return '<span class="agent-result-none">等待处理</span>';
      }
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
    const parts = [
      "执行结果来自最近一次采集器升级任务",
      job.title || "采集器升级",
      fmtTime(job.created_at),
      job.dry_run ? "演练（未下发升级）" : "实际执行",
      JOB_STATES[job.status] || job.status || "",
    ];
    const kept = (job.results || []).length;
    if (job.results_total != null && (job.results_total > 0 || kept > 0)) {
      parts.push("结果 " + kept + " / " + job.results_total + " 条");
      if (job.results_total > kept) parts.push("任务记录最多保留 2000 条逐条结果");
    }
    if (job.error) parts.push("错误：" + job.error);
    el.textContent = parts.filter(Boolean).join(" · ") + "。";
  }
  function renderAgentSelectionBar(info) {
    const allMode = state.agentSelectMode === "all";
    const matched = info.matched;
    const selected = info.selected;
    const matchedKeys = matched.map(agentKey);
    const customKeys = matchedKeys.filter((k) => state.agentSelected.has(k));
    const allChecked = allMode ? matched.length > 0 : (matched.length > 0 && customKeys.length === matched.length);
    const someChecked = allMode ? matched.length > 0 : customKeys.length > 0;
    const chk = $("agentSelectAll");
    if (chk) {
      chk.checked = allChecked;
      chk.indeterminate = !allChecked && someChecked;
      chk.disabled = !state.agents || !matched.length;
    }
    $("agentSelectAllText").textContent = "全选当前筛选（" + fmtInt(matched.length) + "）";
    const clearBtn = $("agentSelectClear");
    if (clearBtn) clearBtn.disabled = !selected.length && !state.agentSelected.size;
    const defBtn = $("agentSelectDefault");
    if (defBtn) defBtn.hidden = allMode;
    const hidden = state.agentSelected.size - customKeys.length;
    let text = "已选 " + fmtInt(selected.length) + " 个 · 当前筛选 " + fmtInt(matched.length) +
      " / 共 " + fmtInt(info.all.length) + " 个";
    if (allMode) {
      text += " · 全选模式：范围 / 架构 / 状态 / 搜索变化时自动跟随匹配集合";
    } else {
      text += " · 自定义选择：仅当前筛选内已勾选的 " + fmtInt(selected.length) + " 个会处理";
      if (hidden > 0) text += "（另有 " + fmtInt(hidden) + " 个已选不在当前筛选内，不会处理）";
    }
    $("agentSelectCount").textContent = text;
  }
  function renderAgentTable(info) {
    const d = state.agents;
    if (!d) return;
    info = info || agentSelection();
    const matched = info.matched;
    const selected = info.selected;
    const selectedKeys = new Set(selected.map(agentKey));
    const rows = matched.slice(0, 200);
    const resultMap = matchAgentResultMap(matched, state.agentResults || { byId: {}, byName: {} });
    const body = $("agentTable").querySelector("tbody");
    const wrap = $("agentTableWrap");
    const sc = wrap ? wrap.scrollTop : 0;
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
          (selectedKeys.has(key) ? " checked" : "") + ' aria-label="选择采集器 ' + esc(a.name) + '"></td>' +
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
    if (wrap) wrap.scrollTop = sc;
    $("agentTableNote").textContent = "表格最多显示前 200 个匹配采集器" +
      (matched.length > rows.length ? "（当前筛选共 " + matched.length + " 个，未显示的行仍按已选状态处理）" : "") +
      "；已选 " + selected.length + " 个。";
    renderAgentSelectionBar(info);
    renderAgentResultNote();
  }
  function renderAgentData() {
    const d = state.agents;
    if (!d) return;
    const s = d.summary || {};
    const imgSub = (s.host_images != null || s.container_images != null)
      ? "非容器 " + (s.host_images || 0) + " · 容器 " + (s.container_images || 0)
      : "来自 DeepFlow 采集器仓库";
    $("agentKpis").innerHTML = [
      ["采集器总数", s.agents || 0, "非容器 " + (s.host_agents || 0) + " · 容器 " + (s.container_agents || 0)],
      ["运行中", s.running || 0, "升级默认仅处理运行中"],
      ["升级镜像", s.images || 0, imgSub],
      ["当前环境", d.environment && d.environment.name ? d.environment.name : "", (d.generated_at ? fmtTime(d.generated_at) : "")],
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
    renderInstallControls();
    renderAgentPreview();
  }
  function renderAgentPreview() {
    const d = state.agents;
    if (!d) return;
    syncAgentImageGroups();
    const info = agentSelection();
    const selected = info.selected;
    let up = 0, same = 0, missing = 0;
    selected.forEach((a) => {
      const ti = agentTargetInfo(a);
      if (ti.cur == null || ti.target == null) missing++;
      else if (ti.cur < ti.target) up++;
      else same++;
    });
    $("agentPreview").innerHTML = [
      ["匹配筛选", info.matched.length, "已选 " + selected.length + " 个 · 范围 / 架构 / 状态 / 搜索"],
      ["将升级", up, "已选且当前版本低于目标版本"],
      ["跳过", same, "已选且已不低于目标版本"],
      ["缺镜像 / 版本", missing, "已选但缺目标镜像或版本无法解析"],
    ].map((k) => '<div class="ot-kpi"><div class="k">' + esc(k[0]) +
      '</div><div class="v">' + esc(k[1]) + '</div><div class="s">' + esc(k[2]) + "</div></div>").join("");
    renderAgentTable(info);
    const runnable = selected.some((a) => {
      const ti = agentTargetInfo(a);
      return !!(ti.img && ti.target != null);
    });
    const running = !!(state.agentJob && state.agentJob.status === "running");
    const btn = $("agentUpgradeBtn");
    btn.disabled = running || !selected.length || !(d.images || []).length || !runnable;
    btn.textContent = running ? "采集器升级执行中…" : "开始批量升级";
  }
  async function loadAgentsData(force) {
    if (!state.envId) {
      $("agentKpis").innerHTML = '<div class="ot-kpi"><div class="k">当前环境</div><div class="v">—</div><div class="s">请先配置 DeepFlow 环境</div></div>';
      $("agentPreview").innerHTML = "";
      $("agentTable").querySelector("tbody").innerHTML = '<tr><td colspan="10" class="ot-empty">请先配置 DeepFlow 环境</td></tr>';
      $("agentTableNote").textContent = "";
      $("agentResultNote").textContent = "";
      $("agentSelectCount").textContent = "";
      const chk = $("agentSelectAll");
      if (chk) { chk.checked = false; chk.indeterminate = false; chk.disabled = true; }
      $("agentSelectAllText").textContent = "全选当前筛选（0）";
      $("agentSelectClear").disabled = true;
      $("agentSelectDefault").hidden = true;
      $("agentUpgradeBtn").disabled = true;
      $("agentUpgradeBtn").textContent = "开始批量升级";
      return;
    }
    if (state.agents && !force) {
      renderAgentData();
      return state.agents;
    }
    const seq = ++state.agentSeq;
    try {
      const d = await api("/api/ops-tools/agents?env=" + enc(state.envId));
      if (seq !== state.agentSeq) return;
      state.agents = d;
      renderAgentData();
    } catch (e) {
      if (seq !== state.agentSeq) return;
      setMsg("agentMsg", e.message, "err");
    }
  }
  async function refreshAgentJob() {
    if (!state.envId) {
      resetAgentResults();
      renderAgentTable();
      renderAgentResultNote();
      return;
    }
    const envId = state.envId;
    const seq = ++state.agentJobSeq;
    try {
      const d = await api("/api/ops-tools/jobs?env=" + enc(envId) + "&limit=40");
      if (seq !== state.agentJobSeq || envId !== state.envId) return;
      const agentJobs = (d.jobs || []).filter((x) => isAgentJob(x));
      agentJobs.sort((a, b) => Number(b.created_at || 0) - Number(a.created_at || 0));
      const job = agentJobs[0] || null;
      if (!job) {
        resetAgentResults();
        if (state.agents) renderAgentPreview();
        renderAgentResultNote();
        return;
      }
      applyAgentJob(job);
      if (state.agents && job.finished_at && Number(job.finished_at) > Number(state.agents.generated_at || 0)) {
        await loadAgentsData(true);
        if (seq !== state.agentJobSeq || envId !== state.envId) return;
        applyAgentJob(job);
      }
      if (job.status === "running") {
        const tracking = state.jobCurrent && state.jobCurrent.id === job.id && state.jobCurrent.status === "running";
        if (!tracking) {
          state.jobDone = async () => { await loadAgentsData(true); };
          await trackJob(job);
        }
      }
      // 已完成任务只回填列表结果与来源说明，不主动在顶部任务卡渲染，避免打开页签时出现陈旧任务卡。
    } catch (e) {
      // 任务列表读取失败不影响采集器列表展示
    }
  }
  async function loadAgentsTab() {
    await loadAgentsData();
    await refreshAgentJob();
  }
  function agentUpgrade() {
    const btn = $("agentUpgradeBtn");
    (async () => {
      if (!state.agents) { setMsg("agentMsg", "采集器列表尚未加载", "err"); return; }
      if (state.agentJob && state.agentJob.status === "running") {
        setMsg("agentMsg", "当前已有采集器升级任务在执行中，请等待完成后再发起。", "err");
        renderAgentPreview();
        return;
      }
      const scope = $("agentScope").value;
      const arch = $("agentArch").value;
      const stScope = $("agentStateScope").value;
      const info = agentSelection();
      const selected = info.selected;
      if (!selected.length) { setMsg("agentMsg", "请先选择要升级的采集器。", "err"); return; }
      const images = { host: {}, container: {} };
      if (scope !== "container") {
        const hx = $("agentImageX86").value;
        const ha = $("agentImageArm").value;
        if (hx) images.host.x86_64 = hx;
        if (ha) images.host.aarch64 = ha;
      }
      if (scope !== "host") {
        const kx = $("agentImageK8sX86").value;
        const ka = $("agentImageK8sArm").value;
        if (kx) images.container.x86_64 = kx;
        if (ka) images.container.aarch64 = ka;
      }
      const kinds = new Set(selected.map(agentImageKind));
      const noHostImage = !images.host.x86_64 && !images.host.aarch64;
      const noK8sImage = !images.container.x86_64 && !images.container.aarch64;
      if (kinds.has("host") && kinds.has("container") && noHostImage && noK8sImage) {
        setMsg("agentMsg", "至少选择一个与已选采集器类型匹配的目标镜像。", "err");
        return;
      }
      if (kinds.has("host") && !kinds.has("container") && noHostImage) {
        setMsg("agentMsg", "已选采集器均为非容器类型，请选择非容器目标镜像。", "err");
        return;
      }
      if (kinds.has("container") && !kinds.has("host") && noK8sImage) {
        setMsg("agentMsg", "已选采集器均为容器类型，请选择容器目标镜像。", "err");
        return;
      }
      const counts = { up: 0, same: 0, missing: 0 };
      selected.forEach((a) => {
        const ti = agentTargetInfo(a);
        if (ti.cur == null || ti.target == null) counts.missing++;
        else if (ti.cur < ti.target) counts.up++;
        else counts.same++;
      });
      const dry = $("agentDry").checked;
      const imgLines = [];
      if (scope !== "container") {
        imgLines.push("  · 非容器 x86_64：" + (images.host.x86_64 || "未选择"));
        imgLines.push("  · 非容器 aarch64：" + (images.host.aarch64 || "未选择"));
      }
      if (scope !== "host") {
        imgLines.push("  · 容器 x86_64：" + (images.container.x86_64 || "未选择"));
        imgLines.push("  · 容器 aarch64：" + (images.container.aarch64 || "未选择"));
      }
      const extraHidden = state.agentSelected.size - selected.length;
      const targetLine = state.agentSelectMode === "all"
        ? "全部匹配采集器（" + selected.length + " 个）"
        : "已选采集器（" + selected.length + " 个" +
          (extraHidden > 0 ? "；另有 " + extraHidden + " 个已选不在当前筛选内，不会处理" : "") + "）";
      const lines = [
        "环境：" + (state.envName || state.envId),
        "处理对象：" + targetLine,
        "处理范围：" + (AGENT_SCOPE_LABELS[scope] || scope),
        "架构过滤：" + (arch || "全部"),
        "运行状态：" + (stScope === "running" ? "仅运行中" : "全部状态"),
        "搜索过滤：" + ((state.agentSearch || "").trim() || "无"),
        "目标镜像：",
      ].concat(imgLines).concat([
        "将处理：" + selected.length + " 个（将升级 " + counts.up + " · 跳过 " + counts.same +
          " · 缺镜像/版本 " + counts.missing + "）",
      ]).concat(counts.missing > 0 ? [
        "提示：缺镜像 / 版本的 " + counts.missing + " 个采集器会逐条记录失败，不会下发升级。",
      ] : []).concat([
        "模式：" + (dry ? "仅演练（不下发 upgrade）" : "实际下发升级"),
      ]);
      const ok = await confirmAction(dry ? "演练批量升级采集器" : "确认批量升级采集器",
        lines.join("\n"), dry ? "开始演练" : "开始升级");
      if (!ok) return;
      btn.disabled = true;
      setMsg("agentMsg", "");
      try {
        const r = await postJSON("/api/ops-tools/agents/upgrade", {
          env: state.envId, scope, arch, state_scope: stScope,
          images,
          dry_run: dry, delay_seconds: Number($("agentDelay").value || 1),
          agents: selected.map((a) => a.name),
          agent_ids: selected.map((a) => a.lcuuid).filter(Boolean),
        });
        state.agentJobSelected = new Set(selected.map(agentKey));
        state.agentJobSelectedId = r.job.id;
        state.jobDone = async () => { await loadAgentsData(true); };
        await trackJob(r.job);
      } catch (e) {
        setMsg("agentMsg", e.message, "err");
      } finally {
        renderAgentPreview();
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
      const d = await api("/api/ops-tools/jobs?env=" + enc(envId) + "&limit=40");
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

  // ---------------- storage ----------------
  async function loadStorage() {
    if (!state.envId) { setMsg("stMsg", "请先配置 DeepFlow 环境", "err"); return; }
    const seq = ++state.storageSeq;
    setMsg("stMsg", "");
    $("stResult").hidden = true;
    state.storageResult = null;
    try {
      const d = await api("/api/ops-tools/storage?env=" + enc(state.envId));
      if (seq !== state.storageSeq) return;
      const c = d.config || {};
      $("stHost").value = c.host || "";
      $("stUser").value = c.user || "root";
      $("stPort").value = c.port || 22;
      $("stDiskCmd").value = c.disk_command || "";
      $("stMysqlCmd").value = c.mysql_command || "";
      $("stClickhouseCmd").value = c.clickhouse_command || "";
      const hints = [];
      hints.push(d.ssh_client ? "ssh 客户端可用" : "运行环境未安装 ssh 客户端");
      hints.push(d.ssh_enabled ? "环境已启用巡检 SSH 配置" : "环境未启用巡检 SSH 配置，仍会使用这里填写的免密 SSH");
      $("stHint").textContent = hints.join(" · ");
    } catch (e) {
      setMsg("stMsg", e.message, "err");
    }
  }
  function storageBody() {
    return {
      env: state.envId,
      host: $("stHost").value,
      user: $("stUser").value,
      port: Number($("stPort").value || 22),
      disk_command: $("stDiskCmd").value,
      mysql_command: $("stMysqlCmd").value,
      clickhouse_command: $("stClickhouseCmd").value,
    };
  }
  async function saveStorage() {
    const btn = $("stSaveBtn");
    btn.disabled = true;
    try {
      await postJSON("/api/ops-tools/storage/save", storageBody());
      setMsg("stMsg", "采集配置已保存。", "ok");
    } catch (e) {
      setMsg("stMsg", e.message, "err");
    } finally {
      btn.disabled = false;
    }
  }
  async function runStorage() {
    const btn = $("stRunBtn");
    btn.disabled = true;
    setMsg("stMsg", "");
    loading(true, "正在通过 SSH 采集数据盘与数据库表大小…");
    try {
      const r = await postJSON("/api/ops-tools/storage/run", storageBody());
      state.storageResult = r.result || null;
      $("stResult").hidden = !state.storageResult;
      renderStorage();
      if (r.result && r.result.ok) setMsg("stMsg", "采集完成。", "ok");
      else setMsg("stMsg", (r.result && r.result.error) || "SSH 采集失败", "err");
    } catch (e) {
      setMsg("stMsg", e.message, "err");
    } finally {
      btn.disabled = false;
      loading(false);
    }
  }
  function renderStorage() {
    const r = state.storageResult;
    if (!r) return;
    const q = ($("stFilter").value || "").trim().toLowerCase();
    const hasQ = (vals) => !q || vals.join(" ").toLowerCase().includes(q);
    $("stSshMsg").textContent = r.ok
      ? "SSH " + (r.host || "") + " 连接成功 · 用户 " + (r.user || "") + " · 端口 " + (r.port || "")
      : "SSH 连接失败：" + (r.error || (r.ssh && (r.ssh.stderr || r.ssh.stdout)) || "未知错误");
    const disk = r.disk || {};
    const mrows = (disk.rows || []).filter((x) => hasQ([x.mount, x.filesystem]));
    $("stDiskTable").querySelector("tbody").innerHTML = mrows.length ? mrows.map((x) => (
      "<tr" + ((x.use_pct || 0) >= 90 ? ' class="is-bad"' : "") + ">" +
      '<td class="name">' + esc(x.mount) + "</td><td>" + esc(x.filesystem) + "</td>" +
      '<td class="num">' + fmtBytes(x.size_bytes) + "</td>" +
      '<td class="num">' + fmtBytes(x.used_bytes) + "</td>" +
      '<td class="num">' + fmtBytes(x.avail_bytes) + "</td>" +
      '<td class="num">' + (x.use_pct != null ? Number(x.use_pct).toFixed(1) + "%" : "—") + "</td>" +
      "</tr>"
    )).join("") : '<tr><td colspan="6" class="ot-empty">' +
      esc(disk.skipped ? "未配置 df 命令" : (disk.error || "没有返回磁盘数据")) + "</td></tr>";
    const mysql = r.mysql || {};
    const myrows = (mysql.rows || []).filter((x) => hasQ([x.database, x.table]));
    $("stMysqlTable").querySelector("tbody").innerHTML = myrows.length ? myrows.map((x) => (
      "<tr><td class=\"name\">" + esc(x.database) + "</td><td>" + esc(x.table) + "</td>" +
      '<td class="num">' + fmtInt(x.rows) + "</td>" +
      '<td class="num">' + fmtBytes(x.total_bytes) + "</td></tr>"
    )).join("") : '<tr><td colspan="4" class="ot-empty">' +
      esc(mysql.skipped ? "未配置 MySQL 命令" : (mysql.error || "没有返回 MySQL 表数据")) + "</td></tr>";
    const ch = r.clickhouse || {};
    const chrows = (ch.rows || []).filter((x) => hasQ([x.database, x.table]));
    $("stChTable").querySelector("tbody").innerHTML = chrows.length ? chrows.map((x) => (
      "<tr><td class=\"name\">" + esc(x.database) + "</td><td>" + esc(x.table) + "</td>" +
      '<td class="num">' + fmtInt(x.rows) + "</td>" +
      '<td class="num">' + fmtBytes(x.total_bytes) + "</td>" +
      '<td class="num">' + fmtInt(x.parts) + "</td></tr>"
    )).join("") : '<tr><td colspan="5" class="ot-empty">' +
      esc(ch.skipped ? "未配置 ClickHouse 命令" : (ch.error || "没有返回 ClickHouse 表数据")) + "</td></tr>";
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
      resetAgentSelection();
      AGENT_IMAGE_IDS.forEach((id) => {
        const sel = $(id);
        if (sel) delete sel.dataset.agentImageInit;
      });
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
      ["agentScope", "agentArch", "agentStateScope", "agentImageX86", "agentImageArm",
       "agentImageK8sX86", "agentImageK8sArm"].forEach((id) => {
        $(id).addEventListener("change", renderAgentPreview);
      });
    $("agentSearch").addEventListener("input", (e) => {
      state.agentSearch = e.target.value || "";
      renderAgentPreview();
    });
    $("agentSelectAll").addEventListener("change", (e) => {
      const info = agentSelection();
      const keys = info.matched.map(agentKey);
      if (e.target.checked) {
        // 勾选“全选当前筛选”：全选模式下保持全选模式；自定义模式下把当前匹配项加入已选。
        if (state.agentSelectMode !== "all") keys.forEach((k) => state.agentSelected.add(k));
      } else {
        // 取消“全选当前筛选”：转为自定义选择，并移除当前筛选内的匹配项。
        if (state.agentSelectMode === "all") state.agentSelected = new Set(keys);
        state.agentSelectMode = "custom";
        keys.forEach((k) => state.agentSelected.delete(k));
      }
      renderAgentPreview();
    });
    $("agentSelectClear").addEventListener("click", () => {
      state.agentSelectMode = "custom";
      state.agentSelected = new Set();
      renderAgentPreview();
    });
    $("agentSelectDefault").addEventListener("click", () => {
      state.agentSelectMode = "all";
      state.agentSelected = new Set();
      renderAgentPreview();
    });
    $("agentTable").addEventListener("change", (e) => {
      const cb = e.target.closest("input[data-agent-key]");
      if (!cb) return;
      const key = cb.dataset.agentKey;
      if (state.agentSelectMode === "all") {
        state.agentSelected = new Set(agentSelection().matched.map(agentKey));
        state.agentSelectMode = "custom";
      }
      if (cb.checked) state.agentSelected.add(key);
      else state.agentSelected.delete(key);
      renderAgentPreview();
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
      $("stSaveBtn").addEventListener("click", saveStorage);
      $("stRunBtn").addEventListener("click", runStorage);
      $("stFilter").addEventListener("input", renderStorage);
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
