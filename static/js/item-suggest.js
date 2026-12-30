/* Suggestions while typing an item name. Works on any <input data-suggest-url="...">.
   Picking a suggestion fills the name (and, when data-size-target names a field, the size).
   Typing something that is not in the list is always allowed: the box keeps what was typed. */
(function () {
  "use strict";
  function setup(input) {
    if (input._suggest) return; input._suggest = true;
    var url = input.getAttribute("data-suggest-url");
    var variantBox = input.getAttribute("data-variant-target") ? document.querySelector(input.getAttribute("data-variant-target")) : null;
    var sizeBox = input.getAttribute("data-size-target") ? document.querySelector(input.getAttribute("data-size-target")) : null;
    var wrap = document.createElement("div"); wrap.className = "is-wrap";
    input.parentNode.insertBefore(wrap, input); wrap.appendChild(input);
    var list = document.createElement("ul"); list.className = "is-list"; list.setAttribute("role", "listbox"); list.hidden = true;
    var hint = document.createElement("div"); hint.className = "is-hint"; hint.hidden = true;
    wrap.appendChild(list); wrap.appendChild(hint);
    input.setAttribute("role", "combobox"); input.setAttribute("aria-autocomplete", "list"); input.setAttribute("aria-expanded", "false");
    input.autocomplete = "off";
    var timer = null, seq = 0, active = -1, rows = [];

    function close() { list.hidden = true; input.setAttribute("aria-expanded", "false"); active = -1; }
    function pick(r) {
      input.value = r.name; if (sizeBox) { if (r.size) sizeBox.value = r.size; } else if (r.size) input.value = r.name + " (" + r.size + ")";
      if (variantBox) variantBox.value = r.variant || "";
      hint.hidden = true; close(); input.dispatchEvent(new Event("change", { bubbles: true }));
      var next = input.form && input.form.querySelector("[data-after-suggest]"); if (next) next.focus();
    }
    function paint(q) {
      list.innerHTML = "";
      rows.forEach(function (r, i) {
        var li = document.createElement("li"); li.setAttribute("role", "option"); li.tabIndex = -1;
        var n = document.createElement("span"); n.className = "is-name"; n.textContent = r.name; li.appendChild(n);
        if (r.size) { var s = document.createElement("span"); s.className = "is-size"; s.textContent = r.size; li.appendChild(s); }
        li.addEventListener("mousedown", function (e) { e.preventDefault(); pick(r); });
        list.appendChild(li);
      });
      list.hidden = !rows.length; input.setAttribute("aria-expanded", String(!!rows.length));
      var exact = rows.some(function (r) { return r.name.toLowerCase() === q.toLowerCase(); });
      hint.hidden = !q || exact;
      hint.textContent = rows.length ? "Not what you meant? Keep typing: you can add it as it is." : "Not in our list yet? You can still add it as you typed it.";
    }
    function search() {
      var q = input.value.trim();
      if (!q) { rows = []; paint(""); hint.hidden = true; return; }
      var mine = ++seq;
      fetch(url + "?q=" + encodeURIComponent(q), { headers: { Accept: "application/json" } })
        .then(function (r) { return r.json(); })
        .then(function (d) { if (mine === seq) { rows = d.results || []; paint(q); } })
        .catch(function () { /* typing still works without suggestions */ });
    }
    input.addEventListener("input", function () { if (variantBox) variantBox.value = ""; clearTimeout(timer); timer = setTimeout(search, 160); });
    input.addEventListener("keydown", function (e) {
      var items = list.querySelectorAll("li");
      if (e.key === "ArrowDown" && items.length) { e.preventDefault(); active = (active + 1) % items.length; }
      else if (e.key === "ArrowUp" && items.length) { e.preventDefault(); active = (active - 1 + items.length) % items.length; }
      else if (e.key === "Enter" && active >= 0 && !list.hidden) { e.preventDefault(); pick(rows[active]); return; }
      else if (e.key === "Escape") { close(); return; }
      else return;
      items.forEach(function (li, i) { li.classList.toggle("is-on", i === active); });
    });
    input.addEventListener("blur", function () { setTimeout(close, 120); });
  }
  function init() { document.querySelectorAll("input[data-suggest-url]").forEach(setup); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
