/* Pop-up windows in the store's own design, used instead of floating banners and the browser's plain boxes.
   sfConfirm(text, {title, ok, danger}) answers true or false. Page messages marked .sf-pop-src are shown once it loads;
   warnings marked data-once show only once per visit. Any button with data-confirm asks before it does its work. */
(function () {
  "use strict";
  var canPop = typeof HTMLDialogElement === "function";

  function open(kind, title, nodes, buttons) {
    return new Promise(function (resolve) {
      var dlg = document.createElement("dialog");
      dlg.className = "sf-pop is-" + kind;
      var h = document.createElement("h2"); h.textContent = title; h.id = "sf-pop-title";
      var body = document.createElement("div"); body.className = "sf-pop-body";
      nodes.forEach(function (n) { body.appendChild(n); });
      var row = document.createElement("div"); row.className = "sf-pop-actions";
      var answer = false;
      buttons.forEach(function (b) {
        var el = document.createElement("button");
        el.type = "button"; el.textContent = b.label;
        if (b.quiet) el.className = "is-quiet";
        el.addEventListener("click", function () { answer = b.value; dlg.close(); });
        row.appendChild(el);
      });
      dlg.setAttribute("aria-labelledby", h.id);
      dlg.appendChild(h); dlg.appendChild(body); dlg.appendChild(row);
      dlg.addEventListener("close", function () { dlg.remove(); resolve(answer); });
      document.body.appendChild(dlg);
      dlg.showModal();
      (kind === "danger" ? row.firstChild : row.lastChild).focus();
    });
  }
  function para(text) { var p = document.createElement("p"); p.textContent = text; return p; }

  window.sfConfirm = function (text, o) {
    o = o || {};
    if (!canPop) return Promise.resolve(window.confirm(text));
    return open(o.danger ? "danger" : "info", o.title || "Are You Sure?", [para(text)],
      [{ label: "Cancel", value: false, quiet: true }, { label: o.ok || "Yes", value: true }]);
  };
  window.sfAlert = function (text, o) {
    o = o || {};
    if (!canPop) { window.alert(text); return Promise.resolve(); }
    return open(o.kind || "warning", o.title || "Please Note", [para(text)], [{ label: "OK", value: true }]);
  };

  // Buttons that ask first (deleting and the like).
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-confirm]");
    if (!b || !b.form) return;
    if (b.dataset.confirmed) { delete b.dataset.confirmed; return; }
    e.preventDefault();
    var form = b.form;
    window.sfConfirm(b.getAttribute("data-confirm"), {
      title: b.getAttribute("data-confirm-title"), ok: b.getAttribute("data-confirm-ok"), danger: true
    }).then(function (yes) {
      if (!yes) return;
      var mark = document.createElement("input");
      mark.type = "hidden"; mark.name = "confirmed"; mark.value = "yes";
      form.appendChild(mark);
      b.dataset.confirmed = "1";
      form.requestSubmit(b);
      mark.remove();
    });
  });

  // Saved messages and page warnings.
  function showPage() {
    if (!canPop) return;
    var list = [], kind = "success", titles = { success: "Done", warning: "Please Note", danger: "Something Went Wrong" };
    var rank = { success: 0, warning: 1, danger: 2 };
    Array.prototype.forEach.call(document.querySelectorAll(".sf-pop-src"), function (el) {
      var key = el.getAttribute("data-once");
      if (key) {
        try { if (sessionStorage.getItem("sf-seen-" + key)) return; sessionStorage.setItem("sf-seen-" + key, "1"); } catch (e) { /* ignore */ }
      }
      var k = el.getAttribute("data-pop");
      if (!(k in rank)) k = "success";
      if (!list.length || rank[k] > rank[kind]) kind = k;
      var p = document.createElement("p");
      Array.prototype.forEach.call(el.childNodes, function (n) { p.appendChild(n.cloneNode(true)); });
      list.push(p);
    });
    if (list.length) open(kind, titles[kind], list, [{ label: "OK", value: true }]);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", showPage);
  else showPage();
})();
