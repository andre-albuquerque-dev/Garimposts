"""Baixa um post já validado: confere os dados antes do download e o arquivo depois.

Uso interno: `python baixar.py` recebe {"link", "pasta", "cookies"} em JSON pela entrada padrão."""
import io
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import links  # noqa: E402

LIMITE_S = {"youtube": 180, "instagram": 600, "tiktok": 600}
LIMITE_BYTES = 300 * 1024 * 1024
LIMITE_IMAGEM = 25 * 1024 * 1024
LIMITE_ITENS = 25
CDN_IMAGEM = (".cdninstagram.com", ".fbcdn.net")


class Recusado(Exception):
    """O post fere uma regra de proteção; tentar com login não muda isso."""


class PrecisaLogin(Exception):
    pass


def conferir_dados(rede: str, info: dict) -> list[dict]:
    """Regras aplicadas antes de baixar qualquer mídia."""
    itens = info.get("entries") if info.get("_type") == "playlist" else [info]
    itens = list(itens or [])
    if not itens or None in itens or len(itens) != (info.get("playlist_count") or len(itens)):
        raise PrecisaLogin("O post veio incompleto.")
    if len(itens) > LIMITE_ITENS:
        raise Recusado(f"O post tem {len(itens)} itens; o limite é {LIMITE_ITENS}.")
    total = 0
    for i in itens:
        if i.get("is_live") or i.get("live_status") in ("is_live", "is_upcoming", "post_live"):
            raise Recusado("Transmissões ao vivo são bloqueadas.")
        total += i.get("duration") or 0
    if rede == "youtube":
        i = itens[0]
        if len(itens) != 1 or i.get("media_type") not in (None, "short"):
            raise Recusado("Esse vídeo do YouTube não é um Short.")
        if not i.get("duration"):
            raise Recusado("O YouTube não informou a duração, então não baixei o vídeo.")
        if (i.get("width") or 0) > (i.get("height") or 0):
            raise Recusado("Esse vídeo do YouTube é horizontal, não é um Short.")
    if total > LIMITE_S[rede]:
        raise Recusado(f"O vídeo tem {int(total) // 60} min {int(total) % 60} s; "
                       f"o limite é {LIMITE_S[rede] // 60} minutos.")
    return itens


def melhor_imagem(item: dict) -> str:
    """A lista mistura a imagem inteira com cortes quadrados (stp=c...), que perdem texto das bordas."""
    candidatas = item.get("thumbnails") or []
    if not candidatas:
        raise PrecisaLogin("O Instagram não entregou uma das imagens.")
    # Em empate (tamanho não informado), vale a última: o yt-dlp ordena da pior para a melhor.
    return max(enumerate(candidatas), key=lambda c: (
        not re.search(r"[?&]stp=c\d", c[1]["url"]),
        (c[1].get("width") or 0) * (c[1].get("height") or 0), c[0]))[1]["url"]


def conferir_cdn(url: str) -> str:
    u = urlsplit(url)
    if u.scheme != "https" or not (u.hostname or "").endswith(CDN_IMAGEM):
        raise Recusado("A imagem apontava para um endereço fora do Instagram e foi bloqueada.")
    return url


class _SoCdn(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        conferir_cdn(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def baixar_imagem(url: str, destino: Path) -> None:
    pedido = urllib.request.Request(conferir_cdn(url), headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.build_opener(_SoCdn).open(pedido, timeout=60) as r:
        dados = r.read(LIMITE_IMAGEM + 1)
    if len(dados) > LIMITE_IMAGEM:
        raise Recusado("Uma das imagens passa do limite de tamanho.")
    regravar_imagem(dados, destino)


def regravar_imagem(dados: bytes, destino: Path) -> None:
    """Só os pixels passam adiante: metadados e qualquer conteúdo escondido no arquivo ficam para trás."""
    from PIL import Image, UnidentifiedImageError
    Image.MAX_IMAGE_PIXELS = 30_000_000
    try:
        img = Image.open(io.BytesIO(dados), formats=("JPEG", "PNG", "WEBP"))
        if img.width * img.height > Image.MAX_IMAGE_PIXELS:
            raise Recusado("Uma das imagens tem dimensões exageradas.")
        img = img.convert("RGB")
        limpa = Image.new("RGB", img.size)  # imagem nova: comentários e metadados do original não acompanham
        limpa.paste(img)
        limpa.save(destino, "JPEG", quality=95)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as e:
        raise Recusado("Um dos arquivos dizia ser imagem, mas não é.") from e


def conferir_video(arquivo: Path, limite_s: float) -> dict:
    """Só MP4/WebM de verdade: uma playlist disfarçada faria o ffmpeg abrir outros endereços."""
    p = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                        "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm", "-show_entries",
                        "format=duration:stream=codec_type,width,height", "-of", "json", str(arquivo.resolve())],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if p.returncode:
        raise Recusado("O arquivo baixado não é um vídeo válido e foi descartado.")
    d = json.loads(p.stdout)
    videos = [s for s in d.get("streams", []) if s.get("codec_type") == "video"]
    duracao = float(d.get("format", {}).get("duration") or 0)
    if not videos:
        raise Recusado("O arquivo baixado não tem imagem de vídeo.")
    if not 0 < duracao <= limite_s + 2:
        raise Recusado("A duração real do vídeo passa do limite ou não pôde ser medida.")
    if max(videos[0].get("width", 0), videos[0].get("height", 0)) > 4096:
        raise Recusado("O vídeo tem dimensões exageradas.")
    return {"duracao": duracao, "som": any(s.get("codec_type") == "audio" for s in d["streams"]),
            "largura": videos[0].get("width"), "altura": videos[0].get("height")}


class _Registro:
    def __init__(self):
        self.avisos = []

    def debug(self, _):
        pass

    info = debug

    def warning(self, m):
        self.avisos.append(m)

    error = warning


def _ydl(rede: str, cookies: str | None, registro: _Registro, destino: Path | None = None, gasto: dict | None = None):
    import yt_dlp

    def vigiar(p):
        gasto[p.get("filename")] = p.get("downloaded_bytes") or 0
        if sum(gasto.values()) > LIMITE_BYTES:
            raise Recusado("O download passou do limite de tamanho e foi interrompido.")
    # Só downloads feitos pelo próprio yt-dlp: os delegados ao ffmpeg escapariam da vigilância de tamanho.
    p = "[protocol~='^(https|m3u8_native|http_dash_segments)$']"
    op = {"quiet": True, "logger": registro, "noplaylist": True, "cachedir": False, "socket_timeout": 30, "retries": 3,
          "allowed_extractors": [f"^{rede}$"], "ignore_no_formats_error": rede == "instagram",
          "format": f"bv*{p}+ba{p}/b{p}", "format_sort": ["res:1080"], "merge_output_format": "mp4"}
    if cookies:
        op["cookiefile"] = io.StringIO(cookies)
    if destino:
        op |= {"outtmpl": {"default": str(destino / "video.%(ext)s")}, "progress_hooks": [vigiar],
               "max_filesize": LIMITE_BYTES}
    return yt_dlp.YoutubeDL(op)


def baixar(post: links.Post, pasta: Path, cookies: str | None = None) -> dict:
    from yt_dlp.utils import DownloadError
    registro, gasto = _Registro(), {}
    try:
        with _ydl(post.rede, cookies, registro) as y:
            info = y.extract_info(post.url, download=False)
        itens = conferir_dados(post.rede, info)
        shutil.rmtree(pasta, ignore_errors=True)
        pasta.mkdir(parents=True)
        saida, resta = [], LIMITE_S[post.rede]
        for n, item in enumerate(itens, 1):
            if not item.get("formats"):
                if post.rede != "instagram":
                    raise Recusado("Esse post não tem vídeo.")
                arquivo = pasta / f"slide-{n:02d}.jpg"
                baixar_imagem(melhor_imagem(item), arquivo)
                saida.append({"arquivo": str(arquivo), "tipo": "imagem"})
                continue
            destino = pasta / f"video-{n:02d}" if len(itens) > 1 else pasta
            destino.mkdir(exist_ok=True)
            with _ydl(post.rede, cookies, registro, destino, gasto) as y:
                y.process_ie_result(item, download=True)
            videos = list(destino.glob("video.*"))
            if len(videos) != 1 or videos[0].suffix not in (".mp4", ".webm", ".mkv", ".mov"):
                raise Recusado("O download não gerou um vídeo único (pode ter passado do limite de tamanho).")
            dados = conferir_video(videos[0], resta)
            resta -= dados["duracao"]
            saida.append({"arquivo": str(videos[0]), "tipo": "video"} | dados)
    except DownloadError as e:
        shutil.rmtree(pasta, ignore_errors=True)
        if isinstance((e.exc_info or [None, None])[1], Recusado):
            raise e.exc_info[1] from e
        raise _traduzir(str(e)) from e
    except BaseException:
        shutil.rmtree(pasta, ignore_errors=True)
        raise
    # Lista fixa de campos: o info completo do yt-dlp pode carregar os cookies da sessão.
    return {"id": post.id, "url": post.url, "rede": post.rede, "titulo": info.get("title") or "",
            "autor": info.get("uploader") or info.get("channel") or "", "publicado": info.get("upload_date") or "",
            "legenda": info.get("description") or "", "itens": saida,
            "sessao_vencida": any("no longer valid" in a for a in registro.avisos)}


def _traduzir(erro: str) -> Exception:
    if re.search(r"log ?in|cookies|rate-limit|empty media|private|not available|no csrf|not granting|10204|status code", erro, re.I):
        return PrecisaLogin("A plataforma não liberou o post sem login, ou ele foi apagado.")
    return RuntimeError("Falha no download: " + re.sub(r"\x1b\[[\d;]*m", "", erro)[:300])


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    d = json.loads(sys.stdin.buffer.read())
    try:
        post = links.validar(d["link"])
        print(json.dumps(baixar(post, Path(d["pasta"]) / post.id, d.get("cookies")), ensure_ascii=False))
    except (links.LinkRecusado, Recusado, PrecisaLogin, RuntimeError, OSError) as e:
        print(json.dumps({"erro": str(e), "login": isinstance(e, PrecisaLogin)}, ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
