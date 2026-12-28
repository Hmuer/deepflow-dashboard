(() => {
  "use strict";
  // 功能页标题下拉切换（按首页三类分组）：业务观测 / 运营观测 / 运维工具。
  // 页面只需在标题 h1 上加 data-feature-nav，脚本会把它变成下拉按钮，无需返回首页。
  const FEATURES = [
    { href: "/business-wall.html", label: "业务全景状态", group: "业务观测" },
    { href: "/dashboard.html", label: "业务健康看板", group: "业务观测" },
    { href: "/probe.html", label: "链路主动拨测", group: "业务观测" },
    { href: "/operations.html", label: "平台运营分析", group: "运营观测" },
    { href: "/environment.html", label: "平台运行状态", group: "运营观测" },
    { href: "/resource.html", label: "资源资产清单", group: "运营观测" },
    { href: "/npb-check.html", label: "流量分发分析", group: "运维工具" },
    { href: "/inspection.html", label: "系统状态巡检", group: "运维工具" },
    { href: "/changes.html", label: "版本变更比对", group: "运维工具" },
    { href: "/ops-npb.html", label: "分发策略导入导出", group: "运维工具" },
    { href: "/ops-cloud.html", label: "云资源录入", group: "运维工具" },
    { href: "/ops-agents.html", label: "采集器批量升级", group: "运维工具" },
    { href: "/ops-install.html", label: "采集器安装", group: "运维工具" },
    { href: "/ops-storage.html", label: "ClickHouse 容量分析", group: "运维工具" },
    { href: "/ops-key.html", label: "云平台密钥解密", group: "运维工具" },
    { href: "/component-monitor.html", label: "开源组件监控", group: "运维工具" },
  ];
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const path = location.pathname.replace(/\/+$/, "") || "/";
  const current = FEATURES.find((f) => f.href === path);

  document.querySelectorAll("h1[data-feature-nav]").forEach((h1) => {
    const label = current ? current.label : h1.textContent.trim();
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = "featureTrigger";
    btn.className = "feature-trigger";
    btn.title = "切换功能";
    btn.setAttribute("aria-haspopup", "true");
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-controls", "featureMenu");
    btn.innerHTML = '<span class="feature-label">' + esc(label) + '</span><span class="feature-caret" aria-hidden="true">▾</span>';

    const menu = document.createElement("nav");
    menu.id = "featureMenu";
    menu.className = "feature-menu";
    menu.hidden = true;
    menu.setAttribute("aria-label", "切换功能");
    menu.innerHTML = FEATURES.map((f, i) => {
      const prev = FEATURES[i - 1];
      const head = !prev || prev.group !== f.group
        ? '<div class="feature-menu-group" role="presentation">' + esc(f.group) + '</div>'
        : '';
      return head + '<a href="' + f.href + '" data-group="' + esc(f.group) + '"' +
        (f.href === path ? ' class="active" aria-current="page"' : '') + '>' + esc(f.label) + '</a>';
    }).join("");

    h1.textContent = "";
    h1.append(btn, menu);

    const close = () => {
      menu.hidden = true;
      btn.setAttribute("aria-expanded", "false");
    };
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (menu.hidden) {
        menu.hidden = false;
        btn.setAttribute("aria-expanded", "true");
      } else {
        close();
      }
    });
    document.addEventListener("click", (e) => {
      if (!h1.contains(e.target)) close();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !menu.hidden) {
        close();
        btn.focus();
      }
    });
  });
})();
