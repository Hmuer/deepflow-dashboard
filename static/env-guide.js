(() => {
  "use strict";
  // 无环境引导：首页显示接入步骤；功能页显示引导层，避免把“未配置数据源”误认为功能故障。
  // 环境新增/删除后，home-settings.js 会派发 df:envs-changed，首页提示会即时出现或消失。
  const path = location.pathname.replace(/\/+$/, "") || "/";
  const isHome = path === "/" || path === "/index.html";
  const MASK_ID = "envGuideMask";
  let homeGuideRendered = false;
  let gateRendered = false;

  const icon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    + '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/></svg>';

  function guideHtml(mode) {
    const gate = mode === "gate";
    const first = gate
      ? ["打开环境管理", "点击「去创建环境」回到功能首页，系统设置会直接打开「环境管理」页签。"]
      : ["打开环境管理", "点击右上角「系统设置」→「环境管理」，或直接点下方「去添加环境」。"];
    return ''
      + '<div class="env-guide-kicker">' + (gate ? "DEEPFLOW ACCESS · 尚未接入环境" : "GETTING STARTED · 接入数据源") + '</div>'
      + '<div class="env-guide-main">'
      + '  <span class="env-guide-mark">' + icon + '</span>'
      + '  <div class="env-guide-copy">'
      + '    <h2>' + (gate ? "先接入 DeepFlow 环境，再看这里的数据" : "还没有配置 DeepFlow 环境") + '</h2>'
      + '    <p class="env-guide-lead">' + (gate
        ? "当前工作台还没有配置任何环境，这个功能暂时没有可展示的数据。请先创建一个 DeepFlow 连接，通常一分钟内即可完成。"
        : "工作台的数据来自 DeepFlow。完成一次环境接入后，业务看板、运营分析、平台巡检等功能会自动使用这份连接。") + '</p>'
      + '  </div>'
      + '</div>'
      + '<ol class="env-guide-steps" aria-label="创建环境步骤">'
      + '  <li><div class="env-guide-step-no">STEP 01</div><b>' + first[0] + '</b><p>' + first[1] + '</p></li>'
      + '  <li><div class="env-guide-step-no">STEP 02</div><b>填写 DeepFlow 连接</b><p>填写环境名称，选择 V7.x.x 或 V6.6.9，再填 DeepFlow 地址和端口；按平台配置选择 API Key 或账号密码。</p></li>'
      + '  <li><div class="env-guide-step-no">STEP 03</div><b>保存并测试连接</b><p>点击「保存并测试」。连接成功后关闭设置' + (gate ? "，再回到本功能查看数据。" : "，就可以从下方功能卡片开始使用。") + '</p></li>'
      + '</ol>'
      + '<p class="env-guide-note"><span>从哪里获取</span><span>登录你的 DeepFlow 控制台，准备平台的访问地址；认证可使用 API Key，或平台上具备查询权限的账号和密码。</span></p>'
      + '<div class="env-guide-actions">'
      + (gate
        ? '<a class="env-guide-btn env-guide-btn-primary" href="/?setup=env">去创建环境 <span class="env-guide-arrow" aria-hidden="true">→</span></a>'
        : '<button type="button" class="env-guide-btn env-guide-btn-primary" data-env-guide-setup>去添加环境 <span class="env-guide-arrow" aria-hidden="true">→</span></button>')
      + '  <button type="button" class="env-guide-btn env-guide-btn-ghost" data-env-guide-help>查看帮助手册</button>'
      + (gate && document.getElementById("installPkgManageBtn")
        ? '<button type="button" class="env-guide-btn env-guide-btn-ghost" data-env-guide-install-pkgs>先管理安装包（无需环境）</button>'
        : '')
      + (gate ? '<a class="env-guide-link" href="/">先返回工作台</a>' : '')
      + '</div>';
  }

  function openHelpFromGuide() {
    const btn = document.getElementById("readmeBtn") || document.getElementById("homeReadmeBtn");
    if (btn) btn.click();
  }

  function ensureHomeGuide() {
    const host = document.getElementById("homeEnvGuide");
    if (!host) return null;
    if (!homeGuideRendered) {
      host.innerHTML = guideHtml("home");
      host.addEventListener("click", (e) => {
        if (e.target.closest("[data-env-guide-setup]")) {
          if (window.DFHomeSettings && typeof window.DFHomeSettings.openEnvSetup === "function") {
            window.DFHomeSettings.openEnvSetup();
          } else {
            location.href = "/?setup=env";
          }
        } else if (e.target.closest("[data-env-guide-help]")) {
          openHelpFromGuide();
        }
      });
      homeGuideRendered = true;
    }
    return host;
  }

  function renderGate() {
    if (gateRendered || isHome) return;
    const mask = document.createElement("div");
    mask.id = MASK_ID;
    mask.className = "env-guide-mask";
    mask.setAttribute("role", "dialog");
    mask.setAttribute("aria-modal", "true");
    mask.setAttribute("aria-labelledby", "envGuideTitle");
    const art = document.createElement("section");
    art.className = "env-guide env-guide-gate";
    art.innerHTML = guideHtml("gate");
    const title = art.querySelector("h2");
    if (title) title.id = "envGuideTitle";
    mask.appendChild(art);
    mask.addEventListener("click", (e) => {
      if (e.target.closest("[data-env-guide-help]")) {
        openHelpFromGuide();
      } else if (e.target.closest("[data-env-guide-install-pkgs]")) {
        // 安装包管理不依赖 DeepFlow 环境：直接打开安装包弹窗（#installPkgModal z-index 48 高于本引导层 45）。
        const pkgBtn = document.getElementById("installPkgManageBtn");
        if (pkgBtn) pkgBtn.click();
      }
    });
    document.body.appendChild(mask);
    document.body.classList.add("env-guide-open");
    gateRendered = true;
  }

  function apply(envs) {
    if (!Array.isArray(envs)) return;
    if (isHome) {
      document.querySelectorAll(".js-env-count").forEach((el) => { el.textContent = String(envs.length); });
      const host = ensureHomeGuide();
      if (host) host.hidden = envs.length !== 0;
      return;
    }
    if (!envs.length) renderGate();
  }

  window.addEventListener("df:envs-changed", (e) => {
    if (e && e.detail) apply(e.detail.envs);
  });
  window.DFEnvGuide = { apply };

  fetch("/api/envs", { cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null))
    .then((j) => { if (j && Array.isArray(j.envs)) apply(j.envs); })
    .catch(() => {});
})();
