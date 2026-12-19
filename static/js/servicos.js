document.querySelectorAll(".service-fields").forEach((grupo) => {
  const linhas = Array.from(grupo.querySelectorAll("[data-service-entry]"));
  const botaoAdicionar = grupo.querySelector("[data-add-service]");

  function atualizarBotao() {
    linhas.forEach((linha) => {
      const categoria = linha.querySelector("[data-service-category]");
      const identificador = linha.querySelector('input[name^="servico_id_"]');
      const camposServico = Array.from(
        linha.querySelectorAll("[data-service-name], [data-service-price]")
      );
      if (categoria) {
        categoria.required =
          (!identificador || !identificador.value) &&
          camposServico.some((campo) => campo.value.trim() !== "");
      }
    });

    const linhasVisiveis = linhas.filter((linha) => !linha.hidden);
    const ultimaLinha = linhasVisiveis[linhasVisiveis.length - 1];
    const campos = ultimaLinha
      ? Array.from(ultimaLinha.querySelectorAll("[data-service-name], [data-service-price]"))
      : [];
    const completa =
      campos.length === 2 &&
      campos.every((campo) => campo.value.trim() !== "" && campo.checkValidity());

    botaoAdicionar.hidden = linhasVisiveis.length >= linhas.length || !completa;
  }

  linhas.forEach((linha) => {
    linha.addEventListener("input", atualizarBotao);
    linha.addEventListener("change", atualizarBotao);
  });

  botaoAdicionar.addEventListener("click", () => {
    const proximaLinha = linhas.find((linha) => linha.hidden);
    if (!proximaLinha) {
      return;
    }
    proximaLinha.hidden = false;
    proximaLinha.querySelectorAll("[data-service-name], [data-service-price]").forEach((campo) => {
      campo.required = true;
    });
    const categoria = proximaLinha.querySelector("[data-service-category]");
    if (categoria) {
      categoria.required = true;
    }
    atualizarBotao();
    proximaLinha.querySelector("[data-service-name]").focus();
  });

  atualizarBotao();
});
