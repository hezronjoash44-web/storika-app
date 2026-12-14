/* Reader preferences: text size + light/dark mode, remembered per device. */
(function () {
  "use strict";

  var SIZE_KEY = "storika-reader-size";
  var THEME_KEY = "storika-reader-theme";
  var MIN = 16;
  var MAX = 28;
  var size = parseInt(window.localStorage.getItem(SIZE_KEY) || "", 10);
  if (!size || isNaN(size)) size = 19;
  size = Math.min(MAX, Math.max(MIN, size));

  function applySize() {
    document.documentElement.style.setProperty("--reader-size", size + "px");
  }

  function applyTheme(theme) {
    var dark = theme === "dark";
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
    document.querySelectorAll("[data-theme-icon]").forEach(function (el) {
      el.hidden = el.getAttribute("data-theme-icon") !== (dark ? "dark" : "light");
    });
    var toggle = document.getElementById("themeToggle");
    if (toggle) {
      toggle.setAttribute(
        "aria-label",
        dark ? "Badilisha hadi hali ya mwanga" : "Badilisha hadi hali ya giza"
      );
    }
  }

  applySize();
  applyTheme(window.localStorage.getItem(THEME_KEY) === "dark" ? "dark" : "light");

  /* ------------------------------------------------- copy / selection guard */
  var readerText = document.getElementById("readerText");
  if (readerText) {
    ["copy", "cut", "dragstart", "contextmenu", "selectstart"].forEach(function (type) {
      readerText.addEventListener(type, function (event) {
        event.preventDefault();
      });
    });

    document.addEventListener("copy", function (event) {
      var selection = window.getSelection();
      if (!selection || selection.isCollapsed) return;
      var anchor = selection.anchorNode;
      if (anchor && readerText.contains(anchor.nodeType === 1 ? anchor : anchor.parentNode)) {
        event.preventDefault();
      }
    });

    document.addEventListener("keydown", function (event) {
      if (!(event.ctrlKey || event.metaKey)) return;
      var key = (event.key || "").toLowerCase();
      if (key === "c" || key === "x" || key === "s" || key === "p") {
        event.preventDefault();
      }
    });
  }

  document.querySelectorAll("[data-font]").forEach(function (button) {
    button.addEventListener("click", function () {
      size += button.getAttribute("data-font") === "up" ? 1 : -1;
      size = Math.min(MAX, Math.max(MIN, size));
      applySize();
      try {
        window.localStorage.setItem(SIZE_KEY, String(size));
      } catch (error) {
        /* storage may be blocked; the size still applies for this page */
      }
    });
  });

  var themeToggle = document.getElementById("themeToggle");
  if (themeToggle) {
    themeToggle.addEventListener("click", function () {
      var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
      try {
        window.localStorage.setItem(THEME_KEY, next);
      } catch (error) {
        /* ignore */
      }
    });
  }
})();
