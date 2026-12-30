/* Editable stock list: every changed cell is saved to the real product or variant, then the cell shows what was stored. */
(function () {
  "use strict";
  var saveUrl = (document.querySelector('meta[name="pd-save-url"]') || {}).content;
  var csrf = (document.querySelector('meta[name="pd-csrf"]') || {}).content;
  var statusEl = document.getElementById("pd-status");
  if (!saveUrl) return;
  var removeUrl = (document.querySelector('meta[name="pd-remove-url"]') || {}).content;
  var original = new WeakMap();

  function say(text, kind) {
    if (!statusEl) return;
    statusEl.className = "pd-help" + (kind ? " is-" + kind : "");
    statusEl.textContent = text;
  }
  function post(url, data) {
    var body = new URLSearchParams(data);
    return fetch(url, { method: "POST", headers: { "X-CSRFToken": csrf, "Accept": "application/json" }, body: body, credentials: "same-origin" })
      .then(function (r) { return r.json().then(function (j) { j.status = r.status; return j; }); });
  }
  document.addEventListener("click", function (e) {
    var button = e.target.closest && e.target.closest(".pd-remove");
    if (!button || !removeUrl) return;
    var tr = button.closest("tr");
    var name = tr.querySelector('[data-field="name"]');
    if (!window.confirm("Remove " + (name ? name.textContent.trim() : "this product") + " and all its variants from the shop? You can restore it from Removed products.")) return;
    button.disabled = true;
    post(removeUrl, { product: tr.dataset.pid }).then(function (res) {
      if (res.ok) { location.reload(); return; }
      button.disabled = false; say(res.message || "Could not remove the product.", "bad");
    }).catch(function () {
      button.disabled = false; say("Could not remove the product. Check your connection.", "bad");
    });
  });
  function docRow(el) {
    var d = window.__pdDoc;
    return d && d.sections[+el.dataset.si] ? d.sections[+el.dataset.si].rows[+el.dataset.ri] : null;
  }
  function syncDoc(el, tr, res) {
    var row = docRow(el);
    if (!row) return;
    // name, size and price cells in the "Save as image" data follow the stored values
    tr.querySelectorAll(".pd-edit").forEach(function (cell) {
      var f = cell.dataset.field, ci = +cell.dataset.ci;
      if (f === "name") row[ci] = res.name;
      else if (f === "size") row[ci] = res.size;
    });
    var price = tr.querySelector('[data-field="pack_price"]');
    if (price) {
      var ci = +price.dataset.ci;
      row[ci] = res.pack_price ? (res.piece_price ? res.pack_price + "\n" + res.piece_price : res.pack_price) : (res.piece_price ? "\n" + res.piece_price : "");
    }
  }
  function show(tr, res) {
    var map = { name: res.name, size: res.size, pack_price: res.pack_price, piece_price: res.piece_price };
    tr.querySelectorAll(".pd-edit").forEach(function (cell) {
      if (document.activeElement !== cell) cell.textContent = map[cell.dataset.field];
    });
  }

  document.addEventListener("focusin", function (e) {
    var el = e.target.closest && e.target.closest(".pd-edit");
    if (el) original.set(el, el.textContent.trim());
  });
  document.addEventListener("keydown", function (e) {
    var el = e.target.closest && e.target.closest(".pd-edit");
    if (!el) return;
    if (e.key === "Enter") { e.preventDefault(); el.blur(); }
    else if (e.key === "Escape") { el.textContent = original.get(el) || ""; el.blur(); }
  });
  document.addEventListener("focusout", function (e) {
    var el = e.target.closest && e.target.closest(".pd-edit");
    if (!el) return;
    var now = el.textContent.trim(), was = original.get(el);
    if (now === was) return;
    var tr = el.closest("tr");
    el.classList.add("is-saving");
    post(saveUrl, { variant: tr.dataset.vid, field: el.dataset.field, value: now }).then(function (res) {
      el.classList.remove("is-saving");
      if (!res.ok) {
        el.textContent = was; el.classList.add("is-bad"); say(res.message || "That could not be saved.", "bad");
        setTimeout(function () { el.classList.remove("is-bad"); }, 2500);
        return;
      }
      el.classList.add("is-saved"); setTimeout(function () { el.classList.remove("is-saved"); }, 1500);
      show(tr, res); syncDoc(el, tr, res);
      el.textContent = { name: res.name, size: res.size, pack_price: res.pack_price, piece_price: res.piece_price }[el.dataset.field];
      say("Saved to your products.", "ok");
      if (el.dataset.field === "name") {
        // the product's other rows (its other sizes) now carry the new name too
        var old = was;
        document.querySelectorAll('.pd-edit[data-field="name"]').forEach(function (c) {
          if (c !== el && c.textContent.trim() === old) { c.textContent = res.name; var r = docRow(c); if (r) r[+c.dataset.ci] = res.name; }
        });
      }
    }).catch(function () {
      el.classList.remove("is-saving"); el.textContent = was; say("Sorry, that could not be saved. Check your connection.", "bad");
    });
  });

  // + Add Product
  var toggle = document.getElementById("pd-add-toggle"), form = document.getElementById("pd-add");
  if (toggle && form) {
    toggle.addEventListener("click", function () {
      form.hidden = !form.hidden; toggle.setAttribute("aria-expanded", form.hidden ? "false" : "true");
      if (!form.hidden) form.querySelector("[name=name]").focus();
    });
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var data = {}; new FormData(form).forEach(function (v, k) { data[k] = v; });
      post(form.dataset.url, data).then(function (res) {
        if (res.ok) { say(res.message, "ok"); location.reload(); } else { say(res.message || "That could not be added.", "bad"); }
      }).catch(function () { say("Sorry, that could not be added. Check your connection.", "bad"); });
    });
  }
})();
