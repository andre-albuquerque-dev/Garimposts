"""Procura a ferramenta citada na API pública do GitHub. É a única consulta externa feita com algo lido no post."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from quadros import normal

_VALIDO = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")

MAX_BUSCAS = 8  # a busca gratuita do GitHub aceita 10 por minuto
MIN_ESTRELAS = 100  # abaixo disso, um nome igual costuma ser coincidência


class SemConsulta(Exception):
    pass


def _api(caminho: str) -> dict | None:
    # A página do repositório basta para saber se ele existe e não gasta as 60 consultas por hora da API gratuita.
    pagina = caminho.startswith("/repos/")
    endereco = "https://github.com/" + caminho.removeprefix("/repos/") if pagina else "https://api.github.com" + caminho
    pedido = urllib.request.Request(endereco, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD" if pagina else "GET")
    try:
        with urllib.request.urlopen(pedido, timeout=15) as r:
            if not pagina:
                return json.loads(r.read(3_000_000))
            final = r.geturl().removeprefix("https://github.com/").strip("/")  # segue repositório renomeado
            return {"full_name": final} if _VALIDO.fullmatch(final) else None
    except urllib.error.HTTPError as e:
        if e.code in (404, 422):
            return None
        raise SemConsulta(f"O GitHub não respondeu (código {e.code}).") from e
    except (OSError, ValueError) as e:
        raise SemConsulta("Não consegui consultar o GitHub.") from e


def _ficha(r: dict, situacao: str) -> dict:
    # Endereço montado aqui a partir do nome, nunca copiado do post.
    return {"situacao": situacao, "link": f"https://github.com/{r['full_name']}", "repo": r["full_name"]}


def procurar_todos(itens: list[dict], evidencia: str, api=_api) -> None:
    """Preenche `github` em cada item. Repositório repetido é consultado uma vez; a busca por nome tem limite."""
    unicos, buscas = {}, 0
    sem_repo = {i["nome"].lower() for i in itens if i["tipo"] == "codigo" and not i["repo"]}
    # Lista de nomes soltos ao lado de um repositório: são partes dele, e procurar "polish" traria projeto alheio.
    partes = len(sem_repo) > 3 and any(i["repo"] for i in itens)
    for i in itens:
        chave = (i["repo"].lower(), "" if i["repo"] else i["nome"].lower(), i["tipo"])
        if chave not in unicos:
            por_nome = not i["repo"] and i["tipo"] == "codigo"
            buscas += por_nome and not partes
            unicos[chave] = ({"situacao": "sem_repositorio"} if por_nome and partes else
                             {"situacao": "sem_consulta"} if por_nome and buscas > MAX_BUSCAS else i)
        i["github"] = chave
    with ThreadPoolExecutor(6) as ex:
        prontos = dict(zip(unicos, ex.map(
            lambda i: i if "situacao" in i and "nome" not in i else procurar(i, evidencia, api), unicos.values())))
    for i in itens:
        i["github"] = dict(prontos[i["github"]])


def procurar(ferramenta: dict, evidencia: str, api=_api) -> dict:
    """`confirmado` só quando dono/nome foi lido no post e existe. Achar pelo nome nunca passa de `provavel`."""
    try:
        repo = ferramenta.get("repo", "").strip().removeprefix("https://").removeprefix("github.com/").strip("/")
        if _VALIDO.fullmatch(repo) and ".." not in repo and (r := api(f"/repos/{repo}")):
            lido = normal(repo) in normal(evidencia) and normal(r["full_name"]) == normal(repo)
            return _ficha(r, "confirmado" if lido else "provavel")
        if ferramenta.get("tipo") in ("servico", "tecnica"):
            return {"situacao": ferramenta["tipo"]}
        nome = re.sub(r"[^\w .-]", " ", ferramenta["nome"])[:60].strip()
        if len(normal(nome)) < 3:
            return {"situacao": "nao_encontrado"}
        busca = urllib.parse.quote(f"{nome} in:name")
        achados = (api(f"/search/repositories?q={busca}&sort=stars&per_page=5") or {}).get("items", [])
        iguais = [r for r in achados if normal(r["name"]) == normal(nome) and r["stargazers_count"] >= MIN_ESTRELAS]
        return _ficha(iguais[0], "provavel") if iguais else {"situacao": "nao_encontrado"}
    except SemConsulta as e:
        return {"situacao": "sem_consulta", "motivo": str(e)}
