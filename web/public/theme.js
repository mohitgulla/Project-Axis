// Set the theme before the first paint: the saved choice, else the system's.
// A file rather than an inline script, because the server allows no inline scripts.
(function () {
  try {
    var saved = localStorage.getItem("axis.theme");
    var dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    var theme = saved === "light" || saved === "dark" ? saved : dark ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", theme);
  } catch (e) {}
})();
