(function () {
  var rows = document.getElementById("cat-rows");
  if (!rows) return;
  var filter = document.getElementById("cat-filter"), shown = document.getElementById("cat-shown"), none = document.getElementById("cat-none");
  var items = Array.prototype.slice.call(rows.querySelectorAll(".cat-row"));

  function closeAll(except) {
    items.forEach(function (li) {
      if (li === except) return;
      li.querySelector(".cat-rename").hidden = true;
      li.querySelector(".cat-name").hidden = false;
      li.querySelector(".cat-delete-form").hidden = true;
      li.querySelector("[data-cat-del]").setAttribute("aria-expanded", "false");
    });
  }
  rows.addEventListener("click", function (e) {
    var li = e.target.closest(".cat-row");
    if (!li) return;
    var edit = e.target.closest("[data-cat-edit]"), del = e.target.closest("[data-cat-del]"), cancel = e.target.closest("[data-cat-cancel]");
    if (edit) {
      closeAll(li);
      li.querySelector(".cat-delete-form").hidden = true;
      li.querySelector(".cat-name").hidden = true;
      var f = li.querySelector(".cat-rename"); f.hidden = false; f.querySelector("input").focus(); f.querySelector("input").select();
    } else if (del) {
      closeAll(li);
      li.querySelector(".cat-rename").hidden = true; li.querySelector(".cat-name").hidden = false;
      var d = li.querySelector(".cat-delete-form"); d.hidden = !d.hidden;
      del.setAttribute("aria-expanded", d.hidden ? "false" : "true");
    } else if (cancel) {
      closeAll(null);
    }
  });
  rows.addEventListener("keydown", function (e) { if (e.key === "Escape") closeAll(null); });

  function apply() {
    var q = (filter.value || "").trim().toLowerCase(), n = 0;
    items.forEach(function (li) {
      var ok = !q || li.getAttribute("data-name").indexOf(q) !== -1;
      li.hidden = !ok; if (ok) n++;
    });
    if (none) none.hidden = n !== 0 || !items.length;
    shown.textContent = q ? n + " of " + items.length : "";
  }
  if (filter) filter.addEventListener("input", apply);

  var ovP = document.getElementById("ov-products"), ovL = document.getElementById("ov-largest");
  if (ovP) {
    var total = 0, best = null;
    items.forEach(function (li) {
      var n = parseInt(li.getAttribute("data-n"), 10) || 0; total += n;
      if (!best || n > best.n) best = { n: n, name: li.querySelector(".cat-name").textContent };
    });
    ovP.textContent = total;
    if (ovL && best && best.n) ovL.textContent = best.name + " (" + best.n + ")";
  }
})();
