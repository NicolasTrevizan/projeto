const formularioAgendamento = document.querySelector("#formulario");

if (formularioAgendamento) {
  const servico = formularioAgendamento.querySelector("[data-booking-service]");
  const profissional = formularioAgendamento.querySelector("[data-booking-professional]");
  const data = formularioAgendamento.querySelector("[data-booking-date]");
  const hora = formularioAgendamento.querySelector("[data-booking-time]");
  const estado = formularioAgendamento.querySelector("[data-slot-status]");
  const opcoesProfissionais = Array.from(profissional.options).slice(1);

  function filtrarProfissionais() {
    const valorAnterior = profissional.value;
    const servicoSelecionado = servico.value;
    opcoesProfissionais.forEach((opcao) => {
      const atende = opcao.dataset.servicos.split(",").includes(servicoSelecionado);
      opcao.disabled = Boolean(servicoSelecionado) && !atende;
      opcao.hidden = Boolean(servicoSelecionado) && !atende;
    });
    if (valorAnterior && profissional.selectedOptions[0]?.disabled) {
      profissional.value = "";
    }
  }

  async function carregarHorarios() {
    hora.replaceChildren(new Option("Selecione serviço, profissional e data", ""));
    hora.disabled = true;
    const servicoId = servico.value;
    const profissionalId = profissional.value;
    const dataSelecionada = data.value;
    if (!servicoId || !profissionalId || !dataSelecionada) {
      estado.textContent = "";
      return;
    }

    estado.textContent = "Buscando horários disponíveis...";
    const parametros = new URLSearchParams({
      servico: servicoId,
      profissional: profissionalId,
      data: dataSelecionada,
    });
    try {
      const resposta = await fetch(`/disponibilidade?${parametros}`);
      if (!resposta.ok) {
        throw new Error("Não foi possível consultar os horários.");
      }
      const horarios = await resposta.json();
      hora.replaceChildren(new Option("Escolha um horário", ""));
      horarios.forEach((horario) => hora.add(new Option(horario, horario)));
      hora.disabled = horarios.length === 0;
      estado.textContent = horarios.length
        ? `${horarios.length} horário(s) disponível(is).`
        : "Não há horários disponíveis para essa seleção.";
    } catch {
      estado.textContent = "Não foi possível carregar os horários. Tente novamente.";
    }
  }

  servico.addEventListener("change", () => {
    filtrarProfissionais();
    carregarHorarios();
  });
  profissional.addEventListener("change", carregarHorarios);
  data.addEventListener("change", carregarHorarios);
  filtrarProfissionais();
}
