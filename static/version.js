(() => {
  "use strict";
  fetch("/api/version", { cache: "no-store" })
    .then((r) => r.json())
    .then((j) => {
      document.querySelectorAll(".js-app-version").forEach((e) => {
        e.textContent = j && j.version ? "v" + j.version : "";
      });
    })
    .catch(() => {});
})();
