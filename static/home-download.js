(function () {
  "use strict";
  var wrap = document.getElementById("homeDl");
  var btn = document.getElementById("homeDownloadBtn");
  var menu = document.getElementById("homeDownloadMenu");
  if (!wrap || !btn || !menu) return;

  var closeTimer = 0;
  var openedByHover = false;
  var onlineCmdEl = document.getElementById("homeOnlineCmd");
  var onlineCopyBtn = document.getElementById("homeOnlineCopy");
  var onlineCmdText = "curl -fsSL " + window.location.origin + "/install.sh | sudo bash";
  if (onlineCmdEl) onlineCmdEl.textContent = onlineCmdText;

  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-1000px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    var ok = false;
    try {
      ta.select();
      ok = document.execCommand("copy");
    } catch (e) {}
    document.body.removeChild(ta);
    return ok;
  }

  if (onlineCopyBtn) {
    onlineCopyBtn.addEventListener("click", function () {
      window.clearTimeout(closeTimer);
      function done(ok) {
        onlineCopyBtn.textContent = ok ? "已复制" : "复制失败";
        onlineCopyBtn.classList.toggle("copied", !!ok);
        // 降级复制会临时创建 textarea 抢焦点；把焦点还回按钮，避免 focusout 收起菜单。
        try { onlineCopyBtn.focus(); } catch (e) {}
        window.setTimeout(function () {
          onlineCopyBtn.textContent = "复制命令";
          onlineCopyBtn.classList.remove("copied");
        }, 1800);
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(onlineCmdText).then(function () { done(true); }, function () {
          done(fallbackCopy(onlineCmdText));
        });
      } else {
        done(fallbackCopy(onlineCmdText));
      }
    });
  }

  function place() {
    var r = btn.getBoundingClientRect();
    var vw = document.documentElement.clientWidth;
    var w = Math.min(340, vw - 16);
    var left = Math.max(8, Math.min(r.right - w, vw - w - 8));
    menu.style.width = w + "px";
    menu.style.top = (r.bottom + 6) + "px";
    menu.style.left = left + "px";
  }

  function open() {
    window.clearTimeout(closeTimer);
    if (!menu.hidden) return;
    menu.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    place();
  }

  function close() {
    window.clearTimeout(closeTimer);
    if (menu.hidden) return;
    menu.hidden = true;
    btn.setAttribute("aria-expanded", "false");
    openedByHover = false;
  }

  function scheduleClose() {
    window.clearTimeout(closeTimer);
    closeTimer = window.setTimeout(close, 180);
  }

  wrap.addEventListener("mouseenter", function () {
    if (menu.hidden) {
      openedByHover = true;
      open();
    }
  });
  wrap.addEventListener("mouseleave", scheduleClose);

  btn.addEventListener("click", function (e) {
    e.preventDefault();
    if (menu.hidden) {
      openedByHover = false;
      open();
    } else if (openedByHover) {
      // 悬停打开后第一次点击保持展开，避免“刚移到按钮上点一下就关掉”
      openedByHover = false;
    } else {
      close();
    }
  });

  menu.addEventListener("mouseenter", function () {
    window.clearTimeout(closeTimer);
  });
  menu.addEventListener("click", function (e) {
    if (e.target && e.target.closest && e.target.closest("a")) close();
  });

  document.addEventListener("click", function (e) {
    if (!menu.hidden && !wrap.contains(e.target)) close();
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && !menu.hidden) {
      close();
      btn.focus();
    }
  });
  wrap.addEventListener("focusout", function () {
    window.setTimeout(function () {
      if (!wrap.contains(document.activeElement)) close();
    }, 0);
  });
  window.addEventListener("resize", close);
  window.addEventListener("scroll", close, true);
})();
