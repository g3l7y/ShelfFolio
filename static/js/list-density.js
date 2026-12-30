/* Choose a default list size for subsequent page requests. Explicit choices take priority. */
(function () {
  function updateDensity() {
    var density = window.matchMedia("(min-width: 992px)").matches ? "comfortable" : "compact";
    document.cookie = "sf-list-density=" + density + "; Path=/; Max-Age=31536000; SameSite=Lax";
  }
  updateDensity();
  window.addEventListener("resize", updateDensity);
})();
