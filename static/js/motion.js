/* ShelfFolio motion: scroll reveals, tilt, theme preview, count-up. All of it is skipped for reduced motion. */
(function () {
  "use strict";
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var root = document.documentElement;
  root.classList.add("sf-js");

  // scroll reveal for anything marked data-reveal (staggered inside a row)
  var items = [].slice.call(document.querySelectorAll("[data-reveal]"));
  if (reduce || !("IntersectionObserver" in window)) {
    items.forEach(function (el) { el.classList.add("is-in"); });
  } else {
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("is-in"); io.unobserve(e.target); } });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    items.forEach(function (el, i) {
      var sib = el.parentElement ? [].indexOf.call(el.parentElement.children, el) : 0;
      el.style.transitionDelay = Math.min(sib, 5) * 90 + "ms";
      io.observe(el);
    });
  }

  // header gains a shadow once the page scrolls
  var nav = document.querySelector(".sf-nav-top, .sf-owner-nav, header.navbar");
  if (nav) {
    var onScroll = function () { nav.classList.toggle("is-scrolled", window.scrollY > 8); };
    window.addEventListener("scroll", onScroll, { passive: true }); onScroll();
  }

  // hero mock follows the pointer a little
  var tilt = document.querySelector("[data-tilt]");
  if (tilt && !reduce && window.matchMedia("(hover: hover)").matches) {
    var mock = tilt.firstElementChild;
    tilt.addEventListener("pointermove", function (e) {
      var r = tilt.getBoundingClientRect();
      var x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
      mock.style.transform = "rotateY(" + (x * 8).toFixed(2) + "deg) rotateX(" + (-y * 8).toFixed(2) + "deg)";
    });
    tilt.addEventListener("pointerleave", function () { mock.style.transform = ""; });
  }

  // landing page: try a storefront template on the sample shop
  var sample = document.getElementById("sf-mock");
  [].forEach.call(document.querySelectorAll("[data-set-theme]"), function (b) {
    b.addEventListener("click", function () {
      if (sample) sample.setAttribute("data-theme", b.getAttribute("data-set-theme"));
      [].forEach.call(document.querySelectorAll("[data-set-theme]"), function (o) {
        var on = o === b; o.classList.toggle("is-active", on); o.setAttribute("aria-pressed", on ? "true" : "false");
      });
    });
  });

  // dashboard numbers count up once
  if (!reduce) {
    [].forEach.call(document.querySelectorAll(".sf-stat .fs-2"), function (el) {
      var end = parseInt(el.textContent.replace(/[^0-9]/g, ""), 10);
      if (!end || end > 100000) return;
      var t0 = null, label = el.textContent;
      el.setAttribute("aria-label", label.trim());
      function step(t) {
        if (t0 === null) t0 = t;
        var p = Math.min((t - t0) / 700, 1), v = Math.round(end * (1 - Math.pow(1 - p, 3)));
        el.textContent = v.toLocaleString();
        if (p < 1) requestAnimationFrame(step); else el.textContent = label;
      }
      el.textContent = "0"; requestAnimationFrame(step);
    });
  }
})();
