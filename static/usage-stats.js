// 当前平台使用统计弹窗（0.417）
// - 首页页脚 #homeUsage 的 .js-usage-total 显示 payload.today.actions_total（今日总动作数）
// - 点击打开 #usageModal，按范围请求 GET /api/usage-stats?range=today|7d|30d|all
// - 原生 JS、无外部依赖；失败显示错误 + 重试；全 0 如实显示 0 并保留口径说明
// - 关闭方式：× / 点击遮罩 / Esc；关闭后焦点回到入口；不干扰 #homeModal 与 help.js 的 #helpModal
(() => {
  "use strict";

  const RANGE_KEYS = ["today", "7d", "30d", "all"];
  const RANGE_LABELS = { today: "今日", "7d": "近 7 天", "30d": "近 30 天", all: "全部" };
  const MAIL_ORDER = ["report", "inspection", "test"];
  const MAIL_LABELS = { report: "报表推送", inspection: "巡检结果推送", test: "SMTP 测试" };
  // API 正常始终返回 notes；仅在字段缺失时兜底，不写死版本号（版本由 GET /api/usage-stats 的 notes 动态给出）。
  const DEFAULT_NOTES = [
    "模块点击与邮件推送自本版本上线起开始累计；巡检与拨测已导入平台现有历史记录并持续累计。",
    "模块点击量按进入功能页面的次数统计：首页卡片、标题功能菜单和直接访问均计入，刷新页面计 1 次。",
    "邮件推送量按成功发送的推送次数统计（一次发送给多个收件人计 1 次），收件人按人次统计；失败发送不计入。",
    "巡检次数按已保存的巡检记录统计（手动 / 定时）；拨测次数按任务 × 节点的执行记录统计（含启动失败）。",
    "统计范围为当前工作台全部已配置环境；「最近使用 / 最近推送」为累计最近时间，不受当前时间范围影响。",
  ];

  const state = {
    open: false,
    range: "today",
    seq: 0,
    footerSeqApplied: 0,
    status: "idle",
    hasData: false,
    lastFocus: null,
  };

  const els = {};

  // --------------------------------------------------------------- helpers
  function $(id) {
    return document.getElementById(id);
  }

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (m) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[m]));
  }

  function toNum(value, fallback) {
    if (value == null || value === "") return fallback;
    const n = Number(value);
    return isFinite(n) ? n : fallback;
  }

  function toCount(value) {
    return Math.max(0, Math.round(toNum(value, 0)));
  }

  function toShare(value) {
    const n = toNum(value, 0);
    return Math.max(0, Math.min(100, n));
  }

  function fmtInt(value) {
    const v = Math.round(toNum(value, 0));
    const s = String(Math.abs(v));
    return (v < 0 ? "-" : "") + s.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  }

  function fmtPct(value) {
    return toShare(value).toFixed(1) + "%";
  }

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  function fmtTime(ts, withSeconds) {
    const n = toNum(ts, 0);
    if (!(n > 0)) return "—";
    const d = new Date(n * 1000);
    if (isNaN(d.getTime())) return "—";
    const base = d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) +
      " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes());
    return withSeconds ? base + ":" + pad2(d.getSeconds()) : base;
  }

  function safeHref(href) {
    if (typeof href !== "string") return "";
    // 仅允许站内绝对路径，拒绝 javascript: / 协议相对地址
    return /^\/(?!\/)[A-Za-z0-9_\-\/.]*$/.test(href) ? href : "";
  }

  function focusEl(el) {
    if (!el || typeof el.focus !== "function") return;
    try {
      el.focus({ preventScroll: true });
    } catch (e) {
      try { el.focus(); } catch (e2) {}
    }
  }

  function helpModalOpen() {
    const help = document.getElementById("helpModal");
    return !!(help && !help.hidden);
  }

  // --------------------------------------------------------------- footer
  function todayActions(data) {
    if (!data || typeof data !== "object") return null;
    const t = data.today;
    if (t && typeof t === "object") {
      if (t.actions_total != null && t.actions_total !== "" && isFinite(Number(t.actions_total))) {
        return Math.max(0, Math.round(Number(t.actions_total)));
      }
      const keys = ["module_clicks", "mail_pushes", "inspections", "probes"];
      if (keys.some((k) => t[k] != null)) return keys.reduce((sum, k) => sum + toCount(t[k]), 0);
    }
    if (data.range && data.range.key === "today" && data.totals && typeof data.totals === "object") {
      if (data.totals.actions_total != null && data.totals.actions_total !== "" && isFinite(Number(data.totals.actions_total))) {
        return Math.max(0, Math.round(Number(data.totals.actions_total)));
      }
      return ["module_clicks", "mail_pushes", "inspections", "probes"].reduce((sum, k) => sum + toCount(data.totals[k]), 0);
    }
    return null;
  }

  function setFooterTotal(total) {
    const raw = String(total);
    document.querySelectorAll(".js-usage-total").forEach((el) => {
      el.textContent = raw;
      el.setAttribute("data-value", raw);
    });
    if (!els.usageBtn) return;
    const pretty = fmtInt(total);
    els.usageBtn.title = "当前平台使用统计：今日总动作 " + pretty + " 次（模块点击 / 邮件推送 / 巡检 / 拨测）；点击查看今日 / 近 7 天 / 近 30 天 / 全部明细";
    els.usageBtn.setAttribute("aria-label", "当前平台使用统计：今日总动作 " + pretty + " 次，点击查看详情");
    els.usageBtn.setAttribute("data-today-actions", raw);
  }

  function markFooterFailed() {
    if (!els.usageBtn) return;
    if (els.usageBtn.getAttribute("data-today-actions") != null) return;
    els.usageBtn.title = "当前平台使用统计：今日总动作加载失败，点击打开弹窗重试";
    els.usageBtn.setAttribute("aria-label", "当前平台使用统计：今日总动作暂不可用，点击打开弹窗重试");
  }

  function updateFooter(data, reqId) {
    const total = todayActions(data);
    if (total == null) return;
    if (reqId < state.footerSeqApplied) return;
    state.footerSeqApplied = reqId;
    setFooterTotal(total);
  }

  // --------------------------------------------------------------- request
  function parseJsonSafe(text) {
    if (!text) return null;
    try {
      return JSON.parse(text);
    } catch (e) {
      return null;
    }
  }

  function requestUsage(rangeKey) {
    const reqId = ++state.seq;
    const url = "/api/usage-stats?range=" + encodeURIComponent(rangeKey);
    const promise = fetch(url, {
      cache: "no-store",
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    }).then((res) => res.text().then((text) => {
      const data = parseJsonSafe(text);
      if (!res.ok) {
        const err = new Error((data && (data.error || data.message)) || ("HTTP " + res.status));
        err.status = res.status;
        throw err;
      }
      if (!data || typeof data !== "object") {
        const err = new Error("接口返回数据格式异常（非 JSON）");
        err.code = "badjson";
        throw err;
      }
      if (data.ok === false) {
        const err = new Error(data.error || "统计接口返回失败");
        err.status = res.status;
        throw err;
      }
      if (!data.totals || typeof data.totals !== "object") {
        const err = new Error("接口返回数据格式异常（缺少 totals）");
        err.code = "badpayload";
        throw err;
      }
      return data;
    })).then((data) => {
      // 任何范围响应都带回 today，可同步刷新页脚；旧请求不覆盖更新值
      updateFooter(data, reqId);
      return data;
    });
    return { reqId, promise };
  }

  function describeError(err) {
    if (!err) return "未知错误，请稍后重试。";
    if (err.status === 401) return "登录状态已失效，请重新登录后再试。";
    if (err.status === 403) return "当前账号没有查看使用统计的权限。";
    if (err.status === 404) return "使用统计接口暂不可用（/api/usage-stats 未就绪）。";
    if (err.status) {
      const msg = String(err.message || "").trim();
      return "服务返回错误（HTTP " + err.status + "）" +
        (msg && msg.indexOf("HTTP ") !== 0 ? "：" + msg : "");
    }
    if (err.code === "badjson" || err.code === "badpayload") return String(err.message || "接口返回数据格式异常。");
    if (err.name === "TypeError" || /failed to fetch|networkerror|network request failed|load failed/i.test(String(err.message || ""))) {
      return "网络异常，无法连接服务，请检查网络后重试。";
    }
    return String(err.message || "未知错误，请稍后重试。");
  }

  // --------------------------------------------------------------- metadata
  function formatRange(range, fallbackKey) {
    const r = range && typeof range === "object" ? range : {};
    const key = r.key || fallbackKey;
    const label = r.label || RANGE_LABELS[key] || "";
    if (r.is_all) return (label ? label + " · " : "") + "全部累计";
    const from = r.from_date ? String(r.from_date) : "";
    const to = r.to_date ? String(r.to_date) : "";
    if (from && to) return (label ? label + " · " : "") + (from === to ? from : from + " ~ " + to);
    if (from) return (label ? label + " · " : "") + from + " 起";
    return label || "—";
  }

  function renderMeta(data, range) {
    const scope = data.scope && typeof data.scope === "object" ? data.scope : {};
    const envRaw = scope.env_count;
    const envCount = envRaw != null && envRaw !== "" && isFinite(Number(envRaw)) ? Math.max(0, Math.round(Number(envRaw))) : null;
    const scopeLabel = scope.label ? String(scope.label) : "全部环境";
    els.metaRange.textContent = formatRange(range, state.range);
    els.metaScope.textContent = scopeLabel + (envCount == null ? " · —" : " · " + fmtInt(envCount) + " 个");
    els.metaSince.textContent = data.tracking_since_text
      ? String(data.tracking_since_text)
      : (toNum(data.tracking_since, 0) > 0 ? fmtTime(data.tracking_since) : "—");
    let gen = toNum(data.generated_at, 0);
    if (!(gen > 0) && data.generated_at_ms != null) gen = toNum(data.generated_at_ms, 0) / 1000;
    els.metaUpdated.textContent = gen > 0 ? fmtTime(gen, true) : "—";
    els.metaRange.title = "当前选择的时间范围（本地自然日）；「最近使用 / 最近推送」为累计最近时间，不受范围影响";
    els.metaScope.title = "统计范围为当前工作台全部已配置环境";
    els.metaSince.title = "统计起始时间：模块点击与邮件推送自该时间起累计；巡检与拨测包含已回填的历史记录";
    els.metaUpdated.title = gen > 0 ? "本次统计生成时间：" + fmtTime(gen, true) : "";
  }

  // --------------------------------------------------------------- KPI
  function availabilityText(probes) {
    const raw = probes && probes.availability;
    if (raw == null || raw === "" || !isFinite(Number(raw))) return "—";
    return Math.max(0, Number(raw)).toFixed(2) + "%";
  }

  function todaySuffix(rangeKey, todayObj, key) {
    if (rangeKey === "today") return "";
    if (!todayObj || todayObj[key] == null) return "";
    return " · 今日 " + fmtInt(toCount(todayObj[key]));
  }

  function setKpi(valId, subId, value, subText) {
    const valEl = $(valId);
    if (valEl) {
      valEl.textContent = fmtInt(value);
      valEl.setAttribute("data-value", String(toCount(value)));
    }
    const subEl = $(subId);
    if (subEl) subEl.textContent = subText;
  }

  function renderKpis(data, totals, todayObj, modules, rangeKey) {
    const mail = data.mail && typeof data.mail === "object" ? data.mail : {};
    const ins = data.inspections && typeof data.inspections === "object" ? data.inspections : {};
    const pr = data.probes && typeof data.probes === "object" ? data.probes : {};

    const modClicks = toCount(totals.module_clicks);
    const mailPushes = toCount(totals.mail_pushes);
    const insTotal = toCount(totals.inspections);
    const probeTotal = toCount(totals.probes);

    const activeMods = modules.filter((m) => toCount(m && m.clicks) > 0).length;
    const modCount = modules.length || 16;
    const modSub = modCount + " 个功能模块 · 有点击 " + fmtInt(activeMods) + " 个" +
      todaySuffix(rangeKey, todayObj, "module_clicks");

    const mailRcpts = mail.recipients != null ? toCount(mail.recipients) : toCount(totals.mail_recipients);
    const mailSub = "收件人次 " + fmtInt(mailRcpts) + todaySuffix(rangeKey, todayObj, "mail_pushes");

    const insSub = "手动 " + fmtInt(toCount(ins.manual)) +
      " · 定时 " + fmtInt(toCount(ins.schedule)) +
      " · 异常 " + fmtInt(toCount(ins.bad_runs)) +
      " / 提醒 " + fmtInt(toCount(ins.warn_runs)) +
      todaySuffix(rangeKey, todayObj, "inspections");

    const probeSub = "成功 " + fmtInt(toCount(pr.ok)) +
      " · 失败 " + fmtInt(toCount(pr.fail)) +
      " · 启动失败 " + fmtInt(toCount(pr.start_fail)) +
      " · 可用率 " + availabilityText(pr) +
      todaySuffix(rangeKey, todayObj, "probes");

    setKpi("usageKpiModules", "usageKpiModulesSub", modClicks, modSub);
    setKpi("usageKpiMail", "usageKpiMailSub", mailPushes, mailSub);
    setKpi("usageKpiInspect", "usageKpiInspectSub", insTotal, insSub);
    setKpi("usageKpiProbes", "usageKpiProbesSub", probeTotal, probeSub);
  }

  // --------------------------------------------------------------- modules
  function buildGroups(data, modules, totals) {
    const raw = Array.isArray(data.module_groups) ? data.module_groups : [];
    const total = totals && totals.module_clicks != null
      ? toCount(totals.module_clicks)
      : modules.reduce((sum, m) => sum + toCount(m.clicks), 0);
    const map = {};
    const order = [];

    function ensure(name, meta) {
      if (!map[name]) {
        map[name] = {
          name: name,
          clicks: meta && meta.clicks != null ? toCount(meta.clicks) : null,
          share: meta && meta.share != null ? toShare(meta.share) : null,
          items: [],
        };
        order.push(name);
      }
      return map[name];
    }

    raw.forEach((g) => {
      if (!g || typeof g !== "object" || !g.name) return;
      ensure(String(g.name), g);
    });
    modules.forEach((m) => {
      const gname = m.group ? String(m.group) : "其他";
      ensure(gname, null).items.push(m);
    });

    const result = [];
    order.forEach((name) => {
      const g = map[name];
      if (!g.items.length) return;
      const clicks = g.clicks != null ? g.clicks : g.items.reduce((sum, m) => sum + toCount(m.clicks), 0);
      const share = g.share != null
        ? g.share
        : (total > 0 ? Math.max(0, Math.min(100, clicks * 100 / total)) : 0);
      result.push({ name: name, clicks: clicks, share: share, items: g.items });
    });
    return result;
  }

  function moduleRowHtml(m, modTotal) {
    const clicks = toCount(m.clicks);
    const share = m.share != null
      ? toShare(m.share)
      : (modTotal > 0 ? Math.max(0, Math.min(100, clicks * 100 / modTotal)) : 0);
    const label = String(m.label || m.key || "未命名模块");
    const href = safeHref(m.href);
    const last = toCount(m.last_at);
    const lastText = last > 0 ? "最近 " + fmtTime(last) : "最近 —";
    const lastTitle = last > 0 ? "最近使用：" + fmtTime(last, true) : "从未使用";
    const nameHtml = href
      ? '<a class="usage-mod-name" href="' + esc(href) + '" title="进入' + esc(label) + '">' + esc(label) + "</a>"
      : '<span class="usage-mod-name" title="' + esc(label) + '">' + esc(label) + "</span>";
    return '<div class="usage-mod"' + (clicks === 0 ? ' data-zero="1"' : "") +
      ' data-module="' + esc(String(m.key || "")) + '">' +
      '<div class="usage-mod-top">' + nameHtml +
      '<span class="usage-mod-count"><b>' + fmtInt(clicks) + "</b> 次</span>" +
      '<span class="usage-mod-share">' + fmtPct(share) + "</span></div>" +
      '<div class="usage-mod-bottom"><span class="usage-mod-bar" aria-hidden="true"><i style="width:' + share.toFixed(1) + '%"></i></span>' +
      '<span class="usage-mod-last" title="' + esc(lastTitle) + '">' + esc(lastText) + "</span></div>" +
      "</div>";
  }

  function renderModules(groups, modules, modTotal) {
    els.modulesMeta.textContent = "共 " + fmtInt(modTotal) + " 次 · " + (modules.length || 16) + " 个模块";
    if (!groups.length) {
      els.modules.innerHTML = '<div class="usage-inline-empty">暂无模块点击明细</div>';
      return;
    }
    els.modules.innerHTML = groups.map((g) => {
      const rows = g.items.map((m) => moduleRowHtml(m, modTotal)).join("");
      return '<div class="usage-group" data-group="' + esc(g.name) + '">' +
        '<div class="usage-group-head"><span class="usage-group-name">' + esc(g.name) + "</span>" +
        '<span class="usage-group-meta">' + fmtInt(g.clicks) + " 次 · " + fmtPct(g.share) + "</span></div>" +
        '<div class="usage-mod-list">' + rows + "</div></div>";
    }).join("");
  }

  // --------------------------------------------------------------- mail
  function mailOrder(item) {
    const idx = MAIL_ORDER.indexOf(item && item.key);
    return idx < 0 ? MAIL_ORDER.length : idx;
  }

  function mailSplit(it) {
    if (it.key === "report") {
      return "定时 " + fmtInt(toCount(it.schedule)) + " · 手动 " + fmtInt(toCount(it.manual));
    }
    if (it.key === "inspection") {
      return "自动 " + fmtInt(toCount(it.auto)) + " · 手动 " + fmtInt(toCount(it.manual));
    }
    if (it.schedule != null || it.manual != null) {
      return "定时 " + fmtInt(toCount(it.schedule)) + " · 手动 " + fmtInt(toCount(it.manual));
    }
    if (it.auto != null) {
      return "自动 " + fmtInt(toCount(it.auto)) + " · 手动 " + fmtInt(toCount(it.manual));
    }
    return "";
  }

  function renderMail(data) {
    const mail = data.mail && typeof data.mail === "object" ? data.mail : {};
    const items = (Array.isArray(mail.items) ? mail.items : [])
      .filter((it) => it && typeof it === "object")
      .slice()
      .sort((a, b) => mailOrder(a) - mailOrder(b));
    const total = mail.total != null ? toCount(mail.total) : items.reduce((sum, it) => sum + toCount(it.count), 0);
    const rcpts = mail.recipients != null ? toCount(mail.recipients) : items.reduce((sum, it) => sum + toCount(it.recipients), 0);
    els.mailMeta.textContent = "共 " + fmtInt(total) + " 次 · 收件 " + fmtInt(rcpts) + " 人次";
    if (!items.length) {
      els.mail.innerHTML = '<div class="usage-inline-empty">暂无邮件推送明细</div>';
      return;
    }
    els.mail.innerHTML = items.map((it) => {
      const label = String(it.label || MAIL_LABELS[it.key] || it.key || "邮件推送");
      const count = toCount(it.count);
      const itemRcpts = toCount(it.recipients);
      const split = mailSplit(it);
      const last = toCount(it.last_at);
      const lastText = last > 0 ? "最近 " + fmtTime(last) : "最近 —";
      const lastTitle = last > 0 ? "最近推送：" + fmtTime(last, true) : "从未推送";
      return '<div class="usage-mail-item" data-mail="' + esc(String(it.key || "")) + '">' +
        '<div class="usage-mail-row1"><span class="usage-mail-label">' + esc(label) + "</span>" +
        '<span class="usage-mail-count"><b>' + fmtInt(count) + "</b> 次</span></div>" +
        '<div class="usage-mail-row2"><span class="usage-mail-rcpt">收件 <b>' + fmtInt(itemRcpts) + "</b> 人次</span>" +
        (split ? '<span class="usage-mail-split">' + esc(split) + "</span>" : "") +
        '<span class="usage-mail-last" title="' + esc(lastTitle) + '">' + esc(lastText) + "</span></div></div>";
    }).join("");
  }

  // --------------------------------------------------------------- inspections & probes
  function kvItem(label, value, cls, title) {
    const c = cls ? " " + cls : "";
    const t = title ? ' title="' + esc(title) + '"' : "";
    return '<div class="usage-kv-item"><span class="usage-kv-k">' + esc(label) + "</span>" +
      '<b class="usage-kv-v' + c + '"' + t + ">" + esc(value) + "</b></div>";
  }

  function renderInspect(data) {
    const ins = data.inspections && typeof data.inspections === "object" ? data.inspections : {};
    const total = toCount(ins.total);
    const manual = toCount(ins.manual);
    const schedule = toCount(ins.schedule);
    const bad = toCount(ins.bad_runs);
    const warn = toCount(ins.warn_runs);
    const last = toCount(ins.last_at);
    els.inspectMeta.textContent = "共 " + fmtInt(total) + " 次";
    els.inspect.innerHTML = '<div class="usage-kv">' + [
      kvItem("巡检次数", fmtInt(total)),
      kvItem("手动", fmtInt(manual)),
      kvItem("定时", fmtInt(schedule)),
      kvItem("异常运行", fmtInt(bad), bad > 0 ? "is-bad" : ""),
      kvItem("提醒运行", fmtInt(warn), warn > 0 ? "is-warn" : ""),
      kvItem("最近巡检", last > 0 ? fmtTime(last) : "—", "is-time" + (last > 0 ? "" : " is-dim"),
        last > 0 ? "最近巡检：" + fmtTime(last, true) : "暂无巡检记录"),
    ].join("") + "</div>";
  }

  function renderProbes(data) {
    const pr = data.probes && typeof data.probes === "object" ? data.probes : {};
    const total = toCount(pr.total);
    const startFail = toCount(pr.start_fail);
    const exec = pr.exec != null ? toCount(pr.exec) : Math.max(0, total - startFail);
    const ok = toCount(pr.ok);
    const fail = pr.fail != null ? toCount(pr.fail) : Math.max(0, exec - ok);
    const tasks = toCount(pr.tasks);
    const enabled = toCount(pr.enabled_tasks);
    const last = toCount(pr.last_at);
    const hasAvail = pr.availability != null && pr.availability !== "" && isFinite(Number(pr.availability));
    const availVal = hasAvail ? Math.max(0, Number(pr.availability)) : null;
    const availText = availVal == null ? "—" : availVal.toFixed(2) + "%";
    const availCls = availVal == null ? "is-dim" : (availVal >= 99 ? "is-ok" : (availVal >= 95 ? "is-warn" : "is-bad"));
    els.probesMeta.textContent = "共 " + fmtInt(total) + " 次 · 有效 " + fmtInt(exec) + " 次";
    els.probes.innerHTML = '<div class="usage-kv">' + [
      kvItem("执行次数", fmtInt(total)),
      kvItem("有效执行", fmtInt(exec), "", "有效执行 = 执行次数 − 启动失败"),
      kvItem("成功", fmtInt(ok), ok > 0 ? "is-ok" : ""),
      kvItem("失败", fmtInt(fail), fail > 0 ? "is-bad" : ""),
      kvItem("启动失败", fmtInt(startFail), startFail > 0 ? "is-warn" : ""),
      kvItem("可用率", availText, availCls, availVal == null ? "暂无有效执行记录" : "可用率 = 成功 / 有效执行 × 100%"),
      kvItem("任务（启用 / 总）", fmtInt(enabled) + " / " + fmtInt(tasks), "", "当前拨测任务快照，不受时间范围影响"),
      kvItem("最近执行", last > 0 ? fmtTime(last) : "—", "is-time" + (last > 0 ? "" : " is-dim"),
        last > 0 ? "最近执行：" + fmtTime(last, true) : "暂无拨测执行记录"),
    ].join("") + "</div>";
  }

  // --------------------------------------------------------------- notes / empty
  function renderNotes(data) {
    let notes = [];
    if (Array.isArray(data.notes)) {
      notes = data.notes.filter((n) => typeof n === "string" && n.trim() !== "");
    }
    if (!notes.length) notes = DEFAULT_NOTES.slice();
    els.notes.innerHTML = notes.map((n) => "<li>" + esc(n) + "</li>").join("");
  }

  function renderEmpty(data, totals, range) {
    const zero = toCount(totals.module_clicks) === 0 &&
      toCount(totals.mail_pushes) === 0 &&
      toCount(totals.inspections) === 0 &&
      toCount(totals.probes) === 0;
    if (!zero) {
      els.empty.hidden = true;
      els.empty.textContent = "";
      return;
    }
    const label = formatRange(range, state.range);
    els.empty.textContent = "当前范围（" + label + "）内暂无使用记录：下方各项计数均为真实 0 值，并非加载失败；统计口径见文末说明。";
    els.empty.hidden = false;
  }

  // --------------------------------------------------------------- render states
  function syncRangeTabs() {
    const tabs = els.rangeButtons || [];
    let active = null;
    tabs.forEach((btn) => {
      const on = btn.getAttribute("data-range") === state.range;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
      btn.tabIndex = on ? 0 : -1;
      if (on) active = btn;
    });
    if (els.body && active) els.body.setAttribute("aria-labelledby", active.id);
  }

  function setLoadingUI(show, keepBody) {
    els.loading.hidden = !show;
    els.dialog.setAttribute("aria-busy", show ? "true" : "false");
    if (show) {
      els.error.hidden = true;
      els.status.textContent = "加载中…";
      els.refresh.disabled = true;
      els.refresh.classList.add("is-loading");
      if (keepBody && state.hasData && !els.body.hidden) {
        els.body.classList.add("is-loading");
        els.body.setAttribute("aria-busy", "true");
      } else {
        els.body.hidden = true;
        els.body.classList.remove("is-loading");
        els.body.removeAttribute("aria-busy");
      }
    } else {
      els.body.classList.remove("is-loading");
      els.body.removeAttribute("aria-busy");
      els.refresh.disabled = false;
      els.refresh.classList.remove("is-loading");
    }
  }

  function render(data) {
    const activeBefore = document.activeElement;
    const restoreFocus = activeBefore === els.retry || activeBefore === document.body ||
      activeBefore === els.loading || !els.dialog.contains(activeBefore);

    setLoadingUI(false);
    els.error.hidden = true;
    els.body.hidden = false;

    const totals = data.totals && typeof data.totals === "object" ? data.totals : {};
    const todayObj = data.today && typeof data.today === "object" ? data.today : {};
    const range = data.range && typeof data.range === "object" ? data.range : {};
    const modules = (Array.isArray(data.modules) ? data.modules : []).filter((m) => m && typeof m === "object");

    // 以服务端实际返回的范围为准（例如非法 range 回退 today）
    if (range.key && RANGE_KEYS.indexOf(range.key) >= 0 && range.key !== state.range) {
      state.range = range.key;
      syncRangeTabs();
    }
    const rangeKey = range.key || state.range;

    renderMeta(data, range);
    renderKpis(data, totals, todayObj, modules, rangeKey);

    const groups = buildGroups(data, modules, totals);
    const modTotal = totals.module_clicks != null
      ? toCount(totals.module_clicks)
      : modules.reduce((sum, m) => sum + toCount(m.clicks), 0);
    renderModules(groups, modules, modTotal);
    renderMail(data);
    renderInspect(data);
    renderProbes(data);
    renderNotes(data);
    renderEmpty(data, totals, range);

    state.status = "ok";
    state.hasData = true;
    els.status.textContent = "已更新";

    if (state.open && restoreFocus) {
      const tab = (els.rangeButtons || []).filter((b) => b.getAttribute("data-range") === state.range)[0];
      focusEl(tab || els.close || els.dialog);
    }
  }

  function renderError(err) {
    setLoadingUI(false);
    els.body.hidden = true;
    els.error.hidden = false;
    els.errorText.textContent = "加载失败：" + describeError(err);
    els.status.textContent = "加载失败";
    state.status = "error";
    state.hasData = false;
    if (state.open && !els.dialog.contains(document.activeElement)) focusEl(els.dialog);
  }

  // --------------------------------------------------------------- open / close
  function loadRange(rangeKey) {
    if (!state.open) return;
    const req = requestUsage(rangeKey);
    state.status = "loading";
    setLoadingUI(true, state.hasData);
    req.promise.then((data) => {
      if (req.reqId !== state.seq || !state.open) return;
      render(data);
    }).catch((err) => {
      if (req.reqId !== state.seq || !state.open) return;
      renderError(err);
    });
  }

  function activateRange(key) {
    if (RANGE_KEYS.indexOf(key) < 0) return;
    if (key === state.range && (state.status === "ok" || state.status === "loading")) return;
    state.range = key;
    syncRangeTabs();
    loadRange(key);
  }

  function openUsage() {
    if (state.open || !els.modal) return;
    state.open = true;
    state.range = "today";
    state.hasData = false;
    state.status = "idle";
    state.lastFocus = document.activeElement && document.activeElement !== document.body
      ? document.activeElement
      : els.usageBtn;

    syncRangeTabs();
    els.loading.hidden = true;
    els.error.hidden = true;
    els.errorText.textContent = "加载失败";
    els.body.hidden = true;
    els.body.classList.remove("is-loading");
    els.body.removeAttribute("aria-busy");
    els.empty.hidden = true;
    els.refresh.disabled = false;
    els.refresh.classList.remove("is-loading");
    els.status.textContent = "";
    els.metaRange.textContent = "—";
    els.metaScope.textContent = "—";
    els.metaSince.textContent = "—";
    els.metaUpdated.textContent = "—";

    els.modal.hidden = false;
    els.modal.scrollTop = 0;
    els.body.scrollTop = 0;
    els.usageBtn.setAttribute("aria-expanded", "true");
    focusEl(els.dialog);
    loadRange("today");
  }

  function closeUsage() {
    if (!state.open) return;
    state.open = false;
    state.seq += 1; // 使进行中的弹窗响应失效（仍可更新页脚）
    state.status = "idle";
    els.modal.hidden = true;
    els.loading.hidden = true;
    els.error.hidden = true;
    els.body.hidden = true;
    els.body.classList.remove("is-loading");
    els.body.removeAttribute("aria-busy");
    els.refresh.disabled = false;
    els.refresh.classList.remove("is-loading");
    els.status.textContent = "";
    els.dialog.setAttribute("aria-busy", "false");
    els.usageBtn.setAttribute("aria-expanded", "false");
    const target = state.lastFocus && document.contains(state.lastFocus) ? state.lastFocus : els.usageBtn;
    state.lastFocus = null;
    focusEl(target);
  }

  // --------------------------------------------------------------- keyboard / focus
  function trapFocus(e) {
    if (!state.open) return;
    const focusables = Array.from(els.dialog.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )).filter((el) => !el.hidden && el.offsetParent !== null && el.getAttribute("aria-hidden") !== "true");
    if (!focusables.length) {
      e.preventDefault();
      focusEl(els.dialog);
      return;
    }
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (e.shiftKey) {
      if (active === first || active === els.dialog || !els.dialog.contains(active)) {
        e.preventDefault();
        focusEl(last);
      }
    } else if (active === last || !els.dialog.contains(active)) {
      e.preventDefault();
      focusEl(first);
    }
  }

  function onDocKeydown(e) {
    if (!state.open) return;
    if (e.key === "Escape") {
      // 帮助手册叠在上层时先让 help.js 处理 Esc
      if (helpModalOpen()) return;
      if (e.defaultPrevented) return;
      e.preventDefault();
      closeUsage();
      return;
    }
    if (e.key === "Tab") trapFocus(e);
  }

  function onRangesKeydown(e) {
    const tabs = els.rangeButtons || [];
    const idx = tabs.indexOf(document.activeElement);
    if (idx < 0) return;
    let next = -1;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") next = (idx + 1) % tabs.length;
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") next = (idx - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = tabs.length - 1;
    if (next < 0) return;
    e.preventDefault();
    focusEl(tabs[next]);
    activateRange(tabs[next].getAttribute("data-range"));
  }

  // --------------------------------------------------------------- init
  function cacheEls() {
    els.usageBtn = $("homeUsage");
    els.modal = $("usageModal");
    els.dialog = els.modal ? els.modal.querySelector(".usage-modal") : null;
    els.close = $("usageClose");
    els.closeBtn = $("usageCloseBtn");
    els.ranges = $("usageRanges");
    els.rangeButtons = Array.from(document.querySelectorAll("#usageRanges .usage-range"));
    els.status = $("usageStatus");
    els.refresh = $("usageRefresh");
    els.metaRange = $("usageMetaRange");
    els.metaScope = $("usageMetaScope");
    els.metaSince = $("usageMetaSince");
    els.metaUpdated = $("usageMetaUpdated");
    els.loading = $("usageLoading");
    els.error = $("usageError");
    els.errorText = $("usageErrorText");
    els.retry = $("usageRetry");
    els.body = $("usageBody");
    els.empty = $("usageEmpty");
    els.modulesMeta = $("usageModulesMeta");
    els.modules = $("usageModules");
    els.mailMeta = $("usageMailMeta");
    els.mail = $("usageMail");
    els.inspectMeta = $("usageInspectMeta");
    els.inspect = $("usageInspect");
    els.probesMeta = $("usageProbesMeta");
    els.probes = $("usageProbes");
    els.notes = $("usageNotes");
  }

  function bindEvents() {
    els.usageBtn.addEventListener("click", openUsage);
    els.close.addEventListener("click", closeUsage);
    els.closeBtn.addEventListener("click", closeUsage);
    els.modal.addEventListener("click", (e) => {
      if (e.target === els.modal) closeUsage();
    });
    els.ranges.addEventListener("click", (e) => {
      const btn = e.target.closest ? e.target.closest(".usage-range") : null;
      if (!btn || !els.ranges.contains(btn)) return;
      activateRange(btn.getAttribute("data-range"));
    });
    els.ranges.addEventListener("keydown", onRangesKeydown);
    els.refresh.addEventListener("click", () => {
      if (state.open && state.status !== "loading") loadRange(state.range);
    });
    els.retry.addEventListener("click", () => {
      if (state.open && state.status !== "loading") loadRange(state.range);
    });
    document.addEventListener("keydown", onDocKeydown);
  }

  function init() {
    cacheEls();
    if (!els.usageBtn) return;
    if (!els.modal || !els.dialog || !els.body || !els.loading || !els.error || !els.ranges ||
        !els.status || !els.refresh || !els.close || !els.closeBtn || !els.retry || !els.notes) {
      // 首页标记不完整时仍尽量刷新页脚数字，不阻塞其他功能
      loadFooter();
      return;
    }
    bindEvents();
    loadFooter();
  }

  function loadFooter() {
    const req = requestUsage("today");
    req.promise.catch(() => {
      if (req.reqId >= state.footerSeqApplied) markFooterFailed();
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
