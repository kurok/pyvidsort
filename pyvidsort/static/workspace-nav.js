"use strict";
(() => {
  if (!["/library", "/storage", "/review", "/cleanup"].includes(location.pathname)) return;
  const brand = document.querySelector("header .brand");
  const home = document.createElement("a");
  home.className = "brand workspaceHome";
  home.href = "/";
  home.setAttribute("aria-label", "Back to workspace");
  home.append(brand.querySelector("svg"), "Workspace");
  brand.replaceWith(home);
  if (location.pathname === "/storage") window.showStorageReview();
})();
