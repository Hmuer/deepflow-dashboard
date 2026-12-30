(() => {
  "use strict";

  const GROUPS = {
    start: "开始",
    guide: "功能指南",
    setup: "配置与口径",
    ops: "部署与排障",
    changelog: "版本更新",
    other: "其他",
  };
  const GROUP_ORDER = ["start", "guide", "setup", "ops", "changelog", "other"];
  const GROUP_DESC = {
    start: "手册范围、首页入口与登录会话",
    guide: "每个功能页怎么用、数据来自哪里",
    setup: "阈值、环境与指标口径",
    ops: "部署、安全、备份与排障",
    changelog: "每个版本的更新内容与发布时间",
    other: "其余章节",
  };
  const CHANGELOG_TITLE = "版本更新说明";
  const GROUP_OTHER = "other";
  const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

  let modal = null;
  let dialog = null;
  let content = null;
  let sectionsEl = null;
  let homeEl = null;
  let resultsEl = null;
  let toc = null;
  let homeLink = null;
  let searchInput = null;
  let searchClear = null;
  let searchStatus = null;
  let searchSummary = null;
  let searchReset = null;
  let hitNext = null;
  let resultsBtn = null;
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
  let searchResults = [];
  let activeItem = null;
  let currentItem = null;
  let view = "home";
  let viewBeforeSearch = "home";
  let chapterBeforeSearch = null;
  let scrollBeforeSearch = 0;
  let searchTimer = 0;
  let lastFocus = null;
  let sideLastFocus = null;
  let frame = 0;
  let versionLoaded = false;
  let changelogMeta = null;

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
                  <button type="button" id="helpSearchResults" title="返回搜索结果">结果</button>
                  <button type="button" id="helpHitNext" title="下一处匹配 (Enter)">下一处</button>
                  <button type="button" id="helpSearchReset" title="清除搜索 (Esc)">清除</button>
                </span>
              </div>
              <div class="help-home" id="helpHome" hidden></div>
              <div class="help-results" id="helpResults" hidden></div>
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
    homeEl = $("#helpHome");
    resultsEl = $("#helpResults");
    toc = $("#helpToc");
    searchInput = $("#helpSearch");
    searchClear = $("#helpSearchClear");
    searchStatus = $("#helpSearchStatus");
    searchSummary = $("#helpSearchSummary");
    searchReset = $("#helpSearchReset");
    hitNext = $("#helpHitNext");
    resultsBtn = $("#helpSearchResults");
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
    resultsBtn.addEventListener("click", () => {
      if (terms.length) showResults(true);
    });
    $("#helpEmptyReset").addEventListener("click", () => {
      clearSearch(true);
      searchInput.focus();
    });
    hitNext.addEventListener("click", () => nextHit(1));

    toc.addEventListener("click", (e) => {
      if (e.target.closest("[data-toc-home]")) {
        e.preventDefault();
        clearSearch(false);
        showHome(true);
        closeSide(false);
        return;
      }
      const link = e.target.closest("a[data-index]");
      if (!link) return;
      e.preventDefault();
      const item = items[Number(link.dataset.index)];
      if (!item) return;
      closeSide(false);
      clearSearch(false);
      openChapter(item, { focus: true });
    });

    homeEl.addEventListener("click", (e) => {
      if (e.target.closest("[data-help-latest]")) {
        const changelogItem = findItemByTitle(CHANGELOG_TITLE);
        if (changelogItem) {
          clearSearch(false);
          openChapter(changelogItem, { focus: true });
        }
        return;
      }
      const link = e.target.closest("[data-index]");
      if (!link) return;
      const item = items[Number(link.dataset.index)];
      if (!item) return;
      clearSearch(false);
      openChapter(item, { focus: true });
    });

    resultsEl.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-index]");
      if (!btn) return;
      const item = items[Number(btn.dataset.index)];
      if (!item) return;
      openChapter(item, { focus: true, jumpHit: true });
    });

    sectionsEl.addEventListener("click", (e) => {
      const tool = e.target.closest("[data-help-release]");
      if (tool) {
        const section = tool.closest(".help-section");
        const open = tool.dataset.helpRelease === "open";
        if (section) {
          section.querySelectorAll("details.help-release").forEach((el) => {
            el.open = open;
          });
        }
        return;
      }
      const homeBtn = e.target.closest("[data-help-home]");
      if (homeBtn) {
        clearSearch(false);
        showHome(true);
        return;
      }
      const prevBtn = e.target.closest("[data-help-prev]");
      if (prevBtn && currentItem) {
        const target = items[currentItem.index - 1];
        if (target) {
          clearSearch(false);
          openChapter(target, { focus: true });
        }
        return;
      }
      const nextBtn = e.target.closest("[data-help-next]");
      if (nextBtn && currentItem) {
        const target = items[currentItem.index + 1];
        if (target) {
          clearSearch(false);
          openChapter(target, { focus: true });
        }
      }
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
    const target = toc.querySelector("a.active") || toc.querySelector(".help-toc-home.active") ||
      toc.querySelector("a[data-index]") || sideClose;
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

    const secNodes = Array.from(sectionsEl.querySelectorAll(".help-section"));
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
        index: items.length,
        title,
        group,
        searchText: (title + " " + bodyText).toLowerCase(),
        bodyText: bodyText.replace(/\s+/g, " ").trim(),
        origHTML: sec.innerHTML,
        link: null,
        hit: null,
      });
    });

    decorateChapters();
    buildToc();
    buildHome();
    searchStatus.hidden = true;
    emptyEl.hidden = true;
    content.scrollTop = 0;
    scrollBeforeSearch = null;
    showHome(false);
    scheduleUpdate();
  }

  function decorateChapters() {
    items.forEach((item, i) => {
      const bar = document.createElement("div");
      bar.className = "help-chapter-bar";
      const back = document.createElement("button");
      back.type = "button";
      back.className = "help-chapter-back";
      back.dataset.helpHome = "";
      back.textContent = "← 目录";
      const meta = document.createElement("span");
      meta.className = "help-chapter-meta";
      meta.textContent = (GROUPS[item.group] || GROUPS[GROUP_OTHER]) + " · " + pad(item.num) + " / " + pad(items.length);
      bar.append(back, meta);
      item.el.insertBefore(bar, item.el.firstChild);

      const nav = document.createElement("div");
      nav.className = "help-chapter-nav";
      if (i > 0) {
        nav.appendChild(chapterNavButton(items[i - 1], "prev"));
      }
      if (i < items.length - 1) {
        nav.appendChild(chapterNavButton(items[i + 1], "next"));
      }
      item.el.appendChild(nav);
      item.origHTML = item.el.innerHTML;
    });
  }

  function chapterNavButton(item, dir) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "help-chapter-nav-btn help-chapter-nav-" + dir;
    btn.dataset[dir === "prev" ? "helpPrev" : "helpNext"] = "";
    const kicker = document.createElement("span");
    kicker.className = "help-chapter-nav-kicker";
    kicker.textContent = dir === "prev" ? "← 上一章" : "下一章 →";
    const title = document.createElement("span");
    title.className = "help-chapter-nav-title";
    title.textContent = item.title;
    btn.append(kicker, title);
    return btn;
  }

  function orderedGroups() {
    const map = new Map();
    items.forEach((item) => {
      if (!map.has(item.group)) map.set(item.group, []);
      map.get(item.group).push(item);
    });
    const order = [];
    GROUP_ORDER.forEach((key) => {
      if (map.has(key)) order.push(key);
    });
    Array.from(map.keys()).forEach((key) => {
      if (order.indexOf(key) < 0) order.push(key);
    });
    return order.map((key) => ({ key, label: GROUPS[key] || GROUPS[GROUP_OTHER], items: map.get(key) }));
  }

  function findItemByTitle(title) {
    return items.find((item) => item.title === title) || null;
  }

  function buildToc() {
    toc.innerHTML = "";
    groups = [];
    const home = document.createElement("button");
    home.type = "button";
    home.className = "help-toc-home";
    home.dataset.tocHome = "";
    const homeIdx = document.createElement("span");
    homeIdx.className = "help-toc-idx";
    homeIdx.textContent = "00";
    const homeTitle = document.createElement("span");
    homeTitle.className = "help-toc-title";
    homeTitle.textContent = "目录首页";
    home.append(homeIdx, homeTitle);
    toc.appendChild(home);
    homeLink = home;

    orderedGroups().forEach((group) => {
      const el = document.createElement("div");
      el.className = "help-toc-group";
      el.dataset.group = group.key;
      const label = document.createElement("div");
      label.className = "help-toc-label";
      label.textContent = group.label;
      const list = document.createElement("div");
      list.className = "help-toc-items";
      el.append(label, list);
      toc.appendChild(el);

      group.items.forEach((item) => {
        const a = document.createElement("a");
        a.href = "#help-sec-" + item.num;
        a.dataset.index = String(item.index);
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
        list.appendChild(a);

        item.link = a;
        item.hit = hit;
      });
      groups.push({ key: group.key, label: group.label, el });
    });

    updateSideCount();
    setActive(activeItem);
  }

  function buildHome() {
    homeEl.replaceChildren();
    const head = document.createElement("div");
    head.className = "help-home-head";
    const kicker = document.createElement("div");
    kicker.className = "help-home-kicker";
    kicker.textContent = "DeepFlow Dashboard · 使用文档";
    const title = document.createElement("h3");
    title.className = "help-home-title";
    title.id = "helpHomeTitle";
    title.tabIndex = -1;
    title.textContent = "目录";
    const desc = document.createElement("p");
    desc.className = "help-home-desc";
    desc.textContent = "共 " + items.length + " 章，按主题分组。点击章节进入单独页面阅读；可随时返回本目录，或用顶部搜索框检索全部章节。";
    head.append(kicker, title, desc);
    homeEl.appendChild(head);

    if (changelogMeta && (changelogMeta.latest || changelogMeta.current)) {
      const latest = changelogMeta.latest || {};
      const banner = document.createElement("button");
      banner.type = "button";
      banner.className = "help-home-latest";
      banner.dataset.helpLatest = "";
      const main = document.createElement("span");
      main.className = "help-home-latest-main";
      const latestKicker = document.createElement("span");
      latestKicker.className = "help-home-latest-kicker";
      latestKicker.textContent = "最新更新";
      const ver = document.createElement("span");
      ver.className = "help-home-latest-ver";
      const latestVersion = latest.version || changelogMeta.current || "";
      ver.textContent = latestVersion ? (latestVersion.charAt(0).toLowerCase() === "v" ? latestVersion : "v" + latestVersion) : "";
      const date = document.createElement("span");
      date.className = "help-home-latest-date";
      date.textContent = latest.date || "发布时间未记录";
      main.append(latestKicker, ver, date);
      const go = document.createElement("span");
      go.className = "help-home-latest-go";
      go.textContent = "查看版本更新说明 →";
      banner.append(main, go);
      homeEl.appendChild(banner);
    }

    const groupWrap = document.createElement("div");
    groupWrap.className = "help-home-groups";
    orderedGroups().forEach((group, gi) => {
      const block = document.createElement("section");
      block.className = "help-home-group";
      const headEl = document.createElement("div");
      headEl.className = "help-home-group-head";
      const idx = document.createElement("span");
      idx.className = "help-home-group-idx";
      idx.textContent = pad(gi + 1);
      const name = document.createElement("h4");
      name.textContent = group.label;
      const count = document.createElement("span");
      count.className = "help-home-group-count";
      count.textContent = group.items.length + " 章";
      headEl.append(idx, name, count);
      block.appendChild(headEl);
      if (GROUP_DESC[group.key]) {
        const groupDesc = document.createElement("p");
        groupDesc.className = "help-home-group-desc";
        groupDesc.textContent = GROUP_DESC[group.key];
        block.appendChild(groupDesc);
      }
      const list = document.createElement("div");
      list.className = "help-home-items";
      group.items.forEach((item) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "help-home-item";
        btn.dataset.index = String(item.index);
        const itemIdx = document.createElement("span");
        itemIdx.className = "help-home-item-idx";
        itemIdx.textContent = pad(item.num);
        const itemTitle = document.createElement("span");
        itemTitle.className = "help-home-item-title";
        itemTitle.textContent = item.title;
        const arrow = document.createElement("span");
        arrow.className = "help-home-item-arrow";
        arrow.textContent = "→";
        btn.append(itemIdx, itemTitle, arrow);
        list.appendChild(btn);
      });
      block.appendChild(list);
      groupWrap.appendChild(block);
    });
    homeEl.appendChild(groupWrap);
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

  function scheduleUpdate() {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      updateProgress();
      updateTopBtn();
    });
  }

  function setActive(item) {
    if (activeItem !== item) {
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
    } else if (item && item.link) {
      item.link.classList.add("active");
      item.link.setAttribute("aria-current", "location");
    }
    if (homeLink) homeLink.classList.toggle("active", view === "home");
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
    if (view !== "chapter") {
      progressBar.style.width = "0%";
      return;
    }
    const max = content.scrollHeight - content.clientHeight;
    const pct = max > 0 ? Math.min(100, Math.max(0, (content.scrollTop / max) * 100)) : 100;
    progressBar.style.width = pct.toFixed(2) + "%";
  }

  function updateTopBtn() {
    if (!topBtn) return;
    topBtn.hidden = view !== "chapter" || content.scrollTop < 320;
  }

  function setView(name) {
    view = name;
    homeEl.hidden = name !== "home";
    resultsEl.hidden = name !== "results";
    sectionsEl.hidden = name !== "chapter";
    if (name !== "results") emptyEl.hidden = true;
    if (resultsBtn) resultsBtn.hidden = !terms.length || name === "results";
    updateProgress();
    updateTopBtn();
  }

  function showHome(focusHome) {
    setView("home");
    emptyEl.hidden = true;
    content.scrollTop = 0;
    setActive(null);
    updateProgress();
    updateTopBtn();
    if (focusHome) {
      const title = homeEl.querySelector("#helpHomeTitle");
      if (title) title.focus({ preventScroll: true });
    }
  }

  function showResults(focusResults) {
    setView("results");
    emptyEl.hidden = true;
    content.scrollTop = 0;
    setActive(null);
    updateProgress();
    updateTopBtn();
    if (focusResults) {
      const title = resultsEl.querySelector("h3");
      if (title) title.focus({ preventScroll: true });
    }
  }

  function activateChapter(item, opts) {
    opts = opts || {};
    setView("chapter");
    items.forEach((it) => {
      it.el.hidden = it !== item;
    });
    currentItem = item;
    if (opts.scroll !== false) content.scrollTop = 0;
    setActive(item);
    updateProgress();
    updateTopBtn();
    if (opts.focus !== false) {
      const heading = item.el.querySelector("h3");
      if (heading && heading.focus) heading.focus({ preventScroll: true });
    }
  }

  function openChapter(item, opts) {
    opts = opts || {};
    activateChapter(item, opts);
    if (opts.jumpHit) jumpToFirstHit(item);
  }

  function revealHit(el, smooth) {
    let node = el;
    while (node) {
      if (node.nodeName === "DETAILS") node.open = true;
      node = node.parentElement;
    }
    el.scrollIntoView({ block: "center", behavior: smooth === false || reducedMotion() ? "auto" : "smooth" });
  }

  function jumpToFirstHit(item) {
    if (!item || !hits.length) return;
    const mark = item.el.querySelector("mark.help-hit");
    if (!mark) return;
    if (hits[hitIndex]) hits[hitIndex].classList.remove("is-current");
    hitIndex = hits.indexOf(mark);
    mark.classList.add("is-current");
    revealHit(mark, false);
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

  function makeSnippet(item, words) {
    const raw = (item.title + " · " + item.bodyText).replace(/\s+/g, " ").trim();
    const lower = raw.toLowerCase();
    let at = -1;
    words.forEach((word) => {
      const idx = lower.indexOf(word);
      if (idx >= 0 && (at < 0 || idx < at)) at = idx;
    });
    if (at < 0) at = 0;
    const start = Math.max(0, at - 46);
    const end = Math.min(raw.length, at + 110);
    return (start > 0 ? "…" : "") + raw.slice(start, end) + (end < raw.length ? "…" : "");
  }

  function buildResults(raw, results, total, visible) {
    resultsEl.replaceChildren();
    const head = document.createElement("div");
    head.className = "help-results-head";
    const title = document.createElement("h3");
    title.textContent = "搜索结果";
    title.tabIndex = -1;
    const desc = document.createElement("p");
    desc.className = "help-results-desc";
    desc.textContent = "“" + raw + "” · 命中 " + visible + " 章 / " + total + " 处";
    head.append(title, desc);
    resultsEl.appendChild(head);
    if (!results.length) return;
    const list = document.createElement("div");
    list.className = "help-results-list";
    results.forEach((entry) => {
      const item = entry.item;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "help-result";
      btn.dataset.index = String(item.index);
      const idx = document.createElement("span");
      idx.className = "help-result-idx";
      idx.textContent = pad(item.num);
      const body = document.createElement("span");
      body.className = "help-result-body";
      const row = document.createElement("span");
      row.className = "help-result-row";
      const itemTitle = document.createElement("span");
      itemTitle.className = "help-result-title";
      itemTitle.textContent = item.title;
      const group = document.createElement("span");
      group.className = "help-result-group";
      group.textContent = GROUPS[item.group] || GROUPS[GROUP_OTHER];
      const count = document.createElement("span");
      count.className = "help-result-count";
      count.textContent = entry.count ? entry.count + " 处" : "标题命中";
      row.append(itemTitle, group, count);
      const snippet = document.createElement("span");
      snippet.className = "help-result-snippet";
      snippet.textContent = makeSnippet(item, terms);
      body.append(row, snippet);
      btn.append(idx, body);
      list.appendChild(btn);
    });
    resultsEl.appendChild(list);
  }

  function applySearch() {
    const raw = searchInput.value.trim();
    const words = Array.from(new Set(raw.toLowerCase().split(/\s+/).filter(Boolean)));
    if (!words.length) {
      clearSearch(true);
      return;
    }
    if (!terms.length) {
      viewBeforeSearch = view;
      chapterBeforeSearch = currentItem;
      scrollBeforeSearch = content.scrollTop;
    }
    terms = words;
    hitIndex = -1;
    searchResults = [];
    let visible = 0;
    let total = 0;

    items.forEach((item) => {
      restoreMarks(item);
      const found = terms.every((t) => item.searchText.indexOf(t) >= 0);
      if (!found) {
        item.hit.hidden = true;
        item.hit.textContent = "";
        item.el.hidden = true;
        return;
      }
      visible += 1;
      let count = 0;
      terms.forEach((t) => {
        count += countOccurrences(item.searchText, t);
      });
      total += count;
      searchResults.push({ item, count });
      item.hit.textContent = count ? String(count) : "";
      item.hit.hidden = !count;
      highlightSection(item.el, terms);
      if (count) {
        item.el.querySelectorAll("details.help-release").forEach((details) => {
          if (details.querySelector("mark.help-hit")) details.open = true;
        });
      }
    });

    hits = Array.from(sectionsEl.querySelectorAll("mark.help-hit"));
    searchStatus.hidden = false;
    searchSummary.textContent = visible
      ? "找到 " + visible + " 个章节 · " + total + " 处匹配"
      : "没有找到「" + raw + "」";
    hitNext.hidden = hits.length === 0;
    resultsBtn.hidden = !terms.length;
    emptyEl.hidden = true;
    updateSideCount(visible);
    buildResults(raw, searchResults, total, visible);
    showResults(false);
    if (!visible) {
      resultsEl.hidden = true;
      emptyEl.hidden = false;
      emptyTitle.textContent = "没有找到「" + raw + "」";
    }
    scheduleUpdate();
  }

  function clearSearch(restoreView) {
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
    const currentView = view;
    const keepItem = currentItem;
    searchInput.value = "";
    searchClear.hidden = true;
    searchStatus.hidden = true;
    resultsBtn.hidden = true;
    emptyEl.hidden = true;
    terms = [];
    hits = [];
    hitIndex = -1;
    searchResults = [];
    items.forEach((item) => {
      restoreMarks(item);
      item.hit.hidden = true;
      item.hit.textContent = "";
    });
    updateSideCount();
    if (restoreView !== false) {
      if (currentView === "chapter" && keepItem) {
        activateChapter(keepItem, { focus: false, scroll: false });
      } else if (viewBeforeSearch === "chapter" && chapterBeforeSearch) {
        activateChapter(chapterBeforeSearch, { focus: false, scroll: true });
        content.scrollTop = scrollBeforeSearch || 0;
      } else {
        showHome(false);
      }
    }
    viewBeforeSearch = "home";
    chapterBeforeSearch = null;
    scrollBeforeSearch = 0;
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
    const section = el.closest(".help-section");
    const item = items.find((it) => it.el === section);
    if (item && item !== currentItem) {
      activateChapter(item, { focus: false, scroll: false });
    }
    el.classList.add("is-current");
    revealHit(el);
  }

  async function load() {
    if (loaded) return;
    if (loading) return loading;
    loading = (async () => {
      try {
        const [response, changelogResponse] = await Promise.all([
          fetch("/static/help-content.html", { cache: "no-store" }),
          fetch("/api/help-changelog", { cache: "no-store" }).catch(() => null),
        ]);
        if (!response.ok) throw new Error("HTTP " + response.status);
        let html = await response.text();
        let payload = null;
        if (changelogResponse && changelogResponse.ok) {
          try {
            payload = await changelogResponse.json();
          } catch (e) {
            payload = null;
          }
        }
        if (payload && payload.chapter) html += "\n" + payload.chapter;
        changelogMeta = payload;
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
    homeEl.hidden = true;
    resultsEl.hidden = true;
    emptyEl.hidden = true;
    sectionsEl.hidden = false;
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
    if (!loaded) return;
    showHome(true);
    requestAnimationFrame(() => {
      updateProgress();
      updateTopBtn();
    });
  }

  function closeHelp() {
    if (!modal || modal.hidden) return;
    closeSide(false);
    if (searchInput.value || terms.length) clearSearch(true);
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
