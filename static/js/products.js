/* Products page: open a product in place and save each part of it without leaving the page.
   Without JavaScript every link and form is still a normal one (the page redraws with the
   product open), so nothing here is required for the page to work. */
(function () {
  "use strict";
  var list = document.getElementById("pp-list");
  var dlg = document.getElementById("pp-confirm");
  if (!list || !window.fetch || !dlg || typeof dlg.showModal !== "function") return;
  var multi = document.getElementById("pp-multi");
  var toastBox = document.getElementById("pp-toast");
  var toastTimer = null;
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  try { multi.checked = localStorage.getItem("pp-multi") === "1"; } catch (e) { /* private mode */ }
  multi.addEventListener("change", function () {
    try { localStorage.setItem("pp-multi", multi.checked ? "1" : "0"); } catch (e) { /* ignore */ }
  });

  // ---------------------------------------------------------------- small helpers
  function row(pk) { return document.getElementById("pp-" + pk); }
  function detail(pk) { return document.getElementById("pp-detail-" + pk); }
  function nameOf(pk) {
    var a = row(pk) && row(pk).querySelector(".pp-open");
    return a ? a.textContent.trim() : "this product";
  }
  function pkOf(el) {
    var panel = el.closest(".pp-panel");
    if (panel) return panel.getAttribute("data-product");
    var r = el.closest("tr.pp-row");
    return r ? r.getAttribute("data-product") : null;
  }
  function token(scope) {
    var i = (scope || document).querySelector('input[name="csrfmiddlewaretoken"]');
    return i ? i.value : "";
  }
  function fromHtml(html) {
    var t = document.createElement("template");
    t.innerHTML = html;
    return t.content.firstElementChild;
  }
  function isJson(r) { return (r.headers.get("content-type") || "").indexOf("application/json") >= 0; }

  function toast(text, kind, link) {
    clearTimeout(toastTimer);
    toastBox.hidden = false;
    toastBox.className = "pp-toast is-" + kind;
    toastBox.setAttribute("role", kind === "bad" ? "alert" : "status");
    toastBox.textContent = "";
    var span = document.createElement("span");
    span.textContent = text;
    toastBox.appendChild(span);
    if (link) {
      var a = document.createElement("a");
      a.href = link.href; a.textContent = link.label; a.className = "fw-bold";
      toastBox.appendChild(a);
    }
    var close = document.createElement("button");
    close.type = "button"; close.className = "btn btn-sm btn-outline-secondary"; close.textContent = "Close";
    close.addEventListener("click", function () { toastBox.hidden = true; });
    toastBox.appendChild(close);
    if (kind !== "bad") toastTimer = setTimeout(function () { toastBox.hidden = true; }, 12000);
  }

  function ask(title, text, okLabel, danger) {
    return new Promise(function (resolve) {
      document.getElementById("pp-confirm-title").textContent = title;
      document.getElementById("pp-confirm-text").textContent = text;
      document.getElementById("pp-confirm-yes").textContent = okLabel || "OK";
      dlg.classList.toggle("is-danger", !!danger);
      dlg.returnValue = "";
      function done() { dlg.removeEventListener("close", done); resolve(dlg.returnValue === "ok"); }
      dlg.addEventListener("close", done);
      dlg.showModal();
    });
  }

  // ---------------------------------------------------------------- open and close
  function setOpen(pk, open) {
    var r = row(pk), d = detail(pk);
    if (!r || !d) return;
    r.classList.toggle("is-open", open);
    d.hidden = !open;
    var b = r.querySelector(".pp-toggle");
    if (b) {
      b.setAttribute("aria-expanded", open ? "true" : "false");
      b.querySelector(".pp-toggle-label").textContent = open ? "Close" : "Edit";
    }
  }

  function dirtyIn(pk) {
    var d = detail(pk);
    return !!(d && d.querySelector(".pp-form.is-dirty"));
  }

  function closeProduct(pk) {
    if (!dirtyIn(pk)) { setOpen(pk, false); return Promise.resolve(true); }
    return ask("You have unsaved changes",
      "You changed something in \u201c" + nameOf(pk) + "\u201d and did not press Save. If you close it now, those changes are lost.",
      "Close and Lose Changes", true).then(function (ok) {
        if (ok) { setOpen(pk, false); }
        return ok;
      });
  }

  function loadPanel(pk) {
    var d = detail(pk);
    if (!d || d.getAttribute("data-loaded")) return;
    var body = d.querySelector(".pp-detail-body");
    body.innerHTML = '<div class="pp-loading" role="status">Loading\u2026</div>';
    fetch(d.getAttribute("data-panel-url"), { credentials: "same-origin", headers: { "X-Requested-With": "fetch" } })
      .then(function (r) {
        if (!r.ok || r.redirected) throw new Error("load");
        return r.text();
      })
      .then(function (html) { body.innerHTML = html; d.setAttribute("data-loaded", "1"); })
      .catch(function () {
        body.innerHTML = "";
        var p = document.createElement("p");
        p.className = "text-danger"; p.setAttribute("role", "alert");
        p.textContent = "This product could not be opened. Please check your internet connection (or sign in again). ";
        var b = document.createElement("button");
        b.type = "button"; b.className = "btn btn-sm btn-outline-secondary pp-retry"; b.textContent = "Try Again";
        b.setAttribute("data-product", pk);
        p.appendChild(b);
        body.appendChild(p);
      });
  }

  function openProduct(pk) {
    var chain = Promise.resolve(true);
    if (!multi.checked) {
      [].slice.call(list.querySelectorAll("tr.pp-row.is-open")).forEach(function (r) {
        var other = r.getAttribute("data-product");
        if (other === String(pk)) return;
        chain = chain.then(function (ok) { return ok ? closeProduct(other) : false; });
      });
    }
    return chain.then(function (ok) {
      if (!ok) return;
      setOpen(pk, true);
      loadPanel(pk);
      var r = row(pk);
      if (r && r.scrollIntoView) r.scrollIntoView({ block: "start", behavior: reduce ? "auto" : "smooth" });
    });
  }

  function toggleProduct(pk) {
    var r = row(pk);
    if (r && r.classList.contains("is-open")) {
      return closeProduct(pk).then(function (ok) {
        if (ok && r.scrollIntoView) r.scrollIntoView({ block: "nearest" });
      });
    }
    return openProduct(pk);
  }

  // ---------------------------------------------------------------- redraw pieces
  function replaceRow(pk, html) {
    var old = row(pk);
    if (!old || !html) return;
    var node = fromHtml("<table><tbody>" + html + "</tbody></table>");
    node = node.querySelector("tr");
    if (!node) return;
    var wasOpen = old.classList.contains("is-open");
    old.replaceWith(node);
    setOpen(pk, wasOpen);
  }

  function refreshRow(pk) {
    var d = detail(pk);
    if (!d) return;
    fetch(d.getAttribute("data-row-url"), { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { return r.json(); })
      .then(function (j) { replaceRow(pk, j.row); })
      .catch(function () { /* the row is only a summary; the next page load fixes it */ });
  }

  function swap(part) {
    var el = document.getElementById(part.target);
    if (!el) return;
    var node = fromHtml(part.html);
    if (!node) return;
    el.replaceWith(node);
    var target;
    if (node.matches("form, .pp-opt, .pp-group")) target = node.querySelector(".pp-actions .btn");
    else { target = node.querySelector(".pp-h"); if (target) target.setAttribute("tabindex", "-1"); }
    if (target) target.focus({ preventScroll: true });
  }

  // ---------------------------------------------------------------- saving a part
  function setBusy(form, busy) {
    [].forEach.call(form.querySelectorAll("button"), function (b) { b.disabled = busy; });
    if (busy) form.setAttribute("aria-busy", "true"); else form.removeAttribute("aria-busy");
  }

  function say(form, text, kind) {
    var fb = form.querySelector(".pp-fb");
    if (!fb) return;
    fb.className = "pp-fb" + (kind ? " pp-fb-" + kind : "");
    fb.setAttribute("role", kind === "bad" ? "alert" : "status");
    fb.textContent = text;
  }

  function structural(form) {
    if (form.hasAttribute("data-structure")) return true;
    if (form.hasAttribute("data-structure-if-renamed")) {
      var n = form.querySelector('[name="variant_name"]');
      return !!n && n.value.trim().replace(/\s+/g, " ") !== n.defaultValue;
    }
    return false;
  }

  function otherDirty(form) {
    var panel = form.closest(".pp-panel");
    return !!panel && [].some.call(panel.querySelectorAll(".pp-form.is-dirty"), function (f) { return f !== form; });
  }

  function post(form, submitter) {
    var body = new FormData(form);
    if (submitter && submitter.name) body.set(submitter.name, submitter.value);
    var pk = pkOf(form);
    setBusy(form, true);
    say(form, "Saving\u2026", "");
    return fetch(form.action, {
      method: "POST", body: body, credentials: "same-origin",
      headers: { "Accept": "application/json", "X-Requested-With": "fetch" }
    }).then(function (r) {
      if (!isJson(r)) throw new Error("format");
      return r.json();
    }).then(function (data) {
      (data.parts || []).forEach(swap);
      if (data.ok && data.row) replaceRow(pk, data.row);
      if (!data.parts || !data.parts.length) toast(data.message, data.ok ? "ok" : "bad");
    }).catch(function () {
      say(form, "Not saved. Please check your internet connection (or sign in again) and press Save again.", "bad");
      toast("Not saved. Please check your internet connection and try again.", "bad");
    }).then(function () {
      if (document.body.contains(form)) setBusy(form, false);
    });
  }

  function save(form, submitter) {
    if (structural(form) && otherDirty(form)) {
      return ask("Other changes are not saved yet",
        "This redraws the variants list, so other changes in this product that you have not saved would be lost. Press Cancel and save them first, or continue and lose them.",
        "Continue and Lose Them", true).then(function (ok) { if (ok) return post(form, submitter); });
    }
    return post(form, submitter);
  }

  // ---------------------------------------------------------------- stock switch (saves at once)
  var LEVEL_WORDS = { normal: "Normal Quantity", low: "Low Quantity", out: "Out of Stock" };
  function setOption(id, level) {
    var card = document.getElementById("pp-stk-" + id);
    if (!card) return;
    card.classList.toggle("is-out", level === "out");
    ["normal", "low", "out"].forEach(function (name) {
      var b = card.querySelector('.btn[value="' + name + '"]');
      if (!b) return;
      b.classList.toggle("is-on", name === level);
      b.setAttribute("aria-pressed", name === level ? "true" : "false");
    });
  }

  function stock(form, submitter) {
    var body = new FormData(form);
    if (submitter && submitter.name) body.set(submitter.name, submitter.value);
    var fb = form.querySelector(".pp-stock-fb");
    var pk = pkOf(form);
    setBusy(form, true);
    if (fb) { fb.className = "pp-stock-fb"; fb.textContent = "Saving\u2026"; }
    return fetch(form.action, {
      method: "POST", body: body, credentials: "same-origin",
      headers: { "Accept": "application/json", "X-Requested-With": "fetch" }
    }).then(function (r) {
      if (!r.ok || !isJson(r)) throw new Error("bad");
      return r.json();
    }).then(function (j) {
      if (j.variants) j.variants.forEach(function (v) { setOption(v.id, v.level); });
      else setOption(form.getAttribute("data-variant"), j.level);
      if (fb) {
        fb.className = "pp-stock-fb is-ok";
        fb.textContent = j.variants ? "\u2713 " + j.message : "\u2713 Saved: " + LEVEL_WORDS[j.level];
      }
      refreshRow(pk);
    }).catch(function () {
      if (fb) { fb.className = "pp-stock-fb is-bad"; fb.textContent = "Not saved. Please check your internet connection and press the button again."; }
    }).then(function () {
      if (document.body.contains(form)) setBusy(form, false);
    });
  }

  // ---------------------------------------------------------------- removing
  function removeRequest(link) {
    var body = new FormData();
    body.set("csrfmiddlewaretoken", token(link.closest(".pp-panel")));
    return fetch(link.href, {
      method: "POST", body: body, credentials: "same-origin",
      headers: { "Accept": "application/json", "X-Requested-With": "fetch" }
    }).then(function (r) {
      if (!r.ok || !isJson(r)) throw new Error("bad");
      return r.json();
    });
  }

  function removeProduct(link) {
    var pk = pkOf(link), name = link.getAttribute("data-name");
    ask("Remove \u201c" + name + "\u201d?",
      "It will be hidden from your shop but kept in the Removed list, where you can bring it back.",
      "Remove Product", true).then(function (ok) {
        if (!ok) return;
        removeRequest(link).then(function (j) {
          var r = row(pk), d = detail(pk);
          if (r) r.remove();
          if (d) d.remove();
          var count = document.getElementById("pp-count");
          if (count) count.textContent = Math.max(0, parseInt(count.textContent, 10) - 1);
          toast(j.message, "ok");
        }).catch(function () {
          toast("The product was not removed. Please check your internet connection and try again.", "bad");
        });
      });
  }

  function removeOption(link) {
    var card = link.closest(".pp-opt"), pk = pkOf(link), name = link.getAttribute("data-name");
    ask("Remove this option?",
      "\u201c" + name + "\u201d will be hidden from your shop but kept in the Removed list, where you can bring it back.",
      "Remove Option", true).then(function (ok) {
        if (!ok) return;
        removeRequest(link).then(function (j) {
          if (card) card.remove();
          toast(j.message, "ok");
          refreshRow(pk);
        }).catch(function () {
          toast("The option was not removed. Please check your internet connection and try again.", "bad");
        });
      });
  }

  // ---------------------------------------------------------------- events
  list.addEventListener("click", function (e) {
    var t = e.target;
    var toggle = t.closest(".pp-toggle, .pp-open");
    if (toggle && list.contains(toggle)) {
      if (e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;  // let "open in new tab" work
      e.preventDefault();
      toggleProduct(toggle.closest("tr.pp-row").getAttribute("data-product"));
      return;
    }
    var close = t.closest(".pp-close");
    if (close) {
      e.preventDefault();
      var pk = pkOf(close);
      closeProduct(pk).then(function (ok) {
        var r = row(pk);
        if (ok && r && r.scrollIntoView) r.scrollIntoView({ block: "nearest" });
      });
      return;
    }
    var rp = t.closest(".pp-remove-product");
    if (rp) { e.preventDefault(); removeProduct(rp); return; }
    var ro = t.closest(".pp-remove-opt");
    if (ro) { e.preventDefault(); removeOption(ro); return; }
    var retry = t.closest(".pp-retry");
    if (retry) { e.preventDefault(); loadPanel(retry.getAttribute("data-product")); }
  });

  function markDirty(e) {
    var f = e.target.closest && e.target.closest(".pp-form");
    if (f) f.classList.add("is-dirty");
  }
  list.addEventListener("input", markDirty);
  list.addEventListener("change", markDirty);

  list.addEventListener("submit", function (e) {
    var form = e.target;
    if (form.matches(".pp-form")) { e.preventDefault(); save(form, e.submitter); }
    else if (form.matches(".pp-stock")) { e.preventDefault(); stock(form, e.submitter); }
  });

  window.addEventListener("beforeunload", function (e) {
    if (list.querySelector(".pp-form.is-dirty")) { e.preventDefault(); e.returnValue = ""; }
  });

  // A product that arrived already open (?open=<id>, or after a save without JavaScript).
  [].forEach.call(list.querySelectorAll("tr.pp-detail"), function (d) {
    if (!d.hidden) setOpen(d.id.replace("pp-detail-", ""), true);
  });
  if (location.hash.indexOf("#pp-") === 0) {
    var target = document.getElementById(location.hash.slice(1));
    if (target && target.scrollIntoView) target.scrollIntoView({ block: "start" });
  }
})();
