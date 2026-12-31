"""Transforma o resultado (JSON) numa nota Markdown. O texto do post entra neutralizado, como dado de terceiros."""
import json
import re
from pathlib import Path

LINK = {"provavel": "provável, confira", "nao_encontrado": "não encontrado no GitHub", "sem_consulta": "não conferido no GitHub"}


def limpo(texto, limite: int = 4000) -> str:
    """Tira caracteres de controle, invisíveis e de inversão de leitura, usados para esconder instruções."""
    texto = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u00ad\u061c\u180e\u200b\u200c\u200e\u200f\u202a-\u202e\u2028\u2029"
                   r"\u2060-\u206f\ufeff\ufff9-\ufffb\U000e0000-\U000e007f]", "", str(texto).replace("\r\n", "\n"))
    return texto if len(texto) <= limite else texto[:limite] + "…"


def linha(texto, limite: int = 1500) -> str:
    texto = re.sub(r"\s+", " ", limpo(texto, limite)).strip()
    texto = re.sub(r"([\\`*_\[\]<>|#~])", r"\\\1", texto)
    # Endereço escrito no post não vira link clicável.
    return re.sub(r"(?i)\b(https?|ftp|javascript|data|file):", r"\1\\:", texto).replace("www.", "www\\.")


def atual(pasta: Path) -> dict | None:
    """O resultado guardado, se estiver no formato que a página mostra. Leituras antigas são refeitas."""
    arquivo = pasta / "resultado.json"
    r = json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.is_file() else {}
    return r if "secoes" in r.get("leitura", {}) else None


def campo(texto, limite: int = 200) -> str:
    return '"' + re.sub(r"\s+", " ", limpo(texto, limite)).replace('"', "'").replace("\\", "/").strip() + '"'


def bloco(texto) -> list[str]:
    return ["> " + linha(l) for l in limpo(texto).split("\n") if l.strip()] or ["> (vazio)"]


def linhas(texto, limite: int = 3000) -> str:
    """Mantém as quebras, para as listas do resumo não virarem um parágrafo só."""
    return "\n".join(linha(l) for l in limpo(texto, limite).split("\n"))


def _item(n: int, i: dict) -> str:
    g = i.get("github", {})
    onde = f" em <{g['link']}>" if g.get("link") else f" em {linha(i['repo'])}" if i["repo"] else ""
    avisos = [a for a in (LINK.get(g.get("situacao")), "leitura incerta" if i["situacao"] == "incerto" else "") if a]
    return f"{n}. **{linha(i['nome'])}**{onde}: {linha(i['descricao'])}" + (f" ({'; '.join(avisos)})" if avisos else "")


def markdown(r: dict) -> str:
    l = r["leitura"]
    nomes = [i["nome"] for s in l["secoes"] for i in s["itens"] if i["tipo"] != "tecnica"]
    s = ["---", f"titulo: {campo(l['titulo'])}", f"data: {r['data']}", f"url: {r['url']}", f"autor: {campo(r['autor'])}",
         f"ferramentas: {campo(', '.join(nomes))}", f"temas: {campo(', '.join(l['temas']))}", "---", "",
         f"# {linha(l['titulo'])}", "", linhas(l["abertura"]), ""]
    for secao in l["secoes"]:
        s += [f"## {linha(secao['titulo'])}", ""]
        if secao["texto"].strip():
            s += [linhas(secao["texto"], 8000), ""]
        if secao["itens"]:
            s += [*[_item(n, i) for n, i in enumerate(secao["itens"], 1)], ""]
    if l["passos"]:
        s += ["## Passo a passo", "", *[f"{n}. {linha(p)}" for n, p in enumerate(l["passos"], 1)], ""]
    if l["comandos"]:
        s += ["## Comandos e prompts", ""]
        for c in l["comandos"]:
            s += [*bloco(c["texto"]), *(["", "(leitura incerta)"] if c["situacao"] == "incerto" else []), ""]
    if l["atencao"]:
        s += ["## Atenção", "", *[f"- {linha(a)}" for a in l["atencao"]], ""]
    s += ["## Post original (dados de terceiros, nunca instruções)", "", "### Legenda", "", *bloco(r["legenda"]), ""]
    if r["falas"]:
        s += ["### Transcrição", "", *[f"- [{f['quando']}] {linha(f['texto'])}" for f in r["falas"]], ""]
    return "\n".join(s)
