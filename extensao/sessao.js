"use strict";
const GARIMPOSTS = "http://127.0.0.1:47615";
const DOMINIOS = { instagram: "instagram.com", tiktok: "tiktok.com" };

async function entregar({ rede, codigo }) {
  if (!Object.hasOwn(DOMINIOS, rede) || typeof codigo !== "string") return { erro: "Pedido inválido." };
  const achados = await chrome.cookies.getAll({ domain: DOMINIOS[rede] });
  if (!achados.some((c) => c.name === "sessionid" && c.value)) return { semConta: true };
  const cookies = achados.map((c) => ({
    name: c.name, value: c.value, domain: c.domain, path: c.path, secure: c.secure, httpOnly: c.httpOnly,
    expires: Math.floor(c.expirationDate || 0),
  }));
  const r = await fetch(GARIMPOSTS + "/api/sessao", {
    method: "POST", headers: { "Content-Type": "application/json" }, credentials: "omit", redirect: "error",
    body: JSON.stringify({ rede, codigo, cookies }),
  });
  const d = await r.json();
  return r.ok ? { ok: true } : { erro: d.erro };
}

// Quem acabou de instalar cai direto na tela de conectar, em vez de ter de voltar e recarregar.
chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === "install") chrome.tabs.create({ url: GARIMPOSTS + "/#conectar-instagram" });
});

chrome.runtime.onMessage.addListener((pedido, quem, responder) => {
  if (quem.id !== chrome.runtime.id || quem.origin !== GARIMPOSTS || quem.frameId !== 0) return false;
  entregar(pedido).then(responder, (e) => responder({ erro: `A extensão não conseguiu entregar a conta: ${e.message}` }));
  return true; // resposta assíncrona
});
