"use strict";
// Roda só na página do Garimposts. Avisa que a extensão existe e espera um clique de verdade no botão.
document.documentElement.dataset.extensao = "1";

document.addEventListener("click", async (e) => {
  const botao = e.isTrusted && e.target instanceof Element && e.target.closest("#usar-chrome");
  if (!botao) return;
  const { rede, codigo } = botao.dataset;
  let r;
  try { r = await chrome.runtime.sendMessage({ rede, codigo }); }
  catch { r = { erro: "A extensão foi atualizada. Recarregue esta página e tente de novo." }; }
  // Só o resultado volta para a página; os cookies nunca passam por ela.
  document.dispatchEvent(new CustomEvent("garimposts-sessao", { detail: JSON.stringify(r) }));
}, true);
