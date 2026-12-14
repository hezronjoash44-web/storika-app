/* Payment modal: network + number -> USSD push -> poll status -> unlock. */
(function () {
  "use strict";

  var modal = document.getElementById("payModal");
  if (!modal) return;

  var form = document.getElementById("payForm");
  var phoneInput = document.getElementById("payPhone");
  var errorEl = document.getElementById("payError");
  var submitBtn = document.getElementById("paySubmit");
  var statusText = document.getElementById("payStatusText");
  var networkName = document.getElementById("payNetworkName");
  var failText = document.getElementById("payFailText");
  var continueLink = document.getElementById("payContinue");
  var card = modal.querySelector(".modal-card");

  var steps = {
    form: form,
    waiting: modal.querySelector('[data-step="waiting"]'),
    success: modal.querySelector('[data-step="success"]'),
    failed: modal.querySelector('[data-step="failed"]')
  };

  var storyId = modal.getAttribute("data-story");
  var readUrl = modal.getAttribute("data-read-url") || "/";
  var pollTimer = null;
  var pollCount = 0;
  var lastFocus = null;
  var busy = false;

  function show(step) {
    Object.keys(steps).forEach(function (key) {
      if (steps[key]) steps[key].hidden = key !== step;
    });
    if (step === "waiting" || step === "success") {
      card.focus({ preventScroll: true });
    }
  }

  function stopPolling() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function setBusy(value) {
    busy = value;
    if (submitBtn) submitBtn.disabled = value;
  }

  function showError(message) {
    if (!errorEl) return;
    errorEl.textContent = message;
    errorEl.hidden = false;
  }

  function clearError() {
    if (!errorEl) return;
    errorEl.hidden = true;
    errorEl.textContent = "";
  }

  function openModal() {
    lastFocus = document.activeElement;
    modal.hidden = false;
    document.body.classList.add("modal-open");
    clearError();
    setBusy(false);
    show("form");
    if (card) card.focus({ preventScroll: true });
  }

  function closeModal() {
    modal.hidden = true;
    document.body.classList.remove("modal-open");
    stopPolling();
    setBusy(false);
    if (lastFocus && typeof lastFocus.focus === "function") lastFocus.focus();
  }

  function success(redirect) {
    stopPolling();
    setBusy(false);
    if (redirect) readUrl = redirect;
    if (continueLink) continueLink.href = readUrl;
    show("success");
  }

  function fail(message) {
    stopPolling();
    setBusy(false);
    if (failText) failText.textContent = message || "Malipo hayakukamilika. Tafadhali jaribu tena.";
    show("failed");
  }

  function startPolling(url) {
    stopPolling();
    pollCount = 0;

    function tick() {
      pollCount += 1;
      if (pollCount > 100) {
        fail("Hatukupata uthibitisho kwa wakati. Kama ulitozwa, wasiliana na msaada ukiwa na ujumbe wa malipo yako.");
        return;
      }
      fetch(url, { headers: { Accept: "application/json" }, credentials: "same-origin" })
        .then(function (response) {
          return response.json().catch(function () { return {}; });
        })
        .then(function (data) {
          if (data.status === "successful") {
            success(data.redirect);
            return;
          }
          if (data.status === "failed" || data.status === "expired") {
            fail(data.message);
            return;
          }
          if (data.message && statusText) statusText.textContent = data.message;
          pollTimer = setTimeout(tick, 2500);
        })
        .catch(function () {
          if (statusText) statusText.textContent = "Tatizo la mtandao. Bado tunakagua…";
          pollTimer = setTimeout(tick, 4000);
        });
    }

    pollTimer = setTimeout(tick, 1500);
  }

  function validPhone(value) {
    var digits = (value || "").replace(/\D/g, "");
    return /^(0[67]\d{8}|255[67]\d{8}|00255[67]\d{8})$/.test(digits);
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (busy) return;
    clearError();

    var phone = phoneInput ? phoneInput.value.trim() : "";
    if (!validPhone(phone)) {
      showError("Weka namba sahihi ya simu ya Tanzania, kwa mfano 0712 345 678.");
      if (phoneInput) phoneInput.focus();
      return;
    }

    var selected = form.querySelector('input[name="network"]:checked');
    var network = selected ? selected.value : "";

    setBusy(true);
    fetch("/api/payments/start", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      credentials: "same-origin",
      body: JSON.stringify({ story_id: storyId, network: network, phone: phone })
    })
      .then(function (response) {
        return response.json().catch(function () { return { ok: false, error: "Jibu lisilotarajiwa. Tafadhali jaribu tena." }; });
      })
      .then(function (data) {
        if (!data.ok) {
          showError(data.error || "Imeshindwa kuanzisha malipo. Tafadhali jaribu tena.");
          setBusy(false);
          return;
        }
        if (data.already_unlocked || data.status === "successful") {
          success(data.redirect);
          return;
        }
        if (networkName) networkName.textContent = network;
        if (statusText) statusText.textContent = data.message || "Inasubiri uthibitisho…";
        show("waiting");
        startPolling(data.poll_url);
      })
      .catch(function () {
        showError("Tatizo la mtandao. Angalia intaneti yako kisha ujaribu tena.");
        setBusy(false);
      });
  });

  var retry = modal.querySelector("[data-retry]");
  if (retry) {
    retry.addEventListener("click", function () {
      clearError();
      setBusy(false);
      show("form");
      if (phoneInput) phoneInput.focus();
    });
  }

  document.querySelectorAll("[data-open-pay]").forEach(function (button) {
    button.addEventListener("click", function (event) {
      event.preventDefault();
      openModal();
    });
  });

  modal.querySelectorAll("[data-close-pay]").forEach(function (button) {
    button.addEventListener("click", closeModal);
  });

  document.addEventListener("keydown", function (event) {
    if (modal.hidden) return;
    if (event.key === "Escape") {
      closeModal();
      return;
    }
    if (event.key !== "Tab") return;

    var focusable = modal.querySelectorAll(
      'button:not([disabled]), a[href], input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"])'
    );
    var visible = Array.prototype.filter.call(focusable, function (el) {
      return el.offsetParent !== null;
    });
    if (!visible.length) return;
    var first = visible[0];
    var last = visible[visible.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });

  if (modal.getAttribute("data-auto-open") === "1") {
    openModal();
  }
})();
