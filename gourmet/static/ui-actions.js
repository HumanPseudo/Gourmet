// Confirmation prompts and print buttons without inline handlers (CSP).
document.addEventListener(
  "submit",
  (event) => {
    const form = event.target.closest("form[data-confirm]");
    if (form && !window.confirm(form.dataset.confirm)) event.preventDefault();
  },
  true,
);
document.addEventListener("click", (event) => {
  const confirmButton = event.target.closest("button[data-confirm]");
  if (confirmButton && !window.confirm(confirmButton.dataset.confirm)) {
    event.preventDefault();
    return;
  }
  if (event.target.closest("[data-print]")) window.print();
  const copy = event.target.closest("[data-copy]");
  if (copy) {
    navigator.clipboard.writeText(copy.dataset.copy).then(() => {
      copy.textContent = "Copiado";
    });
  }
  // Quick-pick: fill a text field (e.g. a waste reason) from a chip.
  const fill = event.target.closest("[data-fill-target]");
  if (fill) {
    const field = document.querySelector(fill.dataset.fillTarget);
    if (field) {
      field.value = fill.dataset.fillValue || fill.textContent.trim();
      field.focus();
    }
  }
});
document.addEventListener("focusin", (event) => {
  if (event.target.matches("input[data-select-on-focus]")) event.target.select();
});
// Submit a form as soon as one of its selects changes (branch switcher).
document.addEventListener("change", (event) => {
  const select = event.target.closest("select[data-autosubmit]");
  if (select && select.form) select.form.requestSubmit();
});
