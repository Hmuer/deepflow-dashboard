(() => {
  "use strict";
  // 在线人数心跳：页面可见时每 30 秒请求一次 /api/online（同时刷新匿名访客 Cookie 与登录会话），
  // 后台标签页暂停；首页用它更新「当前访问 N 人」。首页显示访客数（按 df_visitor Cookie 去重）。
  const INTERVAL = 30000;
  let timer = null;
  let inflight = false;

  function render(j) {
    if (!j) return;
    const visitors = typeof j.visitors === "number" ? j.visitors : j.online;
    if (typeof visitors !== "number") return;
    document.querySelectorAll(".js-online-count").forEach((el) => {
      el.textContent = String(visitors);
    });
    const host = document.getElementById("homeOnline");
    if (host) {
      let title = "最近 5 分钟活跃访客 " + visitors + " 人（按浏览器匿名 Cookie 去重，包含未登录访客）";
      if (typeof j.online === "number") title += "；活跃登录会话 " + j.online + " 个";
      host.title = title;
    }
  }

  function ping() {
    if (document.hidden || inflight) return;
    inflight = true;
    fetch("/api/online", { cache: "no-store", credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then(render)
      .catch(() => {})
      .finally(() => { inflight = false; });
  }

  function start() {
    if (timer) return;
    ping();
    timer = setInterval(ping, INTERVAL);
  }

  function stop() {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
    else start();
  });
  if (!document.hidden) start();
})();
