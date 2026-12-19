document.querySelectorAll("[data-photo-carousel]").forEach((carousel) => {
  const imagens = Array.from(carousel.querySelectorAll("[data-carousel-image]"));
  const estado = carousel.querySelector(".carousel-status");
  const anterior = carousel.querySelector("[data-carousel-previous]");
  const proxima = carousel.querySelector("[data-carousel-next]");
  const movimentoReduzido = window.matchMedia("(prefers-reduced-motion: reduce)");
  let atual = 0;
  let temporizador;

  function mostrar(indice) {
    atual = (indice + imagens.length) % imagens.length;
    imagens.forEach((imagem, posicao) => {
      imagem.hidden = posicao !== atual;
    });
    estado.textContent = `${atual + 1} de ${imagens.length}`;
  }

  function parar() {
    window.clearInterval(temporizador);
  }

  function iniciar() {
    parar();
    if (
      !movimentoReduzido.matches &&
      !document.hidden &&
      !carousel.matches(":hover, :focus-within") &&
      imagens.length > 1
    ) {
      temporizador = window.setInterval(() => mostrar(atual + 1), 4000);
    }
  }

  anterior.addEventListener("click", () => {
    mostrar(atual - 1);
    iniciar();
  });
  proxima.addEventListener("click", () => {
    mostrar(atual + 1);
    iniciar();
  });
  carousel.addEventListener("mouseenter", parar);
  carousel.addEventListener("mouseleave", iniciar);
  carousel.addEventListener("focusin", parar);
  carousel.addEventListener("focusout", (evento) => {
    if (!carousel.contains(evento.relatedTarget)) {
      iniciar();
    }
  });
  document.addEventListener("visibilitychange", iniciar);
  movimentoReduzido.addEventListener("change", iniciar);
  iniciar();
});
