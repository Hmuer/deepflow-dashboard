(() => {
  "use strict";
  const PAGE_T0 = performance.now();

  const PROTO = {
    20: "HTTP", 21: "HTTP2", 40: "Dubbo", 41: "gRPC", 43: "SofaRPC",
    44: "FastCGI", 45: "bRPC", 46: "Tars", 49: "Triple", 60: "MySQL",
    61: "PostgreSQL", 62: "Oracle", 63: "Dameng", 80: "Redis", 81: "MongoDB",
    82: "Memcached", 100: "Kafka", 101: "MQTT", 102: "AMQP", 103: "OpenWire",
    104: "NATS", 105: "Pulsar", 106: "ZMTP", 107: "RocketMQ", 108: "WebSphereMQ",
    120: "DNS", 121: "TLS", 122: "Ping",
  };
  const NS = "http://www.w3.org/2000/svg";
  const PALETTES = {
    dark: {
      request: "#6ab8ff", error: "#ff6470", p95: "#b8a1ff", retrans: "#ffb45c", zero: "#52d6e0",
      ok: "#6fe39a", accent: "#7cc4ff", axis: "#8494a8", errorAxis: "#ff8f96", text: "#dbe4ee",
      tipBg: "#0b1418", tipBorder: "rgba(150,195,180,.4)", ringTrack: "rgba(255,255,255,.06)",
      hoverLine: "rgba(255,255,255,.25)", defaultStroke: "rgba(255,255,255,.4)",
      cmpLine: "rgba(150,175,205,.55)",
      cmpReq: "rgba(106,184,255,.5)", cmpErr: "rgba(255,100,112,.5)",
      cmpP95: "rgba(184,161,255,.5)", cmpRetr: "rgba(255,180,92,.45)",
      bandErr: "rgba(255,100,112,.15)", bandWarn: "rgba(255,180,92,.14)", bandInfo: "rgba(124,196,255,.12)",
      cat: ["#6ab8ff", "#b8a1ff", "#6fe39a", "#ffb45c", "#ff6470", "#52d6e0", "#d4e157"],
    },
    light: {
      request: "#1668d6", error: "#d53844", p95: "#6b46e5", retrans: "#b86a00", zero: "#0b8b99",
      ok: "#15803d", accent: "#0a63c9", axis: "#5c6b80", errorAxis: "#c62f3c", text: "#16202e",
      tipBg: "#ffffff", tipBorder: "rgba(20,40,70,.35)", ringTrack: "rgba(20,40,70,.10)",
      hoverLine: "rgba(20,40,70,.35)", defaultStroke: "rgba(20,40,70,.35)",
      cmpLine: "rgba(20,40,70,.45)",
      cmpReq: "rgba(22,104,214,.45)", cmpErr: "rgba(213,56,68,.45)",
      cmpP95: "rgba(107,70,229,.45)", cmpRetr: "rgba(184,106,0,.45)",
      bandErr: "rgba(213,56,68,.14)", bandWarn: "rgba(184,106,0,.14)", bandInfo: "rgba(22,104,214,.12)",
      cat: ["#1668d6", "#6b46e5", "#15803d", "#b86a00", "#c62f3c", "#0b8b99", "#6b6f1f"],
    },
  };
  const themeMode = () => (document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark");
  const pal = () => PALETTES[themeMode()];
  let COLORS = pal().cat;

  const THEME_KEY = "df_theme";
  function themeChoice() {
    try { return localStorage.getItem(THEME_KEY) || "auto"; } catch (e) { return "auto"; }
  }
  function applyTheme(choice) {
    const resolved = choice === "auto"
      ? (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")
      : choice;
    document.documentElement.setAttribute("data-theme", resolved);
    document.documentElement.setAttribute("data-theme-choice", choice);
    try { localStorage.setItem(THEME_KEY, choice); } catch (e) {}
    COLORS = pal().cat;
    if (state && state.data) {
      renderHealth(state.data); renderSummary(state.data); renderKpis(state.data);
      renderIssues(state.data); renderCharts(state.data); renderServices(state.data);
      renderProtocols(state.data);
    }
  }

  function syncThemeRadios() {
    const c = themeChoice();
    document.querySelectorAll('input[name="themeOpt"]').forEach((r) => { r.checked = (r.value === c); });
    const m = document.getElementById("themeMsg");
    if (m) { m.textContent = ""; m.className = ""; }
  }

  // 自动刷新设置（存 localStorage；默认 开启 + 300 秒）
  const REFRESH_KEY = "df_refresh";
  const REFRESH_DEFAULT_SEC = 300;
  function refreshCfg() {
    try {
      const j = JSON.parse(localStorage.getItem(REFRESH_KEY) || "null");
      if (j && typeof j === "object") {
        const sec = parseInt(j.sec, 10);
        if (sec >= 5 && sec <= 3600) {
          // 旧版本默认 60 秒；没有版本标记的 60 秒配置按旧默认迁移到 300 秒
          const migrated = (j.ver !== 2 && sec === 60) ? REFRESH_DEFAULT_SEC : sec;
          return { on: j.on !== false, sec: migrated };
        }
        return { on: j.on !== false, sec: REFRESH_DEFAULT_SEC };
      }
    } catch (e) {}
    return { on: true, sec: REFRESH_DEFAULT_SEC };
  }
  function updateRefreshText() {
    const el = $("refreshText");
    if (!el) return;
    if (state.loading) { el.textContent = "刷新中…"; return; }
    el.textContent = state.refreshOn ? (state.timer + "s 后刷新") : "自动刷新已关";
  }
  function syncRefreshForm() {
    document.querySelectorAll('input[name="refreshOpt"]').forEach((r) => {
      r.checked = (r.value === (state.refreshOn ? "on" : "off"));
    });
    $("refreshSec").value = state.refreshSec;
    const m = $("refreshMsg");
    if (m) { m.textContent = ""; m.className = ""; }
  }

  let state = { minutes: 60, timer: 300, refreshOn: true, refreshSec: 300, data: null, envs: [], envId: null, loading: false,
                biz: "", service: "", serviceOptions: [], bizList: [], custom: null, cmp: "", http: null, httpSel: { code: null, bucket: null }, mysql: null, mysqlSel: { code: null, bucket: null }, editingEnvId: null, firstLoad: true,
                loadSeq: 0, resToken: { http: 0, mysql: 0 }, lastLoadAt: 0 };
  let timerId = null;
  // 业务全景状态 / 服务墙下钻：/dashboard.html?env=<id>&biz=<lcuuid|__unassigned__>&service=<name>
  let bootQs = null;
  try { bootQs = new URLSearchParams(location.search); } catch (e) { bootQs = null; }
  const bootEnvId = bootQs ? (bootQs.get("env") || "") : "";
  const bootBizId = bootQs ? (bootQs.get("biz") || "") : "";
  const bootServiceName = bootQs ? (bootQs.get("service") || "") : "";
  let bootEnvPending = bootEnvId;
  let bootBizPending = bootBizId;
  let bootServicePending = bootServiceName;

  const $ = (id) => document.getElementById(id);

  function el(tag, attrs, parent) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs || {}) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }

  function fmt(n, d = 0) {
    if (n === null || n === undefined || isNaN(n)) return "--";
    const a = Math.abs(n);
    if (a >= 1e9) return (n / 1e9).toFixed(1) + "B";
    if (a >= 1e6) return (n / 1e6).toFixed(1) + "M";
    if (a >= 1e3) return (n / 1e3).toFixed(a >= 1e4 ? 0 : 1) + "K";
    return n.toFixed(d);
  }
  function pct(arr, p) {
    if (!arr.length) return 0;
    const s = [...arr].sort((a, b) => a - b);
    const i = (s.length - 1) * p;
    const lo = Math.floor(i), hi = Math.ceil(i);
    return s[lo] + (s[hi] - s[lo]) * (i - lo);
  }
  function median(arr) {
    if (!arr.length) return 0;
    const s = [...arr].sort((a, b) => a - b);
    const m = Math.floor(s.length / 2);
    return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
  }
  function mad(arr) {
    const m = median(arr);
    return median(arr.map((v) => Math.abs(v - m)));
  }
  function zOf(v, arr) {
    const m = median(arr), d = mad(arr) || 1e-9;
    return 0.6745 * (v - m) / d;
  }
  const fmtPct = (v) => (v === null || v === undefined ? "--" : Number(v).toFixed(1) + "%");
  const fmtMs = (us) => {
    if (us === null || us === undefined) return "--";
    if (us >= 1e6) return (us / 1e6).toFixed(1) + " s";
    return (us / 1e3).toFixed(us >= 1e5 ? 0 : 1) + " ms";
  };
  const fmtBps = (b) => {
    if (b === null || b === undefined) return "--";
    if (b >= 1e9) return (b / 1e9).toFixed(1) + " GB/s";
    if (b >= 1e6) return (b / 1e6).toFixed(1) + " MB/s";
    if (b >= 1e3) return (b / 1e3).toFixed(1) + " KB/s";
    return b.toFixed(0) + " B/s";
  };
  const hhmm = (t) => {
    const d = new Date(t);
    return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  };
  const pad2 = (n) => String(n).padStart(2, "0");
  const fmtDT = (ms) => {
    const d = new Date(ms);
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  };
  const toLocalInput = (ms) => {
    const d = new Date(ms);
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  };
  const fromLocalInput = (v) => { const t = new Date(v).getTime(); return Number.isNaN(t) ? null : t; };

  function tickClock() {
    const el = $("clock");
    if (!el) return;
    const d = new Date();
    const wd = "日一二三四五六"[d.getDay()];
    el.textContent = `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ` +
      `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())} 周${wd}`;
  }

  function syncTimeInputs() {
    const now = Date.now();
    if (state.custom) {
      $("startInput").value = toLocalInput(state.custom.start);
      $("endInput").value = toLocalInput(state.custom.end);
    } else {
      $("endInput").value = toLocalInput(now);
      $("startInput").value = toLocalInput(now - state.minutes * 60000);
    }
    syncTimeLabel();
  }

  function compactRangeTxt(m) {
    if (m >= 1440 && m % 1440 === 0) return (m / 1440) + " 天";
    if (m >= 60 && m % 60 === 0) return (m / 60) + " 小时";
    return m + " 分钟";
  }

  function syncTimeLabel() {
    const el = $("timeLabel");
    if (!el) return;
    if (state.custom) {
      const a = new Date(state.custom.start), b = new Date(state.custom.end);
      const p = (n) => (n < 10 ? "0" : "") + n;
      el.textContent = "自定义 " + p(a.getMonth() + 1) + "-" + p(a.getDate()) + " " +
        p(a.getHours()) + ":" + p(a.getMinutes()) + " → " + p(b.getHours()) + ":" + p(b.getMinutes());
    } else {
      el.textContent = "最近 " + compactRangeTxt(state.minutes);
    }
  }

  // ---------------------------------------------------------------- kpi
  const KPI_DEF = [
    { key: "requests", label: "请求量 / 分", fmt: (v) => fmt(v), prev: "requests", good: "up" },
    { key: "error_ratio", label: "错误率", fmt: fmtPct, prev: "error_ratio", good: "down", pp: true },
    { key: "p95", label: "P95 时延", fmt: fmtMs, prev: "p95", good: "down" },
    { key: "timeouts", label: "超时 / 分", fmt: (v) => fmt(v), prev: "timeouts", good: "down" },
    { key: "throughput", label: "网络吞吐", fmt: fmtBps, prev: "throughput", good: "up" },
    { key: "retrans", label: "TCP 重传率", fmt: (v) => (v * 100).toFixed(2) + "%", prev: "retrans", good: "down" },
  ];

  function renderKpis(d) {
    const box = $("kpis");
    box.innerHTML = "";
    const alerted = new Set((d.issues || []).map((i) => i.metric));
    KPI_DEF.forEach((def) => {
      const v = d.kpi[def.key];
      const card = document.createElement("div");
      card.className = "kpi";
      if (alerted.has(def.key) && (d.issues || []).some((i) => i.metric === def.key && i.severity === "critical"))
        card.classList.add("alert");
      else if (alerted.has(def.key)) card.classList.add("warn");

      let deltaHtml = '<span class="delta">—</span>';
      if (def.prev && d.prev && d.prev[def.prev] != null && d.prev[def.prev] !== 0) {
        const p = d.prev[def.prev];
        const diff = def.pp ? v - p : ((v - p) / Math.abs(p)) * 100;
        const txt = def.pp ? `${diff >= 0 ? "+" : ""}${diff.toFixed(1)}pp` : `${diff >= 0 ? "+" : ""}${diff.toFixed(1)}%`;
        const good = def.good === "up" ? diff >= 0 : diff <= 0;
        deltaHtml = `<span class="delta ${good ? "up" : "down"}">${diff >= 0 ? "▲" : "▼"} ${txt} <span style="color:var(--muted)">vs 上一周期</span></span>`;
      }

      card.innerHTML = `
        <div class="label">${def.label}</div>
        <div class="value">${def.fmt(v)}</div>
        ${deltaHtml}
        <div class="spark"></div>`;
      box.appendChild(card);
      const pts = (d.series[def.key] || []).map((p) => p.v);
      sparkline(card.querySelector(".spark"), pts, alerted.has(def.key) ? pal().retrans : pal().request);
    });
  }

  function sparkline(host, values, color) {
    host.innerHTML = "";
    if (!values || values.length < 2) return;
    const w = host.clientWidth || 140, h = host.clientHeight || 34;
    const svg = el("svg", { viewBox: `0 0 ${w} ${h}`, preserveAspectRatio: "none" }, host);
    let capV = pct(values, 0.95);
    if (!(capV > 0)) capV = Math.max(...values);
    const clipped = values.map((v) => Math.min(v, capV));
    const min = Math.min(...clipped), max = Math.max(...clipped);
    const span = max - min || 1;
    const step = w / (values.length - 1);
    let d = "", area = `M0 ${h} `;
    clipped.forEach((v, i) => {
      const x = i * step, y = h - 3 - ((v - min) / span) * (h - 6);
      d += (i ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1) + " ";
    });
    area += d.replace(/^M/, "L") + `L${w} ${h} Z`;
    const gid = "sp" + Math.random().toString(36).slice(2, 8);
    const defs = el("defs", {}, svg);
    const lg = el("linearGradient", { id: gid, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    el("stop", { offset: "0%", "stop-color": color, "stop-opacity": 0.45 }, lg);
    el("stop", { offset: "100%", "stop-color": color, "stop-opacity": 0 }, lg);
    el("path", { d: area, fill: `url(#${gid})`, stroke: "none" }, svg);
    el("path", { d, fill: "none", stroke: color, "stroke-width": 1.6, "stroke-linejoin": "round" }, svg);
  }

  // ---------------------------------------------------------------- chart
  function lineChart(host, cfg) {
    host.innerHTML = "";
    const w = host.clientWidth || 600, h = host.clientHeight || 230;
    const m = { l: 52, r: cfg.rightAxis ? 54 : 14, t: 12, b: 24 };
    const svg = el("svg", { viewBox: `0 0 ${w} ${h}`, preserveAspectRatio: "none" }, host);
    const series = cfg.series.filter((s) => s.data && s.data.length);
    if (!series.length) {
      const t = el("text", { x: w / 2, y: h / 2, "text-anchor": "middle", fill: pal().axis, "font-size": 12 }, svg);
      t.textContent = "暂无数据";
      return;
    }
    const allT = series.flatMap((s) => s.data.map((p) => p.t));
    const leftSeries = series.filter((s) => s.axis !== "right");
    const rightSeries = series.filter((s) => s.axis === "right");
    const leftVals = (leftSeries.length ? leftSeries : series).flatMap((s) => s.data.map((p) => p.v));
    const rightVals = rightSeries.flatMap((s) => s.data.map((p) => p.v));
    const t0 = Math.min(...allT), t1 = Math.max(...allT);
    // robust scale: cap at the 95th percentile so a single spike can't flatten the chart
    const lmax = Math.max(...leftVals);
    let v1 = Math.min(lmax, Math.max(pct(leftVals, 0.95) * 1.25, 1e-9));
    let v0 = 0;
    let r1 = 1;
    if (rightVals.length) {
      const rmax = Math.max(...rightVals);
      r1 = Math.min(rmax, Math.max(pct(rightVals, 0.95) * 1.25, 1e-9));
    }
    let r0 = 0;
    const X = (t) => m.l + ((t - t0) / (t1 - t0 || 1)) * (w - m.l - m.r);
    const Y = (v, ax) => {
      const lo = ax === "right" ? r0 : v0;
      const hi = ax === "right" ? r1 : v1;
      const c = Math.max(lo, Math.min(hi, v));
      return h - m.b - ((c - lo) / (hi - lo || 1)) * (h - m.t - m.b);
    };

    const defs = el("defs", {}, svg);
    // anomaly event bands: translucent vertical span + a bright top edge
    (cfg.bands || []).forEach((b) => {
      const bx0 = Math.max(m.l, X(b.t0));
      const bx1 = Math.min(w - m.r, X(b.t1));
      if (bx1 <= bx0) return;
      el("rect", { x: bx0, y: m.t, width: Math.max(2, bx1 - bx0), height: h - m.t - m.b,
                   fill: b.color }, svg);
      el("line", { x1: bx0, x2: bx1, y1: m.t, y2: m.t, stroke: b.stroke || b.color,
                   "stroke-width": 2 }, svg);
    });
    for (let i = 0; i < 4; i++) {
      const y = m.t + ((h - m.t - m.b) / 4) * i;
      el("line", { x1: m.l, x2: w - m.r, y1: y, y2: y, class: "grid-line" }, svg);
      const val = v1 - ((v1 - v0) / 4) * i;
      const tx = el("text", { x: m.l - 8, y: y + 3, "text-anchor": "end", class: "axis", fill: pal().axis }, svg);
      tx.textContent = cfg.yFmt ? cfg.yFmt(val) : fmt(val);
    }
    for (let i = 0; i <= 4; i++) {
      const t = t0 + ((t1 - t0) / 4) * i;
      const tx = el("text", { x: X(t), y: h - 6, "text-anchor": "middle", class: "axis", fill: pal().axis }, svg);
      tx.textContent = hhmm(t);
    }
    if (rightVals.length) {
      for (let i = 0; i <= 4; i++) {
        const y = m.t + ((h - m.t - m.b) / 4) * i;
        const val = r1 - ((r1 - r0) / 4) * i;
        const tx = el("text", { x: w - m.r + 6, y: y + 3, "text-anchor": "start", class: "axis",
                                fill: pal().errorAxis }, svg);
        tx.textContent = (cfg.rightFmt || cfg.yFmt || fmt)(val);
      }
    }
    if (cfg.threshold) {
      const ty = Y(cfg.threshold.value, cfg.threshold.axis || "left");
      el("line", { x1: m.l, x2: w - m.r, y1: ty, y2: ty,
                   stroke: cfg.threshold.color || pal().defaultStroke,
                   "stroke-dasharray": "2 5", "stroke-width": 1 }, svg);
      const tt = el("text", { x: m.l + 4, y: Math.max(m.t + 9, ty - 4),
                              "text-anchor": "start", fill: cfg.threshold.color || pal().axis,
                              "font-size": 10.5 }, svg);
      tt.textContent = cfg.threshold.label || "基线";
    }
    (cfg.thresholds || []).forEach((th) => {
      const ty = Y(th.value, th.axis || "left");
      if (ty < m.t - 2 || ty > h - m.b + 2) return;   // 超出当前坐标范围就不画
      el("line", { x1: m.l, x2: w - m.r, y1: ty, y2: ty,
                   stroke: th.color || pal().defaultStroke,
                   "stroke-dasharray": "6 4", "stroke-width": 1, opacity: 0.85 }, svg);
      const tt = el("text", { x: w - m.r - 4, y: Math.max(m.t + 9, ty - 4),
                              "text-anchor": "end", fill: th.color || pal().axis,
                              "font-size": 10.5 }, svg);
      tt.textContent = th.label || "";
    });
    (cfg.markers || []).forEach((mk) => {
      const color = mk.color || pal().error;
      el("circle", { cx: X(mk.t), cy: Y(mk.v, mk.axis), r: 4.2, fill: "none",
                     stroke: color, "stroke-width": 1.6 }, svg);
      el("circle", { cx: X(mk.t), cy: Y(mk.v, mk.axis), r: 1.8, fill: color }, svg);
    });

    series.forEach((s, idx) => {
      const color = s.color || COLORS[idx % COLORS.length];
      const step = s.data.length > 1 ? (s.data[1].t - s.data[0].t) : 0;
      let d = "";
      s.data.forEach((p, i) => {
        d += (i ? "L" : "M") + X(p.t).toFixed(1) + " " + Y(p.v, s.axis).toFixed(1) + " ";
      });
      if (s.fill && !s.dashed) {
        const gid = "g" + Math.random().toString(36).slice(2, 8);
        const lg = el("linearGradient", { id: gid, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
        el("stop", { offset: "0%", "stop-color": color, "stop-opacity": 0.35 }, lg);
        el("stop", { offset: "100%", "stop-color": color, "stop-opacity": 0.02 }, lg);
        const lastX = X(s.data[s.data.length - 1].t);
        el("path", {
          d: d + `L${lastX.toFixed(1)} ${h - m.b} L${X(s.data[0].t).toFixed(1)} ${h - m.b} Z`,
          fill: `url(#${gid})`, stroke: "none",
        }, svg);
      }
      const path = el("path", {
        d: d.trim(), fill: "none", stroke: color,
        "stroke-width": s.width || 2, "stroke-linejoin": "round",
        "stroke-linecap": "round",
      }, svg);
      if (s.dashed) path.setAttribute("stroke-dasharray", "4 4");
      if (!s.dashed && s.data.length) {
        const lp = s.data[s.data.length - 1];
        el("circle", { cx: X(lp.t), cy: Y(lp.v, s.axis), r: 3.2, fill: color }, svg);
        el("circle", { cx: X(lp.t), cy: Y(lp.v, s.axis), r: 7, fill: "none", stroke: color, "stroke-opacity": 0.35 }, svg);
      }
    });

    // hover
    const hover = el("line", { y1: m.t, y2: h - m.b, stroke: pal().hoverLine, "stroke-dasharray": "3 3", opacity: 0 }, svg);
    const tip = document.createElement("div");
    tip.style.cssText = `position:absolute;pointer-events:none;background:${pal().tipBg};border:1px solid ${pal().tipBorder};border-radius:0;padding:6px 9px;font-family:var(--mono);font-size:10.5px;color:${pal().text};opacity:0;transition:opacity .12s;z-index:5;white-space:nowrap`;
    host.appendChild(tip);
    const primary = series[0];
    svg.addEventListener("mousemove", (ev) => {
      const rect = host.getBoundingClientRect();
      const px = ev.clientX - rect.left;
      if (px < m.l || px > w - m.r) { hover.setAttribute("opacity", 0); tip.style.opacity = 0; return; }
      const t = t0 + ((px - m.l) / (w - m.l - m.r)) * (t1 - t0);
      let best = primary.data[0], bd = Infinity;
      primary.data.forEach((p) => { const dd = Math.abs(p.t - t); if (dd < bd) { bd = dd; best = p; } });
      hover.setAttribute("x1", X(best.t)); hover.setAttribute("x2", X(best.t));
      hover.setAttribute("opacity", 1);
      let html = `<div style="color:${pal().axis}">${hhmm(best.t)}</div>`;
      series.forEach((s) => {
        if (s.dashed && s.data.length && best.t < s.data[0].t) return;
        let bp = s.data[0], dd0 = Infinity;
        s.data.forEach((p) => { const dd = Math.abs(p.t - best.t); if (dd < dd0) { dd0 = dd; bp = p; } });
        html += `<div style="margin-top:2px"><span style="display:inline-block;width:7px;height:7px;border-radius:2px;background:${s.color || pal().request};margin-right:5px"></span>${s.name} <b style="float:right;margin-left:10px">${s.fmt ? s.fmt(bp.v) : fmt(bp.v)}</b></div>`;
      });
      (cfg.bands || []).forEach((b) => {
        if (best.t >= b.t0 && best.t <= b.t1)
          html += `<div style="margin-top:3px;color:${b.stroke || pal().text}">▌异常：${b.label}</div>`;
      });
      tip.innerHTML = html;
      tip.style.opacity = 1;
      const tx = X(best.t);
      tip.style.left = Math.min(Math.max(tx - 50, 4), w - 150) + "px";
      tip.style.top = "8px";
    });
    svg.addEventListener("mouseleave", () => { hover.setAttribute("opacity", 0); tip.style.opacity = 0; });
  }

  function legend(host, items) {
    host.innerHTML = items.map((i) =>
      `<span><i style="background:${i.color}"></i>${i.name}</span>`).join("");
  }

  // ---------------------------------------------------------------- donut
  function donut(host, items, centerMain, centerSub) {
    host.innerHTML = "";
    if (!items.length) { host.innerHTML = '<div class="empty">暂无数据</div>'; return; }
    const w = 150, h = 150, r = 56, c = 2 * Math.PI * r;
    const svg = el("svg", { viewBox: `0 0 ${w} ${h}` }, host);
    const total = items.reduce((a, b) => a + b.value, 0) || 1;
    let off = 0;
    el("circle", { cx: 75, cy: 75, r, fill: "none", stroke: pal().ringTrack, "stroke-width": 16 }, svg);
    items.forEach((it, i) => {
      const frac = it.value / total;
      const len = c * frac;
      el("circle", {
        cx: 75, cy: 75, r, fill: "none",
        stroke: COLORS[i % COLORS.length], "stroke-width": 16,
        "stroke-dasharray": `${len} ${c - len}`,
        "stroke-dashoffset": -off, "stroke-linecap": "butt",
        transform: "rotate(-90 75 75)",
      }, svg);
      off += len;
    });
    const t1 = el("text", { x: 75, y: 71, "text-anchor": "middle", fill: pal().text, "font-size": 18, "font-weight": 700 }, svg);
    t1.textContent = centerMain != null ? centerMain : items.length;
    const t2 = el("text", { x: 75, y: 88, "text-anchor": "middle", fill: pal().axis, "font-size": 10 }, svg);
    t2.textContent = centerSub != null ? centerSub : "协议";
  }

  // ---------------------------------------------------------------- render
  const ISSUE_DIM_LABEL = {
    business: "业务维度", service: "服务维度", instance: "实例维度", global: "全局维度",
  };
  function issueDim(i) {
    return i.dimension || (i.instance ? "instance" : i.service ? "service"
      : i.business ? "business" : "global");
  }
  function issueGroup(i) {
    if (issueDim(i) === "instance" && i.instance)
      return i.service ? i.service + " / " + i.instance : i.instance;
    const g = i.service || i.business || "";
    return g && !i.title.includes(g) ? g : "";
  }

  function bizIdForName(name) {
    if (!name) return null;
    if (name === "未归属业务") return "__unassigned__";
    const b = (state.bizList || []).find((x) => x.name === name);
    return b ? b.id : null;
  }

  function issueNav(i, d) {
    if (issueDim(i) === "service" && i.service && state.biz)
      return { kind: "svc", name: i.service };
    if (issueDim(i) === "business" && d.group_mode === "business"
        && i.business && bizIdForName(i.business))
      return { kind: "biz", name: i.business };
    return null;
  }

  function issueTag(i, d) {
    const g = issueGroup(i);
    if (!g) return "";
    const dim = issueDim(i);
    let attrs = "";
    if (dim === "service" && i.service && state.biz)
      attrs = ` data-svc="${esc(i.service)}" title="点击只看该服务"`;
    else if (dim === "business" && d.group_mode === "business"
             && i.business && !state.biz && bizIdForName(i.business))
      attrs = ` data-biz="${esc(i.business)}" title="点击只看该业务"`;
    return `<span class="biz-tag"${attrs}>${esc(g)}</span>`;
  }

  function issueContributors(i) {
    const cs = i.contributors || [];
    if (!cs.length) return "";
    const label = cs[0].kind === "instance" ? "主要来源（实例）" : "主要来源（服务）";
    const chips = cs.map((c) => {
      // 渲染发生在 renderServiceSelect 之前，serviceOptions 可能还是上一轮的值；
      // 这里只按维度给出可点击样式，真正的服务是否存在由点击处理函数校验。
      const link = c.kind === "service" && state.biz;
      const attrs = link ? ` data-svc="${esc(c.name)}" title="点击只看该服务"` : "";
      const val = c.value_label
        ? `<span class="contrib-val">${esc(c.value_label)}</span>` : "";
      const share = c.share == null ? "" : `<b>${Number(c.share).toFixed(1)}%</b>`;
      return `<span class="contrib-tag${link ? " is-link" : ""}"${attrs}>${esc(c.name)}${share}${val}</span>`;
    }).join("");
    return `<div class="d contrib"><span class="contrib-head">${label}</span>${chips}</div>`;
  }

  // DeepFlow 下钻：业务 / 服务 / 实例的链接由后端按环境版本生成，前端只补当前
  // DeepFlow 地址和当前时间窗口（与页面看到的窗口一致）。
  function deepflowUrl(d, link) {
    if (!link || !window.DFDeepFlowLink) return "";
    const base = (d && d.environment && d.environment.base) || "";
    const win = d && d.window ? d.window : null;
    return window.DFDeepFlowLink.url(link, base, win);
  }

  function deepflowJumpHtml(d, link, subject) {
    const u = deepflowUrl(d, link);
    if (!u) return "";
    const label = (link && link.label) || "控制台";
    return `<a class="df-jump" href="${esc(u)}" target="_blank" rel="noopener noreferrer" title="${esc(
      "在 DeepFlow " + label + "中查看" + subject)}">DeepFlow ↗</a>`;
  }

  function issueDeepflowSubject(i) {
    const dim = issueDim(i);
    return dim === "instance" ? "该实例" : dim === "service" ? "该服务" : "该业务";
  }

  function renderServiceSelect(d) {
    const sel = $("svcSelect");
    const opts = d.service_options || [];
    const beforeSvc = state.service;
    if (!opts.length) {
      sel.hidden = true; sel.innerHTML = ""; state.service = ""; state.serviceOptions = [];
      if (beforeSvc) syncDashboardUrl();
      return;
    }
    state.serviceOptions = opts;
    if (state.service && !opts.includes(state.service)) state.service = "";
    sel.innerHTML = '<option value="">全部服务（汇总）</option>' +
      opts.map((n) => `<option value="${esc(n)}">${esc(n)}</option>`).join("");
    sel.value = state.service;
    sel.hidden = false;
    if (state.service !== beforeSvc) syncDashboardUrl();
  }

  function renderIssues(d) {
    const box = $("issueList");
    const issues = d.issues || [];
    const cntEl = $("issueCount");
    if (cntEl) cntEl.textContent = "共 " + issues.length + " 条";
    if (!issues.length) {
      box.innerHTML = `<div class="all-clear"><div class="big">✓</div><p><b style="color:var(--text)">未发现异常</b><br/>错误率、时延、请求量与网络质量均在基线范围内。</p></div>`;
      return;
    }
    box.innerHTML = issues.map((i) => {
      const nav = issueNav(i, d);
      const navAttr = nav ? (nav.kind === "svc" ? ` data-svc="${esc(nav.name)}"` : ` data-biz="${esc(nav.name)}"`) : "";
      const dim = issueDim(i);
      return `
      <div class="issue ${i.severity}"${navAttr}>
        <div class="icon"></div>
        <div>
          <div class="t"><span class="dim-tag dim-${dim}" title="事件检测维度">${ISSUE_DIM_LABEL[dim] || "全局维度"}</span>${issueTag(i, d)}${i.title}${deepflowJumpHtml(d, i.deepflow, issueDeepflowSubject(i))}</div>
          <div class="d">${i.detail}</div>
          ${issueContributors(i)}
        </div>
      </div>`;
    }).join("");
  }

  function renderServices(d) {
    const body = $("servicesBody");
    const rows = d.services || [];
    const bizMode = d.group_mode === "business";
    const instMode = d.group_mode === "instance";
    $("svcTitle").textContent = bizMode ? "业务健康 Top" : instMode ? "实例健康 Top" : "服务健康 Top";
    $("svcColName").textContent = bizMode ? "业务" : instMode ? "实例" : "服务";
    $("svcHint").textContent = bizMode
      ? "未选择业务：按业务系统汇总（错误率/时延按请求量加权）；在右上角选择业务后按服务展开"
      : instMode
        ? "已选服务：按 auto_instance 汇总该服务的实例（按请求量排序），右侧为近 30 分钟请求量走势"
        : "按请求量排序，右侧为近 30 分钟请求量走势（requests/min）";
    if (!rows.length) { body.innerHTML = '<tr><td colspan="6" class="empty">暂无数据</td></tr>'; return; }
    body.innerHTML = rows.map((s) => {
      const bad = s.error_ratio > 60 || s.timeouts > 0 && s.error_ratio > 30;
      const warn = s.error_ratio > 20;
      const cls = bad ? "bad" : warn ? "warn" : "ok";
      const color = bad ? pal().error : warn ? pal().retrans : pal().request;
      const members = bizMode && s.members
        ? `<span style="color:var(--dim);font-size:10px;margin-left:6px">${s.members} 个服务</span>` : "";
      const dfJump = deepflowJumpHtml(d, s.deepflow,
        bizMode ? "该业务" : instMode ? "该实例" : "该服务");
      return `<tr>
        <td><div class="svc"><span class="dot ${cls}"></span><span class="name">${esc(s.name || "-")}</span>${members}${dfJump}</div></td>
        <td class="num">${fmt(s.requests)}</td>
        <td class="num"><div class="errbar"><div class="bar"><i style="width:${Math.min(100, s.error_ratio)}%;background:${color}"></i></div><span style="color:${(s.error_ratio || 0) > 0 ? pal().error : "inherit"}">${fmtPct(s.error_ratio)}</span></div></td>
        <td class="num">${fmtMs(s.rrt)}</td>
        <td class="num">${fmt(s.timeouts)}</td>
        <td><div class="spark" data-spark='${JSON.stringify((s.spark || []).slice(-30))}' style="color:${color}"></div></td>
      </tr>`;
    }).join("");
    body.querySelectorAll(".spark").forEach((node) => {
      const vals = JSON.parse(node.getAttribute("data-spark") || "[]");
      sparkline(node, vals, node.style.color || pal().request);
    });
  }

  // ---------------------------------------------------- HTTP 请求资源（接口）
  function updateDeepFlowButton(d) {
    const btn = $("dfAnalyzeBtn");
    if (!btn) return;
    let link = null;
    let subject = "";
    if (state.service && d.service_deepflow) {
      link = d.service_deepflow;
      subject = "当前服务";
    } else if (state.biz && d.business && d.business.deepflow) {
      link = d.business.deepflow;
      subject = "当前业务";
    }
    const u = deepflowUrl(d, link);
    if (u) {
      btn.dataset.url = u;
      btn.title = "在 DeepFlow " + (link.label || "控制台") + "中进一步分析" + subject;
      btn.hidden = false;
    } else {
      delete btn.dataset.url;
      btn.hidden = true;
    }
  }

  function httpDonut(host, items, selectedKey, onPick) {
    host.innerHTML = "";
    if (!items.length) { host.innerHTML = '<div class="empty">暂无数据</div>'; return; }
    const w = 150, h = 150, r = 56, c = 2 * Math.PI * r;
    const svg = el("svg", { viewBox: `0 0 ${w} ${h}` }, host);
    const total = items.reduce((a, b) => a + b.value, 0) || 1;
    let off = 0;
    el("circle", { cx: 75, cy: 75, r, fill: "none", stroke: pal().ringTrack, "stroke-width": 16 }, svg);
    items.forEach((it, i) => {
      const frac = it.value / total;
      const len = c * frac;
      const node = el("circle", {
        cx: 75, cy: 75, r, fill: "none",
        stroke: COLORS[i % COLORS.length], "stroke-width": 16,
        "stroke-dasharray": `${len} ${c - len}`,
        "stroke-dashoffset": -off, "stroke-linecap": "butt",
        transform: "rotate(-90 75 75)",
        opacity: selectedKey != null && it.key !== selectedKey ? 0.3 : 1,
      }, svg);
      node.style.cursor = "pointer";
      node.addEventListener("click", () => onPick(it.key));
      off += len;
    });
    const t1 = el("text", { x: 75, y: 71, "text-anchor": "middle", fill: pal().text, "font-size": 18, "font-weight": 700 }, svg);
    t1.textContent = fmt(total);
    const t2 = el("text", { x: 75, y: 88, "text-anchor": "middle", fill: pal().axis, "font-size": 10 }, svg);
    t2.textContent = "请求";
  }

  function fmtLatencyMs(ms) {
    if (ms === null || ms === undefined || !isFinite(ms)) return "--";
    if (ms >= 1000) return (ms / 1000).toFixed(ms >= 10000 ? 1 : 2) + " s";
    if (ms < 1) return Math.round(ms * 1000) + " μs";
    return (ms >= 100 ? ms.toFixed(0) : ms.toFixed(1)) + " ms";
  }

  function httpRows(items, withAvg, resLabel) {
    const head = `<div class="http-row http-head">
        <span class="http-idx">#</span>
        <span class="http-res">${resLabel || "接口"}</span>
        <span class="http-cnt">次数</span>${withAvg ? '<span class="http-avg">平均时延</span>' : ""}
      </div>`;
    if (!items || !items.length) return head + '<div class="empty">暂无数据</div>';
    return head + items.map((it, i) => `<div class="http-row">
        <span class="http-idx">${i + 1}</span>
        <span class="http-res" title="${esc(it.resource)}">${esc(it.resource)}</span>
        <span class="http-cnt">${fmt(it.count)}</span>${withAvg ? `<span class="http-avg">${it.avg_ms != null ? fmtLatencyMs(it.avg_ms) : ""}</span>` : ""}
      </div>`).join("");
  }

  function fmtDur(ms) {
    if (ms == null || !isFinite(ms)) return "—";
    return ms >= 1000 ? (ms / 1000).toFixed(2) + "s" : Math.round(ms) + "ms";
  }

  function renderLoadTiming(d, tStart, tAfterData, hMs, mMs, bootMs, cacheHit, overviewMs) {
    const el = $("loadTiming");
    if (!el) return;
    const tm = d.timing || {};
    const total = performance.now() - tStart + (bootMs || 0);
    const render = performance.now() - tAfterData;
    const parts = [];
    if (bootMs != null) parts.push("初始化 " + fmtDur(bootMs));
    if (cacheHit) {
      // 缓存命中时，d.timing.query / detect 是缓存数据当时的生成耗时，不是本次请求耗时；
      // 本次查询耗时用主报表请求的实际等待时间，生成耗时单独在括号里说明，避免大于总耗时。
      if (overviewMs != null) {
        let extra = [];
        if (tm.query != null) extra.push("数据生成 " + fmtDur(tm.query));
        if (tm.detect != null) extra.push("检测 " + fmtDur(tm.detect));
        parts.push("查询 " + fmtDur(overviewMs) + "（缓存" + (extra.length ? "；" + extra.join("，") : "") + "）");
      } else if (tm.query != null) {
        parts.push("查询 " + fmtDur(tm.query) + "（缓存数据生成）");
        if (tm.detect != null) parts.push("检测 " + fmtDur(tm.detect) + "（缓存数据生成）");
      } else if (tm.detect != null) {
        parts.push("检测 " + fmtDur(tm.detect) + "（缓存数据生成）");
      }
    } else {
      if (tm.query != null) parts.push("查询 " + fmtDur(tm.query));
      if (tm.detect != null) parts.push("检测 " + fmtDur(tm.detect));
    }
    parts.push("渲染 " + fmtDur(render));
    if (hMs != null) parts.push("HTTP请求资源 " + fmtDur(hMs));
    if (mMs != null) parts.push("MySQL请求资源 " + fmtDur(mMs));
    el.textContent = "总耗时 " + fmtDur(total) + " · " + parts.join(" · ");
    el.title = "总耗时：首次加载从打开页面（初始化）到渲染完成的墙钟时间，其后为本次刷新耗时；初始化：页面启动到开始 load 的耗时（环境列表、业务列表与条件准备，仅首次显示）；查询/检测：后端 build_report 内部耗时；命中 60 秒响应缓存时，查询显示本次请求的实际等待耗时，括号内为缓存数据的生成耗时及其中检测耗时，不是本次查询耗时；渲染：拿到数据到画完页面；HTTP请求资源 / MySQL请求资源：对应接口的请求耗时，两个资源接口按 HTTP → MySQL 顺序加载（后端 l7_flow_log 查询也按环境串行）；主报表先发出，与资源接口并行；折叠的资源卡片不查询、不显示耗时。";
    el.hidden = false;
  }

  function renderMysqlResources(m) {
    state.mysql = m || null;
    const sPie = $("mysqlStatusPie"), sLeg = $("mysqlStatusLegend"), sList = $("mysqlStatusList");
    const lPie = $("mysqlLatencyPie"), lLeg = $("mysqlLatencyLegend"), lList = $("mysqlLatencyList");
    if (!m || m.error) {
      sPie.innerHTML = '<div class="empty">暂无数据</div>'; sLeg.innerHTML = ""; sList.innerHTML = "";
      lPie.innerHTML = '<div class="empty">暂无数据</div>'; lLeg.innerHTML = ""; lList.innerHTML = "";
      $("mysqlTotalPie").innerHTML = '<div class="empty">暂无数据</div>'; $("mysqlTotalLegend").innerHTML = "";
      $("mysqlHint").textContent = m && m.error ? ("MySQL 请求资源加载失败：" + m.error) : "按 MySQL 错误响应码 / 响应时延区间分布；点击扇区或图例查看对应的 Top SQL";
      return;
    }
    renderTotalSplit("mysqlTotalPie", "mysqlTotalLegend", m.total, m.abnormal);
    const codes = (m.codes || []).filter((x) => x.count > 0);
    const buckets = (m.buckets || []).filter((b) => b.count > 0);
    if (!codes.length) {
      sPie.innerHTML = '<div class="empty">当前窗口无错误响应码</div>'; sLeg.innerHTML = ""; sList.innerHTML = "";
    } else {
      const sel = codes.some((x) => x.code === state.mysqlSel.code) ? state.mysqlSel.code : codes[0].code;
      state.mysqlSel.code = sel;
      httpDonut(sPie, codes.map((x) => ({ key: x.code, value: x.count })), sel, (k) => { state.mysqlSel.code = k; renderMysqlResources(state.mysql); });
      sLeg.innerHTML = codes.map((x, i) => `<button type="button" class="http-lg${x.code === sel ? " active" : ""}" data-k="${x.code}"><i style="background:${COLORS[i % COLORS.length]}"></i>${x.code}<b>${fmt(x.count)}</b></button>`).join("");
      sLeg.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { state.mysqlSel.code = Number(b.dataset.k); renderMysqlResources(state.mysql); }));
      const top = (m.code_top || {})[String(sel)] || [];
      sList.innerHTML = '<div class="http-list-title">响应码 ' + sel + ' · Top SQL（按次数）</div>' + httpRows(top, false, "SQL");
    }
    if (!buckets.length) {
      lPie.innerHTML = '<div class="empty">暂无数据</div>'; lLeg.innerHTML = ""; lList.innerHTML = "";
    } else {
      const selB = buckets.some((b) => b.key === state.mysqlSel.bucket) ? state.mysqlSel.bucket : buckets[0].key;
      state.mysqlSel.bucket = selB;
      httpDonut(lPie, buckets.map((b) => ({ key: b.key, value: b.count })), selB, (k) => { state.mysqlSel.bucket = k; renderMysqlResources(state.mysql); });
      lLeg.innerHTML = buckets.map((b, i) => `<button type="button" class="http-lg${b.key === selB ? " active" : ""}" data-k="${b.key}"><i style="background:${COLORS[i % COLORS.length]}"></i>${esc(b.label)}<b>${fmt(b.count)}</b></button>`).join("");
      lLeg.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { state.mysqlSel.bucket = b.dataset.k; renderMysqlResources(state.mysql); }));
      const top2 = (m.bucket_top || {})[selB] || [];
      const bl = (buckets.find((b) => b.key === selB) || {}).label || "";
      lList.innerHTML = '<div class="http-list-title">' + esc(bl) + ' · Top SQL（按平均时延从大到小）</div>' + httpRows(top2, true, "SQL");
    }
    $("mysqlHint").textContent = "按 MySQL 错误响应码 / 响应时延区间分布；点击扇区或图例查看对应的 Top SQL（当前环境 · 当前时间范围 · 当前业务/服务筛选）";
  }

  function totalDonut(host, total, abnormal) {
    host.innerHTML = "";
    if (!total) { host.innerHTML = '<div class="empty">暂无数据</div>'; return; }
    const normal = Math.max(0, total - abnormal);
    const segs = [];
    if (abnormal > 0) segs.push({ v: abnormal, c: pal().error });
    if (normal > 0) segs.push({ v: normal, c: pal().ok });
    const w = 150, h = 150, r = 56, cc = 2 * Math.PI * r;
    const svg = el("svg", { viewBox: `0 0 ${w} ${h}` }, host);
    const tot = (abnormal + normal) || 1;
    el("circle", { cx: 75, cy: 75, r, fill: "none", stroke: pal().ringTrack, "stroke-width": 16 }, svg);
    let off = 0;
    segs.forEach((s) => {
      const len = cc * s.v / tot;
      el("circle", {
        cx: 75, cy: 75, r, fill: "none", stroke: s.c, "stroke-width": 16,
        "stroke-dasharray": `${len} ${cc - len}`, "stroke-dashoffset": -off,
        "stroke-linecap": "butt", transform: "rotate(-90 75 75)",
      }, svg);
      off += len;
    });
    const t1 = el("text", { x: 75, y: 71, "text-anchor": "middle", fill: pal().text, "font-size": 18, "font-weight": 700 }, svg);
    t1.textContent = fmt(total);
    const t2 = el("text", { x: 75, y: 88, "text-anchor": "middle", fill: pal().axis, "font-size": 10 }, svg);
    t2.textContent = "总量";
  }

  function renderTotalSplit(pieId, legId, total, abnormal) {
    total = Number(total) || 0; abnormal = Number(abnormal) || 0;
    totalDonut($(pieId), total, abnormal);
    const normal = Math.max(0, total - abnormal);
    const _pct = (v) => total > 0 ? (v / total * 100).toFixed(1) + "%" : "—";
    $(legId).innerHTML =
      `<span class="http-stat"><i style="background:${pal().error}"></i>异常<b>${fmt(abnormal)} <span class="http-stat-pct">${_pct(abnormal)}</span></b></span>` +
      `<span class="http-stat"><i style="background:${pal().ok}"></i>正常<b>${fmt(normal)} <span class="http-stat-pct">${_pct(normal)}</span></b></span>`;
  }

  function renderHttpResources(h) {
    state.http = h || null;
    const codePie = $("http5xxPie"), codeLeg = $("http5xxLegend"), codeList = $("http5xxList");
    const latPie = $("httpLatencyPie"), latLeg = $("httpLatencyLegend"), latList = $("httpLatencyList");
    if (!h || h.error) {
      codePie.innerHTML = '<div class="empty">暂无数据</div>'; codeLeg.innerHTML = ""; codeList.innerHTML = "";
      latPie.innerHTML = '<div class="empty">暂无数据</div>'; latLeg.innerHTML = ""; latList.innerHTML = "";
      $("httpTotalPie").innerHTML = '<div class="empty">暂无数据</div>'; $("httpTotalLegend").innerHTML = "";
      $("httpHint").textContent = h && h.error ? ("HTTP 请求资源加载失败：" + h.error) : "按 HTTP 响应码 / 响应时延分布；点击扇区或图例查看对应的 Top 接口";
      return;
    }
    renderTotalSplit("httpTotalPie", "httpTotalLegend", h.total, h.abnormal);
    const codes = (h.codes || []).filter((c) => c.count > 0);
    const buckets = (h.buckets || []).filter((b) => b.count > 0);
    if (!codes.length) {
      codePie.innerHTML = '<div class="empty">当前窗口无 5xx</div>'; codeLeg.innerHTML = ""; codeList.innerHTML = "";
    } else {
      const selC = codes.some((c) => c.code === state.httpSel.code) ? state.httpSel.code : codes[0].code;
      state.httpSel.code = selC;
      httpDonut(codePie, codes.map((c) => ({ key: c.code, value: c.count })), selC, (k) => { state.httpSel.code = k; renderHttpResources(state.http); });
      codeLeg.innerHTML = codes.map((c, i) => `<button type="button" class="http-lg${c.code === selC ? " active" : ""}" data-k="${c.code}"><i style="background:${COLORS[i % COLORS.length]}"></i>${c.code}<b>${fmt(c.count)}</b></button>`).join("");
      codeLeg.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { state.httpSel.code = Number(b.dataset.k); renderHttpResources(state.http); }));
      const top = (h.code_top || {})[String(selC)] || [];
      codeList.innerHTML = '<div class="http-list-title">响应码 ' + selC + ' · Top 接口（按次数）</div>' + httpRows(top, false);
    }
    if (!buckets.length) {
      latPie.innerHTML = '<div class="empty">暂无数据</div>'; latLeg.innerHTML = ""; latList.innerHTML = "";
    } else {
      const selB = buckets.some((b) => b.key === state.httpSel.bucket) ? state.httpSel.bucket : buckets[0].key;
      state.httpSel.bucket = selB;
      httpDonut(latPie, buckets.map((b) => ({ key: b.key, value: b.count })), selB, (k) => { state.httpSel.bucket = k; renderHttpResources(state.http); });
      latLeg.innerHTML = buckets.map((b, i) => `<button type="button" class="http-lg${b.key === selB ? " active" : ""}" data-k="${b.key}"><i style="background:${COLORS[i % COLORS.length]}"></i>${esc(b.label)}<b>${fmt(b.count)}</b></button>`).join("");
      latLeg.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { state.httpSel.bucket = b.dataset.k; renderHttpResources(state.http); }));
      const top2 = (h.bucket_top || {})[selB] || [];
      const bl = (buckets.find((b) => b.key === selB) || {}).label || "";
      latList.innerHTML = '<div class="http-list-title">' + esc(bl) + ' · Top 接口（按平均时延从大到小）</div>' + httpRows(top2, true);
    }
    $("httpHint").textContent = "按 HTTP 响应码 / 响应时延区间分布；点击扇区或图例查看对应的 Top 接口（当前环境 · 当前时间范围 · 当前业务/服务筛选）";
  }

  function renderProtocols(d) {
    const items = (d.protocols || []).map((p) => ({
      name: PROTO[p.code] || ("proto " + p.code),
      value: p.requests || 0, err: p.error_ratio || 0, rrt: p.rrt || 0,
      spark: p.spark || [],
    })).filter((i) => i.value > 0).sort((a, b) => b.value - a.value);
    const total = items.reduce((a, b) => a + b.value, 0) || 1;
    donut($("protocolDonut"), items.map((i) => ({ name: i.name, value: i.value })),
          fmt(total), "请求/分");
    $("protocolList").innerHTML = items.map((it, i) => `
      <div class="proto-row">
        <span class="proto-name"><i style="background:${COLORS[i % COLORS.length]}"></i>${esc(it.name)}</span>
        <span class="proto-share">${(it.value / total * 100).toFixed(1)}%</span>
        <span class="proto-req">${fmt(it.value)}</span>
        <span class="proto-err" style="color:${it.err > 0 ? pal().error : pal().axis}">${it.err > 0 ? fmtPct(it.err) : "—"}</span>
        <span class="proto-rrt">${it.rrt > 0 ? fmtMs(it.rrt) : "—"}</span>
        <span class="proto-spark" data-spark='${JSON.stringify(it.spark)}'></span>
      </div>`).join("") || '<div class="empty">暂无数据</div>';
    $("protocolList").querySelectorAll(".proto-spark").forEach((node) => {
      sparkline(node, JSON.parse(node.getAttribute("data-spark") || "[]"), pal().request);
    });
  }

  function showNavToast(text) {
    $("navToastText").textContent = text;
    $("navToast").hidden = false;
  }
  function hideNavToast() { $("navToast").hidden = true; }

  function renderHealth(d) {
    const score = d.health.score;
    $("healthScore").textContent = score;
    $("healthGrade").textContent = d.health.grade;
    const on = d.health.issues_ongoing || 0;
    $("healthSub").textContent = d.health.issues_now
      ? `${d.health.issues_now} 个问题 · ${on ? on + " 进行中" : "均已恢复"}`
      : "0 个问题";
    const c = 2 * Math.PI * 25;
    const fg = $("ringFg");
    fg.setAttribute("stroke-dasharray", c.toFixed(1));
    fg.setAttribute("stroke-dashoffset", (c * (1 - score / 100)).toFixed(1));
    const color = score >= 85 ? pal().ok : score >= 70 ? pal().request : score >= 50 ? pal().retrans : pal().error;
    fg.setAttribute("stroke", color);
    $("healthScore").style.color = color;
  }

  function renderSummary(d) {
    const strip = $("summaryStrip");
    const now = (d.issues || []).filter((i) => i.kind === "now");
    let tone = "ok";
    if (now.some((i) => i.severity === "critical")) tone = "bad";
    else if (now.length) tone = "warn";
    let msg;
    if (!now.length) {
      msg = "<b>业务运行平稳</b> · 所有关键指标均在基线范围内";
    } else {
      const top = now.slice(0, 3).map((i) =>
        (issueGroup(i) ? issueGroup(i) + "·" : "") + i.title).join("；");
      const ongoing = now.filter((i) => i.ongoing).length;
      msg = `<b>${now.length}</b> 个问题 · ${ongoing ? ongoing + " 个进行中" : "均已恢复"}` +
            ` <span class="sep">|</span> ${top}`;
    }
    strip.className = "summary-strip " + tone;
    strip.innerHTML = '<span class="sd"></span><span>' + msg + "</span>";
  }

  function renderCharts(d) {
    const TH = d.thresholds || {};
    const errVals = (d.series.error_ratio || []).map((p) => p.v);
    const p95Vals = (d.series.p95 || []).map((p) => p.v);
    const retrVals = (d.series.retrans || []).map((p) => p.v);
    const reqVals = (d.series.requests || []).map((p) => p.v);
    // 基线/阈值与后端 episodes() 同口径：整个窗口的中位数 / MAD（旧版用“前缀 z”会与事件不一致）
    const errBase = median(errVals), errMad = mad(errVals);
    const p95Base = median(p95Vals), retrBase = median(retrVals), reqBase = median(reqVals);
    const errMarkers = [];
    {
      let run = [];
      const flush = () => {
        if (run.length && Math.max(...run.map((p) => p.v)) - errBase >= (TH.err_delta_pp ?? 0.5)) {
          errMarkers.push(...run.map((p) => ({ t: p.t, v: p.v, axis: "right" })));
        }
        run = [];
      };
      (d.series.error_ratio || []).forEach((p) => {
        const hit = errBase > 0 && errMad > 0 && p.v > errBase * (TH.err_ratio ?? 1.5)
          && 0.6745 * (p.v - errBase) / errMad > (TH.err_z ?? 3.5);
        if (hit) run.push(p); else flush();
      });
      flush();
    }
    // 阈值线：基线×倍数 与 绝对下限 取更严的那个；跟随系统设置实时变化
    const errThr = Math.max(errBase * (TH.err_ratio ?? 1.5), errBase + (TH.err_delta_pp ?? 0.5));
    const p95Thr = Math.max(p95Base * (TH.p95_ratio ?? 1.6), p95Base + (TH.p95_delta_ms ?? 50) * 1000,
                            (TH.p95_min_ms ?? 100) * 1000);
    const retrThr = Math.max(retrBase * (TH.retr_ratio ?? 1.8), (TH.retr_min_pct ?? 0.5) / 100);
    const reqLowThr = reqBase * (TH.req_low ?? 0.5), reqHighThr = reqBase * (TH.req_high ?? 1.6);
    const reqDetect = reqBase >= (TH.req_min_base ?? 1000);

    // 阈值线只在「即将触发 / 已触发」时显示：窗口内最大数据 ≥ 阈值 × 0.8，否则不画
    const nearThr = (vals, thr) => thr > 0 && vals.length > 0 && Math.max(...vals) >= thr * 0.8;
    const showErrThr = nearThr(errVals, errThr);
    const showP95Thr = nearThr(p95Vals, p95Thr);
    const showRetrThr = nearThr(retrVals, retrThr);

    // 异常事件 → 对应曲线上的高亮时间带（覆盖该事件的桶，右边界 +1 个 interval）
    const stepMs = (d.series.requests && d.series.requests.length > 1)
      ? (d.series.requests[1].t - d.series.requests[0].t) : 60000;
    const bandColor = (sev) => sev === "critical"
      ? { color: pal().bandErr, stroke: pal().error }
      : sev === "warning"
        ? { color: pal().bandWarn, stroke: pal().retrans }
        : { color: pal().bandInfo, stroke: pal().accent };
    // 阴影带必须与当前曲线同口径：业务汇总图只画业务维度事件；选中服务后只画该服务
    // 自己的服务维度事件（实例维度事件在列表里展示，不叠加到服务曲线上避免重复阴影）。
    const bandIssues = (d.issues || []).concat(d.band_issues || []).filter((i) => {
      const dim = issueDim(i);
      if (state.service) return dim === "service" && i.service === state.service;
      if (state.biz) return dim === "business";
      return dim === "business" || dim === "global";
    });
    const bandFor = (metrics) => bandIssues
      .filter((i) => metrics.includes(i.metric) && i.start && i.end)
      .map((i) => Object.assign({ t0: i.start - stepMs * 0.5, t1: i.end + stepMs * 1.5,
                                  label: ((i.service || i.business) ? (i.service || i.business) + " · " : "") + i.title },
                                 bandColor(i.severity)));

    const cmp = d.compare || null;
    const cmpSeries = (k) => (cmp && cmp.series && cmp.series[k]) || [];
    const cmpTail = cmp ? "·" + cmp.label : "";
    const cmpName = state.cmp === "day" ? "前一天" : state.cmp === "week" ? "上周同一天" : "";
    const cmpHint = cmp ? " · 虚线=对比（" + cmp.label + "）"
      : (state.cmp ? " · 对比（" + cmpName + "）无数据（可能超出该环境的数据保留期）" : "");

    lineChart($("trafficChart"), {
      zeroBase: false,
      rightAxis: true,
      rightFmt: (v) => v.toFixed(1) + "%",
      series: [
        { name: "请求/分", data: d.series.requests || [], color: pal().request, fill: true, fmt: (v) => fmt(v) },
        { name: "错误率", data: d.series.error_ratio || [], color: pal().error, width: 1.8, axis: "right", fmt: fmtPct },
        ...(cmp ? [
          { name: "请求/分" + cmpTail, data: cmpSeries("requests"), color: pal().cmpReq, width: 1.2, dashed: true, fmt: (v) => fmt(v) },
          { name: "错误率" + cmpTail, data: cmpSeries("error_ratio"), color: pal().cmpErr, width: 1.2, dashed: true, axis: "right", fmt: fmtPct },
        ] : []),
      ],
      yFmt: (v) => fmt(v),
      threshold: { value: errBase, axis: "right", label: "错误率中位基线 " + fmtPct(errBase),
                   color: pal().cmpErr },
      thresholds: showErrThr
        ? [{ value: errThr, axis: "right", label: "错误率阈值 " + fmtPct(errThr), color: pal().error }]
        : [],
      markers: errMarkers,
      bands: bandFor(["error_ratio", "requests"]),
    });
    legend($("trafficLegend"), [
      { name: "请求量", color: pal().request },
      { name: "错误率", color: pal().error },
      ...(cmp ? [{ name: "虚线·对比(" + cmp.label + ")", color: pal().cmpLine }] : []),
    ]);
    // secondary axis hint
    $("trafficHint").textContent = `请求量 ${fmt(d.kpi.requests)}/min · 错误率 ${fmtPct(d.kpi.error_ratio)} · 细虚线=窗口内中位数 · 异常阈值（错误率 ≥ ${fmtPct(errThr)}` + (reqDetect ? `；请求量 < ${fmt(reqLowThr)} / > ${fmt(reqHighThr)}` : "") + `） · 阴影=异常事件时段` + cmpHint;

    lineChart($("latencyChart"), {
      series: [
        { name: "P95", data: d.series.p95 || [], color: pal().p95, fill: true, fmt: fmtMs },
        ...(cmp ? [{ name: "P95" + cmpTail, data: cmpSeries("p95"), color: pal().cmpP95, width: 1.2, dashed: true, fmt: fmtMs }] : []),
      ],
      yFmt: (v) => fmtMs(v),
      threshold: { value: p95Base, label: "中位基线 " + fmtMs(p95Base), color: pal().cmpP95 },
      thresholds: showP95Thr
        ? [{ value: p95Thr, label: "P95 阈值 " + fmtMs(p95Thr), color: pal().p95 }]
        : [],
      bands: bandFor(["p95"]),
    });
    $("latencyHint").textContent = "用户体感的长尾时延，细虚线为窗口中位数，异常阈值 " + fmtMs(p95Thr) + "，阴影为异常事件时段" + cmpHint;

    lineChart($("netChart"), {
      series: [
        { name: "重传率", data: d.series.retrans || [], color: pal().retrans, fmt: (v) => (v * 100).toFixed(2) + "%" },
        { name: "零窗口", data: d.series.zero_win || [], color: pal().zero, fmt: (v) => (v * 100).toFixed(2) + "%" },
        ...(cmp ? [{ name: "重传率" + cmpTail, data: cmpSeries("retrans"), color: pal().cmpRetr, width: 1.2, dashed: true, fmt: (v) => (v * 100).toFixed(2) + "%" }] : []),
      ],
      yFmt: (v) => (v * 100).toFixed(1) + "%",
      threshold: { value: retrBase, label: "重传中位基线 " + (retrBase * 100).toFixed(2) + "%",
                   color: pal().cmpRetr },
      thresholds: showRetrThr
        ? [{ value: retrThr, label: "重传阈值 " + (retrThr * 100).toFixed(2) + "%", color: pal().retrans }]
        : [],
      bands: bandFor(["retrans"]),
    });
    legend($("netLegend"), [
      { name: "TCP 重传率", color: pal().retrans },
      { name: "零窗口比例", color: pal().zero },
      ...(cmp ? [{ name: "虚线·对比(" + cmp.label + ")", color: pal().cmpLine }] : []),
    ]);
    $("netHint").textContent = "TCP 重传率与零窗口比例，异常阈值 " + (retrThr * 100).toFixed(2) + "%，阴影为异常事件时段" + cmpHint;
  }

  // ---------------------------------------------------- 资源卡片（默认折叠）
  function resourceCard(kind) { return $(kind === "http" ? "httpResCard" : "mysqlResCard"); }
  function resourceOpen(kind) { const c = resourceCard(kind); return !!(c && c.open); }
  function resourceUrl(kind) {
    let u = `/api/${kind}-resources?minutes=${state.minutes}&env=${encodeURIComponent(state.envId || "")}` +
      `&biz=${encodeURIComponent(state.biz || "")}&service=${encodeURIComponent(state.service || "")}`;
    if (state.custom) u += `&start=${Math.floor(state.custom.start / 1000)}&end=${Math.floor(state.custom.end / 1000)}`;
    return u;
  }
  async function fetchTimed(url) {
    const t0 = performance.now();
    try {
      const r = await fetch(url, { cache: "no-store" });
      let j = null;
      try { j = await r.json(); } catch (e) { j = null; }
      return { j, ms: performance.now() - t0 };
    } catch (e) {
      return { j: null, ms: performance.now() - t0 };
    }
  }
  function setResourceLoading(kind) {
    const hint = $(kind === "http" ? "httpHint" : "mysqlHint");
    if (hint) hint.textContent = (kind === "http" ? "正在查询 HTTP 请求资源" : "正在查询 MySQL 请求资源") +
      "（调用日志查询可能较慢，请稍候）…";
    // 首次展开时先给出明确的加载态，避免“暂无数据”被误认为没有流量
    const hasData = kind === "http" ? !!state.http : !!state.mysql;
    if (!hasData) {
      const pies = kind === "http" ? ["httpTotalPie", "http5xxPie", "httpLatencyPie"]
        : ["mysqlTotalPie", "mysqlStatusPie", "mysqlLatencyPie"];
      const rest = kind === "http"
        ? ["httpTotalLegend", "http5xxLegend", "httpLatencyLegend", "http5xxList", "httpLatencyList"]
        : ["mysqlTotalLegend", "mysqlStatusLegend", "mysqlLatencyLegend", "mysqlStatusList", "mysqlLatencyList"];
      pies.forEach((id) => { const e = $(id); if (e) e.innerHTML = '<div class="empty">加载中…</div>'; });
      rest.forEach((id) => { const e = $(id); if (e) e.innerHTML = ""; });
    }
  }
  async function fetchResourceOnly(kind) {
    const token = ++state.resToken[kind];
    const res = await fetchTimed(resourceUrl(kind));
    return token === state.resToken[kind] ? res : null;
  }
  async function loadResourceCard(kind) {
    if (!resourceOpen(kind)) return;
    if (state.loading) { state.queued = true; return; }
    setResourceLoading(kind);
    const seq = state.loadSeq;
    const res = await fetchResourceOnly(kind);
    if (!res || seq !== state.loadSeq) return;
    if (kind === "http") renderHttpResources(res.j);
    else renderMysqlResources(res.j);
  }
  function onResourceToggle(kind, open) {
    if (!open) {
      // 折叠后不参与后续刷新；作废可能还在途的单卡片查询
      state.resToken[kind]++;
      return;
    }
    loadResourceCard(kind);
  }

  // ---------------------------------------------------------------- fetch
  async function load() {
    if (state.loading) { state.queued = true; return; }   // 加载期间切换筛选：排队一次，别把请求丢掉
    state.loading = true;
    const dfBtn = $("dfAnalyzeBtn");
    if (dfBtn) dfBtn.hidden = true;
    const loadSeq = ++state.loadSeq;
    state.resToken.http++;
    state.resToken.mysql++;
    const openHttp = resourceOpen("http");
    const openMysql = resourceOpen("mysql");
    const tStart = performance.now();
    const bootMs = state.firstLoad ? (tStart - PAGE_T0) : null;
    const btn = $("refreshBtn");
    if (btn) { btn.classList.add("spinning"); btn.disabled = true; }
    $("refreshText").textContent = "刷新中…";
    try {
      let url = `/api/overview?minutes=${state.minutes}&env=${encodeURIComponent(state.envId || "")}&biz=${encodeURIComponent(state.biz || "")}&service=${encodeURIComponent(state.service || "")}`;
      if (state.cmp) url += `&cmp=${state.cmp}`;
      if (state.custom) url += `&start=${Math.floor(state.custom.start / 1000)}&end=${Math.floor(state.custom.end / 1000)}`;
      // 主报表先发出去；HTTP / MySQL 资源接口按顺序加载（共享后端 l7_flow_log 串行锁），
      // 避免两个调用日志接口同时占用服务端线程和 DeepFlow。折叠的卡片直接跳过。
      const tMain = performance.now();
      const rp = fetch(url, { cache: "no-store" })
        .then((resp) => ({ resp, ms: performance.now() - tMain }));
      let hres = null;
      let mres = null;
      if (openHttp && resourceOpen("http")) {
        setResourceLoading("http");
        hres = await fetchResourceOnly("http");
      }
      if (openMysql && resourceOpen("mysql")) {
        setResourceLoading("mysql");
        mres = await fetchResourceOnly("mysql");
      }
      const mainRes = await rp;
      const r = mainRes.resp;
      const overviewMs = mainRes.ms;
      const overviewCacheHit = !!(r.headers && r.headers.get("X-Cache") === "HIT");
      const d = await r.json();
      if (loadSeq !== state.loadSeq) return;
      const hMs = hres ? hres.ms : null;
      const mMs = mres ? mres.ms : null;
      const tAfterData = performance.now();
      if (d.error) throw new Error(d.error);
      if (!state.cmp) d.compare = null;   // 加载期间点了「不对比」：丢弃迟到的对比数据
      state.data = d;
      renderHealth(d);
      renderSummary(d);
      renderKpis(d);
      renderIssues(d);
      renderCharts(d);
      renderServices(d);
      updateDeepFlowButton(d);
      renderProtocols(d);
      renderServiceSelect(d);
      // 折叠的卡片不渲染结果（保持空/旧内容被隐藏）；展开时再单独查询。
      renderHttpResources(hres ? hres.j : null);
      renderMysqlResources(mres ? mres.j : null);
      $("footRight").textContent = "更新于 " + new Date(d.generated_at).toLocaleString();
      renderLoadTiming(d, tStart, tAfterData, hMs, mMs, bootMs, overviewCacheHit, overviewMs);
      state.firstLoad = false;
    } catch (e) {
      const en = state.envs.find((x) => x.id === state.envId);
      $("issueList").innerHTML = `<div class="issue critical"><div class="icon"></div><div><div class="t">数据加载失败${en ? " · " + en.name : ""}</div><div class="d">${e.message}</div></div></div>`;
    } finally {
      state.loading = false;
      state.lastLoadAt = Date.now();
      if (btn) { btn.classList.remove("spinning"); btn.disabled = false; }
      state.timer = state.refreshSec;
      updateRefreshText();
      if (state.queued) { state.queued = false; load(); }
      else hideNavToast();
    }
  }

  function tick() {
    if (!state.refreshOn || state.loading) return;
    if (document.hidden) return;   // 后台标签页暂停自动刷新，回到前台再按需补刷
    state.timer -= 1;
    if (state.timer <= 0) { showNavToast("正在自动刷新数据…"); load(); return; }
    $("refreshText").textContent = state.timer + "s 后刷新";
  }

  // ---------------------------------------------------------------- environments
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  }

  function renderEnvSelect() {
    const sel = $("envSelect");
    sel.innerHTML = state.envs.length
      ? state.envs.map((e) =>
          `<option value="${e.id}" ${e.id === state.envId ? "selected" : ""}>${esc(e.name)}</option>`).join("")
      : '<option value="">未配置环境</option>';
  }

  async function refreshEnvs() {
    const r = await fetch("/api/envs", { cache: "no-store" });
    const j = await r.json();
    state.envs = j.envs || [];
    const saved = localStorage.getItem("df_env_id");
    if (bootEnvPending) {
      const pending = bootEnvPending;
      bootEnvPending = "";
      if (state.envs.some((e) => e.id === pending)) {
        state.envId = pending;
        try { localStorage.setItem("df_env_id", pending); } catch (e) {}
      }
    }
    if (!state.envId || !state.envs.some((e) => e.id === state.envId)) {
      state.envId = (saved && state.envs.some((e) => e.id === saved))
        ? saved : (j.active || (state.envs[0] && state.envs[0].id) || null);
    }
    renderEnvSelect();
  }

  function syncDashboardUrl() {
    try {
      if (!window.history || !history.replaceState) return;
      const u = new URL(location.href);
      if (state.envId) u.searchParams.set("env", state.envId); else u.searchParams.delete("env");
      if (state.biz) u.searchParams.set("biz", state.biz); else u.searchParams.delete("biz");
      if (state.service) u.searchParams.set("service", state.service); else u.searchParams.delete("service");
      u.searchParams.delete("login");
      const q = u.searchParams.toString();
      history.replaceState(null, "", u.pathname + (q ? "?" + q : "") + u.hash);
    } catch (e) {}
  }

  async function switchEnv(id) {
    const _env = (state.envs || []).find((x) => x.id === id);
    showNavToast("正在切换环境「" + (_env ? _env.name : id) + "」…");
    state.envId = id;
    state.biz = ""; state.service = "";
    localStorage.setItem("df_env_id", id);
    renderEnvSelect();
    syncDashboardUrl();
    try {
      await fetch("/api/active", { method: "POST", headers: { "Content-Type": "application/json" },
                                   body: JSON.stringify({ id }) });
    } catch (e) { /* non fatal */ }
    await refreshBiz(id);
    load();
  }

  async function refreshBiz(envId) {
    const sel = $("bizSelect");
    if (!sel) return;
    if (!envId) { sel.hidden = true; return; }
    if (bootBizPending) {
      state.biz = bootBizPending;
      bootBizPending = "";
    }
    const pendingSvc = bootServicePending;
    bootServicePending = "";
    try {
      const r = await fetch(`/api/biz-systems?env=${encodeURIComponent(envId)}`, { cache: "no-store" });
      const j = await r.json();
      if (!j.supported) {
        state.bizList = []; state.biz = ""; state.service = ""; sel.hidden = true; sel.innerHTML = "";
        syncDashboardUrl();
        return;
      }
      const blist = j.list || [];
      state.bizList = blist;
      if (state.biz !== "__unassigned__" && !blist.some((b) => b.id === state.biz)) state.biz = "";
      state.service = (pendingSvc && state.biz) ? pendingSvc : "";
      sel.innerHTML = '<option value="">全部业务</option>' + blist.map((b) =>
        `<option value="${b.id}">${esc(b.name)}${b.services ? "（" + b.services + "）" : ""}</option>`).join("")
        + '<option value="__unassigned__">未归属业务</option>';
      sel.value = state.biz;
      sel.title = sel.selectedOptions[0]?.textContent || "";
      sel.hidden = false;
      syncDashboardUrl();
    } catch (e) {
      state.bizList = []; state.biz = ""; state.service = ""; sel.hidden = true; sel.innerHTML = "";
      syncDashboardUrl();
    }
  }

  function showSettingsTab(name) {
    document.querySelectorAll("#settingsTabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
    document.querySelectorAll("#envModal .tab-pane").forEach((p) => { p.hidden = p.dataset.pane !== name; });
  }

  function openModal(show) {
    $("envModal").hidden = !show;
    if (show) {
      renderEnvList(); resetEnvForm(); loadThresholds();
      syncThemeRadios(); syncRefreshForm(); showSettingsTab("thresholds");
      $("filterMsg").textContent = ""; $("filterMsg").className = "mono-msg";
    }
  }

  function renderEnvList() {
    $("envList").innerHTML = state.envs.map((e) => `
      <div class="env-item ${e.id === state.envId ? "active" : ""}" data-id="${e.id}">
        <div>
          <div class="en">${esc(e.name)} ${e.id === state.envId ? '<span style="color:var(--accent);font-size:10px">当前</span>' : ""}</div>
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
    $("fPass").placeholder = "留空则保持不变";
    $("fKey").placeholder = "留空则保持不变";
    const keyMode = $("fAuth").value === "apikey";
    $("rowPassword").hidden = keyMode;
    $("rowApiKey").hidden = !keyMode;
    $("envFormTitle").textContent = "编辑环境 · " + e.name;
    $("fSave").textContent = "保存修改";
    $("fMsg").textContent = ""; $("fMsg").className = "";
    try { $("envForm").scrollIntoView({ block: "nearest" }); } catch (err) {}
    $("fName").focus();
  }

  function msg(text, isErr) {
    const m = $("fMsg");
    m.textContent = text;
    m.className = isErr ? "err-text" : "ok-text";
  }

  // ------------------------------------------------ threshold settings
  const TH_FIELDS = [
    { group: "错误率", items: [
      { k: "err_ratio", label: "相对中位基线倍数（×）", step: "0.05",
        tip: "条件一：当前错误率必须大于「窗口中位基线 × 该倍数」。数值越大越不敏感。" },
      { k: "err_z", label: "稳健 z 阈值（>）", step: "0.1",
        tip: "条件二：稳健 z 分数 = 0.6745 × (值 − 中位数) / MAD，必须大于该阈值。z 越大越严格，可抑制偶发抖动；MAD 为中位数绝对偏差。" },
      { k: "err_delta_pp", label: "绝对增幅下限（百分点）", step: "0.1",
        tip: "条件三：峰值相对中位基线至少高出的百分点数（峰值 − 基线），防止错误率整体很低时被微小波动误报。三个条件需同时满足。" },
    ] },
    { group: "P95 时延", items: [
      { k: "p95_ratio", label: "相对中位基线倍数（×）", step: "0.05",
        tip: "条件一：P95 时延 > 窗口中位基线 × 该倍数。" },
      { k: "p95_min_ms", label: "峰值下限（ms）", step: "10",
        tip: "条件二：P95 峰值至少达到该毫秒数，低于它不报（过滤本来就很快的服务）。" },
      { k: "p95_delta_ms", label: "增幅下限（ms）", step: "10",
        tip: "条件三：P95 峰值相对中位基线至少增加的毫秒数（峰值 − 基线）。三个条件需同时满足。" },
    ] },
    { group: "请求量", items: [
      { k: "req_min_base", label: "基线最低值（/min）", step: "100",
        tip: "仅当中位基线 ≥ 该值（次/分）时才检测请求量骤降/突增；流量更低的服不参与，避免噪声。" },
      { k: "req_low", label: "骤降比例（< ×基线）", step: "0.05",
        tip: "骤降判定：某分钟请求量 < 基线 × 该比例。例 0.5 = 掉到基线的一半以下。" },
      { k: "req_high", label: "突增比例（> ×基线）", step: "0.05",
        tip: "突增判定：某分钟请求量 > 基线 × 该比例。例 1.6 = 涨到基线的 1.6 倍以上。" },
    ] },
    { group: "超时数", items: [
      { k: "tout_ratio", label: "相对中位基线倍数（×）", step: "0.1",
        tip: "条件一：超时数 > 窗口中位基线 × 该倍数。" },
      { k: "tout_min", label: "峰值下限（/min）", step: "1",
        tip: "条件二：峰值至少达到该分钟超时数，低于它不报。" },
      { k: "tout_delta", label: "增幅下限（/min）", step: "1",
        tip: "条件三：峰值相对中位基线至少增加的次数（每分钟）。三个条件需同时满足。" },
    ] },
    { group: "TCP 重传率", items: [
      { k: "retr_ratio", label: "相对中位基线倍数（×）", step: "0.05",
        tip: "条件一：TCP 重传率 > 窗口中位基线 × 该倍数。" },
      { k: "retr_min_pct", label: "峰值下限（%）", step: "0.1",
        tip: "条件二：重传率峰值至少达到该百分比（例 0.5 = 0.5%），低于它不报，避免重传率极低时被相对倍数放大。" },
    ] },
  ];

  function renderThresholdFields(vals) {
    const box = $("thFields");
    box.innerHTML = "";
    TH_FIELDS.forEach((g) => {
      const h = document.createElement("div");
      h.className = "th-group-title";
      h.textContent = g.group;
      box.appendChild(h);
      g.items.forEach((it) => {
        const d = document.createElement("div");
        d.className = "th-item";
        d.innerHTML = `<label>${it.label}<span class="th-help" tabindex="0" data-tip="${esc(it.tip || "")}" title="${esc(it.tip || "")}">?</span><input type="number" min="0" step="${it.step}" data-th="${it.k}" value="${vals[it.k] != null ? vals[it.k] : ""}"></label>`;
        box.appendChild(d);
      });
    });
  }

  async function loadThresholds() {
    try {
      const r = await fetch("/api/settings", { cache: "no-store" });
      const j = await r.json();
      state.thresholds = j.thresholds || {};
      state.thDefaults = j.defaults || {};
      state.excludeServices = j.exclude_services || [];
      $("filterServices").value = state.excludeServices.join("\n");
      renderThresholdFields(state.thresholds);
      $("thMsg").textContent = "";
      $("thMsg").className = "";
    } catch (e) {
      $("thMsg").textContent = "读取阈值失败：" + e.message;
      $("thMsg").className = "err-text";
    }
  }

  async function saveThresholds() {
    const th = {};
    let bad = false;
    document.querySelectorAll("#thFields input[data-th]").forEach((inp) => {
      const v = Number(inp.value);
      if (inp.value === "" || !Number.isFinite(v) || v < 0) bad = true;
      th[inp.dataset.th] = v;
    });
    const m = $("thMsg");
    if (bad) { m.textContent = "请输入合法的非负数"; m.className = "err-text"; return; }
    m.textContent = "保存中…"; m.className = "";
    try {
      const r = await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
                                               body: JSON.stringify({ thresholds: th }) });
      const j = await r.json();
      if (!j.ok) { m.textContent = "保存失败：" + (j.error || ""); m.className = "err-text"; return; }
      state.thresholds = j.thresholds;
      renderThresholdFields(j.thresholds);
      m.textContent = "已保存，正在按新阈值重新计算…"; m.className = "ok-text";
      load();
    } catch (e) {
      m.textContent = "保存失败：" + e.message; m.className = "err-text";
    }
  }

  function bindEnvUi() {
    $("envSelect").addEventListener("change", (e) => { if (e.target.value) switchEnv(e.target.value); });
    $("bizSelect").addEventListener("change", (e) => {
      state.biz = e.target.value; state.service = "";
      e.target.title = e.target.selectedOptions[0]?.textContent || "";
      syncDashboardUrl();
      showNavToast(state.biz ? "正在加载业务「" + (e.target.selectedOptions[0]?.textContent || "") + "」…" : "正在加载全部业务…");
      load();
    });
    $("svcSelect").addEventListener("change", (e) => {
      state.service = e.target.value;
      syncDashboardUrl();
      showNavToast(state.service ? "正在加载服务「" + state.service + "」…" : "正在加载全部服务（汇总）…");
      load();
    });
    $("envBtn").addEventListener("click", () => openModal(true));
    $("settingsTabs").addEventListener("click", (e) => {
      const b = e.target.closest("button[data-tab]");
      if (b) showSettingsTab(b.dataset.tab);
    });
    $("filterSave").addEventListener("click", async () => {
      const m = $("filterMsg");
      const pats = $("filterServices").value.split(/\n/).map((x) => x.trim()).filter(Boolean);
      m.textContent = "保存中…"; m.className = "mono-msg";
      try {
        const r = await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
                                                 body: JSON.stringify({ exclude_services: pats }) });
        const j = await r.json();
        if (!j.ok) { m.textContent = "保存失败：" + (j.error || ""); m.className = "mono-msg err-text"; return; }
        state.excludeServices = j.exclude_services || [];
        $("filterServices").value = state.excludeServices.join("\n");
        m.textContent = "已保存，正在按过滤规则重新计算…"; m.className = "mono-msg ok-text";
        load();
      } catch (e) {
        m.textContent = "保存失败：" + e.message; m.className = "mono-msg err-text";
      }
    });
    $("envClose").addEventListener("click", () => openModal(false));
    $("fCancel").addEventListener("click", () => {
      if (state.editingEnvId) { resetEnvForm(); return; }
      openModal(false);
    });
    $("envModal").addEventListener("click", (e) => { if (e.target === $("envModal")) openModal(false); });
    $("thSave").addEventListener("click", () => saveThresholds());
    $("thReset").addEventListener("click", () => {
      const d = state.thDefaults || {};
      document.querySelectorAll("#thFields input[data-th]").forEach((inp) => {
        if (d[inp.dataset.th] != null) inp.value = d[inp.dataset.th];
      });
      saveThresholds();
    });
    $("themeSave").addEventListener("click", () => {
      const checked = document.querySelector('input[name="themeOpt"]:checked');
      if (!checked) return;
      applyTheme(checked.value);
      const m = $("themeMsg");
      m.textContent = "已保存"; m.className = "ok-text";
    });
    $("refreshSave").addEventListener("click", () => {
      const m = $("refreshMsg");
      const on = (document.querySelector('input[name="refreshOpt"]:checked') || {}).value === "on";
      const sec = Number($("refreshSec").value);
      if (!Number.isInteger(sec) || sec < 5 || sec > 3600) {
        m.textContent = "间隔需为 5–3600 秒的整数"; m.className = "err-text";
        return;
      }
      state.refreshOn = on; state.refreshSec = sec; state.timer = sec;
      try { localStorage.setItem(REFRESH_KEY, JSON.stringify({ on: on, sec: sec, ver: 2 })); } catch (e) {}
      updateRefreshText();
      m.textContent = "已保存"; m.className = "ok-text";
    });

    $("fAuth").addEventListener("change", () => {
      const keyMode = $("fAuth").value === "apikey";
      $("rowPassword").hidden = keyMode;
      $("rowApiKey").hidden = !keyMode;
    });

    $("envList").addEventListener("click", async (e) => {
      const b = e.target.closest("button[data-act]");
      if (!b) return;
      const item = b.closest(".env-item");
      const id = item.getAttribute("data-id");
      const et = item.querySelector(".et");
      if (b.dataset.act === "edit") {
        startEditEnv(id);
      } else if (b.dataset.act === "use") {
        openModal(false);
        switchEnv(id);
      } else if (b.dataset.act === "test") {
        et.className = "et";
        et.textContent = "测试中…";
        try {
          const r = await fetch(`/api/envs/${id}/test`, { method: "POST" });
          const j = await r.json();
          et.textContent = j.ok ? "✓ " + j.message : "✗ " + (j.error || "连接失败");
          et.className = "et " + (j.ok ? "ok-text" : "err-text");
        } catch (err) {
          et.textContent = "✗ " + err.message;
          et.className = "et err-text";
        }
      } else if (b.dataset.act === "del") {
        if (!confirm("确定删除环境 " + id + " 吗？")) return;
        await fetch(`/api/envs/${id}`, { method: "DELETE" });
        const wasCurrent = state.envId === id;
        await refreshEnvs();
        if (state.editingEnvId === id) resetEnvForm();
        renderEnvList();
        if (wasCurrent && state.envId) {
          state.biz = ""; state.service = "";
          await refreshBiz(state.envId);
          load();
        }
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
      msg("保存中…", false);
      try {
        const r = await fetch("/api/envs", { method: "POST", headers: { "Content-Type": "application/json" },
                                             body: JSON.stringify(body) });
        const j = await r.json();
        if (!j.ok) { msg(j.error || "保存失败", true); return; }
        state.envs = j.envs;
        state.envId = j.active;
        state.biz = ""; state.service = "";
        localStorage.setItem("df_env_id", state.envId);
        renderEnvSelect();
        renderEnvList();
        msg("已保存，正在测试连接…", false);
        const tr = await fetch(`/api/envs/${editing ? body.id : state.envId}/test`, { method: "POST" });
        const tj = await tr.json();
        if (tj.ok) {
          resetEnvForm();
          msg("✓ " + tj.message, false);
          await refreshBiz(state.envId);
          load();
        } else {
          msg("已保存但连接失败：" + (tj.error || ""), true);
        }
      } catch (err) {
        msg("请求失败：" + err.message, true);
      }
    });
  }

  // ------------------------------------------- searchable select (业务 / 服务)
  function makeSearchSelect(sel) {
    const wrap = document.createElement("div");
    wrap.className = "ss";
    wrap.id = sel.id.replace("Select", "") + "SS";
    wrap.innerHTML = '<button type="button" class="ss-btn" aria-haspopup="listbox" aria-expanded="false"><span class="ss-label"></span><span class="ss-caret">▾</span></button>' +
      '<div class="ss-pop" hidden><input type="text" class="ss-input" placeholder="搜索…" autocomplete="off"><div class="ss-list"></div></div>';
    sel.parentNode.insertBefore(wrap, sel);
    sel.style.display = "none";
    const btn = wrap.querySelector(".ss-btn"), label = wrap.querySelector(".ss-label");
    const pop = wrap.querySelector(".ss-pop"), inp = wrap.querySelector(".ss-input"), list = wrap.querySelector(".ss-list");
    let opened = false;
    function sync() {
      wrap.hidden = sel.hidden || !sel.options.length;
      label.textContent = sel.selectedOptions[0]?.textContent || "";
      btn.title = sel.title || label.textContent;
      if (opened) render();
    }
    function render() {
      const q = inp.value.trim().toLowerCase();
      const opts = [...sel.options].map((o) => ({ v: o.value, t: o.textContent }));
      const shown = opts.filter((o) => !q || o.t.toLowerCase().includes(q));
      list.innerHTML = shown.map((o) => `<div class="ss-item${o.v === sel.value ? " active" : ""}" data-v="${esc(o.v)}">${esc(o.t)}</div>`).join("") || '<div class="ss-empty">无匹配项</div>';
      list.querySelectorAll(".ss-item").forEach((node) => node.addEventListener("click", () => {
        sel.value = node.dataset.v;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
        close();
      }));
    }
    function open() { opened = true; pop.hidden = false; inp.value = ""; inp.placeholder = "搜索…"; render(); inp.focus(); btn.setAttribute("aria-expanded", "true"); }
    function close() { opened = false; pop.hidden = true; btn.setAttribute("aria-expanded", "false"); }
    btn.addEventListener("click", (e) => { e.stopPropagation(); if (opened) close(); else open(); });
    inp.addEventListener("input", render);
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { close(); btn.focus(); }
      if (e.key === "Enter") { const first = list.querySelector(".ss-item"); if (first) first.click(); }
    });
    document.addEventListener("click", (e) => { if (opened && !wrap.contains(e.target)) close(); });
    new MutationObserver(sync).observe(sel, { attributes: true, childList: true, subtree: true });
    sel.addEventListener("change", sync);
    const vd = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
    Object.defineProperty(sel, "value", { configurable: true, get() { return vd.get.call(this); }, set(v) { vd.set.call(this, v); sync(); } });
    sync();
    return wrap;
  }

  // ---------------------------------------------------------------- boot
  $("rangeBtns").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    [...$("rangeBtns").children].forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    state.minutes = Number(b.dataset.min);
    state.custom = null;
    syncTimeInputs();
    closeTimePop();
    showNavToast("正在加载数据（" + $("timeLabel").textContent + "）…");
    load();
  });

  $("timeTrigger").addEventListener("click", () => {
    const pop = $("timePop");
    if (pop.hidden) { syncTimeInputs(); pop.hidden = false; }
    else pop.hidden = true;
    $("timeTrigger").setAttribute("aria-expanded", String(!pop.hidden));
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#timePicker")) closeTimePop();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeTimePop(); });
  $("timePop").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.tagName === "INPUT") $("applyRange").click();
  });

  $("compareBtns").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-cmp]");
    if (!b) return;
    const next = b.dataset.cmp;
    if (next === state.cmp) return;                    // 已经选中，不用再请求
    [...$("compareBtns").querySelectorAll("button")].forEach((x) => x.classList.toggle("active", x === b));
    state.cmp = next;
    if (!next && state.data) {
      // 点「不对比」：主数据没变，只是不要对比曲线 → 不用重新拉接口，本地去掉 compare 后重画
      state.data.compare = null;
      renderCharts(state.data);
      return;
    }
    showNavToast("正在加载对比数据…");
    load();
  });

  $("applyRange").addEventListener("click", () => {
    const s = fromLocalInput($("startInput").value);
    const en = fromLocalInput($("endInput").value);
    if (!s || !en) { alert("请填写开始时间和结束时间"); return; }
    if (s >= en) { alert("开始时间必须早于结束时间"); return; }
    if (en - s > 30 * 24 * 3600 * 1000) { alert("时间范围不能超过 30 天"); return; }
    state.custom = { start: s, end: en };
    state.minutes = Math.max(1, Math.round((en - s) / 60000));
    [...$("rangeBtns").children].forEach((x) => x.classList.remove("active"));
    syncTimeInputs();
    closeTimePop();
    showNavToast("正在加载自定义时间范围…");
    load();
  });

  function closeTimePop() {
    const pop = $("timePop"); if (!pop) return;
    pop.hidden = true;
    $("timeTrigger").setAttribute("aria-expanded", "false");
  }

  window.addEventListener("resize", () => { if (state.data) renderCharts(state.data); });

  if (window.matchMedia) {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    if (mq.addEventListener) mq.addEventListener("change", () => { if (themeChoice() === "auto") applyTheme("auto"); });
  }
  const rc = refreshCfg();
  state.refreshOn = rc.on; state.refreshSec = rc.sec; state.timer = rc.sec;
  updateRefreshText();
  COLORS = pal().cat;
  bindEnvUi();
  ["http", "mysql"].forEach((kind) => {
    const card = resourceCard(kind);
    if (card) card.addEventListener("toggle", () => onResourceToggle(kind, card.open));
  });
  makeSearchSelect($("bizSelect"));
  makeSearchSelect($("svcSelect"));
  $("refreshBtn").addEventListener("click", () => { showNavToast("正在刷新数据…"); load(); });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden || !state.refreshOn || state.loading) return;
    if (state.lastLoadAt && Date.now() - state.lastLoadAt >= state.refreshSec * 1000) {
      showNavToast("正在自动刷新数据…");
      load();
    }
  });
  // 点击异常事件标签：业务标签 → 只看该业务；服务标签 → 只看该服务
  const dfAnalyzeBtn = $("dfAnalyzeBtn");
  if (dfAnalyzeBtn) dfAnalyzeBtn.addEventListener("click", () => {
    const u = dfAnalyzeBtn.dataset.url;
    if (u) window.open(u, "_blank", "noopener");
  });
  $("issueList").addEventListener("click", (e) => {
    if (e.target.closest(".df-jump")) return;
    const tag = e.target.closest(".biz-tag[data-biz], .biz-tag[data-svc], .contrib-tag[data-svc], .issue[data-biz], .issue[data-svc]");
    if (!tag) return;
    if (tag.hasAttribute("data-svc")) {
      const name = tag.getAttribute("data-svc");
      if (!(state.serviceOptions || []).includes(name)) return;
      state.service = name;
      const sel = $("svcSelect");
      if (sel) sel.value = name;
      syncDashboardUrl();
      showNavToast("正在进入服务「" + name + "」的视图…");
      load();
      return;
    }
    const name = tag.getAttribute("data-biz");
    const bid = bizIdForName(name);
    if (!bid) return;
    state.biz = bid;
    state.service = "";
    const sel = $("bizSelect");
    if (sel) sel.value = bid;
    syncDashboardUrl();
    showNavToast("正在进入业务「" + name + "」的视图…");
    load();
  });
tickClock();
  setInterval(tickClock, 1000);
  syncTimeInputs();
  (async () => {
    showNavToast("正在加载页面数据…");
    try { await refreshEnvs(); } catch (e) { /* env api down, still try overview */ }
    try { await refreshBiz(state.envId); } catch (e) { /* no biz systems on this env */ }
    load();
    setInterval(tick, 1000);
  })();
})();
