(() => {
  "use strict";
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-logout]");
    if (!b) return;
    e.preventDefault();
    try { await fetch("/api/logout", { method: "POST" }); } catch (err) {}
    location.href = "/?login=1";
  });
})();
