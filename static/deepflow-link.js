/* DeepFlow 下钻链接：把后端返回的 path / params 与当前时间窗口拼成 DeepFlow 控制台地址。
   后端按环境版本决定下钻路径和固定参数；时间在这里按浏览器本地时区格式化，
   这样业务健康看板 / 业务全景状态看到的时间段与 DeepFlow 中打开的时间段一致。 */
(function () {
  "use strict";
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function fmtTime(ms) {
    var d = new Date(ms);
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) + " " +
      pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
  }
  function url(link, base, win) {
    if (!link || !link.path) return "";
    var params = link.params || {};
    var parts = [];
    Object.keys(params).forEach(function (k) {
      var v = params[k];
      if (v === undefined || v === null) return;
      parts.push(encodeURIComponent(k) + "=" + encodeURIComponent(String(v)));
    });
    if (win && win.start && win.end) {
      var ts = JSON.stringify({
        startTimeStr: fmtTime(win.start),
        endTimeStr: fmtTime(win.end),
        interval: 2,
        isAutoInterval: true
      });
      parts.push("timestamp=" + encodeURIComponent(ts));
    }
    var b = String(base || "").replace(/\/+$/, "");
    return b + link.path + (parts.length ? "?" + parts.join("&") : "");
  }
  function open(link, base, win) {
    var u = url(link, base, win);
    if (u) window.open(u, "_blank", "noopener");
    return u;
  }
  window.DFDeepFlowLink = { url: url, open: open, fmtTime: fmtTime };
})();
