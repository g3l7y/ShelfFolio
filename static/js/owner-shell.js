(function () {
  var root = document.documentElement, btn = document.getElementById("sf-collapse");
  if (!btn) return;
  var side = btn.closest(".sf-sidebar");
  function apply(collapsed) {
    root.classList.toggle("sf-collapsed", collapsed);
    btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
    btn.setAttribute("aria-label", collapsed ? "Expand sidebar" : "Collapse sidebar");
    side.querySelectorAll(".sf-nav a").forEach(function (a) {
      var l = a.querySelector(".sf-label");
      if (collapsed && l) a.setAttribute("title", l.textContent.trim()); else a.removeAttribute("title");
    });
  }
  apply(root.classList.contains("sf-collapsed"));
  btn.addEventListener("click", function () {
    var c = !root.classList.contains("sf-collapsed");
    apply(c);
    try { localStorage.setItem("sf-sidebar", c ? "collapsed" : "expanded"); } catch (e) {}
  });
})();
