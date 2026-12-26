(() => {
  "use strict";

  const GROUPS = {
    start: "开始",
    guide: "功能指南",
    setup: "配置与口径",
    ops: "部署与排障",
    other: "其他",
  };
  const GROUP_OTHER = "other";
  const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

  let modal = null;
  let dialog = null;
  let content = null;
  let sectionsEl = null;
  let toc = null;
  let searchInput = null;
  let searchClear = null;
  let searchStatus = null;
  let searchSummary = null;
  let searchReset = null;
  let hitNext = null;
  let emptyEl = null;
  let emptyTitle = null;
  let side = null;
  let tocBtn = null;
  let sideClose = null;
  let sideScrim = null;
  let topBtn = null;
  let progressBar = null;
  let sideCount = null;
  let versionEl = null;

  let loaded = false;
  let loading = null;
  let items = [];
  let groups = [];
  let terms = [];
  let hits = [];
  let hitIndex = -1;
  let activeItem = null;
  let searchTimer = 0;
  let scrollBeforeSearch = null;
  let lastFocus = null;
  let sideLastFocus = null;
  let frame = 0;
  let versionLoaded = false;

  const $ = (sel) => modal.querySelector(sel);

  function pad(n) {
    return n < 10 ? "0" + n : String(n);
  }

  function reducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function drawerMode() {
    return window.matchMedia("(max-width: 900px)").matches;
  }

  function escapeRe(s) {
    return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function countOccurrences(text, needle) {
    if (!needle) return 0;
    let count = 0;
    let from = 0;
    while (true) {
      const at = text.indexOf(needle, from);
      if (at < 0) break;
      count += 1;
      from = at + needle.length;
    }
    return count;
  }

  function isEditable(el) {
    if (!el) return false;
    const tag = el.tagName;
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
  }

  function ensureModal() {
    if (modal) return;
    modal = document.createElement("div");
    modal.className = "modal-mask help-mask";
    modal.id = "helpModal";
    modal.hidden = true;
    modal.innerHTML = `
      <div class="modal help-modal" role="dialog" aria-modal="true" aria-labelledby="helpTitle" tabindex="-1">
        <div class="help-top">
          <div class="help-brand">
            <span class="help-mark" aria-hidden="true">?</span>
            <div class="help-brand-text">
              <div class="help-kicker">DeepFlow Dashboard · 使用文档</div>
              <h2 id="helpTitle">帮助手册</h2>
            </div>
          </div>
          <div class="help-search">
            <svg class="help-search-icon" viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.5"></circle><path d="M10.5 10.5 14 14"></path></svg>
            <input id="helpSearch" type="search" placeholder="搜索功能、指标或接口…" aria-label="搜索帮助手册" autocomplete="off" spellcheck="false" disabled>
            <button type="button" class="help-search-clear" id="helpSearchClear" aria-label="清除搜索" hidden>×</button>
            <kbd class="help-kbd" title="按 / 聚焦搜索">/</kbd>
          </div>
          <button type="button" class="help-toc-btn" id="helpTocBtn" aria-label="打开目录" aria-controls="helpSide" aria-expanded="false">目录</button>
          <button type="button" class="help-close" id="helpClose" aria-label="关闭帮助手册" title="关闭 (Esc)">×</button>
        </div>
        <div class="help-progress" aria-hidden="true"><span id="helpProgress"></span></div>
        <div class="help-body">
          <aside class="help-side" id="helpSide" aria-label="帮助目录">
            <div class="help-side-head">
              <span class="help-side-cap">目录</span>
              <span class="help-side-count" id="helpSideCount"></span>
              <button type="button" class="help-side-close" id="helpSideClose" aria-label="关闭目录">×</button>
            </div>
            <nav class="help-toc" id="helpToc" aria-label="手册章节"></nav>
            <div class="help-side-foot">
              <span>DeepFlow Dashboard</span>
              <span class="help-side-ver" id="helpVersion"></span>
            </div>
          </aside>
          <div class="help-side-scrim" id="helpSideScrim" hidden></div>
          <main class="help-content" id="helpContent" tabindex="-1" aria-label="帮助手册正文">
            <div class="help-doc">
              <div class="help-search-status" id="helpSearchStatus" role="status" hidden>
                <span id="helpSearchSummary"></span>
                <span class="help-search-actions">
                  <button type="button" id="helpHitNext" title="下一处匹配 (Enter)">下一处</button>
                  <button type="button" id="helpSearchReset" title="清除搜索 (Esc)">清除</button>
                </span>
              </div>
              <div class="help-sections" id="helpSections">
                <div class="help-loading">正在加载帮助手册…</div>
              </div>
              <div class="help-empty" id="helpEmpty" hidden>
                <div class="help-empty-mark" aria-hidden="true">∅</div>
                <div class="help-empty-title" id="helpEmptyTitle">没有找到匹配内容</div>
                <p class="help-empty-desc">试试更短的关键词，或按 Esc 清除搜索。</p>
                <button type="button" class="help-empty-btn" id="helpEmptyReset">清除搜索</button>
              </div>
            </div>
          </main>
          <button type="button" class="help-top-btn" id="helpTopBtn" aria-label="回到顶部" title="回到顶部" hidden>↑</button>
        </div>
      </div>`;
    document.body.appendChild(modal);

    dialog = $(".help-modal");
    content = $("#helpContent");
    sectionsEl = $("#helpSections");
    toc = $("#helpToc");
    searchInput = $("#helpSearch");
    searchClear = $("#helpSearchClear");
    searchStatus = $("#helpSearchStatus");
    searchSummary = $("#helpSearchSummary");
    searchReset = $("#helpSearchReset");
    hitNext = $("#helpHitNext");
    emptyEl = $("#helpEmpty");
    emptyTitle = $("#helpEmptyTitle");
    side = $("#helpSide");
    tocBtn = $("#helpTocBtn");
    sideClose = $("#helpSideClose");
    sideScrim = $("#helpSideScrim");
    topBtn = $("#helpTopBtn");
    progressBar = $("#helpProgress");
    sideCount = $("#helpSideCount");
    versionEl = $("#helpVersion");

    $("#helpClose").addEventListener("click", closeHelp);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeHelp();
    });
    searchInput.addEventListener("input", onSearchInput);
    searchInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && hits.length) {
        e.preventDefault();
        nextHit(e.shiftKey ? -1 : 1);
      }
    });
    searchClear.addEventListener("click", () => {
      clearSearch(true);
      searchInput.focus();
    });
    searchReset.addEventListener("click", () => {
      clearSearch(true);
      searchInput.focus();
    });
    $("#helpEmptyReset").addEventListener("click", () => {
      clearSearch(true);
      searchInput.focus();
    });
    hitNext.addEventListener("click", () => nextHit(1));

    toc.addEventListener("click", (e) => {
      const link = e.target.closest("a[data-index]");
      if (!link) return;
      e.preventDefault();
      const item = items[Number(link.dataset.index)];
      if (!item) return;
      closeSide(false);
      const heading = item.el.querySelector("h3");
      if (heading && heading.focus) heading.focus({ preventScroll: true });
      content.scrollTo({
        top: sectionTop(item),
        behavior: reducedMotion() ? "auto" : "smooth",
      });
    });

    tocBtn.addEventListener("click", () => {
      if (dialog.classList.contains("toc-open")) closeSide(true);
      else openSide();
    });
    sideClose.addEventListener("click", () => closeSide(true));
    sideScrim.addEventListener("click", () => closeSide(true));
    topBtn.addEventListener("click", () => {
      content.scrollTo({ top: 0, behavior: reducedMotion() ? "auto" : "smooth" });
    });

    content.addEventListener("scroll", scheduleUpdate, { passive: true });
    window.addEventListener("resize", onResize);

    syncSideState();
    loadVersion();
  }

  function loadVersion() {
    if (versionLoaded || !versionEl) return;
    const existing = document.querySelector(".js-app-version");
    if (existing && existing.textContent.trim()) {
      versionEl.textContent = existing.textContent.trim();
      versionLoaded = true;
      return;
    }
    fetch("/api/version", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => {
        if (j && j.version) {
          versionEl.textContent = "v" + j.version;
          versionLoaded = true;
        }
      })
      .catch(() => {});
  }

  function syncSideState() {
    if (!side) return;
    const hidden = drawerMode() && !dialog.classList.contains("toc-open");
    side.inert = hidden;
    if (hidden) side.setAttribute("aria-hidden", "true");
    else side.removeAttribute("aria-hidden");
  }

  function openSide() {
    sideLastFocus = document.activeElement;
    dialog.classList.add("toc-open");
    tocBtn.setAttribute("aria-expanded", "true");
    sideScrim.hidden = false;
    syncSideState();
    const target = toc.querySelector("a.active") || toc.querySelector("a[data-index]:not([hidden])") || sideClose;
    if (target) target.focus({ preventScroll: true });
  }

  function closeSide(restoreFocus) {
    if (!dialog.classList.contains("toc-open")) return;
    dialog.classList.remove("toc-open");
    tocBtn.setAttribute("aria-expanded", "false");
    sideScrim.hidden = true;
    syncSideState();
    if (restoreFocus !== false && sideLastFocus && document.contains(sideLastFocus)) {
      sideLastFocus.focus({ preventScroll: true });
    }
  }

  function onResize() {
    if (dialog.classList.contains("toc-open") && !drawerMode()) closeSide(false);
    syncSideState();
    scheduleUpdate();
  }

  function buildContent(html) {
    sectionsEl.innerHTML = html;
    const frag = document.createDocumentFragment();
    const pre = [];
    let current = null;

    Array.from(sectionsEl.childNodes).forEach((node) => {
      if (node.nodeType === 1 && node.nodeName === "H3") {
        current = document.createElement("section");
        current.className = "help-section";
        frag.appendChild(current);
        current.appendChild(node);
        return;
      }
      if (current) {
        current.appendChild(node);
      } else if (node.nodeType === 1 || (node.nodeType === 3 && node.nodeValue.trim())) {
        pre.push(node);
      }
    });

    if (pre.length) {
      const preamble = document.createElement("div");
      preamble.className = "help-preamble";
      pre.forEach((n) => preamble.appendChild(n));
      sectionsEl.replaceChildren(preamble, frag);
    } else {
      sectionsEl.replaceChildren(frag);
    }

    const secNodes = Array.from(sectionsEl.children).filter((el) => el.classList.contains("help-section"));
    items = [];

    secNodes.forEach((sec, i) => {
      const h3 = sec.querySelector("h3");
      if (!h3) return;
      const title = h3.textContent.trim();
      const rawGroup = h3.dataset.group || GROUP_OTHER;
      const group = Object.prototype.hasOwnProperty.call(GROUPS, rawGroup) ? rawGroup : GROUP_OTHER;
      const num = i + 1;
      const id = "help-sec-" + num;

      h3.id = id;
      h3.dataset.group = group;
      h3.tabIndex = -1;

      const idx = document.createElement("span");
      idx.className = "help-sec-idx";
      idx.textContent = pad(num);
      const titleEl = document.createElement("span");
      titleEl.className = "help-sec-title";
      titleEl.textContent = title;
      h3.textContent = "";
      h3.append(idx, titleEl);

      sec.querySelectorAll("table").forEach((table) => {
        if (table.parentElement && table.parentElement.classList.contains("help-table-wrap")) return;
        const wrap = document.createElement("div");
        wrap.className = "help-table-wrap";
        table.parentNode.insertBefore(wrap, table);
        wrap.appendChild(table);
      });

      if (title === "这是什么") {
        sec.classList.add("help-section--intro");
        const ul = sec.querySelector("ul");
        if (ul) {
          ul.classList.add("help-feature-grid");
          Array.from(ul.children).forEach((li) => {
            if (li.tagName !== "LI") return;
            const b = li.querySelector("b");
            if (!b) return;
            const rest = [];
            let n = b.nextSibling;
            while (n) {
              rest.push(n);
              n = n.nextSibling;
            }
            if (!rest.length) return;
            const desc = document.createElement("span");
            desc.className = "help-feature-desc";
            rest.forEach((rn) => desc.appendChild(rn));
            desc.textContent = desc.textContent.replace(/^[：:]\s*/, "");
            li.appendChild(desc);
          });
        }
      }

      const bodyText = Array.from(sec.childNodes)
        .filter((n) => n !== h3)
        .map((n) => n.textContent || "")
        .join(" ");

      items.push({
        el: sec,
        num,
        title,
        group,
        searchText: (title + " " + bodyText).toLowerCase(),
        origHTML: sec.innerHTML,
        link: null,
        hit: null,
      });
    });

    buildToc();
    searchStatus.hidden = true;
    emptyEl.hidden = true;
    content.scrollTop = 0;
    scrollBeforeSearch = null;
    scheduleUpdate();
  }

  function buildToc() {
    toc.innerHTML = "";
    groups = [];
    const map = new Map();

    items.forEach((item, i) => {
      let g = map.get(item.group);
      if (!g) {
        const el = document.createElement("div");
        el.className = "help-toc-group";
        el.dataset.group = item.group;
        const label = document.createElement("div");
        label.className = "help-toc-label";
        label.textContent = GROUPS[item.group] || GROUPS[GROUP_OTHER];
        const list = document.createElement("div");
        list.className = "help-toc-items";
        el.append(label, list);
        toc.appendChild(el);
        g = { el, links: [] };
        map.set(item.group, g);
        groups.push(g);
      }

      const a = document.createElement("a");
      a.href = "#help-sec-" + item.num;
      a.dataset.index = String(i);
      a.title = item.title;
      const idx = document.createElement("span");
      idx.className = "help-toc-idx";
      idx.textContent = pad(item.num);
      const title = document.createElement("span");
      title.className = "help-toc-title";
      title.textContent = item.title;
      const hit = document.createElement("span");
      hit.className = "help-toc-hit";
      hit.hidden = true;
      a.append(idx, title, hit);
      g.el.querySelector(".help-toc-items").appendChild(a);

      item.link = a;
      item.hit = hit;
      g.links.push(a);
    });

    updateSideCount();
  }

  function updateSideCount(filtered) {
    if (!sideCount) return;
    if (typeof filtered === "number" && terms.length) {
      sideCount.textContent = filtered + " / " + items.length + " 章节";
    } else {
      sideCount.textContent = items.length ? items.length + " 章节" : "";
    }
  }

  function restoreMarks(item) {
    if (item.el.querySelector("mark.help-hit")) item.el.innerHTML = item.origHTML;
  }

  function highlightSection(sec, words) {
    const re = new RegExp(words.map(escapeRe).join("|"), "gi");
    const walker = document.createTreeWalker(sec, NodeFilter.SHOW_TEXT, null);
    const nodes = [];
    while (walker.nextNode()) {
      const node = walker.currentNode;
      const parent = node.parentElement;
      if (!parent || parent.closest(".help-sec-idx")) continue;
      nodes.push(node);
    }
    nodes.forEach((node) => {
      const text = node.nodeValue;
      if (!text) return;
      re.lastIndex = 0;
      let last = 0;
      let match;
      let frag = null;
      while ((match = re.exec(text))) {
        if (!match[0]) {
          re.lastIndex += 1;
          continue;
        }
        if (!frag) frag = document.createDocumentFragment();
        if (match.index > last) frag.appendChild(document.createTextNode(text.slice(last, match.index)));
        const mark = document.createElement("mark");
        mark.className = "help-hit";
        mark.textContent = match[0];
        frag.appendChild(mark);
        last = match.index + match[0].length;
      }
      if (!frag) return;
      if (last < text.length) frag.appendChild(document.createTextNode(text.slice(last)));
      node.parentNode.replaceChild(frag, node);
    });
  }

  function sectionTop(item) {
    const cr = content.getBoundingClientRect();
    const sr = item.el.getBoundingClientRect();
    const sticky = searchStatus && !searchStatus.hidden ? searchStatus.offsetHeight + 14 : 0;
    return Math.max(0, content.scrollTop + (sr.top - cr.top) - sticky - 14);
  }

  function scheduleUpdate() {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      updateActive();
      updateProgress();
      updateTopBtn();
    });
  }

  function updateActive() {
    if (!items.length) {
      setActive(null);
      return;
    }
    const cr = content.getBoundingClientRect();
    const visible = items.filter((it) => !it.el.hidden);
    if (!visible.length) {
      setActive(null);
      return;
    }
    let act = null;
    for (const it of visible) {
      if (it.el.getBoundingClientRect().top - cr.top <= 120) act = it;
    }
    if (content.scrollTop + content.clientHeight >= content.scrollHeight - 2) {
      act = visible[visible.length - 1];
    }
    if (!act) act = visible[0];
    setActive(act);
  }

  function setActive(item) {
    if (activeItem === item) return;
    if (activeItem && activeItem.link) {
      activeItem.link.classList.remove("active");
      activeItem.link.removeAttribute("aria-current");
    }
    activeItem = item;
    if (item && item.link) {
      item.link.classList.add("active");
      item.link.setAttribute("aria-current", "location");
      ensureTocVisible(item.link);
    }
  }

  function ensureTocVisible(link) {
    if (!toc || toc.offsetParent === null) return;
    const lr = link.getBoundingClientRect();
    const tr = toc.getBoundingClientRect();
    if (lr.top < tr.top + 8) toc.scrollTop -= tr.top + 8 - lr.top;
    else if (lr.bottom > tr.bottom - 8) toc.scrollTop += lr.bottom - (tr.bottom - 8);
  }

  function updateProgress() {
    if (!progressBar) return;
    const max = content.scrollHeight - content.clientHeight;
    const pct = max > 0 ? Math.min(100, Math.max(0, (content.scrollTop / max) * 100)) : 100;
    progressBar.style.width = pct.toFixed(2) + "%";
  }

  function updateTopBtn() {
    if (!topBtn) return;
    topBtn.hidden = content.scrollTop < 320;
  }

  function onSearchInput() {
    const value = searchInput.value;
    searchClear.hidden = !value;
    if (searchTimer) clearTimeout(searchTimer);
    if (!value.trim()) {
      clearSearch(true);
      return;
    }
    searchTimer = window.setTimeout(applySearch, 130);
  }

  function applySearch() {
    const raw = searchInput.value.trim();
    const words = Array.from(new Set(raw.toLowerCase().split(/\s+/).filter(Boolean)));
    if (!words.length) {
      clearSearch(true);
      return;
    }
    if (!terms.length) scrollBeforeSearch = content.scrollTop;
    terms = words;
    hitIndex = -1;
    setActive(null);

    let visible = 0;
    let total = 0;

    items.forEach((item) => {
      restoreMarks(item);
      const found = terms.every((t) => item.searchText.indexOf(t) >= 0);
      item.el.hidden = !found;
      if (!found) {
        item.hit.hidden = true;
        item.hit.textContent = "";
        return;
      }
      visible += 1;
      let count = 0;
      terms.forEach((t) => {
        count += countOccurrences(item.searchText, t);
      });
      total += count;
      item.hit.textContent = count ? String(count) : "";
      item.hit.hidden = !count;
      highlightSection(item.el, terms);
    });

    groups.forEach((g) => {
      g.el.hidden = !g.links.some((link) => !link.hidden);
    });

    hits = Array.from(sectionsEl.querySelectorAll("mark.help-hit"));
    searchStatus.hidden = false;
    searchSummary.textContent = visible
      ? "找到 " + visible + " 个章节 · " + total + " 处匹配"
      : "没有找到「" + raw + "」";
    hitNext.hidden = hits.length === 0;
    emptyEl.hidden = visible !== 0;
    if (!visible) emptyTitle.textContent = "没有找到「" + raw + "」";
    updateSideCount(visible);

    if (visible) {
      const first = items.find((it) => !it.el.hidden);
      if (first) content.scrollTop = sectionTop(first);
    }

    scheduleUpdate();
  }

  function clearSearch(restoreScroll) {
    if (searchTimer) {
      clearTimeout(searchTimer);
      searchTimer = 0;
    }
    if (!searchInput.value && !terms.length) {
      searchClear.hidden = true;
      searchStatus.hidden = true;
      emptyEl.hidden = true;
      return;
    }
    searchInput.value = "";
    searchClear.hidden = true;
    searchStatus.hidden = true;
    emptyEl.hidden = true;
    terms = [];
    hits = [];
    hitIndex = -1;
    items.forEach((item) => {
      restoreMarks(item);
      item.el.hidden = false;
      if (item.hit) {
        item.hit.hidden = true;
        item.hit.textContent = "";
      }
    });
    groups.forEach((g) => {
      g.el.hidden = false;
    });
    updateSideCount();
    if (restoreScroll !== false && scrollBeforeSearch != null) {
      content.scrollTop = scrollBeforeSearch;
    }
    scrollBeforeSearch = null;
    setActive(null);
    scheduleUpdate();
  }

  function nextHit(dir) {
    if (!hits.length) return;
    let idx;
    if (hitIndex < 0) idx = dir < 0 ? hits.length - 1 : 0;
    else idx = (hitIndex + dir + hits.length) % hits.length;
    if (hits[hitIndex]) hits[hitIndex].classList.remove("is-current");
    hitIndex = idx;
    const el = hits[idx];
    el.classList.add("is-current");
    el.scrollIntoView({ block: "center", behavior: reducedMotion() ? "auto" : "smooth" });
  }

  async function load() {
    if (loaded) return;
    if (loading) return loading;
    loading = (async () => {
      try {
        const r = await fetch("/static/help-content.html", { cache: "no-store" });
        if (!r.ok) throw new Error("HTTP " + r.status);
        const html = await r.text();
        buildContent(html);
        loaded = true;
        searchInput.disabled = false;
      } catch (e) {
        loading = null;
        showLoadError(e);
      }
    })();
    return loading;
  }

  function showLoadError(e) {
    searchInput.disabled = true;
    sectionsEl.innerHTML =
      '<div class="help-error"><b>帮助手册加载失败</b>' +
      '<p class="help-error-msg"></p>' +
      '<button type="button" class="help-retry" id="helpRetry">重新加载</button></div>';
    const msg = sectionsEl.querySelector(".help-error-msg");
    msg.textContent = "无法读取 /static/help-content.html：" + (e && e.message ? e.message : "未知错误");
    sectionsEl.querySelector("#helpRetry").addEventListener("click", () => {
      sectionsEl.innerHTML = '<div class="help-loading">正在重新加载帮助手册…</div>';
      searchInput.disabled = true;
      load();
    });
  }

  function trapFocus(e) {
    if (e.key !== "Tab") return;
    const scope = dialog.classList.contains("toc-open") ? side : modal;
    const focusables = Array.from(scope.querySelectorAll(FOCUSABLE)).filter(
      (el) => !el.hidden && !el.disabled && !el.closest("[inert]") && el.getClientRects().length
    );
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (e.shiftKey) {
      if (active === first || !scope.contains(active)) {
        e.preventDefault();
        last.focus();
      }
    } else if (active === last || !scope.contains(active)) {
      e.preventDefault();
      first.focus();
    }
  }

  async function openHelp() {
    ensureModal();
    if (modal.hidden) {
      lastFocus = document.activeElement;
      modal.hidden = false;
      document.body.classList.add("help-open");
      dialog.focus({ preventScroll: true });
    }
    await load();
    requestAnimationFrame(() => {
      updateActive();
      updateProgress();
      updateTopBtn();
    });
  }

  function closeHelp() {
    if (!modal || modal.hidden) return;
    closeSide(false);
    if (searchInput.value) clearSearch(true);
    modal.hidden = true;
    document.body.classList.remove("help-open");
    if (lastFocus && document.contains(lastFocus)) lastFocus.focus({ preventScroll: true });
  }

  document.addEventListener("keydown", (e) => {
    if (!modal || modal.hidden) return;
    if (e.key === "Escape") {
      if (dialog.classList.contains("toc-open")) {
        closeSide(true);
        e.preventDefault();
        return;
      }
      if (searchInput.value) {
        clearSearch(true);
        searchInput.focus();
        e.preventDefault();
        return;
      }
      closeHelp();
      e.preventDefault();
      return;
    }
    if (e.key === "/" && !isEditable(e.target) && !e.metaKey && !e.ctrlKey && !e.altKey) {
      e.preventDefault();
      searchInput.focus();
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      searchInput.focus();
      return;
    }
    if (e.key === "Tab") trapFocus(e);
  });

  document.querySelectorAll("#readmeBtn, #homeReadmeBtn").forEach((btn) => {
    btn.addEventListener("click", openHelp);
  });
})();
