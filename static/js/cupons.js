const tipoCupom = document.querySelector("[data-coupon-type]");

if (tipoCupom) {
  const campoValor = document.querySelector("[data-coupon-value]");
  const unidadeValor = document.querySelector("[data-coupon-unit]");

  function atualizarTipoCupom() {
    const fixo = tipoCupom.value === "fixo";
    campoValor.min = fixo ? "0.01" : "1";
    campoValor.max = fixo ? "999999.99" : "50";
    campoValor.step = fixo ? "0.01" : "1";
    unidadeValor.textContent = fixo ? "(R$)" : "(%)";
  }

  tipoCupom.addEventListener("change", atualizarTipoCupom);
  atualizarTipoCupom();
}
