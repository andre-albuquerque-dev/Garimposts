"""Login na página oficial, em janela própria. A senha nunca passa por este programa.

1. Abre o navegador num perfil temporário, sem nenhum controle remoto: a pessoa entra e fecha a janela.
2. Reabre o mesmo perfil sem janela, numa página vazia, só para copiar os cookies da rede escolhida.
3. Guarda os cookies cifrados para este usuário do Windows (DPAPI) e apaga o perfil."""
import ctypes
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

from processo import SEM_JANELA, Processo

COFRE = Path.home() / ".ledor-reels"
REDES = {"instagram": ("https://www.instagram.com/accounts/login/", "instagram.com"),
         "tiktok": ("https://www.tiktok.com/login", "tiktok.com")}


class ErroLogin(Exception):
    pass


def navegador() -> str:
    for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        for fim in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
            exe = Path(os.environ.get(base, "")) / fim
            if exe.is_file():
                return str(exe)
    raise ErroLogin("Não encontrei o Chrome nem o Edge neste computador.")


def comando_janela(exe: str, perfil: str, url: str) -> list[str]:
    return [exe, f"--user-data-dir={perfil}", "--no-first-run", "--no-default-browser-check", "--disable-sync",
            "--disable-background-mode", "--disable-extensions", "--disable-features=msEdgeStartupBoost",
            "--new-window", url]


# ---------- cofre (DPAPI) ----------
class _Blob(ctypes.Structure):
    _fields_ = [("n", wintypes.DWORD), ("p", ctypes.POINTER(ctypes.c_char))]


def _dpapi(funcao: str, dados: bytes) -> bytes:
    f = getattr(ctypes.WinDLL("crypt32", use_last_error=True), funcao)
    f.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                  wintypes.DWORD, ctypes.POINTER(_Blob)]
    buf = ctypes.create_string_buffer(dados, len(dados))
    entrada, saida = _Blob(len(dados), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    if not f(ctypes.byref(entrada), None, None, None, None, 1, ctypes.byref(saida)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(saida.p, saida.n)
    finally:
        livre = ctypes.WinDLL("kernel32").LocalFree
        livre.argtypes = [ctypes.c_void_p]
        livre(saida.p)


def guardar(rede: str, cookies: list[dict]) -> None:
    COFRE.mkdir(exist_ok=True)
    dados = {"desde": datetime.now().strftime("%d/%m/%Y %H:%M"), "cookies": cookies}
    temp = COFRE / f"{rede}.tmp"
    temp.write_bytes(_dpapi("CryptProtectData", json.dumps(dados).encode()))
    os.replace(temp, COFRE / f"{rede}.sessao")


def _abrir(rede: str) -> dict | None:
    arquivo = COFRE / f"{rede}.sessao"
    if rede not in REDES or not arquivo.exists():
        return None
    try:
        return json.loads(_dpapi("CryptUnprotectData", arquivo.read_bytes()))
    except (OSError, ValueError) as e:
        raise ErroLogin(f"A sessão guardada do {rede} está danificada. Desconecte e conecte de novo.") from e


def cookies_de(rede: str) -> str | None:
    """No formato Netscape, que o yt-dlp lê."""
    dados = _abrir(rede)
    if not dados:
        return None
    linhas = ["# Netscape HTTP Cookie File"]
    for c in dados["cookies"]:
        linhas.append("\t".join([("#HttpOnly_" if c.get("httpOnly") else "") + c["domain"],
                                 "TRUE" if c["domain"].startswith(".") else "FALSE", c["path"],
                                 "TRUE" if c.get("secure") else "FALSE", str(max(0, int(c.get("expires") or 0))),
                                 c["name"], c["value"]]))
    return "\n".join(linhas) + "\n"


def situacao() -> dict:
    saida = {}
    for rede in REDES:
        try:
            d = _abrir(rede)
            saida[rede] = {"conectado": bool(d), "desde": d["desde"] if d else ""}
        except ErroLogin as e:
            saida[rede] = {"conectado": False, "desde": "", "erro": str(e)}
    return saida


def desconectar(rede: str) -> None:
    if rede in REDES:
        (COFRE / f"{rede}.sessao").unlink(missing_ok=True)


# ---------- login ----------
def _apagar(perfil: Path) -> None:
    for _ in range(20):
        shutil.rmtree(perfil, ignore_errors=True)
        if not perfil.exists():
            return
        time.sleep(0.5)
    raise ErroLogin(f"Não consegui apagar o perfil temporário de login. Apague a pasta {perfil}")


def limpar_sobras() -> None:
    """Um perfil esquecido por uma queda guarda uma sessão viva."""
    for perfil in COFRE.glob("perfil-*"):
        _apagar(perfil)


def _ler_cookies(exe: str, perfil: Path) -> list[dict]:
    from websockets.sync.client import connect
    porta = perfil / "DevToolsActivePort"
    porta.unlink(missing_ok=True)
    proc = Processo([exe, f"--user-data-dir={perfil}", "--headless=new", "--remote-debugging-port=0", "--no-first-run",
                     "--disable-sync", "--disable-extensions", "about:blank"], 60,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=SEM_JANELA)
    try:
        fim = time.time() + 30
        while not (porta.exists() and len(porta.read_text().splitlines()) >= 2):
            if time.time() > fim or proc.p.poll() is not None:
                raise ErroLogin("O navegador não liberou a sessão. Feche todas as janelas de login e tente de novo.")
            time.sleep(0.2)
        numero, caminho = porta.read_text().splitlines()[:2]
        with connect(f"ws://127.0.0.1:{int(numero)}{caminho}", max_size=20_000_000, proxy=None) as ws:
            ws.send(json.dumps({"id": 1, "method": "Storage.getCookies"}))
            while (r := json.loads(ws.recv(timeout=20))).get("id") != 1:
                pass
            ws.send(json.dumps({"id": 2, "method": "Browser.close"}))
        return r["result"]["cookies"]
    finally:
        try:
            proc.p.wait(5)
        except subprocess.TimeoutExpired:
            pass  # fechar() encerra à força logo abaixo
        proc.fechar()


def so_da_rede(cookies: list[dict], dominio: str) -> list[dict]:
    return [c for c in cookies if c["domain"].lstrip(".") == dominio or c["domain"].endswith("." + dominio)]


def _cookie_valido(c) -> bool:
    """Tabulação ou quebra de linha criaria outra linha no arquivo de cookies que o yt-dlp lê."""
    return (isinstance(c, dict) and all(isinstance(c.get(k), str) and len(c[k]) <= 8192 and c[k].isprintable()
                                        for k in ("name", "value", "domain", "path"))
            and c["name"] and re.fullmatch(r"\.?[a-z0-9.-]+", c["domain"]) and c["path"].startswith("/")
            and all(isinstance(c.get(k), bool) for k in ("secure", "httpOnly"))
            and type(c.get("expires")) in (int, float) and 0 <= c["expires"] < 1e11)


def receber(rede: str, cookies) -> None:
    """Guarda a sessão entregue pela extensão, sem confiar no que veio."""
    if not isinstance(cookies, list) or len(cookies) > 300:
        raise ErroLogin("A sessão recebida do navegador está fora do formato esperado.")
    cookies = so_da_rede([c for c in cookies if _cookie_valido(c)], REDES[rede][1])
    if not any(c["name"] == "sessionid" and c["value"] for c in cookies):
        raise ErroLogin("Não há conta aberta nesta rede no navegador.")
    guardar(rede, cookies)


def conectar(rede: str, ao_abrir=lambda proc: None, limite_s: int = 900) -> None:
    url, dominio = REDES[rede]
    exe = navegador()
    COFRE.mkdir(exist_ok=True)
    perfil = Path(tempfile.mkdtemp(prefix="perfil-", dir=COFRE))
    try:
        proc = Processo(comando_janela(exe, str(perfil), url), limite_s)
        try:
            ao_abrir(proc)
            proc.p.wait()
        finally:
            proc.fechar()
        if proc.estourou:
            raise ErroLogin("O tempo para entrar acabou. Tente de novo.")
        cookies = so_da_rede(_ler_cookies(exe, perfil), dominio)
        if not any(c["name"] == "sessionid" and c["value"] for c in cookies):
            raise ErroLogin("A janela foi fechada antes de o login terminar. Tente de novo.")
        guardar(rede, cookies)
    finally:
        _apagar(perfil)
