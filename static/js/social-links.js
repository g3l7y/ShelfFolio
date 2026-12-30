/* Social links editor. The "social_urls" textarea stays in the page (hidden), one link per line, so the
   form saves as before. Each saved link shows as a chip: the service's icon, the username, and an x to remove it.
   Paste or type the next link in the box underneath and press Add (or Enter). */
(function () {
  var MAX = 12;
  var P = [ // key, label, icon, hosts, show @ before the name
    ["facebook", "Facebook", "facebook", ["facebook.com", "fb.com", "fb.me"], 0],
    ["messenger", "Messenger", "messenger", ["m.me", "messenger.com"], 0],
    ["instagram", "Instagram", "instagram", ["instagram.com", "instagr.am"], 1],
    ["x", "X", "twitter-x", ["x.com", "twitter.com"], 1],
    ["tiktok", "TikTok", "tiktok", ["tiktok.com"], 1],
    ["youtube", "YouTube", "youtube", ["youtube.com", "youtu.be"], 1],
    ["threads", "Threads", "threads", ["threads.net", "threads.com"], 1],
    ["telegram", "Telegram", "telegram", ["t.me", "telegram.me"], 1],
    ["whatsapp", "WhatsApp", "whatsapp", ["wa.me", "whatsapp.com"], 0],
    ["viber", "Viber", "chat-dots-fill", ["viber.com"], 0],
    ["linkedin", "LinkedIn", "linkedin", ["linkedin.com"], 0],
    ["pinterest", "Pinterest", "pinterest", ["pinterest.com", "pin.it"], 0],
    ["snapchat", "Snapchat", "snapchat", ["snapchat.com"], 0],
    ["reddit", "Reddit", "reddit", ["reddit.com"], 0],
    ["twitch", "Twitch", "twitch", ["twitch.tv"], 0],
    ["discord", "Discord", "discord", ["discord.com", "discord.gg"], 0],
    ["github", "GitHub", "github", ["github.com"], 0],
    ["spotify", "Spotify", "spotify", ["spotify.com"], 0],
    ["shopee", "Shopee", "bag-fill", ["shopee.ph", "shopee.com"], 0],
    ["lazada", "Lazada", "bag-fill", ["lazada.com.ph", "lazada.com"], 0]
  ];
  var SKIP = ["share", "profile.php", "people", "pages", "p", "in", "user", "users", "channel", "c", "u", "pg", "groups"];

  function host(h) {
    h = h.toLowerCase();
    var s = h.replace(/^(www|m|web|mbasic|mobile|l|lm)\./, "");
    return s.indexOf(".") > -1 ? s : h;
  }
  function info(url) {
    var u; try { u = new URL(url); } catch (e) { return { key: "website", label: "Website", icon: "globe2", name: url, sub: "" }; }
    var h = host(u.hostname), p = null, i, j;
    for (i = 0; i < P.length && !p; i++)
      for (j = 0; j < P[i][3].length; j++)
        if (h === P[i][3][j] || h.slice(-P[i][3][j].length - 1) === "." + P[i][3][j]) { p = P[i]; break; }
    var seg = u.pathname.split("/").filter(Boolean);
    if (!p) return { key: "website", label: h, icon: "globe2", name: h, sub: "Website" };
    var name = "";
    if (p[0] === "facebook" && seg[0] === "profile.php") name = "";
    else if (seg.length && (SKIP.indexOf(seg[0]) < 0 || (["in", "user", "channel", "c", "u"].indexOf(seg[0]) > -1 && seg[1]))) {
      name = (["in", "user", "channel", "c", "u"].indexOf(seg[0]) > -1) ? seg[1] : seg[0];
    } else if (p[0] === "messenger" || p[0] === "telegram" || p[0] === "whatsapp") name = seg[0] || "";
    if (p[0] === "messenger" && u.hostname.replace(/^www\./, "") === "m.me" && seg[0]) name = seg[0];
    name = decodeURIComponent(name || "").replace(/^@/, "");
    if (!name) return { key: p[0], label: p[1], icon: p[2], name: p[0] === "facebook" ? "Facebook profile" : p[1], sub: p[1] };
    return { key: p[0], label: p[1], icon: p[2], name: (p[4] ? "@" : "") + name, sub: p[1] };
  }
  function normalise(raw) {
    var v = (raw || "").trim().replace(/^[<"']+|[>"']+$/g, "");
    if (!v) return "";
    if (/\s/.test(v)) throw "That has a space in it. Paste just one link.";
    if (v.charAt(0) === "@") throw "That is only a name. Paste the whole link, for example instagram.com/yourname.";
    if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(v)) {
      if (!/^[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?(\/|$|\?)/i.test(v)) throw "That is not a link. Paste the whole address, for example facebook.com/yourname.";
      v = "https://" + v;
    }
    var u; try { u = new URL(v); } catch (e) { throw "That is not a valid link."; }
    if (!/^https?:$/.test(u.protocol) || u.hostname.indexOf(".") < 0) throw "That is not a web link.";
    return u.href.replace(/\/$/, "");
  }

  function build(area) {
    if (area.dataset.slReady) return;
    area.dataset.slReady = "1";
    var links = area.value.split(/[\n,;]+/).map(function (s) { return s.trim(); }).filter(Boolean);
    var chips = document.createElement("div"); chips.className = "sl-chips";
    var wrap = document.createElement("div"); wrap.className = "sl-new";
    var inp = document.createElement("input");
    inp.type = "text"; inp.className = "form-control"; inp.inputMode = "url";
    inp.placeholder = "Paste a link, e.g. https://www.instagram.com/your.name";
    inp.setAttribute("aria-label", "Paste a social media link");
    inp.setAttribute("autocomplete", "off"); inp.setAttribute("spellcheck", "false");
    var add = document.createElement("button");
    add.type = "button"; add.className = "btn btn-primary"; add.textContent = "Add";
    var err = document.createElement("p"); err.className = "sl-err"; err.hidden = true;
    wrap.appendChild(inp); wrap.appendChild(add);

    function render() {
      area.value = links.join("\n");
      chips.textContent = "";
      links.forEach(function (url, idx) {
        var d = info(url), c = document.createElement("div"); c.className = "sl-chip";
        var ic = document.createElement("span"); ic.className = "sl-ic sl-ic-" + d.key; ic.innerHTML = '<i class="bi bi-' + d.icon + '"></i>';
        var nm = document.createElement("span"); nm.className = "sl-name";
        nm.textContent = d.name; c.title = d.sub ? d.sub + ": " + url : url;
        var x = document.createElement("button"); x.type = "button"; x.className = "sl-x";
        x.setAttribute("aria-label", "Remove " + d.name); x.innerHTML = '<i class="bi bi-x-lg"></i>';
        x.addEventListener("click", function () { links.splice(idx, 1); render(); });
        c.appendChild(ic); c.appendChild(nm); c.appendChild(x); chips.appendChild(c);
      });
      chips.hidden = !links.length;
      wrap.hidden = links.length >= MAX;
    }
    function take() { // add what is typed; returns false when it was not a usable link
      err.hidden = true;
      var v;
      try { v = normalise(inp.value); } catch (m) { err.textContent = m; err.hidden = false; return false; }
      if (v && links.indexOf(v) < 0) links.push(v);
      inp.value = ""; render(); return true;
    }
    add.addEventListener("click", function () { take(); inp.focus(); });
    inp.addEventListener("keydown", function (e) { if (e.key === "Enter") { e.preventDefault(); take(); } });
    inp.addEventListener("paste", function () { setTimeout(function () { if (inp.value.trim()) take(); }, 0); });
    if (area.form) area.form.addEventListener("submit", function (e) {
      if (inp.value.trim() && !take()) e.preventDefault();
    });
    area.hidden = true;
    area.insertAdjacentElement("afterend", chips);
    chips.insertAdjacentElement("afterend", wrap);
    wrap.insertAdjacentElement("afterend", err);
    render();
  }
  function init() { document.querySelectorAll("textarea[name=social_urls]").forEach(build); }
  document.addEventListener("DOMContentLoaded", init);
  document.addEventListener("shown.bs.modal", init);
})();
