"""Chama o Claude Code já autenticado no plano do usuário, sem dar a ele nenhuma ferramenta."""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

MODELO = os.environ.get("LEDOR_MODELO", "sonnet")


class ErroClaude(Exception):
    pass


def _versao(caminho: Path) -> tuple:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", str(caminho))
    return tuple(map(int, m.groups())) if m else (0,)


def executavel() -> str:
    """O do PATH; senão, a cópia mais nova que vem com o app de desktop ou com a extensão do VS Code."""
    if achado := shutil.which("claude"):
        return achado
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    casa = Path.home()
    copias = [*local.glob("Claude-Data/*/claude-code/*/*/claude.exe"),
              *casa.glob(".vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude.exe")]
    if not copias:
        raise ErroClaude("Claude Code não encontrado neste computador.")
    return str(max(copias, key=_versao))


def imagem(img: Image.Image) -> dict:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=92)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.b64encode(buf.getvalue()).decode()}}


def perguntar(sistema: str, conteudo: list, esquema: dict, limite_s: int = 300, rodar=subprocess.run) -> dict:
    # Sem CLAUDE*/ANTHROPIC*: usa o login do plano, nunca uma chave de API paga que esteja no ambiente.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    cmd = [executavel(), "-p", "--model", MODELO, "--tools", "", "--strict-mcp-config", "--setting-sources", "",
           "--disable-slash-commands", "--no-session-persistence", "--no-chrome", "--system-prompt", sistema,
           "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
           "--json-schema", json.dumps(esquema)]
    pedido = json.dumps({"type": "user", "message": {"role": "user", "content": conteudo}}) + "\n"
    with tempfile.TemporaryDirectory(prefix="ledor-") as vazio:
        try:
            p = rodar(cmd, input=pedido, capture_output=True, text=True, encoding="utf-8", errors="replace",
                      env=env, cwd=vazio, timeout=limite_s, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as e:
            raise ErroClaude("O Claude demorou demais para responder. Tente de novo.") from e
    return interpretar(p.stdout, p.stderr)


def interpretar(saida: str, erro: str = "") -> dict:
    final = None
    for linha in saida.splitlines():
        try:
            d = json.loads(linha)
        except json.JSONDecodeError:
            continue
        if d.get("type") == "system" and d.get("subtype") == "init":
            extras = set(d.get("tools") or []) - {"StructuredOutput"}
            if extras or d.get("mcp_servers"):
                raise ErroClaude(f"Proteção: o Claude abriu com ferramentas ({', '.join(sorted(extras)) or 'MCP'}).")
            if d.get("apiKeySource") not in (None, "none"):
                raise ErroClaude("Proteção: o Claude usaria uma chave de API paga, e não o seu plano.")
        if d.get("type") == "rate_limit_event" and (d.get("rate_limit_info") or {}).get("isUsingOverage"):
            raise ErroClaude("Proteção: o limite do plano acabou e a leitura geraria cobrança extra.")
        if d.get("type") == "result":
            final = d
    if not final:
        raise ErroClaude("O Claude não respondeu. " + (erro or saida)[-400:])
    if final.get("is_error") or not isinstance(final.get("structured_output"), dict):
        raise ErroClaude("O Claude não concluiu a leitura: " + str(final.get("result") or final.get("subtype"))[:400])
    return final["structured_output"] | {"_uso": final.get("usage", {})}
