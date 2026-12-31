"""Escolhe qual IA lê os posts. Todas recebem o mesmo pedido e nenhuma recebe ferramentas.

Claude, ChatGPT e Grok usam o programa oficial, com o login da própria pessoa. O Gemini não tem hoje um programa que
aceite conta pessoal e imagens: usa a API, com uma chave do Google AI Studio cifrada neste computador."""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import claude
import login
from processo import SEM_JANELA, Processo

ErroIA = claude.ErroClaude
NOMES = {"claude": "Claude", "chatgpt": "ChatGPT", "gemini": "Gemini", "grok": "Grok"}
MODELO_GEMINI = os.environ.get("GARIMPOSTS_GEMINI", "gemini-3.8-flash")
URL_GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/"
GASTO: list[dict] = []  # um registro por pedido feito neste processo

DESLIGAR_CODEX = """shell_tool unified_exec view_image apps plugins remote_plugin image_generation browser_use
browser_use_external computer_use in_app_browser multi_agent goals hooks tool_suggest sleep_tool
skill_mcp_dependency_install workspace_dependencies code_mode_host""".split()
FERRAMENTAS_GROK = """run_terminal_command read_file search_replace list_dir grep kill_command_or_subagent todo_write
get_command_or_subagent_output scheduler_create scheduler_delete scheduler_list monitor search_tool use_tool workflow
enter_plan_mode exit_plan_mode ask_user_question send_feedback image_gen image_edit image_to_video reference_to_video
write web_search web_fetch spawn_subagent""".split()


# ---------- escolha ----------
def escolhida() -> str:
    try:
        ia = json.loads((login.COFRE / "ia.json").read_text(encoding="utf-8")).get("ia")
    except (OSError, ValueError, AttributeError):
        return "claude"  # nada escolhido ainda
    return ia if ia in NOMES else "claude"


def escolher(ia: str) -> None:
    login.COFRE.mkdir(exist_ok=True)
    temp = login.COFRE / "ia.tmp"
    temp.write_text(json.dumps({"ia": ia}), encoding="utf-8")
    os.replace(temp, login.COFRE / "ia.json")


def nome() -> str:
    return NOMES[escolhida()]


# ---------- programas oficiais ----------
def executavel(ia: str) -> str:
    """Sempre o .exe: um .cmd do npm interpretaria caracteres especiais dos argumentos."""
    if ia == "claude":
        return claude.executavel()
    comando = {"chatgpt": "codex", "grok": "grok"}[ia]
    achado = shutil.which(comando)
    if achado and achado.lower().endswith(".exe"):
        return achado
    if ia == "grok":
        copias = [Path.home() / ".grok/bin/grok.exe"]
    else:
        npm = Path(achado).parent if achado else Path(os.environ.get("APPDATA", "")) / "npm"
        copias = list((npm / "node_modules/@openai").glob("**/vendor/*/bin/codex.exe"))
    for c in copias:
        if c.is_file():
            return str(c)
    raise ErroIA(f"O programa do {NOMES[ia]} não está instalado neste computador.")


def ambiente(ia: str) -> dict:
    """Sem chaves herdadas: vale o login da pessoa, nunca uma chave de API paga esquecida no ambiente."""
    fora = ("CLAUDE", "ANTHROPIC", "OPENAI", "CODEX", "XAI", "GROK", "GEMINI", "GOOGLE")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(fora)}
    if ia == "grok":
        env |= {"GROK_HOME": str(Path.home() / ".grok"), "GROK_TELEMETRY_ENABLED": "0", "GROK_MEMORY": "0",
                "GROK_SUBAGENTS": "0", "GROK_WEB_FETCH": "0", "GROK_WORKFLOWS": "0"}
    return env


def conectada(ia: str) -> bool:
    if ia == "gemini":
        return (login.COFRE / "gemini.chave").is_file()
    exe = executavel(ia)
    if ia == "grok":
        return (Path.home() / ".grok/auth.json").is_file()
    pergunta = {"claude": ["auth", "status"], "chatgpt": ["login", "status"]}[ia]
    try:
        return subprocess.run([exe, *pergunta], env=ambiente(ia), stdin=subprocess.DEVNULL, capture_output=True,
                              timeout=20, creationflags=SEM_JANELA).returncode == 0
    except subprocess.TimeoutExpired as e:
        raise ErroIA(f"O programa do {NOMES[ia]} não respondeu.") from e


def situacao() -> dict:
    saida = {}
    for ia, n in NOMES.items():
        d = {"nome": n, "instalada": True, "conectada": False, "erro": ""}
        try:
            if ia != "gemini":
                executavel(ia)
        except ErroIA:
            saida[ia] = d | {"instalada": False}
            continue
        try:
            d["conectada"] = conectada(ia)
        except (ErroIA, OSError) as e:
            d["erro"] = str(e)
        saida[ia] = d
    return {"escolhida": escolhida(), "opcoes": saida}


def entrar(ia: str, ao_abrir=lambda proc: None, limite_s: int = 600) -> None:
    """O programa oficial abre a página da empresa no navegador; a senha não passa por aqui."""
    cmd = [executavel(ia), *{"claude": ["auth", "login"], "chatgpt": ["login"], "grok": ["login"]}[ia]]
    proc = Processo(cmd, limite_s, env=ambiente(ia), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, creationflags=SEM_JANELA)
    try:
        ao_abrir(proc)
        proc.p.wait()
    finally:
        proc.fechar()
    if not conectada(ia):
        raise ErroIA(f"O login do {NOMES[ia]} não foi concluído. Tente de novo.")


# ---------- pedido ----------
def _conferir(v, e: dict, onde: str = "resposta") -> None:
    """O esquema já vai no pedido; aqui se garante que a resposta de qualquer IA o cumpre."""
    tipo = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}[e["type"]]
    if not isinstance(v, tipo) or (tipo is int and isinstance(v, bool)) or ("enum" in e and v not in e["enum"]):
        raise ErroIA(f"A IA respondeu fora do formato combinado ({onde}). Tente de novo.")
    if tipo is dict:
        if set(v) != set(e["properties"]):
            raise ErroIA(f"A IA respondeu fora do formato combinado ({onde}). Tente de novo.")
        for k, x in v.items():
            _conferir(x, e["properties"][k], k)
    elif tipo is list:
        for x in v:
            _conferir(x, e["items"], onde)


def perguntar(sistema: str, conteudo: list, esquema: dict) -> dict:
    ia = escolhida()
    r = {"claude": claude.perguntar, "chatgpt": _chatgpt, "gemini": _gemini, "grok": _grok}[ia](sistema, conteudo, esquema)
    bruto = r.pop("_uso", None) or {}
    _conferir(r, esquema)
    uso = _uso(ia, bruto)
    GASTO.append(uso)
    return r | {"_uso": uso}


def _uso(ia: str, u: dict) -> dict:
    """`entrada` é tudo que foi lido, com cache; `cache` é a parte reaproveitada; `saida` inclui o raciocínio."""
    def n(*campos):
        return sum(int(u.get(c) or 0) for c in campos)
    if ia == "gemini":
        return {"entrada": n("promptTokenCount"), "cache": n("cachedContentTokenCount"),
                "saida": n("candidatesTokenCount", "thoughtsTokenCount")}
    if ia == "chatgpt":
        return {"entrada": n("input_tokens"), "cache": n("cached_input_tokens"), "saida": n("output_tokens")}
    return {"entrada": n("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"),
            "cache": n("cache_read_input_tokens"), "saida": n("output_tokens")}


def somar(usos: list[dict]) -> dict:
    return {c: sum(u[c] for u in usos) for c in ("entrada", "cache", "saida")} | {"pedidos": len(usos)}


def _rodar(ia: str, cmd: list, entrada: str, env: dict, cwd: str, limite_s: int = 300) -> tuple[str, str]:
    try:
        p = subprocess.run(cmd, input=entrada, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env, cwd=cwd, timeout=limite_s, creationflags=SEM_JANELA)
    except subprocess.TimeoutExpired as e:
        raise ErroIA(f"O {NOMES[ia]} demorou demais para responder. Tente de novo.") from e
    return p.stdout, p.stderr


def _linhas(saida: str) -> list[dict]:
    lidas = []
    for linha in saida.splitlines():
        try:
            d = json.loads(linha)
        except json.JSONDecodeError:
            continue  # aviso em texto puro; a falta da resposta final é tratada por quem chama
        if isinstance(d, dict):
            lidas.append(d)
    return lidas


def _objeto(texto: str, ia: str) -> dict:
    try:
        d = json.loads(texto)
    except ValueError:
        d = None
    if not isinstance(d, dict):
        raise ErroIA(f"O {NOMES[ia]} respondeu fora do formato combinado. Tente de novo.")
    return d


# ---------- ChatGPT (Codex) ----------
def _chatgpt(sistema: str, conteudo: list, esquema: dict) -> dict:
    with tempfile.TemporaryDirectory(prefix="ledor-") as pasta:
        base = Path(pasta)
        (base / "vazio").mkdir()
        (base / "esquema.json").write_text(json.dumps(esquema), encoding="utf-8")
        (base / "sistema.txt").write_text(sistema, encoding="utf-8")
        textos, imagens = [], []
        for b in conteudo:
            if b["type"] == "image":
                imagens.append(base / f"{len(imagens) + 1}.jpg")
                imagens[-1].write_bytes(base64.b64decode(b["source"]["data"]))
                textos.append(f"[anexo {len(imagens)}]")
            else:
                textos.append(b["text"])
        if imagens:
            textos.append("As imagens foram anexadas antes deste texto, na mesma ordem: a primeira é o [anexo 1].")
        cmd = [executavel("chatgpt"), "exec", "--json", "--ephemeral", "--ignore-user-config", "--ignore-rules",
               "--skip-git-repo-check", "--sandbox", "read-only", "--web-search", "disabled", "--no-subagents",
               *(x for f in DESLIGAR_CODEX for x in ("--disable", f)), "-C", str(base / "vazio"),
               *(x for i in imagens for x in ("-i", str(i))), "--output-schema", str(base / "esquema.json"),
               "-c", f"model_instructions_file={json.dumps(str(base / 'sistema.txt'))}", "-c", 'forced_login_method="chatgpt"',
               "-c", 'approval_policy="never"', "-"]
        return interpretar_codex(*_rodar("chatgpt", cmd, "\n".join(textos), ambiente("chatgpt"), pasta))


def interpretar_codex(saida: str, erro: str = "") -> dict:
    texto, uso, falha = None, {}, ""
    for d in _linhas(saida):
        tipo = d.get("type")
        if tipo in ("item.started", "item.updated", "item.completed"):
            item = d.get("item") or {}
            if item.get("type") not in ("reasoning", "agent_message", "error"):
                raise ErroIA(f"Proteção: o ChatGPT tentou usar uma ferramenta ({item.get('type')}).")
            if tipo == "item.completed" and item["type"] == "agent_message":
                texto = item.get("text")
        elif tipo == "turn.completed":
            uso = d.get("usage") or {}
        elif tipo in ("turn.failed", "error"):
            falha = str((d.get("error") or {}).get("message") or d.get("message") or tipo)
    if texto is None or not uso:
        raise ErroIA("O ChatGPT não concluiu a leitura: " + (falha or erro or "sem resposta")[-400:])
    return _objeto(texto, "chatgpt") | {"_uso": uso}


# ---------- Grok ----------
def _grok(sistema: str, conteudo: list, esquema: dict) -> dict:
    env, sessao = ambiente("grok"), str(uuid.uuid4())
    with tempfile.TemporaryDirectory(prefix="ledor-") as pasta:
        base = Path(pasta)
        for d in ("vazio", "casa"):
            (base / d).mkdir()
        blocos = [{"type": "text", "text": b["text"]} if b["type"] == "text" else
                  {"type": "image", "mimeType": "image/jpeg", "data": b["source"]["data"]} for b in conteudo]
        (base / "pedido.json").write_text(json.dumps(blocos), encoding="utf-8")
        (base / "sistema.txt").write_text(sistema, encoding="utf-8")
        # Casa vazia: sem isto o Grok leria as regras, skills e MCPs que a pessoa usa em outros programas.
        env |= {"USERPROFILE": str(base / "casa"), "HOME": str(base / "casa")}
        # `--tools` sozinho mantém as ferramentas ligadas; só a lista de proibidas zera todas. O init é conferido depois.
        cmd = [executavel("grok"), "--prompt-file", str(base / "pedido.json"), "--system-prompt-file", str(base / "sistema.txt"),
               "--tools", "todo_write", "--disallowed-tools", ",".join(FERRAMENTAS_GROK), "--disable-web-search",
               "--no-subagents", "--no-memory", "--no-plan", "--permission-mode", "dontAsk", "--deny", "*",
               "--max-turns", "2", "--verbatim", "--session-id", sessao, "--cwd", str(base / "vazio"),
               "--json-schema", json.dumps(esquema), "--output-format", "streaming-messages-json"]
        try:
            return interpretar_grok(*_rodar("grok", cmd, "", env, pasta))
        finally:
            # O post não fica no histórico do Grok: ele guarda o pedido numa pasta com o nome da pasta temporária daqui.
            for resto in Path(env["GROK_HOME"]).glob(f"sessions/*{base.name}*"):
                shutil.rmtree(resto, onexc=lambda _, caminho, e: print(f"Sobrou no histórico do Grok: {caminho} ({e})", file=sys.stderr))


def interpretar_grok(saida: str, erro: str = "") -> dict:
    final, abriu = None, False
    for d in _linhas(saida):
        if d.get("type") == "system" and d.get("subtype") == "init":
            abriu = True
            if d.get("tools") != [] or d.get("mcp_servers"):
                raise ErroIA("Proteção: o Grok abriu com ferramentas.")
        elif d.get("type") == "result":
            final = d
    if not final or not abriu:
        raise ErroIA("O Grok não respondeu. " + (erro or saida)[-400:])
    if final.get("is_error") or not isinstance(final.get("structured_output"), dict):
        raise ErroIA("O Grok não concluiu a leitura: " + str(final.get("errors") or final.get("subtype"))[:400])
    return final["structured_output"] | {"_uso": final.get("usage") or {}}


# ---------- Gemini (API) ----------
class _SemDesvio(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # um desvio levaria a chave para outro endereço


def _google(caminho: str, chave: str, corpo: dict | None = None, limite_s: int = 300) -> dict:
    pedido = urllib.request.Request(URL_GEMINI + caminho, headers={"x-goog-api-key": chave, "Content-Type": "application/json"},
                                    data=json.dumps(corpo).encode() if corpo else None)
    try:
        with urllib.request.build_opener(_SemDesvio).open(pedido, timeout=limite_s) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            detalhe = str(json.loads(e.read())["error"]["message"])[:300]
        except (ValueError, KeyError, TypeError, OSError):
            detalhe = f"erro {e.code}"
        if e.code == 429:
            raise ErroIA("O limite de uso do Gemini acabou por enquanto. Espere ou escolha outra IA.") from e
        if e.code in (401, 403) or "API key" in detalhe:
            raise ErroIA("O Google recusou a chave do Gemini. Confira se copiou inteira ou crie outra.") from e
        raise ErroIA(f"O Gemini não concluiu a leitura: {detalhe}") from e
    except (OSError, ValueError) as e:
        raise ErroIA("Não consegui falar com o Gemini. Confira a internet e tente de novo.") from e


def guardar_chave(chave: str) -> None:
    chave = chave.strip()
    if not 20 <= len(chave) <= 200 or not chave.isascii() or not chave.isprintable() or " " in chave:
        raise ErroIA("Isso não parece uma chave do Gemini.")
    _google(MODELO_GEMINI, chave, limite_s=30)  # só consulta o modelo: não gasta tokens
    login.COFRE.mkdir(exist_ok=True)
    temp = login.COFRE / "gemini.tmp"
    temp.write_bytes(login._dpapi("CryptProtectData", chave.encode()))
    os.replace(temp, login.COFRE / "gemini.chave")


def apagar_chave() -> None:
    (login.COFRE / "gemini.chave").unlink(missing_ok=True)


def _gemini(sistema: str, conteudo: list, esquema: dict) -> dict:
    try:
        chave = login._dpapi("CryptUnprotectData", (login.COFRE / "gemini.chave").read_bytes()).decode()
    except FileNotFoundError as e:
        raise ErroIA("O Gemini ainda não está conectado.") from e
    except (OSError, ValueError) as e:
        raise ErroIA("A chave guardada do Gemini está danificada. Apague e cole de novo.") from e
    partes = [{"text": b["text"]} if b["type"] == "text" else
              {"inlineData": {"mimeType": "image/jpeg", "data": b["source"]["data"]}} for b in conteudo]
    return interpretar_gemini(_google(f"{MODELO_GEMINI}:generateContent", chave, {
        "systemInstruction": {"parts": [{"text": sistema}]}, "contents": [{"role": "user", "parts": partes}],
        "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": esquema}}))


def interpretar_gemini(d: dict) -> dict:
    candidato = (d.get("candidates") or [{}])[0]
    if candidato.get("finishReason") != "STOP":
        motivo = candidato.get("finishReason") or (d.get("promptFeedback") or {}).get("blockReason") or "sem resposta"
        raise ErroIA(f"O Gemini não concluiu a leitura: {motivo}")
    texto = "".join(p.get("text", "") for p in (candidato.get("content") or {}).get("parts", []) if not p.get("thought"))
    return _objeto(texto, "gemini") | {"_uso": d.get("usageMetadata") or {}}
