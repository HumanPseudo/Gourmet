(() => {
  const key = "gourmet-theme";
  const root = document.documentElement;
  const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  const vars = {
    light: {
      "--g-bg":"#f7f5f2","--g-surface":"#fbfaf8","--g-surface-alt":"#ffffff",
      "--g-text":"#1a1816","--g-text-soft":"#3d3835","--g-muted":"#6b6560","--g-faint":"#9a948d",
      "--g-line":"#e5e0da","--g-line-soft":"#edeae5","--g-accent":"#8a6a43","--g-accent-soft":"#b08d63",
      "--g-accent-wash":"#f3ede4","--g-focus":"#8a6a43"
    },
    dark: {
      "--g-bg":"#141210","--g-surface":"#1e1b18","--g-surface-alt":"#262320",
      "--g-text":"#f3efea","--g-text-soft":"#d8d0c6","--g-muted":"#a8a098","--g-faint":"#7e7770",
      "--g-line":"#332f2b","--g-line-soft":"#2b2724","--g-accent":"#b08d63","--g-accent-soft":"#c9a577",
      "--g-accent-wash":"rgba(176,141,99,.14)","--g-focus":"#b08d63"
    }
  };

  function preferred() {
    try {
      const saved = localStorage.getItem(key);
      if (saved === "light" || saved === "dark") return saved;
    } catch (e) {}
    return media && media.matches ? "dark" : "light";
  }

  function apply(theme, persist) {
    const t = theme === "dark" ? "dark" : "light";
    const v = vars[t];
    root.setAttribute("data-theme", t);
    root.classList.toggle("g-dark", t === "dark");
    root.style.colorScheme = t;
    Object.keys(v).forEach((k) => root.style.setProperty(k, v[k], "important"));
    root.style.setProperty("background", v["--g-bg"], "important");
    root.style.setProperty("color", v["--g-text"], "important");
    if (document.body) {
      document.body.setAttribute("data-theme", t);
      document.body.style.setProperty("background", v["--g-bg"], "important");
      document.body.style.setProperty("color", v["--g-text"], "important");
    }
    document.querySelectorAll("#theme-toggle").forEach((btn) => {
      const next = t === "dark" ? "light" : "dark";
      btn.textContent = next === "dark" ? "Tema oscuro" : "Tema claro";
      btn.setAttribute("aria-label", next === "dark" ? "Cambiar a tema oscuro" : "Cambiar a tema claro");
      btn.setAttribute("aria-pressed", t === "dark" ? "true" : "false");
    });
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
    const btn = e.target.closest && e.target.closest("#theme-toggle");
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
