/* Print and "Save as image" for the printable pages (order checklist, picking list, stock lists).
   The picture is drawn in the browser straight from the page's own data (a JSON block), so no
   outside service and no extra library is needed. Long lists are cut into several pictures. */
(function () {
  "use strict";
  var dataEl = document.getElementById("doc-data");
  var printBtn = document.getElementById("pd-print");
  var imageBtn = document.getElementById("pd-image");
  var statusEl = document.getElementById("pd-status");
  if (!dataEl || !printBtn || !imageBtn) return;
  var doc = JSON.parse(dataEl.textContent);
  window.__pdDoc = doc; // the edit script keeps this in step with the page so "Save as image" matches
  var helpHtml = statusEl.innerHTML;

  function say(text, kind) {
    statusEl.className = "pd-help" + (kind ? " is-" + kind : "");
    statusEl.textContent = text;
  }

  printBtn.addEventListener("click", function () {
    say("Opening the print window. Choose your printer, then press Print.", "ok");
    window.print();
  });

  // ------------------------------------------------------------ drawing
  var FONT = '"Segoe UI", system-ui, -apple-system, Roboto, Arial, sans-serif';
  var W = 900, PAD = 40, MAX_ROWS = 110;
  var INK = "#241a17", MUTED = "#6f6256", LINE = "#e4d5b8", OLIVE = "#15203b", CREAM = "#f1e4c8", GOLD = "#c9a45c", MAROON = "#6b1f24";
  var SERIF = '"Cormorant Garamond", Georgia, "Times New Roman", serif';

  function setFont(ctx, size, weight, serif) { ctx.font = (weight || 400) + " " + size + "px " + (serif ? SERIF : FONT); }

  // Break text into lines that fit maxW (long words are cut so nothing runs off the page).
  function wrap(ctx, text, size, weight, maxW, serif) {
    setFont(ctx, size, weight, serif);
    var out = [], line = "";
    String(text).split(/\s+/).filter(Boolean).forEach(function (word) {
      while (ctx.measureText(word).width > maxW) {
        var cut = word.length;
        while (cut > 1 && ctx.measureText(word.slice(0, cut)).width > maxW) cut--;
        if (line) { out.push(line); line = ""; }
        out.push(word.slice(0, cut));
        word = word.slice(cut);
      }
      var tryLine = line ? line + " " + word : word;
      if (line && ctx.measureText(tryLine).width > maxW) { out.push(line); line = word; } else { line = tryLine; }
    });
    if (line) out.push(line);
    return out.length ? out : [""];
  }

  function draw(ctx, d, dry) {
    var cw = W - PAD * 2, y = 0;
    function txt(s, x, base, size, weight, color, align, serif) {
      if (dry) return;
      setFont(ctx, size, weight, serif); ctx.fillStyle = color; ctx.textAlign = align || "left"; ctx.textBaseline = "alphabetic";
      ctx.fillText(s, x, base);
    }
    function hline(y0, w, color, x0, x1) {
      if (dry) return;
      ctx.fillStyle = color; ctx.fillRect(x0 === undefined ? PAD : x0, y0, (x1 === undefined ? W - PAD : x1) - (x0 === undefined ? PAD : x0), w);
    }

    // header band
    var storeL = wrap(ctx, d.store, 22, 700, cw), titleL = wrap(ctx, d.title, 48, 700, cw, true), subL = wrap(ctx, d.subtitle, 24, 600, cw);
    var bandH = 28 + storeL.length * 30 + titleL.length * 52 + subL.length * 34 + 22;
    if (!dry) { ctx.fillStyle = OLIVE; ctx.fillRect(0, 0, W, bandH); ctx.fillStyle = GOLD; ctx.fillRect(0, bandH, W, 4); }
    y = 28;
    storeL.forEach(function (l) { y += 30; txt(l.toUpperCase(), PAD, y - 7, 20, 700, GOLD); });
    titleL.forEach(function (l) { y += 52; txt(l, PAD, y - 12, 48, 700, CREAM, "left", true); });
    subL.forEach(function (l) { y += 34; txt(l, PAD, y - 9, 24, 600, CREAM); });
    y = bandH + 4 + 24;

    // facts (two columns)
    var colW = (cw - 30) / 2;
    for (var i = 0; i < d.meta.length; i += 2) {
      var pair = [d.meta[i], d.meta[i + 1]].filter(Boolean), lines = pair.map(function (m) { return wrap(ctx, m[1], 20, 600, colW); });
      var h = 22 + Math.max.apply(null, lines.map(function (l) { return l.length; })) * 27 + 8;
      pair.forEach(function (m, k) {
        var x = PAD + k * (colW + 30);
        txt(m[0].toUpperCase(), x, y + 15, 13, 700, MAROON);
        lines[k].forEach(function (l, n) { txt(l, x, y + 22 + (n + 1) * 27 - 6, 20, 600, INK); });
      });
      y += h;
    }
    hline(y + 2, 2, GOLD); y += 24;

    // tables
    d.sections.forEach(function (sec) {
      var headL = wrap(ctx, sec.heading, 30, 700, cw, true);
      headL.forEach(function (l) { y += 36; txt(l, PAD, y - 8, 30, 700, OLIVE, "left", true); });
      y += 8;
      var xs = [], x = PAD;
      sec.columns.forEach(function (c) { xs.push(x); x += c.width * cw; });
      function cellX(c, i) {
        var left = xs[i] + 8, right = xs[i] + c.width * cw - 8;
        return c.align === "right" ? [right, "right"] : c.align === "center" ? [(left + right) / 2, "center"] : [left, "left"];
      }
      sec.columns.forEach(function (c, i) {
        var p = cellX(c, i); txt(c.label.toUpperCase(), p[0], y + 24, 14, 700, OLIVE, p[1]);
      });
      y += 36; hline(y, 2, GOLD); y += 2;
      if (!sec.rows.length) { y += 36; txt("Nothing to show here.", PAD + 8, y - 10, 19, 400, MUTED); y += 8; }
      sec.rows.forEach(function (row) {
        var cellLines = row.map(function (text, i) {
          var c = sec.columns[i];
          if (c.box) return null;
          var parts = String(text).split("\n"), inner = c.width * cw - 16;
          return { main: parts[0] ? wrap(ctx, parts[0], 20, 600, inner) : [], sub: parts.slice(1).join(" ") ? wrap(ctx, parts.slice(1).join(" "), 17, 400, inner) : [] };
        });
        var rh = 46;
        cellLines.forEach(function (cl) { if (cl) rh = Math.max(rh, 14 + cl.main.length * 26 + cl.sub.length * 23 + 8); });
        cellLines.forEach(function (cl, i) {
          var c = sec.columns[i], p = cellX(c, i);
          if (!cl) {
            if (!dry) { ctx.strokeStyle = OLIVE; ctx.lineWidth = 2.5; ctx.strokeRect(xs[i] + (c.width * cw) / 2 - 14, y + (rh - 28) / 2, 28, 28); }
            return;
          }
          var ty = y + 12;
          cl.main.forEach(function (l) { ty += 26; txt(l, p[0], ty - 6, 20, 600, INK, p[1]); });
          cl.sub.forEach(function (l) { ty += 23; txt(l, p[0], ty - 6, 17, 400, MUTED, p[1]); });
        });
        y += rh; hline(y, 1, LINE); y += 1;
      });
      y += 22;
    });

    // totals
    if (d.totals && d.totals.length) {
      var tx0 = W - PAD - 420;
      d.totals.forEach(function (t, k) {
        var last = k === d.totals.length - 1, size = last ? 26 : 20, weight = last ? 800 : 600;
        if (last) { hline(y, 2, GOLD, tx0); y += 2; }
        y += last ? 42 : 36;
        txt(t[0], tx0 + 8, y - 11, size, weight, INK);
        txt(t[1], W - PAD - 8, y - 11, size, weight, INK, "right");
        if (!last) hline(y, 1, LINE, tx0);
      });
      y += 20;
    }
    if (d.note) {
      wrap(ctx, d.note, 17, 400, cw).forEach(function (l) { y += 24; txt(l, PAD, y - 6, 17, 400, MUTED); });
      y += 8;
    }
    return y + 28;
  }

  // Cut very long lists into parts so each picture stays a sensible size.
  function parts(d) {
    var total = d.sections.reduce(function (n, s) { return n + s.rows.length; }, 0);
    if (total <= MAX_ROWS) return [d];
    var out = [], cur = null, used = 0;
    function fresh() { cur = Object.assign({}, d, { sections: [] }); out.push(cur); used = 0; }
    fresh();
    d.sections.forEach(function (s) {
      var i = 0, first = true;
      while (i < s.rows.length || (first && !s.rows.length)) {
        if (used >= MAX_ROWS) fresh();
        var take = s.rows.slice(i, i + (MAX_ROWS - used));
        cur.sections.push(Object.assign({}, s, { heading: first ? s.heading : s.heading.replace(/ \(\d+\)$/, "") + " (continued)", rows: take }));
        used += take.length; i += take.length; first = false;
        if (!s.rows.length) break;
      }
    });
    out.forEach(function (p, n) { p.subtitle = d.subtitle + " (part " + (n + 1) + " of " + out.length + ")"; p.filename = d.filename + "-part-" + (n + 1); });
    return out;
  }

  function toBlob(d, cb) {
    var probe = document.createElement("canvas").getContext("2d");
    var height = Math.ceil(draw(probe, d, true));
    var scale = Math.min(2, 15000 / height);
    var canvas = document.createElement("canvas");
    canvas.width = Math.round(W * scale); canvas.height = Math.round(height * scale);
    var ctx = canvas.getContext("2d");
    ctx.scale(scale, scale);
    ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, W, height);
    draw(ctx, d, false);
    canvas.toBlob(cb, "image/png");
  }

  function download(blob, name) {
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name + ".png";
    document.body.appendChild(a); a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  }

  imageBtn.addEventListener("click", function () {
    var list = parts(doc), done = 0;
    imageBtn.disabled = true;
    say("Making your picture. Please wait a moment.");
    function next() {
      if (done >= list.length) {
        imageBtn.disabled = false;
        say(list.length > 1 ? "Saved " + list.length + " pictures. Look in your Downloads folder." : "Saved. Look for “" + doc.filename + ".png” in your Downloads folder.", "ok");
        return;
      }
      var part = list[done];
      try {
        toBlob(part, function (blob) {
          if (!blob) { fail(); return; }
          download(blob, part.filename);
          done += 1;
          setTimeout(next, 500);
        });
      } catch (e) { fail(); }
    }
    function fail() {
      imageBtn.disabled = false;
      say("Sorry, the picture could not be made. Please use Print instead (you can choose “Save as PDF” as the printer).", "bad");
    }
    next();
  });
  statusEl.dataset.help = helpHtml;
})();
