(() => {
  const key = "gourmet-theme";
  const root = document.documentElement;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function preferred() {
    const saved = localStorage.getItem(key);
    if (saved === "light" || saved === "dark") return saved;
    return media && media.matches ? "dark" : "light";
  }

  function apply(theme, persist) {
    root.setAttribute("data-theme", theme);
    root.classList.toggle("g-dark", theme === "dark");
    root.style.colorScheme = theme;
    const btn = document.getElementById("theme-toggle");
    if (btn) {
      const next = theme === "dark" ? "light" : "dark";
      btn.textContent = next === "dark" ? "Tema oscuro" : "Tema claro";
      btn.setAttribute("aria-label", next === "dark" ? "Cambiar a tema oscuro" : "Cambiar a tema claro");
      btn.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
    }
    if (persist) localStorage.setItem(key, theme);
  }

  function sync() { apply(preferred(), false); }

  sync();
  document.addEventListener("DOMContentLoaded", sync);

  window.gourmetTheme = {
    toggle() { apply(root.getAttribute("data-theme") === "dark" ? "light" : "dark", true); },
    apply,
  };

  if (media) {
    media.addEventListener("change", (e) => {
      if (!localStorage.getItem(key)) apply(e.matches ? "dark" : "light", false);
    });
  }
})();
