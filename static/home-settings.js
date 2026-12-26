(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const state = { envs: [], envId: "", editingEnvId: null, rcpts: [], editingRcptId: null, service: null };
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  // --------------------------------------------------------------- modal
  function showTab(name) {
    document.querySelectorAll("#homeSettingsTabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
    document.querySelectorAll("#homeModal .tab-pane").forEach((p) => { p.hidden = p.dataset.pane !== name; });
  }
  function openHome(show) {
    $("homeModal").hidden = !show;
    if (show) {
      showTab("env");
      syncThemeRadios();
      loadEnvsForModal();
      loadAlertPush();
      loadServiceStatus();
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
    renderEnvList();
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
      fmsg("已保存", false);
      if (tid) {
        try {
          const tj = await (await fetch(`/api/envs/${tid}/test`, { method: "POST" })).json();
          fmsg(tj.ok ? "已保存 ✓ " + tj.message : "已保存，但连接测试失败：" + (tj.error || ""), !tj.ok);
        } catch (err) { fmsg("已保存，但连接测试失败：" + err.message, true); }
      }
    } catch (err) { fmsg("保存失败：" + err.message, true); }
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
