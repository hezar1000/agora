/*
 * agoraConfirm(message, options) -> Promise<boolean>
 *
 * The app's own confirmation dialog, in place of the browser's confirm()
 * box pinned to the top of the window: a Bootstrap modal centred on the
 * screen, styled like every other panel.
 *
 *   options.title         heading (default "Please confirm")
 *   options.confirmLabel  the confirming button's text (default "OK")
 *   options.danger        true for a destructive action: a red button
 *
 * Pages shown inside the lecture screen's frames (the message boards) hand
 * the question to the page around them, so the dialog is centred on the
 * screen rather than inside a small panel.
 *
 * Forms: <form data-confirm="Remove this user?" data-confirm-label="Remove"
 * data-confirm-danger> asks first and submits only on confirmation. The same
 * attributes on one submit button ask only when that button is pressed.
 *
 * agoraAlert(message, options) -> Promise<void>
 *
 * The same dialog with only an OK button, in place of alert(). It does not
 * freeze the page as alert() did, so anything that must wait until the
 * message has been read (a reload, putting the cursor back in a box) goes
 * in .then() or after await.
 *
 *   options.title         heading (default "Notice")
 */
(function () {
  "use strict";

  function build() {
    var el = document.createElement("div");
    el.className = "modal fade";
    el.id = "agora-confirm";
    el.tabIndex = -1;
    el.setAttribute("aria-labelledby", "agora-confirm-title");
    el.setAttribute("aria-describedby", "agora-confirm-message");
    el.setAttribute("aria-hidden", "true");
    // Above the lecture screen's .popup panels (z-index 1060), since it is
    // often asked from one of them, such as the blocked-students list.
    el.style.zIndex = "1090";
    el.innerHTML =
      '<div class="modal-dialog modal-dialog-centered">' +
        '<div class="modal-content">' +
          '<div class="modal-header">' +
            '<h2 class="modal-title h5" id="agora-confirm-title"></h2>' +
          '</div>' +
          '<div class="modal-body">' +
            '<p class="mb-0" id="agora-confirm-message"></p>' +
          '</div>' +
          '<div class="modal-footer">' +
            '<button type="button" class="btn btn-secondary" id="agora-confirm-cancel" data-bs-dismiss="modal">Cancel</button>' +
            '<button type="button" class="btn" id="agora-confirm-ok"></button>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.body.appendChild(el);
    return el;
  }

  function ask(message, options) {
    options = options || {};
    return new Promise(function (resolve) {
      var el = document.getElementById("agora-confirm") || build();
      var ok = el.querySelector("#agora-confirm-ok");
      el.querySelector("#agora-confirm-title").textContent =
        options.title || (options.alert ? "Notice" : "Please confirm");
      el.querySelector("#agora-confirm-cancel").hidden = !!options.alert;
      el.querySelector("#agora-confirm-message").textContent = message;
      ok.textContent = options.confirmLabel || "OK";
      ok.className = "btn " + (options.danger ? "btn-danger" : "btn-primary");

      var modal = bootstrap.Modal.getOrCreateInstance(el);
      var confirmed = false;
      ok.onclick = function () { confirmed = true; modal.hide(); };
      el.addEventListener("shown.bs.modal", function () { ok.focus(); }, { once: true });
      el.addEventListener("show.bs.modal", function () {
        // Bootstrap adds the backdrop during show; lift it with the dialog.
        setTimeout(function () {
          var backdrops = document.querySelectorAll(".modal-backdrop");
          if (backdrops.length) backdrops[backdrops.length - 1].style.zIndex = "1085";
        }, 0);
      }, { once: true });
      el.addEventListener("hidden.bs.modal", function () { resolve(confirmed); }, { once: true });
      modal.show();
    });
  }

  function fromTop(name) {
    // Inside a frame: let the page around it show the dialog, centred on
    // the screen.
    try {
      if (window.top !== window && typeof window.top[name] === "function") {
        return window.top[name];
      }
    } catch (e) { /* a different origin: show it here instead */ }
    return null;
  }

  window.agoraConfirm = function (message, options) {
    var top = fromTop("agoraConfirm");
    if (top) return top(message, options);
    if (!window.bootstrap || !document.body) {
      return Promise.resolve(window.confirm(message));
    }
    return ask(message, options);
  };

  window.agoraAlert = function (message, options) {
    var top = fromTop("agoraAlert");
    if (top) return top(message, options);
    if (!window.bootstrap || !document.body) {
      window.alert(message);
      return Promise.resolve();
    }
    var opts = Object.assign({}, options, { alert: true });
    return ask(message, opts).then(function () {});
  };

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    var submitter = event.submitter || null;
    var source = submitter && submitter.hasAttribute("data-confirm") ? submitter
      : form.hasAttribute("data-confirm") ? form : null;
    if (!source) return;
    if (form.dataset.confirmed === "yes") { delete form.dataset.confirmed; return; }
    event.preventDefault();
    window.agoraConfirm(source.dataset.confirm, {
      confirmLabel: source.dataset.confirmLabel,
      danger: source.hasAttribute("data-confirm-danger"),
    }).then(function (confirmed) {
      if (!confirmed) return;
      form.dataset.confirmed = "yes";
      // requestSubmit keeps the pressed button's name in the post, which
      // views such as the saved-polls list use to tell the actions apart.
      if (submitter && form.requestSubmit) form.requestSubmit(submitter);
      else form.submit();
    });
  }, true);
})();
