"""Processa um post do começo ao fim, num processo separado do servidor.

Recebe {"link", "refazer", "sessao"} pela entrada padrão e emite uma linha JSON por avanço."""
import json
import os
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path[:0] = [str(AQUI), str(AQUI.parent / ".claude/skills/ledor-reels/scripts")]
import baixar  # noqa: E402
import claude  # noqa: E402
import github  # noqa: E402
import ia  # noqa: E402
import ledor  # noqa: E402
import leitura  # noqa: E402
import links  # noqa: E402
import nota  # noqa: E402
import quadros  # noqa: E402

RAIZ = AQUI.parent
TRABALHO, BIBLIOTECA = RAIZ / "trabalho", RAIZ / "biblioteca"


def emitir(**dados) -> None:
    print(json.dumps(dados, ensure_ascii=False), flush=True)


def obter(post: links.Post, cookies: str | None) -> dict:
    """Tenta sem a conta e só usa a sessão quando faz diferença, para expor menos a conta da pessoa."""
    pasta = TRABALHO / post.id
    try:
        dados = baixar.baixar(post, pasta)
    except baixar.PrecisaLogin:
        if not cookies:
            raise
        emitir(etapa="baixar", texto="O post pede login: usando a conta conectada")
        dados = baixar.baixar(post, pasta, cookies)
        if dados["sessao_vencida"]:
            emitir(aviso=f"A sessão do {post.rede} venceu. Desconecte e conecte de novo.")
        return dados | {"com_conta": True}
    menor = min((i["largura"] for i in dados["itens"] if i["tipo"] == "video"), default=9999)
    if cookies and menor < 700:
        emitir(etapa="baixar", texto="A versão pública tem baixa resolução: tentando com a conta conectada")
        try:
            melhor = baixar.baixar(post, TRABALHO / "com-conta" / post.id, cookies)
            largura = min((i["largura"] for i in melhor["itens"] if i["tipo"] == "video"), default=0)
            if largura > menor:
                return melhor | {"com_conta": True}
        except (baixar.PrecisaLogin, RuntimeError, OSError) as e:
            emitir(aviso=f"Usei a versão pública, em baixa resolução. Com a conta: {e}")
    return dados | {"com_conta": False}


def transcrever(videos: list[tuple[int, Path]], varios: bool) -> list[dict]:
    if not videos:
        return []
    from faster_whisper import WhisperModel
    modelo = WhisperModel("turbo", device="auto", compute_type="auto")
    falas = []
    for n, video in videos:
        trechos, _ = modelo.transcribe(str(video), vad_filter=True, vad_parameters={"min_silence_duration_ms": 500},
                                       condition_on_previous_text=False,
                                       hotwords="Claude Code, skill, MCP, GitHub, Anthropic, Cursor, Codex, plugin, prompt")
        for t in trechos:
            quando = (f"item {n}, " if varios else "") + leitura.mmss(t.start)
            falas.append({"quando": quando, "texto": t.text.strip()})
    return falas


def processar(pedido: dict) -> str:
    inicio = time.time()
    emitir(etapa="link", texto="Conferindo o link")
    post = links.validar(pedido["link"])
    destino = BIBLIOTECA / post.id
    if not pedido.get("refazer") and nota.atual(destino):
        return post.id
    tempos, marco = {}, [time.time()]

    def medir(nome):
        tempos[nome], marco[0] = round(time.time() - marco[0], 1), time.time()
    emitir(etapa="baixar", texto="Conferindo duração e baixando")
    dados = obter(post, (pedido.get("sessao") or {}).get(post.rede))
    itens = dados.pop("itens")
    varios = len(itens) > 1
    so_imagem = all(i["tipo"] == "imagem" for i in itens)
    medir("baixar")

    emitir(etapa="ler", texto="Escolhendo os quadros mais nítidos")
    som = [(n, Path(i["arquivo"])) for n, i in enumerate(itens, 1) if i["tipo"] == "video" and i["som"]]
    falas, falha = [], []

    def ouvir():
        try:
            falas.extend(transcrever(som, varios))
        except Exception as e:  # repassado à linha principal logo depois do join
            falha.append(e)
    ouvinte = threading.Thread(target=ouvir)
    ouvinte.start()
    todos = []
    for n, i in enumerate(itens, 1):
        arquivo = Path(i["arquivo"])
        todos += ([quadros.Quadro(arquivo, None, n)] if i["tipo"] == "imagem"
                  else quadros.extrair(arquivo, arquivo.parent / "quadros", n))
    if so_imagem:
        # Todas as fotos vão para a IA: não é preciso esperar o OCR, que só serve para conferir a resposta.
        leitor = ThreadPoolExecutor(1)
        ocr = leitor.submit(quadros.ler_todos, todos)
        leitor.shutdown(wait=False)
        esperar_ocr, escolhidos = ocr.result, todos
    else:
        quadros.ler_todos(todos, lambda feitos: emitir(etapa="ler", texto=f"Lendo a tela: {feitos} de {len(todos)}",
                                                       parte=feitos / len(todos)))
        medir("tela")
        if ouvinte.is_alive():
            emitir(etapa="ler", texto="Terminando a transcrição da fala")
        ouvinte.join()
        if falha:
            raise RuntimeError(f"A transcrição falhou: {falha[0]}")
        medir("espera_da_fala")
        fixos = [q for q in todos if q.tempo is None]
        moveis = [q for q in todos if q.tempo is not None]
        vagas = max(leitura.MAX_IMAGENS - len(fixos), min(len(moveis), 6))
        escolhidos = fixos + (quadros.escolher(moveis, vagas, " ".join(f["texto"] for f in falas)) if moveis else [])
        escolhidos.sort(key=lambda q: (q.item, q.tempo or 0))

        def esperar_ocr():
            pass

    def ocr_pronto():
        medir("claude")
        emitir(etapa="links", texto="Conferindo nomes, repositórios e comandos")
        esperar_ocr()

    emitir(etapa="entender", texto=f"O {ia.nome()} está lendo o post")
    lido = leitura.interpretar(dados, falas, escolhidos, todos, varios, esperar_ocr=ocr_pronto)
    medir("conferir")

    emitir(etapa="links", texto="Procurando os repositórios no GitHub")
    evidencia = "\n".join([dados["legenda"], *(t["texto"] for q in todos for t in q.textos if t["nota"] >= 0.6),
                           *(f["texto"] for f in falas)])
    itens_lidos = [i for s in lido["secoes"] for i in s["itens"]]
    github.procurar_todos(itens_lidos, evidencia + "\n" + "\n".join(i["repo"] for i in itens_lidos if "repo" not in i.get("duvida", [])))
    medir("github")

    salvar(destino, dados | {"data": date.today().isoformat(), "falas": falas, "leitura": lido,
                             "imagens": [{"arquivo": q.arquivo.name, "quando": leitura.rotulo(q, varios)} for q in escolhidos],
                             "segundos": round(time.time() - inicio), "tempos": tempos,
                             "ia": ia.nome(), "uso": ia.somar(ia.GASTO)}, escolhidos)
    return post.id


def _limpar(v):
    if isinstance(v, str):
        return nota.limpo(v, 20000)
    if isinstance(v, list):
        return [_limpar(x) for x in v]
    return {k: _limpar(x) for k, x in v.items()} if isinstance(v, dict) else v


def salvar(destino: Path, resultado: dict, escolhidos: list) -> None:
    resultado = _limpar(resultado)
    novo = destino.with_name("_novo-" + destino.name)
    shutil.rmtree(novo, ignore_errors=True)
    novo.mkdir(parents=True)
    for q in escolhidos:
        shutil.copyfile(q.arquivo, novo / q.arquivo.name)
    (novo / "resultado.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
    texto = nota.markdown(resultado)  # antes de trocar a pasta: se falhar, o resultado antigo continua inteiro
    if destino.exists():
        shutil.rmtree(destino)
    os.replace(novo, destino)
    temp = destino.with_name(destino.name + ".tmp")
    temp.write_text(texto, encoding="utf-8")
    os.replace(temp, destino.with_name(destino.name + ".md"))


ESPERADOS = (links.LinkRecusado, baixar.Recusado, claude.ErroClaude)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    pedido = json.loads(sys.stdin.buffer.readline())
    lido = None
    try:
        lido = processar(pedido)
    except ESPERADOS as e:
        emitir(erro=str(e), tipo="recusado" if not isinstance(e, claude.ErroClaude) else "claude")
    except baixar.PrecisaLogin as e:
        emitir(erro=str(e), tipo="login")
    except Exception as e:
        import traceback
        traceback.print_exc()
        emitir(erro=f"Algo falhou: {e}", tipo="falha")
    try:
        presos = ledor.podar(lido)
    except (ledor.Erro, OSError) as e:
        presos = [str(e)]
    if presos:
        emitir(aviso="Não consegui apagar tudo dos posts antigos: " + "; ".join(presos))
    if lido:
        emitir(pronto=lido)
    return 0


if __name__ == "__main__":
    sys.exit(main())
