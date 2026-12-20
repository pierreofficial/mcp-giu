// Login page enhancements. The page works without this script.
// - "Show password" toggle (a real button, hidden until this script runs).
// - The Connect button shows "Checking…" and is disabled while the single
//   login check runs, so a second click can't send a second attempt.
// - The error summary takes focus, so screen readers announce it.
"use strict";

(function () {
  var form = document.querySelector("form.login");
  if (!form) {
    return;
  }

  var password = document.getElementById("password");
  var toggle = form.querySelector(".show-password");
  if (password && toggle) {
    toggle.hidden = false;
    toggle.addEventListener("click", function () {
      var show = password.type === "password";
      password.type = show ? "text" : "password";
      toggle.setAttribute("aria-pressed", show ? "true" : "false");
      toggle.textContent = show ? toggle.dataset.hide : toggle.dataset.show;
    });
  }

  var connect = form.querySelector("button.primary");
  form.addEventListener("submit", function (event) {
    if (event.submitter && event.submitter !== connect) {
      return;
    }
    if (password && toggle) {
      password.type = "password";
    }
    // Disable after the browser has read the form: a disabled submitter isn't sent.
    window.setTimeout(function () {
      connect.disabled = true;
      connect.textContent = connect.dataset.checking;
    }, 0);
  });

  // Coming back with the Back button shows the page from the cache: re-enable it.
  window.addEventListener("pageshow", function () {
    connect.disabled = false;
    connect.textContent = connect.dataset.label;
  });

  var summary = document.querySelector(".error-summary");
  if (summary) {
    summary.focus();
  }
})();
