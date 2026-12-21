/* To Buy lists: an editable preview, item search, paper sizes, Print and Save as Image.
   Everything is drawn in the browser from this page's own data, so no outside service is used.
   What the owner types is kept in this browser (so a reload does not lose it) until "Start Over". */
(function () {
  "use strict";
  var dataEl = document.getElementById("tb-data");
  if (!dataEl) return;
  var D = JSON.parse(dataEl.textContent);
  var $ = function (id) { return document.getElementById(id); };
  var sheet = $("doc"), statusEl = $("tb-status"), msg = $("tb-msg");
  var sizeSel = $("tb-size"), orientSel = $("tb-orient"), pageStyle = $("tb-page");
  var printBtn = $("tb-print"), imageBtn = $("tb-image");
  var search = $("tb-search"), suggest = $("tb-suggest");
  var KEY = "sf-tobuy-" + D.kind, PAPER_KEY = "sf-tobuy-paper";
  var help = statusEl.innerHTML;

  // ------------------------------------------------------------ saved typing
  var saved = { amounts: {}, removed: [], added: [] };
  try { var raw = JSON.parse(localStorage.getItem(KEY) || "null"); if (raw && raw.amounts) saved = raw; } catch (e) { /* no storage: fine */ }
  function persist() { try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) { /* ignore */ } }

  function say(text, kind) {
    statusEl.className = "pd-help" + (kind ? " is-" + kind : "");
    statusEl.textContent = text;
  }
  function note(text, kind) { msg.className = "tb-msg" + (kind ? " is-" + kind : ""); msg.textContent = text; }

  // ------------------------------------------------------------ rows
  function rowsIn(section) { return Array.prototype.slice.call(section.querySelectorAll("tbody tr")); }
  function section(key) { return sheet.querySelector('[data-section="' + key + '"]'); }
  function allRows() { return Array.prototype.slice.call(sheet.querySelectorAll("tbody tr")); }
  function idOf(tr) { return tr.getAttribute("data-id"); }

  function combined(tr) {
    var a = tr.querySelector(".tb-amt").value.trim(), u = tr.querySelector(".tb-unit").value.trim();
    return (a + " " + u).trim();
  }
  function sync(tr) { tr.querySelector(".tb-final").textContent = combined(tr); }

  function recount() {
    var total = 0;
    Array.prototype.forEach.call(sheet.querySelectorAll(".tb-section"), function (sec) {
      var n = rowsIn(sec).length;
      sec.querySelector(".tb-n").textContent = n;
      if (sec.getAttribute("data-section") === "added") sec.hidden = n === 0;
      else sec.hidden = false;
      total += n;
    });
    $("tb-total").textContent = total;
    $("tb-empty").hidden = total > 0;
    printBtn.disabled = imageBtn.disabled = $("tb-check").disabled = total === 0;
    Array.prototype.forEach.call(sheet.querySelectorAll(".tb-section"), function (sec) {
      if (sec.getAttribute("data-section") !== "added" && rowsIn(sec).length === 0 && total > 0) sec.hidden = true;
    });
  }

  function makeRow(r) {
    var tr = document.createElement("tr");
    tr.setAttribute("data-id", r.id); tr.setAttribute("data-name", r.name); tr.setAttribute("data-size", r.size || "");
    var label = r.name + (r.size ? " (" + r.size + ")" : "");
    tr.innerHTML =
      '<td class="pd-center"><span class="pd-box" aria-hidden="true"></span></td>' +
      '<td class="tb-how"><span class="tb-edit"><input class="tb-amt" type="text" inputmode="decimal" maxlength="12" placeholder="Qty"><input class="tb-unit" type="text" list="tb-units" maxlength="30" placeholder="Unit"></span><span class="tb-final"></span></td>' +
      '<td><span class="pd-main"></span><span class="pd-sub"></span></td>' +
      '<td class="tb-x"><button type="button" class="tb-remove">Take Off</button></td>';
    tr.querySelector(".tb-amt").setAttribute("aria-label", "How many of " + label);
    tr.querySelector(".tb-unit").setAttribute("aria-label", "Unit for " + label);
    tr.querySelector(".tb-remove").setAttribute("aria-label", "Take " + r.name + " off this list");
    tr.querySelector(".pd-main").textContent = r.name;
    var sub = tr.querySelector(".pd-sub");
    if (r.size) sub.textContent = r.size; else sub.remove();
    return tr;
  }

  function addRow(r, quiet) {
    var existing = allRows().filter(function (t) { return idOf(t) === String(r.id); })[0];
    if (existing) {
      if (!quiet) { note("“" + r.name + "” is already on this list.", "bad"); existing.querySelector(".tb-amt").focus(); }
      return;
    }
    var tr = makeRow(r);
    section("added").querySelector("tbody").appendChild(tr);
    recount();
    if (!quiet) {
      saved.added = saved.added.filter(function (x) { return String(x.id) !== String(r.id); });
      saved.added.push({ id: r.id, name: r.name, size: r.size || "" });
      saved.removed = saved.removed.filter(function (x) { return String(x) !== String(r.id); });
      persist();
      note("Added “" + r.name + "”. Now type how many.", "ok");
      tr.querySelector(".tb-amt").focus();
    }
  }

  sheet.addEventListener("input", function (e) {
    var tr = e.target.closest("tr");
    if (!tr || !e.target.matches(".tb-amt, .tb-unit")) return;
    sync(tr);
    saved.amounts[idOf(tr)] = { a: tr.querySelector(".tb-amt").value, u: tr.querySelector(".tb-unit").value };
    persist();
  });
  sheet.addEventListener("click", function (e) {
    var btn = e.target.closest(".tb-remove");
    if (!btn) return;
    var tr = btn.closest("tr"), id = idOf(tr), name = tr.getAttribute("data-name");
    tr.remove();
    saved.added = saved.added.filter(function (x) { return String(x.id) !== id; });
    if (saved.removed.indexOf(id) < 0) saved.removed.push(id);
    delete saved.amounts[id];
    persist(); recount();
    note("Took “" + name + "” off this list. Your stock was not changed.", "ok");
    search.focus();
  });

  // restore what was typed before
  saved.removed.forEach(function (id) {
    allRows().forEach(function (tr) { if (idOf(tr) === String(id) && !tr.closest('[data-section="added"]')) tr.remove(); });
  });
  saved.added.forEach(function (r) { addRow(r, true); });
  allRows().forEach(function (tr) {
    var s = saved.amounts[idOf(tr)];
    if (s) { tr.querySelector(".tb-amt").value = s.a || ""; tr.querySelector(".tb-unit").value = s.u || ""; }
    sync(tr);
  });
  recount();

  $("tb-reset").addEventListener("click", function () {
    window.sfConfirm("Clear everything you typed here, and bring back anything you took off this list?",
      { title: "Start Over?", ok: "Start Over", danger: true }).then(function (yes) {
      if (!yes) return;
      try { localStorage.removeItem(KEY); } catch (e) { /* ignore */ }
      window.location.reload();
    });
  });

  // ------------------------------------------------------------ paper size
  var paper = { key: "letter", orient: "portrait" };
  try { var p = JSON.parse(localStorage.getItem(PAPER_KEY) || "null"); if (p) paper = p; } catch (e) { /* ignore */ }
  function dims() {
    var info = D.papers.filter(function (x) { return x.key === paper.key; })[0] || D.papers[0];
    var w = info.w, h = info.h;
    if (paper.orient === "landscape") { var t = w; w = h; h = t; }
    return { w: w, h: h, label: info.label, key: info.key };
  }
  function applyPaper() {
    var d = dims();
    sizeSel.value = d.key; orientSel.value = paper.orient;
    // the preview is a scaled picture of the real sheet (860 px = 8.5 in wide)
    var px = Math.max(440, Math.min(900, Math.round(720 * d.w / 215.9)));
    sheet.style.width = "min(100%, " + px + "px)";
    sheet.style.aspectRatio = d.w + " / " + d.h;
    pageStyle.textContent = "@page { size: " + d.w + "mm " + d.h + "mm; margin: 12mm; }";
    var pt = Math.max(8.5, Math.min(10.5, 10 * Math.min(d.w, d.h * 0.77) / 215.9));
    document.documentElement.style.setProperty("--tb-print-pt", pt.toFixed(1) + "pt");
    try { localStorage.setItem(PAPER_KEY, JSON.stringify(paper)); } catch (e) { /* ignore */ }
  }
  sizeSel.addEventListener("change", function () { paper.key = sizeSel.value; applyPaper(); });
  orientSel.addEventListener("change", function () { paper.orient = orientSel.value; applyPaper(); });
  applyPaper();

  printBtn.addEventListener("click", function () {
    allRows().forEach(sync);
    say("Opening the print window. Your paper is set to " + dims().label + ". Choose your printer, then press Print.", "ok");
    window.print();
  });

  // ------------------------------------------------------------ adding items (with suggestions)
  var timer = null, current = [], active = -1, lastQuery = "";
  function csrf() { var el = document.querySelector("#tb-csrf input[name=csrfmiddlewaretoken]"); return el ? el.value : ""; }
  function closeList() { suggest.hidden = true; search.setAttribute("aria-expanded", "false"); active = -1; search.removeAttribute("aria-activedescendant"); }
  function mark(n) {
    var items = suggest.querySelectorAll("li[data-i]");
    Array.prototype.forEach.call(items, function (li, i) { li.setAttribute("aria-selected", i === n ? "true" : "false"); });
    active = n;
    if (items[n]) { search.setAttribute("aria-activedescendant", items[n].id); items[n].scrollIntoView({ block: "nearest" }); }
  }
  function render(results, q, exact) {
    suggest.innerHTML = ""; current = [];
    results.forEach(function (r) {
      var li = document.createElement("li");
      li.setAttribute("role", "option"); li.id = "tb-opt-" + current.length; li.setAttribute("data-i", current.length);
      var left = document.createElement("span");
      var nm = document.createElement("span"); nm.className = "tb-s-name"; nm.textContent = r.name; left.appendChild(nm);
      if (r.size) { var sz = document.createElement("span"); sz.className = "tb-s-size"; sz.textContent = " · " + r.size; left.appendChild(sz); }
      var lv = document.createElement("span"); lv.className = "tb-s-level" + (r.level === "out" ? " is-out" : ""); lv.textContent = r.level_label || "";
      li.appendChild(left); li.appendChild(lv);
      current.push({ kind: "item", row: r });
      suggest.appendChild(li);
    });
    if (!results.length) {
      var none = document.createElement("li"); none.className = "tb-s-none"; none.setAttribute("role", "presentation");
      none.textContent = "No product like “" + q + "” was found."; suggest.appendChild(none);
    }
    if (!exact) {
      var nw = document.createElement("li"); nw.className = "tb-s-new"; nw.setAttribute("role", "option");
      nw.id = "tb-opt-" + current.length; nw.setAttribute("data-i", current.length);
      nw.textContent = "+ Add “" + q + "” as a New Product";
      current.push({ kind: "new", name: q });
      suggest.appendChild(nw);
    }
    suggest.hidden = false; search.setAttribute("aria-expanded", "true"); active = -1;
  }
  function lookup() {
    var q = search.value.replace(/\s+/g, " ").trim();
    lastQuery = q;
    if (!q) { closeList(); return; }
    fetch(D.search_url + "?q=" + encodeURIComponent(q), { credentials: "same-origin", headers: { "Accept": "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error("bad"); return r.json(); })
      .then(function (j) { if (q === lastQuery) render(j.results || [], q, !!j.exact); })
      .catch(function () { note("Could not look up your products. Please check your internet connection.", "bad"); });
  }
  function choose(entry) {
    if (!entry) return;
    closeList();
    if (entry.kind === "item") { addRow(entry.row); search.value = ""; return; }
    note("Adding “" + entry.name + "” as a new product…");
    var body = new FormData(); body.set("name", entry.name); body.set("csrfmiddlewaretoken", csrf());
    fetch(D.new_url, { method: "POST", body: body, credentials: "same-origin", headers: { "Accept": "application/json", "X-Requested-With": "fetch" } })
      .then(function (r) { return r.json().then(function (j) { return { status: r.status, j: j }; }); })
      .then(function (x) {
        if (x.j.ok) { addRow(x.j.row, true); persistAdded(x.j.row); search.value = ""; note(x.j.message, "ok"); focusRow(x.j.row.id); }
        else {
          note(x.j.message || "Sorry, that could not be added.", "bad");
          if (x.j.results && x.j.results.length) render(x.j.results, entry.name, true);
        }
      })
      .catch(function () { note("Sorry, that could not be added. Please check your internet connection and try again.", "bad"); });
  }
  function persistAdded(r) {
    saved.added = saved.added.filter(function (x) { return String(x.id) !== String(r.id); });
    saved.added.push({ id: r.id, name: r.name, size: r.size || "" }); persist();
  }
  function focusRow(id) {
    var tr = allRows().filter(function (t) { return idOf(t) === String(id); })[0];
    if (tr) tr.querySelector(".tb-amt").focus();
  }

  search.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(lookup, 200); });
  search.addEventListener("focus", function () { if (search.value.trim() && suggest.hidden) lookup(); });
  search.addEventListener("keydown", function (e) {
    var n = current.length;
    if (e.key === "ArrowDown" && n) { e.preventDefault(); mark((active + 1) % n); }
    else if (e.key === "ArrowUp" && n) { e.preventDefault(); mark((active - 1 + n) % n); }
    else if (e.key === "Enter") {
      e.preventDefault();
      if (active >= 0) choose(current[active]);
      else if (n) choose(current[0].kind === "item" && current.length ? current[0] : current[n - 1]);
      else lookup();
    } else if (e.key === "Escape") closeList();
  });
  suggest.addEventListener("mousedown", function (e) {
    var li = e.target.closest("li[data-i]");
    if (li) { e.preventDefault(); choose(current[parseInt(li.getAttribute("data-i"), 10)]); }
  });
  document.addEventListener("click", function (e) { if (!e.target.closest(".tb-combo")) closeList(); });

  // ------------------------------------------------------------ Save as image (one picture per sheet of paper)
  var FONT = '"Lato", "Segoe UI", system-ui, -apple-system, Roboto, Arial, sans-serif';
  var SERIF = '"Cormorant Garamond", Georgia, "Times New Roman", serif';
  var INK = "#241a17", MUTED = "#6f6256", LINE = "#e4d5b8", NAVY = "#15203b", CREAM = "#f1e4c8", GOLD = "#c9a45c", MAROON = "#6b1f24";
  var DW = 800, PAD = 40, DPI = 150;
  var COLS = [{ x: 0, w: 0.10 }, { x: 0.10, w: 0.30 }, { x: 0.40, w: 0.60 }];

  function setFont(ctx, size, weight, serif) { ctx.font = (weight || 400) + " " + size + "px " + (serif ? SERIF : FONT); }
  function wrap(ctx, text, size, weight, maxW, serif) {
    setFont(ctx, size, weight, serif);
    var out = [], line = "";
    String(text).split(/\s+/).filter(Boolean).forEach(function (word) {
      while (ctx.measureText(word).width > maxW) {
        var cut = word.length;
        while (cut > 1 && ctx.measureText(word.slice(0, cut)).width > maxW) cut--;
        if (line) { out.push(line); line = ""; }
        out.push(word.slice(0, cut)); word = word.slice(cut);
      }
      var t = line ? line + " " + word : word;
      if (line && ctx.measureText(t).width > maxW) { out.push(line); line = word; } else line = t;
    });
    if (line) out.push(line);
    return out.length ? out : [""];
  }

  function gather() {
    var out = [];
    Array.prototype.forEach.call(sheet.querySelectorAll(".tb-section"), function (sec) {
      var rows = rowsIn(sec).map(function (tr) { return { name: tr.getAttribute("data-name"), size: tr.getAttribute("data-size"), amount: combined(tr) }; });
      if (rows.length) out.push({ heading: sec.querySelector(".tb-heading").textContent, rows: rows });
    });
    return out;
  }

  // Compact lettering (about the size of neat handwriting) so more fits on each sheet.
  var F = { name: 15, size: 12.5, amt: 15, line: 19, sline: 16, head: 20, hline: 26, minRow: 30 };

  function rowHeight(ctx, r, colW) {
    var n = wrap(ctx, r.name, F.name, 700, colW[2].w - 14).length, s = r.size ? wrap(ctx, r.size, F.size, 400, colW[2].w - 14).length : 0;
    var a = r.amount ? wrap(ctx, r.amount, F.amt, 700, colW[1].w - 16).length : 1;
    return Math.max(F.minRow, 8 + Math.max(n * F.line + s * F.sline + 2, a * F.line + 4));
  }

  // Cut the content into pages that exactly fit the paper's shape, then draw each page.
  function buildPages(ctx, sections, W, H) {
    var cw = W - PAD * 2, pages = [], page = null, y = 0, first = true;
    var colW = COLS.map(function (c) { return { x: PAD + c.x * cw, w: c.w * cw }; });
    var foot = 34;

    function header(pg) {
      if (first) {
        var storeL = wrap(ctx, D.store, 13, 700, cw), titleL = wrap(ctx, D.title, 28, 700, cw, true), subL = wrap(ctx, D.subtitle, 14, 400, cw);
        var h = 14 + storeL.length * 18 + titleL.length * 32 + subL.length * 20 + 12;
        pg.ops.push({ t: "band", h: h, store: storeL, title: titleL, sub: subL, date: D.date });
        y = h + 4 + 10;
        first = false;
      } else {
        var tl = wrap(ctx, D.title, 18, 700, cw, true);
        var h2 = 8 + tl.length * 24 + 8;
        pg.ops.push({ t: "band", h: h2, title: tl, store: [], sub: [], small: true });
        y = h2 + 4 + 8;
      }
    }
    function newPage() { page = { ops: [] }; pages.push(page); header(page); }
    function colHead() {
      if (y + 26 > H - foot) newPage();
      page.ops.push({ t: "colhead", y: y }); y += 26;
    }
    newPage();
    sections.forEach(function (sec) {
      var hl = wrap(ctx, sec.heading + " (" + sec.rows.length + ")", F.head, 700, cw, true);
      function sectionHead(cont) {
        var lines = cont ? wrap(ctx, sec.heading + " (continued)", F.head, 700, cw, true) : hl;
        page.ops.push({ t: "heading", y: y, lines: lines }); y += lines.length * F.hline + 4;
        colHead();
      }
      var firstH = sec.rows.length ? rowHeight(ctx, sec.rows[0], colW) : 0;
      if (y + hl.length * F.hline + 4 + 26 + firstH > H - foot) newPage();
      sectionHead(false);
      sec.rows.forEach(function (r) {
        var rh = rowHeight(ctx, r, colW);
        if (y + rh > H - foot) { newPage(); sectionHead(true); }
        page.ops.push({ t: "row", y: y, h: rh, r: r, nameL: wrap(ctx, r.name, F.name, 700, colW[2].w - 14), sizeL: r.size ? wrap(ctx, r.size, F.size, 400, colW[2].w - 14) : [], amtL: r.amount ? wrap(ctx, r.amount, F.amt, 700, colW[1].w - 16) : [] });
        y += rh;
      });
      y += 10;
    });
    return pages;
  }

  function drawPage(ctx, pg, n, total, W, H) {
    var cw = W - PAD * 2;
    var colW = COLS.map(function (c) { return { x: PAD + c.x * cw, w: c.w * cw }; });
    ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, W, H);
    function txt(s, x, base, size, weight, color, align, serif) {
      setFont(ctx, size, weight, serif); ctx.fillStyle = color; ctx.textAlign = align || "left"; ctx.textBaseline = "alphabetic"; ctx.fillText(s, x, base);
    }
    pg.ops.forEach(function (op) {
      if (op.t === "band") {
        ctx.fillStyle = NAVY; ctx.fillRect(0, 0, W, op.h); ctx.fillStyle = GOLD; ctx.fillRect(0, op.h, W, 4);
        var y = op.small ? 8 : 14;
        op.store.forEach(function (l) { y += 18; txt(l.toUpperCase(), PAD, y - 5, 13, 700, GOLD); });
        op.title.forEach(function (l) { y += op.small ? 24 : 32; txt(l, PAD, y - (op.small ? 6 : 8), op.small ? 18 : 28, 700, CREAM, "left", true); });
        op.sub.forEach(function (l) { y += 20; txt(l, PAD, y - 5, 14, 400, CREAM); });
        if (op.date) txt(op.date, W - PAD, op.h - 10, 13, 700, GOLD, "right");
      } else if (op.t === "heading") {
        var yy = op.y;
        op.lines.forEach(function (l) { yy += F.hline; txt(l, PAD, yy - 6, F.head, 700, NAVY, "left", true); });
      } else if (op.t === "colhead") {
        txt("BOUGHT", colW[0].x + colW[0].w / 2, op.y + 17, 10.5, 700, NAVY, "center");
        txt("HOW MANY", colW[1].x + 8, op.y + 17, 10.5, 700, NAVY);
        txt("ITEM", colW[2].x + 8, op.y + 17, 10.5, 700, NAVY);
        ctx.fillStyle = GOLD; ctx.fillRect(PAD, op.y + 23, cw, 2);
      } else if (op.t === "row") {
        var by = op.y;
        ctx.strokeStyle = NAVY; ctx.lineWidth = 1.8; ctx.strokeRect(colW[0].x + colW[0].w / 2 - 8, by + (op.h - 16) / 2, 16, 16);
        if (!op.r.amount) { ctx.fillStyle = INK; ctx.fillRect(colW[1].x + 8, by + op.h - 9, colW[1].w - 24, 1.2); }
        var ay = by + 7;
        op.amtL.forEach(function (l) { ay += F.line; txt(l, colW[1].x + 8, ay - 4, F.amt, 700, MAROON); });
        var ty = by + 7;
        op.nameL.forEach(function (l) { ty += F.line; txt(l, colW[2].x + 8, ty - 4, F.name, 700, INK); });
        op.sizeL.forEach(function (l) { ty += F.sline; txt(l, colW[2].x + 8, ty - 3, F.size, 400, MUTED); });
        ctx.fillStyle = LINE; ctx.fillRect(PAD, by + op.h - 1, cw, 1);
      }
    });
    txt("Page " + n + " of " + total, W / 2, H - 12, 11, 400, MUTED, "center");
  }

  function makeImages() {
    // text size follows the paper's short side, so a wide (landscape) sheet gets the same lettering
    var d = dims(), W = Math.round(DW * Math.max(1, d.w / d.h)), H = Math.round(W * d.h / d.w), scale = (d.w / 25.4 * DPI) / W;
    var probe = document.createElement("canvas").getContext("2d");
    var pages = buildPages(probe, gather(), W, H);
    var blobs = [], i = 0;
    return new Promise(function (resolve, reject) {
      function next() {
        if (i >= pages.length) { resolve(blobs); return; }
        var c = document.createElement("canvas");
        c.width = Math.round(W * scale); c.height = Math.round(H * scale);
        var ctx = c.getContext("2d"); ctx.scale(scale, scale);
        drawPage(ctx, pages[i], i + 1, pages.length, W, H);
        c.toBlob(function (b) { if (!b) { reject(new Error("blob")); return; } blobs.push(b); i += 1; setTimeout(next, 0); }, "image/png");
      }
      next();
    });
  }
  function download(blob, name) {
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name + ".png";
    document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  }
  imageBtn.addEventListener("click", function () {
    allRows().forEach(sync);
    imageBtn.disabled = true; say("Making your picture. Please wait a moment.");
    var fonts = document.fonts && document.fonts.load ? Promise.all([document.fonts.load('700 38px "Cormorant Garamond"'), document.fonts.load('700 19px "Lato"'), document.fonts.load('400 15px "Lato"')]).catch(function () {}) : Promise.resolve();
    fonts.then(makeImages).then(function (blobs) {
      var now = new Date(), pad2 = function (n) { return (n < 10 ? "0" : "") + n; }, stamp = "" + now.getFullYear() + pad2(now.getMonth() + 1) + pad2(now.getDate()), d = dims();
      blobs.forEach(function (b, i) {
        setTimeout(function () { download(b, D.filename + "-" + stamp + "-" + d.key + (blobs.length > 1 ? "-page-" + (i + 1) : "")); }, i * 500);
      });
      say(blobs.length > 1 ? "Saved " + blobs.length + " pictures (one for each sheet of " + d.label + "). Look in your Downloads folder." : "Saved one picture sized for " + d.label + ". Look in your Downloads folder.", "ok");
    }).catch(function () {
      say("Sorry, the picture could not be made. Please use Print instead (you can choose “Save as PDF” as the printer).", "bad");
    }).then(function () { imageBtn.disabled = allRows().length === 0; });
  });
  // ------------------------------------------------------------ Generate Checklist (saved under Stocks > Checklist)
  var checkBtn = $("tb-check");
  checkBtn.addEventListener("click", function () {
    allRows().forEach(sync);
    var items = [];
    gather().forEach(function (sec) {
      sec.rows.forEach(function (r) { items.push({ section: sec.heading, name: r.name, size: r.size, amount: r.amount }); });
    });
    if (!items.length) { say("There is nothing on this list yet.", "bad"); return; }
    checkBtn.disabled = true; say("Making your checklist. Please wait a moment.");
    var token = document.querySelector("#tb-csrf input[name=csrfmiddlewaretoken]");
    fetch(D.checklist_url, { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "Accept": "application/json", "X-CSRFToken": token ? token.value : "" },
      body: JSON.stringify({ kind: D.kind, items: items }) })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (x) {
        if (!x.ok || !x.j.ok) throw new Error(x.j.message || "bad");
        say("Checklist saved as " + x.j.name + ". Opening it now.", "ok");
        window.location.href = x.j.url;
      })
      .catch(function (e) {
        checkBtn.disabled = false;
        say(e && e.message && e.message !== "bad" ? e.message : "Sorry, the checklist could not be saved. Please check your internet connection and try again.", "bad");
      });
  });
  statusEl.dataset.help = help;
})();
