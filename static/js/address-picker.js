/* Province -> City or municipality -> Barangay dropdowns.
   The lists come from this site (/psgc/...), never from an outside service. A city list stays
   locked until a province is picked, a barangay list until a city is picked, and changing a
   parent empties and reloads the children. */
(function () {
  "use strict";

  function setOptions(select, names, prompt) {
    select.innerHTML = "";
    var first = document.createElement("option");
    first.value = ""; first.textContent = prompt;
    select.appendChild(first);
    names.forEach(function (name) {
      var o = document.createElement("option");
      o.value = name; o.textContent = name;
      select.appendChild(o);
    });
  }

  function announce(select) {  // tell other scripts (the checkout fee quote) the value changed
    select.dispatchEvent(new Event("input", { bubbles: true }));  // not "change": that is ours
  }

  function lock(select) {
    setOptions(select, [], select.getAttribute("data-waiting") || "");
    select.disabled = true;
  }

  function load(select, url, query, key, prompt, token) {
    select.disabled = true;
    setOptions(select, [], "Loading\u2026");
    fetch(url + "?" + query, { headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (data) {
        if (select._psgcToken !== token) return;  // a newer choice replaced this one
        setOptions(select, data[key] || [], prompt);
        select.disabled = false;
      })
      .catch(function () {
        if (select._psgcToken !== token) return;
        setOptions(select, [], "Could not load the list. Pick again.");
        select.disabled = true;
      });
  }

  function start(form) {
    var province = form.querySelector('select[data-psgc="province"]');
    var city = form.querySelector('select[data-psgc="city"]');
    var barangay = form.querySelector('select[data-psgc="barangay"]');
    if (!province || !city || !barangay || province._psgcReady) return;
    province._psgcReady = true;
    var token = 0;

    province.addEventListener("change", function () {
      token += 1;
      lock(barangay);
      if (!province.value) { lock(city); announce(city); announce(barangay); return; }
      city._psgcToken = token;
      load(city, province.getAttribute("data-cities-url"),
           "province=" + encodeURIComponent(province.value), "cities",
           city.getAttribute("data-prompt"), token);
      announce(city); announce(barangay);
    });

    city.addEventListener("change", function () {
      token += 1;
      if (!city.value) { lock(barangay); announce(barangay); return; }
      barangay._psgcToken = token;
      load(barangay, city.getAttribute("data-barangays-url"),
           "province=" + encodeURIComponent(province.value) + "&city=" + encodeURIComponent(city.value),
           "barangays", barangay.getAttribute("data-prompt"), token);
      announce(barangay);
    });
  }

  function init() {
    document.querySelectorAll("form").forEach(start);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
