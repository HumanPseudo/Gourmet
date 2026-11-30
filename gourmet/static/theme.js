(() => {
  const key = "gourmet-theme";
  const root = document.documentElement;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function preferred() {
    try {
      const saved = localStorage.getItem(key);
      if (saved === "light" || saved === "dark") return saved;
    } catch (e) {}
    return media && media.matches ? "dark" : "light";
  }

  function apply(theme, persist) {
    const t = theme === "dark" ? "dark" : "light";
    root.setAttribute("data-theme", t);
    root.classList.toggle("g-dark", t === "dark");
    root.style.colorScheme = t;
    if (document.body) document.body.setAttribute("data-theme", t);
    const btn = document.getElementById("theme-toggle");
    if (btn) {
      const next = t === "dark" ? "light" : "dark";
      btn.textContent = next === "dark" ? "Tema oscuro" : "Tema claro";
      btn.setAttribute("aria-label", next === "dark" ? "Cambiar a tema oscuro" : "Cambiar a tema claro");
      btn.setAttribute("aria-pressed", t === "dark" ? "true" : "false");
    }
    if (persist) {
      try { localStorage.setItem(key, t); } catch (e) {}
    }
  }

  function current() { return root.getAttribute("data-theme") === "dark" ? "dark" : "light"; }
  function toggle() { apply(current() === "dark" ? "light" : "dark", true); }

  window.gourmetTheme = { toggle, apply, current };

  apply(preferred(), false);
  document.addEventListener("DOMContentLoaded", () => apply(current(), false));
  document.addEventListener("click", (e) => {
    const btn = e.target.closest("#theme-toggle");
    if (!btn) return;
    e.preventDefault();
    toggle();
  });

  if (media) {
    const onChange = (e) => {
      try { if (localStorage.getItem(key)) return; } catch (err) {}
      apply(e.matches ? "dark" : "light", false);
    };
    if (media.addEventListener) media.addEventListener("change", onChange);
    else if (media.addListener) media.addListener(onChange);
  }
})();
