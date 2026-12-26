/* 通用可搜索下拉：把原生 select 包装成带搜索框的下拉，保留 value / change / options 语义。
 * 用法：dfMakeSearchSelect(document.getElementById("xxx"), { placeholder: "搜索用户…" });
 * 页面需要在业务脚本之前引入本文件；样式复用 style.css 的 .ss / .ss-*。
 */
(function () {
  "use strict";
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));

  function makeSearchSelect(sel, opts) {
    if (!sel || sel.dataset.dfSearchSelect === "1") return null;
    sel.dataset.dfSearchSelect = "1";
    const placeholder = (opts && opts.placeholder) || sel.dataset.searchPlaceholder || "搜索…";
    const wrap = document.createElement("div");
    wrap.className = "ss";
    wrap.id = sel.id ? sel.id + "SS" : "";
    wrap.setAttribute("data-for", sel.id || "");
    wrap.innerHTML =
      '<button type="button" class="ss-btn" aria-haspopup="listbox" aria-expanded="false">' +
        '<span class="ss-label"></span><span class="ss-caret" aria-hidden="true">▾</span>' +
      '</button>' +
      '<div class="ss-pop" hidden>' +
        '<input type="text" class="ss-input" placeholder="' + esc(placeholder) + '" autocomplete="off">' +
        '<div class="ss-list" role="listbox"></div>' +
      '</div>';
    sel.parentNode.insertBefore(wrap, sel);
    sel.style.display = "none";

    const btn = wrap.querySelector(".ss-btn");
    const label = wrap.querySelector(".ss-label");
    const pop = wrap.querySelector(".ss-pop");
    const inp = wrap.querySelector(".ss-input");
    const list = wrap.querySelector(".ss-list");
    let opened = false;

    function sync() {
      wrap.hidden = !!(sel.hidden || !sel.options.length);
      label.textContent = sel.selectedOptions[0]?.textContent || "";
      btn.title = sel.title || label.textContent;
      btn.setAttribute("aria-label", btn.title || "选择");
      if (opened) render();
    }

    function render() {
      const q = inp.value.trim().toLowerCase();
      const opts = [...sel.options]
        .filter((o) => !o.disabled)
        .map((o) => ({ v: o.value, t: o.textContent }));
      const shown = opts.filter((o) => !q || o.t.toLowerCase().includes(q) || String(o.v).toLowerCase().includes(q));
      list.innerHTML = shown.map((o) =>
        `<div class="ss-item${o.v === sel.value ? " active" : ""}" role="option" aria-selected="${o.v === sel.value}" data-v="${esc(o.v)}">${esc(o.t)}</div>`
      ).join("") || '<div class="ss-empty">无匹配项</div>';
      list.querySelectorAll(".ss-item").forEach((node) => node.addEventListener("click", () => {
        sel.value = node.dataset.v;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
        close();
      }));
    }

    function open() {
      if (opened) return;
      opened = true;
      pop.hidden = false;
      inp.value = "";
      render();
      inp.focus();
      btn.setAttribute("aria-expanded", "true");
    }
    function close() {
      opened = false;
      pop.hidden = true;
      btn.setAttribute("aria-expanded", "false");
    }

    btn.addEventListener("click", (e) => { e.stopPropagation(); if (opened) close(); else open(); });
    inp.addEventListener("input", render);
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); close(); btn.focus(); }
      if (e.key === "Enter") {
        e.preventDefault();
        const first = list.querySelector(".ss-item");
        if (first) first.click();
      }
    });
    document.addEventListener("click", (e) => { if (opened && !wrap.contains(e.target)) close(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && opened) { close(); btn.focus(); } });

    // 点击 label（for=原生 select）时打开下拉，避免命中被隐藏的原生 select。
    [...document.querySelectorAll("label")].forEach((lb) => {
      if (lb.htmlFor === sel.id) lb.addEventListener("click", (e) => { e.preventDefault(); open(); });
    });

    new MutationObserver(sync).observe(sel, { attributes: true, childList: true, subtree: true });
    sel.addEventListener("change", sync);
    const vd = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
    Object.defineProperty(sel, "value", {
      configurable: true,
      get() { return vd.get.call(this); },
      set(v) { vd.set.call(this, v); sync(); },
    });
    sync();
    return wrap;
  }

  window.dfMakeSearchSelect = makeSearchSelect;
})();
