document.querySelectorAll("[data-confirm-delete-form]").forEach((form) => {
  form.addEventListener("submit", (evento) => {
    if (!window.confirm(form.dataset.confirmDeleteForm)) {
      evento.preventDefault();
    }
  });
});

document.querySelectorAll("[data-confirm-delete]").forEach((botao) => {
  botao.addEventListener("click", (evento) => {
    if (!window.confirm(botao.dataset.confirmDelete)) {
      evento.preventDefault();
    }
  });
});
