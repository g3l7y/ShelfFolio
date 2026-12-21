/* Stocks page: tick boxes, select all, one-tap toggles that save at once, and the Checklist tab.
   Without JavaScript every button is still a normal form button, so it works the same, just slower. */
(function () {
  "use strict";
  var page = document.querySelector(".stk-page");
  if (!page) return;
  var tab = page.getAttribute("data-tab");
  var total = parseInt(page.getAttribute("data-total"), 10) || 0;
  var statusEl = document.getElementById("stk-status");
  var timer = null;

  function say(text, kind) {
    if (kind === "bad" && window.sfAlert) { window.sfAlert(text); return; }
    statusEl.hidden = false;
    statusEl.className = "stk-status alert " + (kind === "bad" ? "is-bad" : "is-ok");
    statusEl.textContent = text;
    clearTimeout(timer);
    timer = setTimeout(function () { statusEl.hidden = true; }, 6000);
  }
  function setCount(id, n) { var el = document.getElementById(id); if (el) el.textContent = n; }

  // ------------------------------------------------------------ select all (both kinds of list)
  function picker(allId, selector, countId, rowOf) {
    var all = document.getElementById(allId), selected = document.getElementById(countId);
    if (!all) return null;
    var api = {
      rows: function () { return Array.prototype.slice.call(document.querySelectorAll(selector)); },
      refresh: function () {
        var list = api.rows(), n = list.filter(function (c) { return c.checked; }).length;
        list.forEach(function (c) { var r = rowOf(c); if (r) r.classList.toggle("is-picked", c.checked); });
        all.checked = list.length > 0 && n === list.length;
        all.indeterminate = n > 0 && n < list.length;
        selected.textContent = n + " selected";
        return n;
      }
    };
    all.addEventListener("change", function () { api.rows().forEach(function (c) { c.checked = all.checked; }); api.refresh(); });
    document.addEventListener("change", function (e) { if (e.target.matches(selector)) api.refresh(); });
    api.refresh();
    return api;
  }

  // ------------------------------------------------------------ Low Quantity / Out of Stock tabs
  if (tab !== "checklist") {
    var list = document.getElementById("stk-list");
    var pages = document.getElementById("stk-pages");
    var pickAll = document.getElementById("stk-pick-all");
    var allPages = document.getElementById("stk-allpages");
    var bulk = document.getElementById("stk-bulk");
    var p = picker("stk-all", ".stk-row", "stk-selected", function (c) { return c.closest(".stk-item"); });
    var base = p.refresh;
    p.refresh = function () {
      var n = base();
      if (allPages.value === "1") document.getElementById("stk-selected").textContent = total + " selected";
      if (pages) pages.hidden = !(document.getElementById("stk-all").checked && p.rows().length);
      if (!document.getElementById("stk-all").checked) allPages.value = "0";
      return n;
    };
    document.getElementById("stk-all").addEventListener("change", function () { allPages.value = "0"; });
    document.addEventListener("change", function (e) { if (e.target.matches(".stk-row")) allPages.value = "0"; });
    if (pickAll) pickAll.addEventListener("click", function () {
      allPages.value = "1"; pages.firstChild.textContent = "All " + total + " items in this list are selected. "; pickAll.hidden = true; p.refresh();
    });
    bulk.addEventListener("submit", function (e) {
      if (!p.rows().some(function (c) { return c.checked; })) {
        e.preventDefault();
        say("Nothing is selected yet. Tick the box of each item you want to change, or tick Select All.", "bad");
      }
    });

    list.addEventListener("submit", function (e) {
      var form = e.target;
      if (!form.classList.contains("stk-form")) return;
      var btn = e.submitter;
      if (!btn || !window.fetch) return;
      e.preventDefault();
      if (btn.classList.contains("is-on")) return;
      var body = new FormData(form);
      body.set(btn.name, btn.value);
      var row = form.closest(".stk-item");
      Array.prototype.forEach.call(form.querySelectorAll("button"), function (b) { b.disabled = true; });
      fetch(form.action, { method: "POST", body: body, credentials: "same-origin",
        headers: { "Accept": "application/json", "X-Requested-With": "fetch" } })
        .then(function (r) { if (!r.ok) throw new Error("bad"); return r.json(); })
        .then(function (j) {
          setCount("count-low", j.counts.low); setCount("count-out", j.counts.out);
          row.classList.add("is-leaving");
          setTimeout(function () {
            row.remove();
            if (!p.rows().length) document.getElementById("stk-empty").hidden = false;
            p.refresh();
          }, 250);
          var dest = j.level === "out" ? " It is now on the Out of Stock list." : j.level === "low" ? " It is now on the Low Quantity list." : " It is off both lists.";
          say("Saved. " + form.getAttribute("data-name") + " is now " + ({ normal: "Normal Quantity", low: "Low Quantity", out: "Out of Stock" })[j.level] + "." + dest);
        })
        .catch(function () {
          Array.prototype.forEach.call(form.querySelectorAll("button"), function (b) { b.disabled = false; });
          say("Not saved. Please check your internet connection (or sign in again) and press the button again.", "bad");
        });
    });
    return;
  }

  // ------------------------------------------------------------ Checklist tab
  var cp = picker("cl-all", ".cl-pick", "cl-selected", function (c) { return c.closest(".cl"); });
  var bulkForm = document.getElementById("cl-bulk");
  bulkForm.addEventListener("submit", function (e) {
    if (!cp.rows().some(function (c) { return c.checked; })) {
      e.preventDefault();
      say("Nothing is selected yet. Tick the box of each checklist first, or tick Select All.", "bad");
    }
  });
  // Each list has its own product search: it only hides rows, so ticks and counts stay as they are.
  Array.prototype.forEach.call(document.querySelectorAll(".cl-search"), function (wrap) {
    var input = wrap.querySelector(".cl-q"), none = wrap.querySelector(".cl-none"), body = wrap.closest(".cl-body");
    wrap.hidden = false;
    input.addEventListener("input", function () {
      var words = input.value.toLowerCase().split(/\s+/).filter(Boolean), found = 0;
      Array.prototype.forEach.call(body.querySelectorAll(".cl-items"), function (ul) {
        var here = 0;
        Array.prototype.forEach.call(ul.children, function (li) {
          var text = li.querySelector(".cl-name").textContent.toLowerCase();
          var hit = words.every(function (w) { return text.indexOf(w) !== -1; });
          li.hidden = !hit;
          if (hit) here += 1;
        });
        ul.hidden = !here;
        var heading = ul.previousElementSibling;
        if (heading && heading.classList.contains("cl-sec")) heading.hidden = !here;
        found += here;
      });
      none.hidden = found > 0;
    });
  });
  // Ticking an item saves at once and updates the "x of y bought" count.
  document.addEventListener("change", function (e) {
    var box = e.target.closest(".cl-tick");
    if (!box || !window.fetch) return;
    var body = new FormData();
    body.set("checked", box.checked ? "1" : "0");
    body.set("csrfmiddlewaretoken", bulkForm.querySelector("input[name=csrfmiddlewaretoken]").value);
    fetch(box.getAttribute("data-url"), { method: "POST", body: body, credentials: "same-origin",
      headers: { "Accept": "application/json", "X-Requested-With": "fetch" } })
      .then(function (r) { if (!r.ok) throw new Error("bad"); return r.json(); })
      .then(function (j) { box.closest(".cl").querySelector(".cl-prog").textContent = j.checked + " of " + j.total + " bought"; })
      .catch(function () { box.checked = !box.checked; say("Not saved. Please check your internet connection and tick it again.", "bad"); });
  });
})();
