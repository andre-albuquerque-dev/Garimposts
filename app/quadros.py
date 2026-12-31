"""Escolhe os quadros mais nítidos do vídeo e lê o texto deles com OCR local."""
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import av
import numpy as np
from PIL import Image

MAX_QUADROS = 60
LEITORES = 5  # medido num processador de 12 núcleos: acima disso não acelera
_local = threading.local()
_na_placa = threading.Lock()  # duas leituras ao mesmo tempo na placa de vídeo derrubam o programa


@dataclass
class Quadro:
    arquivo: Path
    tempo: float | None  # None em foto
    item: int = 1
    textos: list = field(default_factory=list)  # [{texto, nota, caixa(0..1)}]


def nitidez(cinza: np.ndarray) -> float:
    c = cinza.astype(np.float32)
    lap = 4 * c[1:-1, 1:-1] - c[:-2, 1:-1] - c[2:, 1:-1] - c[1:-1, :-2] - c[1:-1, 2:]
    return float(lap.var())


def extrair(video: Path, pasta: Path, item: int = 1) -> list[Quadro]:
    """Divide o vídeo em trechos (corte de cena ou ~1 s) e guarda o quadro mais nítido de cada um."""
    pasta.mkdir(parents=True, exist_ok=True)
    quadros, minis = [], []
    with av.open(str(video), options={"protocol_whitelist": "file"}) as c:
        fluxo = c.streams.video[0]
        fluxo.thread_type = "AUTO"
        duracao = float(c.duration or 0) / av.time_base
        trecho = max(1.0, duracao / MAX_QUADROS)
        proximo, inicio, ref, melhor = 0.0, 0.0, None, None

        def guardar():
            if melhor:
                destino = pasta / f"q{item:02d}-{len(quadros) + 1:03d}.jpg"
                melhor[2].save(destino, quality=93)
                quadros.append(Quadro(destino, melhor[1], item))
                minis.append(melhor[3])

        for f in c.decode(fluxo):
            t = float(f.time or 0)
            if t < proximo:
                continue
            proximo = t + 0.2
            img = f.to_image()
            if getattr(f, "rotation", 0):
                img = img.rotate(f.rotation, expand=True)
            mini = np.asarray(img.convert("L").resize((64, 64)), np.float32)
            if ref is not None and (np.abs(mini - ref).mean() > 14 or t - inicio >= trecho):
                guardar()
                ref = melhor = None
            if ref is None:
                ref, inicio = mini, t
            larg = min(540, img.width)
            nota = nitidez(np.asarray(img.convert("L").resize((larg, max(3, img.height * larg // img.width)))))
            if melhor is None or nota > melhor[0]:
                melhor = (nota, t, img, mini)
        guardar()
    return enxugar(quadros, minis)


def enxugar(quadros: list, minis: list, limite: int = MAX_QUADROS) -> list:
    """Se passar do limite, descarta os quadros mais parecidos com o anterior, em qualquer ponto do vídeo."""
    quadros, minis = list(quadros), list(minis)
    while len(quadros) > limite:
        i = min(range(1, len(quadros)), key=lambda i: np.abs(minis[i] - minis[i - 1]).mean())
        del quadros[i], minis[i]
    return quadros


def _placa() -> bool:
    import onnxruntime
    return "DmlExecutionProvider" in onnxruntime.get_available_providers()


def _leitor(guarda):
    if not hasattr(guarda, "ocr"):
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
        guarda.ocr = RapidOCR(params={
            "Rec.lang_type": LangRec.LATIN, "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE,
            "Global.log_level": "error", "EngineConfig.onnxruntime.use_dml": _placa(), "EngineConfig.onnxruntime.intra_op_num_threads": 2,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1})
    return guarda.ocr


def ocr(img: Image.Image) -> list[dict]:
    pixels = np.asarray(img.convert("RGB"))[:, :, ::-1]
    if _placa():
        with _na_placa:
            r = _leitor(_leitor)(pixels)
    else:
        r = _leitor(_local)(pixels)
    saida = []
    for texto, nota, caixa in zip(r.txts or [], r.scores or [], r.boxes if r.boxes is not None else []):
        xs, ys = [p[0] / img.width for p in caixa], [p[1] / img.height for p in caixa]
        saida.append({"texto": texto, "nota": round(float(nota), 3),
                      "caixa": [round(float(v), 4) for v in (min(xs), min(ys), max(xs), max(ys))]})
    return saida


def ler_todos(quadros: list[Quadro], avancar=lambda feitos: None) -> None:
    def um(q):
        with Image.open(q.arquivo) as img:
            q.textos = ocr(img)
    with ThreadPoolExecutor(LEITORES) as ex:
        for n, _ in enumerate(ex.map(um, quadros), 1):
            avancar(n)


def normal(texto: str) -> str:
    return re.sub(r"[^\w]+", "", texto.casefold())


def parecido(a: str, b: str) -> float:
    a, b = normal(a), normal(b)
    return SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def escolher(quadros: list[Quadro], quantos: int, falado: str = "") -> list[Quadro]:
    """Prioriza texto que ainda não foi visto nem falado (é onde se esconde o nome da ferramenta) e espalha no tempo."""
    if len(quadros) <= quantos:
        return quadros
    vistas = {normal(p) for p in falado.split()}
    escolhidos = {0, len(quadros) - 1}

    def letreiros(q: Quadro) -> set:
        """Títulos em maiúsculas, como "PASSO UM": marcam o assunto da cena e valem mesmo que também sejam falados."""
        return {"#" + normal(t["texto"]) for t in q.textos
                if t["nota"] >= 0.8 and t["texto"].isupper() and len(normal(t["texto"])) > 3}

    # Quando a própria legenda do vídeo é toda em maiúsculas, isso não distingue letreiro nenhum.
    com_letreiro = sum(bool(letreiros(q)) for q in quadros) <= len(quadros) / 3

    def palavras(q: Quadro) -> set:
        soltas = {normal(p) for t in q.textos if t["nota"] >= 0.6 for p in re.split(r"[\s/]+", t["texto"])
                  if len(normal(p)) > 2}
        return soltas | letreiros(q) if com_letreiro else soltas

    for i in escolhidos:
        vistas |= palavras(quadros[i])
    while len(escolhidos) < quantos:
        def valor(i):
            novas = sum(min(len(p), 12) for p in palavras(quadros[i]) - vistas)
            return min(novas, 60) / 60 + 1.5 * min(abs(i - j) for j in escolhidos) / len(quadros)
        i = max((i for i in range(len(quadros)) if i not in escolhidos), key=valor)
        escolhidos.add(i)
        vistas |= palavras(quadros[i])
    return [quadros[i] for i in sorted(escolhidos)]
