/* Owner tables: centre each column label over the real visual span of that column's content
   (the leftmost to rightmost edge of everything in the column), not over the whole cell.
   Cell contents and column widths are never changed. Without JavaScript the labels simply stay
   centred in their column (see shelffolio.css). */
(function () {
  function leafRects(node, out) {
    for (var child = node.firstChild; child; child = child.nextSibling) {
      if (child.nodeType === 3) {
        if (!child.textContent.trim()) continue;
        var r = document.createRange();
        r.selectNodeContents(child);
        var b = r.getBoundingClientRect();
        if (b.width) out.push(b);
      } else if (child.nodeType === 1) {
        var tag = child.tagName;
        if (tag === "IMG" || tag === "INPUT" || tag === "BUTTON" || tag === "SELECT" || tag === "TEXTAREA") {
          var rb = child.getBoundingClientRect();
          if (rb.width) out.push(rb);
        } else {
          leafRects(child, out);
        }
      }
    }
    return out;
  }

  function labelOf(th) {
    var el = th.querySelector(".sf-th-label");
    if (!el) {
      el = document.createElement("span");
      el.className = "sf-th-label";
      while (th.firstChild) el.appendChild(th.firstChild);
      th.appendChild(el);
    }
    return el;
  }

  function arrange(table) {
    var heads = Array.prototype.slice.call(table.querySelectorAll("thead th"));
    var rows = Array.prototype.slice.call(table.querySelectorAll("tbody tr")).filter(function (tr) {
      return tr.children.length === heads.length;
    });
    heads.forEach(function (th) {
      if (!th.textContent.trim()) return;
      var el = labelOf(th);
      el.style.left = "0px";
      th.style.textAlign = "left";
      th.style.whiteSpace = "nowrap";
    });
    heads.forEach(function (th, i) {
      if (!th.textContent.trim() || !rows.length) return;
      var left = Infinity, right = -Infinity;
      rows.forEach(function (tr) {
        leafRects(tr.children[i], []).forEach(function (b) {
          if (b.left < left) left = b.left;
          if (b.right > right) right = b.right;
        });
      });
      if (!isFinite(left)) return;
      var box = labelOf(th).getBoundingClientRect();
      // shift the label (layout is untouched) so its midpoint equals the content span's midpoint
      labelOf(th).style.left = ((left + right) / 2 - (box.left + box.width / 2)) + "px";
    });
  }


  /* Balance: give every pair of neighbouring columns the SAME visible gap between their contents.
     Each column keeps the width its content needs (long text columns are capped and wrap); all the
     remaining table width is shared equally between the gaps. Content alignment is not changed. */
  var CAP_FIRST = 560, CAP_OTHER = 260, MIN_FLEX = 130;

  function balance(table) {
    var cols = table.querySelectorAll("colgroup col");
    var heads = Array.prototype.slice.call(table.querySelectorAll("thead th"));
    var rows = Array.prototype.slice.call(table.querySelectorAll("tbody tr")).filter(function (tr) {
      return tr.children.length === heads.length;
    });
    var n = heads.length;
    if (n < 2 || !rows.length || cols.length !== n) return;
    var cells = rows.map(function (tr) { return Array.prototype.slice.call(tr.children); });
    function reset() {
      table.classList.remove("sf-balanced");
      heads.forEach(function (th) { th.style.paddingLeft = th.style.paddingRight = ""; });
      cells.forEach(function (r) { r.forEach(function (td) { td.style.paddingLeft = td.style.paddingRight = ""; }); });
    }
    reset();
    var wrap = table.parentElement;
    var cs = getComputedStyle(wrap);
    var W = wrap.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    if (!W) return;
    // natural (single-line) width of every column
    table.classList.add("sf-measure");
    Array.prototype.forEach.call(cols, function (c) { c.style.width = "auto"; });
    var nat = heads.map(function (th, i) {
      var m = th.getBoundingClientRect().width;
      cells.forEach(function (r) { m = Math.max(m, r[i].getBoundingClientRect().width); });
      return Math.ceil(m);
    });
    table.classList.remove("sf-measure");
    var alignRight = heads.map(function (th, i) {
      var a = getComputedStyle(cells[0][i]).textAlign;
      return a === "right" || a === "end";
    });
    var w = nat.map(function (x, i) { return Math.min(x, i === 0 ? CAP_FIRST : CAP_OTHER); });
    var total = w.reduce(function (a, b) { return a + b; }, 0);
    if (total > W) { // too narrow: let the wrappable columns share the squeeze in proportion
      var floor = w.map(function (x, i) {
        if (x <= 130 || cells[0][i].querySelector(".btn, button, input, select")) return x;
        return Math.min(x, i === 0 ? 190 : 100);
      });
      var room = w.map(function (x, i) { return x - floor[i]; });
      var roomSum = room.reduce(function (a, b) { return a + b; }, 0);
      var cut = Math.min(total - W, roomSum);
      w = w.map(function (x, i) { return roomSum ? x - cut * room[i] / roomSum : x; });
    }
    var used = w.reduce(function (a, b) { return a + b; }, 0);
    var extra = Math.max(0, (W - used) / (n - 1));
    var padL = w.map(function () { return 0; });
    for (var i = 0; i < n - 1; i++) {
      if (!alignRight[i]) { w[i] += extra; }
      else if (alignRight[i + 1]) { w[i + 1] += extra; }
      else { w[i + 1] += extra; padL[i + 1] += extra; }
    }
    var sum = w.reduce(function (a, b) { return a + b; }, 0);
    Array.prototype.forEach.call(cols, function (c, i) { c.style.width = (w[i] / sum * 100) + "%"; });
    if (extra > 0) {
      heads.forEach(function (th, i) { if (padL[i]) th.style.paddingLeft = (parseFloat(getComputedStyle(th).paddingLeft) + padL[i]) + "px"; });
      cells.forEach(function (r) { r.forEach(function (td, i) {
        if (padL[i]) td.style.paddingLeft = (parseFloat(getComputedStyle(td).paddingLeft) + padL[i]) + "px";
      }); });
    }
    table.classList.add("sf-balanced");
  }

  function run() {
    document.querySelectorAll(".sf-app .table.sf-fixed").forEach(balance);
    document.querySelectorAll(".sf-app .table").forEach(arrange);
  }

  var timer;
  function later() { clearTimeout(timer); timer = setTimeout(run, 60); }
  window.addEventListener("load", run);
  window.addEventListener("resize", later);
  document.addEventListener("htmx:afterSwap", later);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(run);
  run();
})();
