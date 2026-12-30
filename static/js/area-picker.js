/* Owner preferences: pick the home town and any more free-delivery places with
   Province -> City dropdowns (province first). The result is written, one "City, Province"
   per line, into the hidden #id_local_areas box that the form saves. The lists come from this
   site (/psgc/...), never from an outside service. */
(function () {
  "use strict";
  var root = document.getElementById("area-picker");
  if (!root) return;
  var store = document.getElementById(root.getAttribute("data-store"));
  var rowsBox = document.getElementById("area-rows"), homeBox = document.getElementById("area-home");
  var provincesUrl = root.getAttribute("data-provinces-url"), citiesUrl = root.getAttribute("data-cities-url");
  var provinceList = [], cityCache = {};

  function norm(t) {
    return (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
      .replace(/\bcity of\b|\bcity\b|\bmunicipality of\b/g, " ").replace(/[^a-z0-9]+/g, " ").trim();
  }
  function opts(sel, names, prompt, chosen) {
    sel.innerHTML = "";
    var o = document.createElement("option"); o.value = ""; o.textContent = prompt; sel.appendChild(o);
    names.forEach(function (n) {
      var x = document.createElement("option"); x.value = n; x.textContent = n; sel.appendChild(x);
    });
    if (chosen) {
      var hit = names.filter(function (n) { return n === chosen; })[0] ||
                names.filter(function (n) { return norm(n) === norm(chosen); })[0];
      if (hit) sel.value = hit;
    }
  }
  function getCities(province) {
    if (cityCache[province]) return Promise.resolve(cityCache[province]);
    return fetch(citiesUrl + "?province=" + encodeURIComponent(province), { headers: { Accept: "application/json" } })
      .then(function (r) { return r.json(); }).then(function (d) { return (cityCache[province] = d.cities || []); });
  }

  function save() {
    var lines = [];
    root.querySelectorAll(".area-row").forEach(function (row) {
      var p = row.querySelector(".area-prov").value, c = row.querySelector(".area-city").value;
      if (p && c) {
        var line = c + ", " + p;
        if (lines.indexOf(line) < 0) lines.push(line);
      }
    });
    store.value = lines.join("\n");
    var note = document.getElementById("area-summary");
    if (note) note.textContent = lines.length ? "Free-delivery places: " + lines.join("; ") + "." : "No place chosen yet.";
  }

  function makeRow(label, place, removable) {
    var row = document.createElement("div"); row.className = "area-row";
    row.innerHTML = '<div class="area-lbl"></div>' +
      '<select class="form-select form-select-sm area-prov" aria-label="Province"></select>' +
      '<select class="form-select form-select-sm area-city" aria-label="City or municipality" disabled></select>' +
      (removable ? '<button type="button" class="btn btn-sm btn-secondary area-del" aria-label="Remove this place">Remove</button>' : "");
    row.querySelector(".area-lbl").textContent = label;
    var prov = row.querySelector(".area-prov"), city = row.querySelector(".area-city");
    opts(prov, provinceList, "Province first", place && place.province);
    opts(city, [], "Then city or municipality");
    function loadCities(chosen) {
      if (!prov.value) { opts(city, [], "Then city or municipality"); city.disabled = true; save(); return; }
      city.disabled = true; opts(city, [], "Loading\u2026");
      getCities(prov.value).then(function (list) {
        opts(city, list, "Choose city or municipality", chosen); city.disabled = false; save();
      });
    }
    prov.addEventListener("change", function () { loadCities(""); });
    city.addEventListener("change", save);
    var del = row.querySelector(".area-del");
    if (del) del.addEventListener("click", function () { row.remove(); save(); });
    if (prov.value) loadCities(place && place.city);
    return row;
  }

  function parse(text) {
    return text.split(/[\n;]/).map(function (l) {
      var parts = l.split(","); var city = (parts[0] || "").trim();
      return city ? { city: city, province: (parts[1] || "").trim() } : null;
    }).filter(Boolean);
  }

  fetch(provincesUrl, { headers: { Accept: "application/json" } })
    .then(function (r) { return r.json(); })
    .then(function (d) {
      provinceList = d.provinces || [];
      var places = parse(store.value);
      homeBox.appendChild(makeRow("My town (home)", places[0], false));
      places.slice(1).forEach(function (pl) { rowsBox.appendChild(makeRow("Also free", pl, true)); });
      document.getElementById("area-add").addEventListener("click", function () {
        rowsBox.appendChild(makeRow("Also free", null, true));
      });
      save();
    })
    .catch(function () { root.insertAdjacentHTML("beforeend", '<div class="text-danger small">Could not load the place lists. Reload the page.</div>'); });
})();
