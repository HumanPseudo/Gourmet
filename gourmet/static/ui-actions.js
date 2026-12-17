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
});
