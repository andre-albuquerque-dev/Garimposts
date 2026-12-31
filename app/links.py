"""Aceita só posts das três redes e reconstrói o endereço a partir do ID; nada do texto colado é repassado."""
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

YOUTUBE = {"youtube.com", "www.youtube.com", "m.youtube.com"}
INSTAGRAM = {"instagram.com", "www.instagram.com", "m.instagram.com"}
TIKTOK = {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}
TIKTOK_CURTO = {"vm.tiktok.com", "vt.tiktok.com"}


class LinkRecusado(Exception):
    pass


@dataclass(frozen=True)
class Post:
    rede: str
    codigo: str
    url: str

    @property
    def id(self) -> str:
        return f"{self.rede}-{self.codigo}"


def _partes(texto: str) -> tuple[str, str]:
    if len(texto) > 2000 or re.search(r"[\s\\\x00-\x1f\x7f]", texto) or not texto.isascii():
        raise LinkRecusado("Isso não parece um link válido. Cole só o endereço do post.")
    if "://" not in texto:
        texto = "https://" + texto
    try:
        u = urlsplit(texto)
        porta = u.port
    except ValueError as e:
        raise LinkRecusado("Isso não parece um link válido.") from e
    if u.scheme != "https" or porta or "@" in u.netloc or ":" in u.netloc:
        raise LinkRecusado("Só aceito links https comuns, sem porta nem usuário no endereço.")
    return (u.hostname or "").lower(), u.path


def rede_de(texto: str) -> str | None:
    host = _partes(texto.strip())[0]
    return "instagram" if host in INSTAGRAM else "tiktok" if host in TIKTOK | TIKTOK_CURTO else None


def _seguir(url: str) -> str | None:
    """Pede só o cabeçalho e devolve o destino do redirecionamento, sem segui-lo."""
    class Parado(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a):
            return None
    try:
        with urllib.request.build_opener(Parado).open(
                urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15):
            return None
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308):
            return e.headers.get("Location")
        raise LinkRecusado(f"O TikTok recusou o link curto (código {e.code}).") from e
    except OSError as e:
        raise LinkRecusado("Não consegui abrir o link curto do TikTok. Confira a internet.") from e


def validar(texto: str, seguir=_seguir, saltos: int = 3) -> Post:
    host, caminho = _partes(texto.strip())
    if host in YOUTUBE:
        if m := re.fullmatch(r"/shorts/([\w-]{11})/?", caminho, re.A):
            return Post("youtube", m[1], f"https://www.youtube.com/shorts/{m[1]}")
        raise LinkRecusado("Do YouTube, só leio Shorts (youtube.com/shorts/…). Vídeos comuns são bloqueados.")
    if host == "youtu.be":
        raise LinkRecusado("Do YouTube, só leio Shorts. Use o link no formato youtube.com/shorts/…")
    if host in INSTAGRAM:
        if m := re.fullmatch(r"/(?:[\w.]+/)?(p|reel|reels|tv)/([\w-]{5,40})/?", caminho, re.A):
            tipo = "p" if m[1] == "p" else "reel"
            return Post("instagram", m[2], f"https://www.instagram.com/{tipo}/{m[2]}/")
        raise LinkRecusado("Do Instagram, aceito links de Reel ou de post (instagram.com/reel/… ou /p/…).")
    if host in TIKTOK_CURTO or (host in TIKTOK and re.fullmatch(r"/t/\w+/?", caminho, re.A)):
        if not re.fullmatch(r"/(t/)?\w+/?", caminho, re.A) or not saltos:
            raise LinkRecusado("Link curto do TikTok inválido.")
        origem = f"https://{host}{caminho}"
        destino = seguir(origem)
        if not destino:
            raise LinkRecusado("O link curto do TikTok não leva a um vídeo.")
        destino = urljoin(origem, destino)
        if _partes(destino)[0] not in TIKTOK | TIKTOK_CURTO:
            raise LinkRecusado("O link curto levava para fora do TikTok e foi bloqueado.")
        return validar(destino, seguir, saltos - 1)
    if host in TIKTOK:
        if m := re.fullmatch(r"/@[\w.-]*/video/(\d{8,25})/?", caminho, re.A):
            return Post("tiktok", m[1], f"https://www.tiktok.com/@_/video/{m[1]}")
        if "/photo/" in caminho:
            raise LinkRecusado("Posts de fotos do TikTok ainda não são lidos, só vídeos.")
        raise LinkRecusado("Do TikTok, aceito links de vídeo (tiktok.com/@perfil/video/…).")
    raise LinkRecusado("Só aceito links do YouTube Shorts, Instagram e TikTok.")
