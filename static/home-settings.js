(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const state = {
    envs: [], envId: "", editingEnvId: null, rcpts: [], editingRcptId: null, service: null,
    connEnvId: "", connView: null, connTab: "ssh", connSeq: 0,
    envsLoaded: false, connTabActive: false,
  };
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // --------------------------------------------------------------- modal
  function showTab(name) {
    document.querySelectorAll("#homeSettingsTabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
    document.querySelectorAll("#homeModal .tab-pane").forEach((p) => { p.hidden = p.dataset.pane !== name; });
    const modal = document.querySelector("#homeModal .modal");
    if (modal) modal.classList.toggle("conn-wide", name === "conn");
    state.connTabActive = name === "conn";
    if (name === "conn") ensureConnectionsLoaded();
  }
  function openHome(show) {
    $("homeModal").hidden = !show;
    if (show) {
      state.connEnvId = "";
      state.connView = null;
      state.connSeq = (state.connSeq || 0) + 1;
      showTab("env");
      syncThemeRadios();
      loadEnvsForModal();
      loadAlertPush();
      loadServiceStatus();
    } else {
      state.connSeq = (state.connSeq || 0) + 1;
      state.connTabActive = false;
    }
  }
  $("homeSetBtn").addEventListener("click", () => openHome(true));
  $("homeModalClose").addEventListener("click", () => openHome(false));
  $("homeModal").addEventListener("click", (e) => { if (e.target === $("homeModal")) openHome(false); });
  $("homeSettingsTabs").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-tab]");
    if (b) {
      showTab(b.dataset.tab);
      if (b.dataset.tab === "service") loadServiceStatus();
    }
  });

  // --------------------------------------------------------------- theme
  function themeChoice() { try { return localStorage.getItem("df_theme") || "auto"; } catch (e) { return "auto"; } }
  function applyTheme(choice) {
    const resolved = choice === "auto"
      ? (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")
      : choice;
    document.documentElement.setAttribute("data-theme", resolved);
    document.documentElement.setAttribute("data-theme-choice", choice);
    try { localStorage.setItem("df_theme", choice); } catch (e) {}
  }
  function syncThemeRadios() {
    const c = themeChoice();
    document.querySelectorAll('input[name="themeOpt"]').forEach((r) => { r.checked = (r.value === c); });
    const m = $("themeMsg"); if (m) { m.textContent = ""; m.className = ""; }
  }
  $("themeSave").addEventListener("click", () => {
    const checked = document.querySelector('input[name="themeOpt"]:checked');
    if (!checked) return;
    applyTheme(checked.value);
    $("themeMsg").textContent = "已保存"; $("themeMsg").className = "ok-text";
  });

  // --------------------------------------------------------------- env management
  function savedEnvId() {
    try { return localStorage.getItem("df_env_id") || ""; } catch (e) { return ""; }
  }
  function saveEnvId(id) {
    try { localStorage.setItem("df_env_id", id); } catch (e) {}
  }
  function notifyEnvsChanged() {
    try { window.dispatchEvent(new CustomEvent("df:envs-changed", { detail: { envs: state.envs.slice() } })); } catch (e) {}
  }
  async function loadEnvsForModal() {
    let loaded = false;
    state.envsLoaded = false;
    try {
      const j = await (await fetch("/api/envs", { cache: "no-store" })).json();
      state.envs = j.envs || [];
      let cur = savedEnvId();
      if (!cur || !state.envs.some((e) => e.id === cur)) {
        cur = j.active || (state.envs[0] && state.envs[0].id) || "";
      }
      state.envId = cur;
      loaded = true;
    } catch (e) { state.envs = []; }
    state.envsLoaded = true;
    renderEnvList();
    populateConnEnvSelect();
    if (loaded) notifyEnvsChanged();
  }
  function renderEnvList() {
    $("envList").innerHTML = state.envs.map((e) => `
      <div class="env-item ${e.id === state.envId ? "active" : ""}" data-id="${esc(e.id)}">
        <div>
          <div class="en">${esc(e.name)} ${e.id === state.envId ? '<span title="当前浏览器使用的环境；未选择时使用服务端默认环境" style="color:var(--accent);font-size:10px">当前</span>' : ""}</div>
          <div class="eb">${esc(e.base)} · ${e.authType === "apikey"
            ? "API Key " + esc(e.apiKeyMasked) : "账号 " + esc(e.username)} · ${e.version === "v6" ? "v6.6.9" : "v7.x"}</div>
        </div>
        <div class="et"></div>
        <button data-act="edit">编辑</button>
        <button data-act="conn" title="配置 SSH / Kubernetes / MySQL / Redis / ClickHouse / Prometheus 连接">连接</button>
        <button data-act="use">使用</button>
        <button data-act="test">测试</button>
        <button data-act="del" class="danger">删除</button>
      </div>`).join("") || '<div class="empty">还没有环境，请在下方添加</div>';
  }
  function fmsg(t, err) { const m = $("fMsg"); m.textContent = t; m.className = err ? "err-text" : ""; }
  function resetEnvForm() {
    state.editingEnvId = null;
    $("envForm").reset();
    $("rowPassword").hidden = false;
    $("rowApiKey").hidden = true;
    $("fPass").placeholder = "登录密码";
    $("fKey").placeholder = "X-API-Key";
    $("envFormTitle").textContent = "添加环境";
    $("fSave").textContent = "保存并测试";
    $("fMsg").textContent = ""; $("fMsg").className = "";
  }
  function startEditEnv(id) {
    const e = (state.envs || []).find((x) => x.id === id);
    if (!e) return;
    state.editingEnvId = id;
    $("fName").value = e.name || "";
    $("fAuth").value = e.authType || "password";
    $("fScheme").value = e.scheme || "https";
    $("fHost").value = e.host || "";
    $("fPort").value = e.port || "";
    $("fUser").value = e.username || "";
    $("fPass").value = "";
    $("fKey").value = "";
    $("fVersion").value = e.version || "v7";
    const keyMode = (e.authType || "password") === "apikey";
    $("rowPassword").hidden = keyMode;
    $("rowApiKey").hidden = !keyMode;
    $("fPass").placeholder = e.hasPassword ? "已设置，留空则保持不变" : "登录密码";
    $("fKey").placeholder = e.apiKeyMasked ? "已设置，留空则保持不变" : "X-API-Key";
    $("envFormTitle").textContent = "编辑环境";
    $("fSave").textContent = "保存并测试";
    $("fMsg").textContent = ""; $("fMsg").className = "";
  }
  $("fAuth").addEventListener("change", () => {
    const keyMode = $("fAuth").value === "apikey";
    $("rowPassword").hidden = keyMode;
    $("rowApiKey").hidden = !keyMode;
  });
  $("homeCancelBtn").addEventListener("click", () => { resetEnvForm(); openHome(false); });

  $("envList").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-act]");
    if (!b) return;
    const item = b.closest(".env-item");
    const id = item.getAttribute("data-id");
    const et = item.querySelector(".et");
    if (b.dataset.act === "edit") {
      startEditEnv(id);
    } else if (b.dataset.act === "conn") {
      openEnvConnectionsFor(id);
    } else if (b.dataset.act === "use") {
      try {
        const j = await (await fetch("/api/active", { method: "POST", headers: { "Content-Type": "application/json" },
                                                      body: JSON.stringify({ id: id }) })).json();
        if (!j.ok) { et.textContent = "✗ " + (j.error || "切换失败"); return; }
        saveEnvId(id);
        state.envId = id; renderEnvList();
      } catch (err) { et.textContent = "✗ " + err.message; }
    } else if (b.dataset.act === "test") {
      et.className = "et"; et.textContent = "测试中…";
      try {
        const j = await (await fetch(`/api/envs/${id}/test`, { method: "POST" })).json();
        et.textContent = j.ok ? "✓ " + j.message : "✗ " + (j.error || "连接失败");
        et.className = "et " + (j.ok ? "ok-text" : "err-text");
      } catch (err) { et.textContent = "✗ " + err.message; et.className = "et err-text"; }
    } else if (b.dataset.act === "del") {
      if (!confirm("确定删除环境 " + id + " 吗？")) return;
      try { if (localStorage.getItem("df_env_id") === id) localStorage.removeItem("df_env_id"); } catch (e) {}
      await fetch(`/api/envs/${id}`, { method: "DELETE" });
      await loadEnvsForModal(); renderEnvList();
      if (state.editingEnvId === id) resetEnvForm();
    }
  });

  $("envForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const body = {
      name: $("fName").value.trim(), scheme: $("fScheme").value,
      host: $("fHost").value.trim(), port: $("fPort").value.trim(),
      authType: $("fAuth").value, username: $("fUser").value.trim(),
      password: $("fPass").value, apiKey: $("fKey").value.trim(),
      version: $("fVersion").value,
    };
    const editing = !!state.editingEnvId;
    if (editing) body.id = state.editingEnvId;
    fmsg("保存中…", false);
    try {
      const r = await fetch("/api/envs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const j = await r.json();
      if (!j.ok) { fmsg(j.error || "保存失败", true); return; }
      state.envs = j.envs || state.envs;
      notifyEnvsChanged();
      if (!editing && j.active) {
        saveEnvId(j.active);
        state.envId = j.active;
      } else {
        let cur = savedEnvId();
        if (!cur || !state.envs.some((e) => e.id === cur)) {
          cur = j.active || (state.envs[0] && state.envs[0].id) || "";
        }
        state.envId = cur;
      }
      let tid = body.id;
      if (!tid && j.envs && j.envs.length) tid = j.envs[j.envs.length - 1].id;
      renderEnvList(); resetEnvForm();
      populateConnEnvSelect();
      fmsg("已保存", false);
      if (tid) {
        try {
          const tj = await (await fetch(`/api/envs/${tid}/test`, { method: "POST" })).json();
          fmsg(tj.ok ? "已保存 ✓ " + tj.message : "已保存，但连接测试失败：" + (tj.error || ""), !tj.ok);
        } catch (err) { fmsg("已保存，但连接测试失败：" + err.message, true); }
      }
    } catch (err) { fmsg("保存失败：" + err.message, true); }
  });

  // --------------------------------------------------------------- env connections
  const CONN_TABS = ["ssh", "kube", "mysql", "redis", "clickhouse", "prometheus"];
  function connMsg(id, text, cls) {
    const m = $(id);
    if (!m) return;
    m.textContent = text || "";
    m.className = "mono-msg" + (cls ? " " + cls : "");
  }
  function connShowTab(name) {
    if (CONN_TABS.indexOf(name) < 0) name = "ssh";
    document.querySelectorAll("#envConnTabs button[data-econn-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.econnTab === name);
    });
    document.querySelectorAll("#envConnBody [data-econn-pane]").forEach((p) => {
      p.hidden = p.dataset.econnPane !== name;
    });
    state.connTab = name;
  }
  function setValue(id, value) {
    const el = $(id);
    if (el) el.value = value == null ? "" : value;
  }
  function setPlaceholder(id, text) {
    const el = $(id);
    if (el) el.placeholder = text || "";
  }
  function showConnEmpty(text) {
    state.connView = null;
    $("envConnBody").hidden = true;
    $("envConnError").hidden = true;
    $("envConnLoading").hidden = false;
    $("envConnLoading").textContent = text;
  }
  function populateConnEnvSelect(preferredId) {
    const sel = $("envConnEnv");
    if (!sel) return;
    const envs = state.envs || [];
    if (!envs.length) {
      sel.innerHTML = '<option value="">未配置环境</option>';
      sel.disabled = true;
      state.connEnvId = "";
      state.connView = null;
      if (state.connTabActive) {
        showConnEmpty(state.envsLoaded ? "还没有配置环境，请先在环境管理中添加环境。" : "正在加载环境列表…");
      }
      return;
    }
    sel.disabled = false;
    sel.innerHTML = envs.map((e) => (
      '<option value="' + esc(e.id) + '">' + esc(e.name || e.id) + "</option>"
    )).join("");
    let want = preferredId || state.connEnvId || state.envId || "";
    if (!envs.some((e) => String(e.id) === String(want))) {
      want = (state.envId && envs.some((e) => String(e.id) === String(state.envId)))
        ? state.envId : envs[0].id;
    }
    state.connEnvId = String(want);
    sel.value = state.connEnvId;
    if (state.connTabActive) ensureConnectionsLoaded();
  }
  function ensureConnectionsLoaded() {
    if (!state.envsLoaded) {
      showConnEmpty("正在加载环境列表…");
      return;
    }
    if (!(state.envs || []).length) {
      showConnEmpty("还没有配置环境，请先在环境管理中添加环境。");
      return;
    }
    if (!state.connEnvId) {
      populateConnEnvSelect();
      return;
    }
    if (!state.connView || !state.connView.env ||
        String(state.connView.env.id) !== String(state.connEnvId)) {
      loadEnvConnections();
    }
  }
  function openEnvConnectionsFor(id) {
    state.connEnvId = id;
    if (state.envsLoaded) populateConnEnvSelect(id);
    showTab("conn");
  }
  async function loadEnvConnections() {
    if (!state.connEnvId) {
      showConnEmpty(state.envsLoaded ? "还没有配置环境，请先在环境管理中添加环境。"
        : "正在加载环境列表…");
      return;
    }
    const seq = (state.connSeq = (state.connSeq || 0) + 1);
    state.connView = null;
    $("envConnBody").hidden = true;
    $("envConnError").hidden = true;
    $("envConnLoading").hidden = false;
    $("envConnLoading").textContent = "正在加载连接配置…";
    ["ecSshMsg", "ecKubeMsg", "ecMysqlMsg", "ecRedisMsg",
      "ecCkMsg", "ecCkCapMsg", "ecPromMsg"].forEach((x) => connMsg(x, ""));
    try {
      const r = await fetch("/api/env-connections?env=" + encodeURIComponent(state.connEnvId), { cache: "no-store" });
      const j = await r.json();
      if (seq !== state.connSeq) return;
      if (!r.ok || j.error) throw new Error(j.error || ("加载失败 " + r.status));
      state.connView = j;
      renderEnvConnections(j);
      $("envConnLoading").hidden = true;
      $("envConnBody").hidden = false;
      $("envConnError").hidden = true;
    } catch (e) {
      if (seq !== state.connSeq) return;
      $("envConnLoading").hidden = true;
      $("envConnBody").hidden = true;
      $("envConnError").hidden = false;
      $("envConnError").textContent = "加载连接配置失败：" + ((e && e.message) || e);
    }
  }
  function ckNodeKey(host, port) {
    let h = String(host || "").trim();
    if (h.charAt(0) === "[" && h.charAt(h.length - 1) === "]") h = h.slice(1, -1);
    return h + ":" + Number(port || 0);
  }
  function ckNodeLine(n) {
    n = n || {};
    let h = String(n.host || "");
    if (h.indexOf(":") >= 0 && h.charAt(0) !== "[") h = "[" + h + "]";
    return (n.scheme || "http") + "://" + h + ":" + (n.port || 8123);
  }
  function parseCkNodeLine(line) {
    const s = String(line || "").trim();
    if (!s) return null;
    const explicit = /^(https?):\/\//i.test(s);
    let u;
    try { u = new URL(explicit ? s : "http://" + s); } catch (e) { throw new Error("节点格式无效：" + s); }
    if (u.pathname && u.pathname !== "/") throw new Error("节点不需要带路径：" + s);
    let host = u.hostname || "";
    if (host.charAt(0) === "[" && host.charAt(host.length - 1) === "]") host = host.slice(1, -1);
    if (!host) throw new Error("节点地址为空：" + s);
    const scheme = explicit ? u.protocol.replace(":", "").toLowerCase() : "";
    const pm = s.match(/^(?:https?:\/\/)?(?:\[[^\]]+\]|[^:\/]+):(\d+)\/?$/i);
    const port = pm ? Number(pm[1]) : (scheme === "https" ? 8443 : 8123);
    if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error("节点端口无效：" + s);
    return { scheme: scheme, host: host, port: port };
  }
  function ckNodesFromTextarea() {
    const oldByKey = {};
    const oldNodes = ((state.connView || {}).clickhouse_capacity || {}).nodes || [];
    oldNodes.forEach((n) => { oldByKey[ckNodeKey(n.host, n.port)] = n.name || ""; });
    const nodes = [];
    String($("ecCkCapNodes").value || "").split(/\r?\n/).forEach((line) => {
      const node = parseCkNodeLine(line);
      if (!node) return;
      const name = oldByKey[ckNodeKey(node.host, node.port)];
      if (name) node.name = name;
      nodes.push(node);
    });
    if (!nodes.length) throw new Error("至少填写一个 ClickHouse 节点");
    return nodes;
  }
  function fillModeSelect(id, modes, current) {
    const sel = $(id);
    if (!sel) return;
    sel.innerHTML = '<option value="">自动（跟随组件发现）</option>' +
      (modes || []).map((m) => '<option value="' + esc(m.id) + '">' + esc(m.label || m.id) + "</option>").join("");
    const v = current || "";
    sel.value = v;
    if (sel.value !== v) sel.value = "";
  }
  function syncComponentMode(prefix) {
    const sel = $(prefix + "Mode");
    const mode = sel ? sel.value : "";
    const kubectl = $(prefix + "KubectlFields");
    const ssh = $(prefix + "SshFields");
    if (kubectl) kubectl.hidden = mode !== "kubectl_exec";
    if (ssh) ssh.hidden = mode !== "ssh";
  }
  function fillComponent(prefix, comp, view) {
    comp = comp || {};
    fillModeSelect(prefix + "Mode", view.modes || [], comp.mode || "");
    setValue(prefix + "Ns", comp.namespace || "");
    setValue(prefix + "Pod", comp.pod || "");
    setValue(prefix + "Container", comp.container || "");
    setValue(prefix + "SshHost", comp.ssh_host || "");
    setValue(prefix + "SshUser", comp.ssh_user || "");
    setValue(prefix + "SshPort", comp.ssh_port || "");
    const conn = comp.conn || {};
    setValue(prefix + "Host", conn.host || "");
    setValue(prefix + "Port", conn.port || "");
    setValue(prefix + "User", conn.user || "");
    setValue(prefix + "Pass", "");
    const pass = $(prefix + "Pass");
    if (pass) pass.placeholder = conn.password_set ? "已设置，留空保持原值" : "未设置";
    const clear = $(prefix + "Clear");
    if (clear) {
      clear.checked = false;
      if (clear.parentElement) clear.parentElement.hidden = !conn.password_set;
    }
    if (prefix === "ecMysql") setValue("ecMysqlDataDir", conn.data_dir || "");
    if (prefix === "ecRedis") setValue("ecRedisDb", conn.db || "");
    if (prefix === "ecCk") setValue("ecCkDb", conn.db || "");
    syncComponentMode(prefix);
  }
  function renderEnvConnections(v) {
    state.connView = v;
    const ssh = v.ssh || {};
    $("ecSshEnabled").checked = !!ssh.enabled;
    setValue("ecSshUser", ssh.user || "");
    setValue("ecSshPort", ssh.port || "");
    setValue("ecSshHosts", ssh.hosts || "");
    const cs = ssh.component || {};
    setValue("ecSshComponentHost", cs.host || "");
    setPlaceholder("ecSshComponentHost",
      cs.default_host ? "继承：" + cs.default_host : "留空继承 Kubernetes 执行节点或额外主机");
    const legacyUser = cs.user && String(cs.user) !== String(ssh.user || "");
    const legacyPort = cs.port && String(cs.port) !== String(ssh.port || "");
    const legacyHint = $("ecSshLegacyHint");
    if (legacyHint) {
      legacyHint.hidden = !(legacyUser || legacyPort);
      if (legacyUser || legacyPort) {
        const bits = [];
        if (legacyUser) bits.push("用户 " + cs.user);
        if (legacyPort) bits.push("端口 " + cs.port);
        legacyHint.textContent = "组件监控当前另用独立 SSH " + bits.join(" / ") +
          "（旧配置）；保存后会统一为上面的用户名和端口。某个组件仍需不同身份时，请在该组件的 SSH 覆盖中设置。";
      } else {
        legacyHint.textContent = "";
      }
    }
    const kube = v.kube || {};
    $("ecKubeEnabled").checked = !!kube.enabled;
    setValue("ecKubeHost", kube.host || "");
    setValue("ecKubectlPath", kube.kubectl || "kubectl");
    setValue("ecKubeconfigPath", kube.kubeconfig || "/root/.kube/config");
    setValue("ecKubeContext", kube.context || "");
    const comps = v.components || {};
    fillComponent("ecMysql", comps.mysql, v);
    fillComponent("ecRedis", comps.redis, v);
    fillComponent("ecCk", comps.clickhouse, v);
    $("ecMysqlState").textContent = comps.mysql && comps.mysql.configured
      ? "当前状态：已保存连接配置（采集命令与刷新周期在开源组件监控页）"
      : "当前状态：未配置";
    $("ecRedisState").textContent = comps.redis && comps.redis.configured
      ? "当前状态：已保存连接配置（采集命令与刷新周期在开源组件监控页）"
      : "当前状态：未配置";
    $("ecCkState").textContent = comps.clickhouse && comps.clickhouse.configured
      ? "当前状态：已保存连接配置（采集命令与刷新周期在开源组件监控页）"
      : "当前状态：未配置";
    const cap = v.clickhouse_capacity || {};
    setValue("ecCkCapUser", cap.username || "");
    setValue("ecCkCapPass", "");
    $("ecCkCapPass").placeholder = cap.password_set ? "已设置，留空保持原值" : "未设置";
    $("ecCkCapClear").checked = false;
    if ($("ecCkCapClear").parentElement) $("ecCkCapClear").parentElement.hidden = !cap.password_set;
    $("ecCkCapNodes").value = (cap.nodes || []).map(ckNodeLine).join("\n");
    $("ecCkCapInsecure").checked = !!cap.insecure;
    $("ecCkCapState").textContent = cap.configured
      ? "当前状态：已配置 " + (cap.nodes || []).length + " 个节点"
      : "当前状态：未配置";
    const prom = v.prometheus || {};
    setValue("ecPromUrl", prom.url || "");
    setValue("ecPromUser", prom.user || "");
    setValue("ecPromPass", "");
    setValue("ecPromToken", "");
    $("ecPromPass").placeholder = prom.password_set ? "已设置，留空保持原值" : "未设置";
    $("ecPromToken").placeholder = prom.token_set ? "已设置，留空保持原值" : "未设置";
    $("ecPromVerify").checked = prom.verify_tls !== false;
    $("ecPromClearPass").checked = false;
    $("ecPromClearToken").checked = false;
    if ($("ecPromClearPass").parentElement) $("ecPromClearPass").parentElement.hidden = !prom.password_set;
    if ($("ecPromClearToken").parentElement) $("ecPromClearToken").parentElement.hidden = !prom.token_set;
    $("ecPromSource").textContent = "当前指标来源：" +
      (prom.metrics_source === "prometheus" ? "Prometheus" : "命令采集") +
      "（在开源组件监控配置页切换）";
  }
  function snapshotOtherFormFields(exceptFormId) {
    const snap = {};
    const except = exceptFormId ? $(exceptFormId) : null;
    document.querySelectorAll("#envConnBody input, #envConnBody select, #envConnBody textarea").forEach((el) => {
      if (!el.id || (except && except.contains(el))) return;
      snap[el.id] = { value: el.value, checked: el.checked };
    });
    return snap;
  }
  function restoreFormFields(snap) {
    Object.keys(snap || {}).forEach((id) => {
      const el = $(id);
      if (!el) return;
      if (el.type === "checkbox") el.checked = snap[id].checked;
      else el.value = snap[id].value;
    });
  }
  async function saveConn(section, payload, msgId, btnId, okText, formId) {
    const btn = $(btnId);
    if (btn) btn.disabled = true;
    connMsg(msgId, "保存中…", "");
    const snap = snapshotOtherFormFields(formId);
    try {
      const j = await postJson("/api/env-connections",
        Object.assign({ env: state.connEnvId, section: section }, payload));
      if (j.view) {
        renderEnvConnections(j.view);
        restoreFormFields(snap);
        syncComponentMode("ecMysql");
        syncComponentMode("ecRedis");
        syncComponentMode("ecCk");
      }
      connMsg(msgId, okText, "ok-text");
    } catch (e) {
      connMsg(msgId, "保存失败：" + ((e && e.message) || e), "err-text");
    } finally {
      if (btn) btn.disabled = false;
    }
  }
  function componentPayload(prefix) {
    const mode = $(prefix + "Mode").value;
    const p = {
      mode: mode,
      conn_host: $(prefix + "Host").value,
      conn_port: $(prefix + "Port").value,
      conn_user: $(prefix + "User").value,
    };
    if (prefix === "ecMysql") p.conn_data_dir = $("ecMysqlDataDir").value;
    if (prefix === "ecRedis") p.conn_db = $("ecRedisDb").value;
    if (prefix === "ecCk") p.conn_db = $("ecCkDb").value;
    if (mode === "kubectl_exec") {
      p.namespace = $(prefix + "Ns").value;
      p.pod = $(prefix + "Pod").value;
      p.container = $(prefix + "Container").value;
    }
    if (mode === "ssh") {
      p.ssh_host = $(prefix + "SshHost").value;
      p.ssh_user = $(prefix + "SshUser").value;
      p.ssh_port = $(prefix + "SshPort").value;
    }
    const pass = $(prefix + "Pass").value;
    if (pass) p.conn_password = pass;
    if ($(prefix + "Clear").checked) p.clear_password = true;
    return p;
  }
  function clickhouseCapacityPayload() {
    const p = {
      username: $("ecCkCapUser").value,
      nodes: ckNodesFromTextarea(),
      insecure: $("ecCkCapInsecure").checked,
    };
    const pass = $("ecCkCapPass").value;
    if (pass) p.password = pass;
    if ($("ecCkCapClear").checked) p.clear_password = true;
    return p;
  }
  function prometheusPayload() {
    const p = {
      prom_url: $("ecPromUrl").value.trim(),
      prom_user: $("ecPromUser").value.trim(),
      prom_verify_tls: $("ecPromVerify").checked,
    };
    if ($("ecPromPass").value) p.prom_password = $("ecPromPass").value;
    if ($("ecPromToken").value) p.prom_token = $("ecPromToken").value;
    if ($("ecPromClearPass").checked) p.clear_prom_password = true;
    if ($("ecPromClearToken").checked) p.clear_prom_token = true;
    return p;
  }
  $("envConnTabs").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-econn-tab]");
    if (b) connShowTab(b.dataset.econnTab);
  });
  $("envConnEnv").addEventListener("change", () => {
    state.connEnvId = $("envConnEnv").value;
    state.connView = null;
    loadEnvConnections();
  });
  $("ecSshForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    saveConn("ssh", {
      ssh: {
        enabled: $("ecSshEnabled").checked,
        user: $("ecSshUser").value,
        port: $("ecSshPort").value,
        hosts: $("ecSshHosts").value,
      },
      component_ssh: {
        host: $("ecSshComponentHost").value,
        user: "",
        port: "",
      },
    }, "ecSshMsg", "ecSshSave", "SSH 配置已保存", "ecSshForm");
  });
  $("ecKubeForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    saveConn("kube", { kube: {
      enabled: $("ecKubeEnabled").checked,
      host: $("ecKubeHost").value,
      kubectl: $("ecKubectlPath").value,
      kubeconfig: $("ecKubeconfigPath").value,
      context: $("ecKubeContext").value,
    } }, "ecKubeMsg", "ecKubeSave", "Kubernetes 配置已保存", "ecKubeForm");
  });
  $("ecMysqlForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    saveConn("component", {
      key: "mysql", component: componentPayload("ecMysql"),
    }, "ecMysqlMsg", "ecMysqlSave", "MySQL 连接已保存", "ecMysqlForm");
  });
  $("ecRedisForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    saveConn("component", {
      key: "redis", component: componentPayload("ecRedis"),
    }, "ecRedisMsg", "ecRedisSave", "Redis 连接已保存", "ecRedisForm");
  });
  $("ecCkForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    saveConn("component", {
      key: "clickhouse", component: componentPayload("ecCk"),
    }, "ecCkMsg", "ecCkSave", "组件监控 ClickHouse 连接已保存", "ecCkForm");
  });
  $("ecCkCapForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    let cap;
    try { cap = clickhouseCapacityPayload(); }
    catch (e) { connMsg("ecCkCapMsg", "保存失败：" + e.message, "err-text"); return; }
    saveConn("clickhouse_capacity", { capacity: cap },
      "ecCkCapMsg", "ecCkCapSave", "容量分析 ClickHouse 连接已保存", "ecCkCapForm");
  });
  $("ecPromForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    saveConn("prometheus", { prometheus: prometheusPayload() },
      "ecPromMsg", "ecPromSave", "Prometheus 连接已保存", "ecPromForm");
  });
  ["ecMysql", "ecRedis", "ecCk"].forEach((prefix) => {
    $(prefix + "Mode").addEventListener("change", () => syncComponentMode(prefix));
  });

  // --------------------------------------------------------------- alert push
  function rcptMsg(t, err) { const m = $("rcptMsg"); m.textContent = t; m.className = err ? "mono-msg err-text" : "mono-msg ok-text"; }
  function resetRcptForm() {
    state.editingRcptId = null;
    $("rcptForm").reset();
    $("rEnabled").checked = true;
    $("rcptSave").textContent = "添加接收人";
    $("rcptCancel").hidden = true;
    $("rcptMsg").textContent = ""; $("rcptMsg").className = "mono-msg";
  }
  function renderRcpts() {
    $("rcptList").innerHTML = (state.rcpts || []).map((r) => `
      <div class="env-item" data-id="${esc(r.id)}">
        <div>
          <div class="en">${esc(r.name || "(未命名)")} ${r.enabled ? "" : '<span style="color:var(--dim);font-size:10px">已停用</span>'}</div>
          <div class="eb">${esc(r.email)}</div>
        </div>
        <div class="et"></div>
        <button data-act="edit">编辑</button>
        <button data-act="del" class="danger">删除</button>
      </div>`).join("") || '<div class="empty">还没有接收人，请在下方添加</div>';
  }
  function fillAlertPush(j) {
    const sm = j.smtp || {};
    $("sHost").value = sm.host || "";
    $("sPort").value = sm.port || 465;
    $("sSecurity").value = sm.security || "ssl";
    $("sUser").value = sm.username || "";
    $("sFrom").value = sm.from || "";
    $("sFromName").value = sm.fromName || "";
    $("sSubject").value = sm.subjectPrefix || "";
    $("sPass").value = "";
    $("sPass").placeholder = sm.passwordSet ? "已设置，留空则不修改" : "SMTP 密码/授权码";
    state.rcpts = j.recipients || [];
    renderRcpts();
  }
  async function loadAlertPush() {
    try { fillAlertPush(await (await fetch("/api/alert-push", { cache: "no-store" })).json()); } catch (e) {}
  }
  $("smtpForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const smtp = {
      host: $("sHost").value.trim(), port: Number($("sPort").value || 465), security: $("sSecurity").value,
      username: $("sUser").value.trim(), from: $("sFrom").value.trim(),
      fromName: $("sFromName").value.trim(), subjectPrefix: $("sSubject").value.trim(),
    };
    if ($("sPass").value) smtp.password = $("sPass").value;
    $("smtpMsg").textContent = "保存中…"; $("smtpMsg").className = "mono-msg";
    try {
      const r = await fetch("/api/alert-push", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ smtp: smtp }) });
      const j = await r.json();
      if (!j.ok) { $("smtpMsg").textContent = "保存失败：" + (j.error || ""); $("smtpMsg").className = "mono-msg err-text"; return; }
      fillAlertPush(j);
      $("smtpMsg").textContent = "已保存"; $("smtpMsg").className = "mono-msg ok-text";
    } catch (err) { $("smtpMsg").textContent = "保存失败：" + err.message; $("smtpMsg").className = "mono-msg err-text"; }
  });
  $("smtpTest").addEventListener("click", async () => {
    const m = $("smtpMsg");
    m.textContent = "正在发送测试邮件（使用已保存的 SMTP 配置）…"; m.className = "mono-msg";
    try {
      const r = await fetch("/api/alert-push/test", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const j = await r.json();
      if (!j.ok) { m.textContent = j.error || "测试失败"; m.className = "mono-msg err-text"; return; }
      m.textContent = "测试成功：" + (j.message || "测试邮件已发送"); m.className = "mono-msg ok-text";
    } catch (e) { m.textContent = "测试失败：" + e.message; m.className = "mono-msg err-text"; }
  });
  async function saveRcpts(next) {
    const r = await fetch("/api/alert-push", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ recipients: next }) });
    const j = await r.json();
    if (!j.ok) throw new Error(j.error || "保存失败");
    state.rcpts = j.recipients || [];
    renderRcpts();
  }
  $("rcptList").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-act]");
    if (!b) return;
    const item = b.closest(".env-item");
    const id = item.getAttribute("data-id");
    if (b.dataset.act === "edit") {
      const r = state.rcpts.find((x) => x.id === id);
      if (!r) return;
      state.editingRcptId = id;
      $("rName").value = r.name || "";
      $("rEmail").value = r.email || "";
      $("rEnabled").checked = r.enabled !== false;
      $("rcptSave").textContent = "保存修改";
      $("rcptCancel").hidden = false;
      rcptMsg("正在编辑 " + r.email, false);
    } else if (b.dataset.act === "del") {
      if (!confirm("确定删除接收人 " + id + " 吗？")) return;
      try { await saveRcpts(state.rcpts.filter((x) => x.id !== id)); rcptMsg("已删除", false); if (state.editingRcptId === id) resetRcptForm(); }
      catch (err) { rcptMsg("删除失败：" + err.message, true); }
    }
  });
  $("rcptCancel").addEventListener("click", () => resetRcptForm());
  $("rcptForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const name = $("rName").value.trim(), email = $("rEmail").value.trim(), enabled = $("rEnabled").checked;
    if (!email) { rcptMsg("请填写邮箱", true); return; }
    let next;
    if (state.editingRcptId) {
      next = state.rcpts.map((r) => r.id === state.editingRcptId ? { ...r, name: name, email: email, enabled: enabled } : r);
    } else {
      next = state.rcpts.concat([{ id: "r" + Date.now().toString(36), name: name, email: email, enabled: enabled }]);
    }
    try { await saveRcpts(next); resetRcptForm(); rcptMsg("接收人已保存", false); }
    catch (err) { rcptMsg("保存失败：" + err.message, true); }
  });

  // --------------------------------------------------------------- password
  $("pwdForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const m = $("pwdMsg");
    const oldp = $("pwdOld").value, newp = $("pwdNew").value, new2 = $("pwdNew2").value;
    if (!oldp || !newp) { m.textContent = "请填写原密码和新密码"; m.className = "mono-msg err-text"; return; }
    if (newp.length < 6) { m.textContent = "新密码至少 6 位"; m.className = "mono-msg err-text"; return; }
    if (newp !== new2) { m.textContent = "两次输入的新密码不一致"; m.className = "mono-msg err-text"; return; }
    m.textContent = "提交中…"; m.className = "mono-msg";
    try {
      const r = await fetch("/api/auth/password", { method: "POST", headers: { "Content-Type": "application/json" },
                                                     body: JSON.stringify({ oldPassword: oldp, newPassword: newp }) });
      const j = await r.json();
      if (!j.ok) { m.textContent = "修改失败：" + (j.error || ""); m.className = "mono-msg err-text"; return; }
      $("pwdForm").reset();
      m.textContent = "密码已修改"; m.className = "mono-msg ok-text";
    } catch (e) { m.textContent = "修改失败：" + e.message; m.className = "mono-msg err-text"; }
  });

  // --------------------------------------------------------------- Windows service
  function svcMsg(text, cls) {
    const m = $("svcMsg");
    m.textContent = text;
    m.className = "mono-msg" + (cls ? " " + cls : "");
  }
  async function postJson(url, body) {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    let j = {};
    try { j = await r.json(); } catch (e) { }
    if (!r.ok || j.ok === false) throw new Error(j.error || ("请求失败 " + r.status));
    return j;
  }
  async function loadServiceStatus() {
    const tab = $("homeServiceTab");
    try {
      const j = await (await fetch("/api/service/status", { cache: "no-store" })).json();
      state.service = j;
      if (!j.available) {
        tab.hidden = true;
        if (tab.classList.contains("active")) showTab("env");
        return;
      }
      tab.hidden = false;
      $("svcStatus").textContent = j.state === "running" ? "运行中" : (j.state || "—");
      $("svcStatus").className = j.state === "running" ? "svc-ok" : "";
      $("svcAddr").textContent = (j.host || "") + ":" + (j.port || "");
      $("svcData").textContent = j.dataDir || "";
      $("svcHost").value = j.host || "";
      if (document.activeElement !== $("svcPortInput")) $("svcPortInput").value = j.port || "";
    } catch (e) {
      tab.hidden = true;
      if (tab.classList.contains("active")) showTab("env");
    }
  }
  async function waitServiceRestarted(beforeService, seconds) {
    if (!beforeService || !beforeService.startedAt) return false;
    for (let i = 0; i < seconds; i++) {
      await sleep(1000);
      try {
        const r = await fetch("/api/service/status", { cache: "no-store" });
        if (!r.ok) continue;
        const j = await r.json();
        if (j.available && (j.pid !== beforeService.pid || j.startedAt !== beforeService.startedAt)) return true;
      } catch (e) { }
    }
    return false;
  }
  $("svcRestartBtn").addEventListener("click", async () => {
    if (!confirm("确定重启服务吗？页面会短暂断开后自动恢复。")) return;
    svcMsg("提交中…", "");
    $("svcRestartBtn").disabled = true;
    try {
      let before = state.service;
      try { before = await (await fetch("/api/service/status", { cache: "no-store" })).json(); } catch (e) { }
      const j = await postJson("/api/service/action", { action: "restart" });
      svcMsg(j.message || "正在重启服务…", "");
      if (await waitServiceRestarted(before, 45)) {
        svcMsg("服务已重启", "ok-text");
        await loadServiceStatus();
      } else {
        svcMsg("服务尚未恢复，请查看日志或用托盘图标检查。", "err-text");
      }
    } catch (e) {
      svcMsg("重启失败：" + e.message, "err-text");
    } finally {
      $("svcRestartBtn").disabled = false;
    }
  });
  $("svcStopBtn").addEventListener("click", async () => {
    if (!confirm("确定停止服务吗？当前页面会立即断开，之后只能通过系统托盘图标或 Windows 服务管理器重新启动。")) return;
    svcMsg("正在停止服务…", "");
    try {
      const j = await postJson("/api/service/action", { action: "stop" });
      svcMsg(j.message || "正在停止服务，页面会断开…", "err-text");
    } catch (e) {
      svcMsg("停止失败：" + e.message, "err-text");
    }
  });
  $("svcPortForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const port = Number($("svcPortInput").value);
    const msg = $("svcPortMsg");
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      msg.textContent = "端口必须在 1-65535 之间";
      msg.className = "mono-msg err-text";
      return;
    }
    if (!confirm("保存后服务会重启并切换到端口 " + port + "，当前页面会断开。继续吗？")) return;
    msg.textContent = "提交中…";
    msg.className = "mono-msg";
    try {
      const j = await postJson("/api/service/port", { port: port });
      const url = location.protocol + "//" + location.hostname + ":" + j.port + "/";
      msg.innerHTML = '正在重启，新地址：<a href="' + esc(url) + '" target="_blank" rel="noopener">' + esc(url) + "</a>";
      msg.className = "mono-msg";
    } catch (e) {
      msg.textContent = "修改失败：" + e.message;
      msg.className = "mono-msg err-text";
    }
  });

  function openEnvSetup() {
    resetEnvForm();
    openHome(true);
    showTab("env");
    try {
      if (window.history && history.replaceState) history.replaceState(null, "", location.pathname);
    } catch (e) {}
    setTimeout(() => {
      const first = $("fName");
      if (!first) return;
      try { first.scrollIntoView({ block: "center", behavior: "smooth" }); } catch (e) {}
      try { first.focus({ preventScroll: true }); } catch (e) { try { first.focus(); } catch (e2) {} }
    }, 80);
  }
  window.DFHomeSettings = { openEnvSetup };
  try {
    if (new URLSearchParams(location.search).get("setup") === "env") setTimeout(openEnvSetup, 0);
  } catch (e) {}

})();
