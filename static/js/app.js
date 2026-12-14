/* Storika — small progressive-enhancement layer. */
(function () {
  "use strict";

  /* ---------------------------------------------------------- search drawer */
  var drawer = document.getElementById("searchDrawer");

  function openSearch() {
    if (!drawer) return;
    drawer.hidden = false;
    document.querySelectorAll("[data-search-toggle]").forEach(function (btn) {
      btn.setAttribute("aria-expanded", "true");
    });
    var input = drawer.querySelector("input[type=search]");
    if (input) input.focus();
  }

  function toggleSearch() {
    if (!drawer) return;
    if (drawer.hidden) openSearch();
    else {
      drawer.hidden = true;
      document.querySelectorAll("[data-search-toggle]").forEach(function (btn) {
        btn.setAttribute("aria-expanded", "false");
      });
    }
  }

  document.querySelectorAll("[data-search-toggle]").forEach(function (btn) {
    btn.addEventListener("click", toggleSearch);
  });

  /* ------------------------------------------------------------ season tabs */
  var seasonTabs = Array.prototype.slice.call(document.querySelectorAll("[data-season-tab]"));
  if (seasonTabs.length) {
    var seasonPanels = Array.prototype.slice.call(document.querySelectorAll("[data-season-panel]"));

    var selectSeason = function (tab) {
      var target = tab.getAttribute("data-season-tab");
      seasonTabs.forEach(function (item) {
        var active = item === tab;
        item.classList.toggle("is-active", active);
        item.setAttribute("aria-selected", active ? "true" : "false");
        item.setAttribute("tabindex", active ? "0" : "-1");
      });
      seasonPanels.forEach(function (panel) {
        panel.hidden = panel.id !== target;
      });
    };

    seasonTabs.forEach(function (tab, index) {
      tab.addEventListener("click", function () {
        selectSeason(tab);
      });
      tab.addEventListener("keydown", function (event) {
        var next = null;
        if (event.key === "ArrowRight") next = seasonTabs[(index + 1) % seasonTabs.length];
        else if (event.key === "ArrowLeft") next = seasonTabs[(index - 1 + seasonTabs.length) % seasonTabs.length];
        else if (event.key === "Home") next = seasonTabs[0];
        else if (event.key === "End") next = seasonTabs[seasonTabs.length - 1];
        if (next) {
          event.preventDefault();
          selectSeason(next);
          next.focus();
        }
      });
    });

    selectSeason(seasonTabs[0]);
  }

  /* ------------------------------------------------------- confirm actions */
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      var message = form.getAttribute("data-confirm") || "Una uhakika?";
      if (!window.confirm(message)) event.preventDefault();
    });
  });

  /* ---------------------------------------------- story type / free fields */
  var typeSelect = document.querySelector("[data-story-type]");
  var seriesOnly = document.querySelector("[data-series-only]");
  if (typeSelect && seriesOnly) {
    var syncType = function () {
      seriesOnly.hidden = typeSelect.value !== "series";
    };
    typeSelect.addEventListener("change", syncType);
    syncType();
  }

  /* ------------------------------------------------ paste full story field */
  var storyText = document.querySelector("[data-story-text]");
  if (storyText) {
    var wordCount = document.querySelector("[data-word-count]");
    var blockCount = document.querySelector("[data-block-count]");
    var pasteHelps = document.querySelectorAll("[data-paste-help]");
    var pasteEditor = document.querySelector("[data-paste-editor]");
    var editorCount = document.querySelector("[data-paste-editor-count]");
    var expandBtn = document.querySelector("[data-paste-expand]");
    var expandLabel = document.querySelector("[data-expand-label]");
    var expanded = false;
    var BASE_HEIGHT = 460;

    var growEditor = function () {
      if (expanded) return;
      storyText.style.height = "auto";
      storyText.style.height =
        Math.max(storyText.scrollHeight + 2, BASE_HEIGHT) + "px";
    };

    var setExpanded = function (open) {
      if (!pasteEditor) return;
      expanded = open;
      pasteEditor.classList.toggle("is-expanded", open);
      document.body.classList.toggle("editor-open", open);
      if (expandBtn) {
        expandBtn.setAttribute("aria-pressed", open ? "true" : "false");
        expandBtn.setAttribute(
          "aria-label",
          open ? "Toka kwenye kihariri cha skrini nzima" : "Panua kihariri cha hadithi hadi skrini nzima"
        );
      }
      if (expandLabel) {
        expandLabel.textContent = open ? "Toka skrini nzima" : "Panua";
      }
      if (open) {
        storyText.style.height = "";
        storyText.focus();
        var end = storyText.value.length;
        storyText.setSelectionRange(end, end);
      } else {
        growEditor();
      }
    };

    if (expandBtn) {
      expandBtn.addEventListener("click", function () {
        setExpanded(!expanded);
      });
    }

    document.addEventListener("keydown", function (event) {
      if (expanded && (event.key === "Escape" || event.key === "Esc")) {
        setExpanded(false);
      }
    });

    var syncPasteHelp = function () {
      var type = typeSelect ? typeSelect.value : "single";
      pasteHelps.forEach(function (el) {
        el.hidden = el.getAttribute("data-paste-help") !== type;
      });
    };

    var syncPasteCount = function () {
      var value = storyText.value.trim();
      var words = value ? value.split(/\s+/).filter(Boolean).length : 0;
      var wordsLabel = words.toLocaleString() + (words === 1 ? " neno" : " maneno");
      if (wordCount) wordCount.textContent = wordsLabel;
      if (editorCount) editorCount.textContent = wordsLabel;
      if (!blockCount) return;
      var type = typeSelect ? typeSelect.value : "single";
      if (type === "single") {
        blockCount.textContent = words ? "Imehifadhiwa kama sehemu moja ya hadithi" : "";
        return;
      }
      var blocks = value
        ? value.split(/^\s*---+\s*$/m).filter(function (block) { return block.trim(); }).length
        : 0;
      var noun = type === "series" ? "kipindi" : "sehemu";
      blockCount.textContent = blocks
        ? blocks + " " + noun + (blocks === 1 ? " kimegunduliwa" : " zimegunduliwa")
        : "";
    };

    storyText.addEventListener("input", function () {
      growEditor();
      syncPasteCount();
    });
    storyText.addEventListener("paste", function () {
      window.setTimeout(function () {
        growEditor();
        syncPasteCount();
      }, 0);
    });
    if (typeSelect) {
      typeSelect.addEventListener("change", function () {
        syncPasteHelp();
        syncPasteCount();
      });
    }
    window.addEventListener("resize", growEditor);
    syncPasteHelp();
    syncPasteCount();
    growEditor();
  }

  /* ---------------------------------------------------- cover preview */
  var coverInput = document.querySelector("[data-cover-input]");
  var coverPreview = document.querySelector("[data-cover-preview]");
  if (coverInput && coverPreview) {
    coverInput.addEventListener("change", function () {
      var file = coverInput.files && coverInput.files[0];
      if (!file) return;
      var reader = new FileReader();
      reader.onload = function () {
        coverPreview.innerHTML = "";
        var img = document.createElement("img");
        img.src = reader.result;
        img.alt = "Onyesho la jalada";
        coverPreview.appendChild(img);
      };
      reader.readAsDataURL(file);
    });
  }

  /* --------------------------------------------------------------- PWA */
  if ("serviceWorker" in navigator) {
    var secure = location.protocol === "https:" || location.hostname === "localhost" || location.hostname === "127.0.0.1";
    if (secure) {
      window.addEventListener("load", function () {
        navigator.serviceWorker.register("/sw.js").catch(function () {});
      });
    }
  }
})();
