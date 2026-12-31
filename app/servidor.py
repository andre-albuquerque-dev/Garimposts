"""Interface local do Garimposts. Só responde a este computador e só à própria página."""
import hmac
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RAIZ = AQUI.parent
sys.path[:0] = [str(AQUI), str(RAIZ / ".claude/skills/ledor-reels/scripts")]
import ia  # noqa: E402
import ledor  # noqa: E402
import links  # noqa: E402
import login  # noqa: E402
import nota  # noqa: E402
import prompt  # noqa: E402
from processo import SEM_JANELA, Processo  # noqa: E402

PORTA = 47615
LIMITE_TAREFA_S = 20 * 60
BIBLIOTECA = RAIZ / "biblioteca"
ESTATICOS = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
             "/app.css": ("app.css", "text/css; charset=utf-8"), **{f"/{n}.svg": (f"{n}.svg", "image/svg+xml") for n in ("icone", "instagram", "tiktok")}}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
ID = r"[A-Za-z0-9_-]{1,80}"
EXTENSAO = "chrome-extension://ikmapmdfbgjjilhgegilmfmpmfkjpdcm"  # definido pela "key" de extensao/manifest.json
VALIDADE_CODIGO_S = 5 * 60


class Aviso(Exception):
    pass


class Central:
    """Guarda a tarefa em andamento e o login em andamento; uma de cada por vez."""

    def __init__(self):
        self.trava, self.criando = threading.Lock(), threading.Lock()
        self.tarefa = {"situacao": "parada"}
        self.entrando, self.erro_login = None, ""
        self._proc = self._janela = None
        self._codigo = ("", "", 0.0)
        self.ia_entrando, self.erro_ia, self._ia_proc = None, "", None

    def ler(self, link: str, refazer: bool) -> None:
        with self.trava:
            if self.tarefa["situacao"] == "lendo":
                raise Aviso("Já estou lendo um post. Espere terminar ou cancele.")
            self.tarefa = {"situacao": "lendo", "etapa": "link", "texto": "Conferindo o link", "avisos": []}
        threading.Thread(target=self._ler, args=(link, refazer), daemon=True).start()

    def _mudar(self, **k):
        with self.trava:
            self.tarefa = self.tarefa | k

    def _ler(self, link: str, refazer: bool) -> None:
        proc = None
        try:
            rede = links.rede_de(link)
            sessao = {}
            if rede in login.REDES:
                try:
                    sessao = {rede: login.cookies_de(rede)}
                except login.ErroLogin as e:
                    self._mudar(avisos=[str(e)])
            registro = RAIZ / "trabalho" / "erros.log"
            registro.parent.mkdir(exist_ok=True)
            with registro.open("wb") as erros:
                proc = Processo([sys.executable, "-I", "-X", "utf8", AQUI / "trabalhador.py"], LIMITE_TAREFA_S,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=erros,
                                env=ledor.ambiente(), cwd=RAIZ / "trabalho", creationflags=SEM_JANELA)
                with self.trava:
                    self._proc = proc
                proc.p.stdin.write(json.dumps({"link": link, "refazer": refazer, "sessao": sessao}).encode() + b"\n")
                proc.p.stdin.close()
                for bruto in proc.p.stdout:
                    self._receber(json.loads(bruto))
                proc.p.wait()
            if self.tarefa["situacao"] == "lendo":
                self._mudar(situacao="erro", tipo="falha", texto="A leitura passou de 20 minutos e foi interrompida."
                            if proc.estourou else "A leitura parou antes do fim. Detalhes em trabalho/erros.log")
        except Exception as e:
            if self.tarefa["situacao"] == "lendo":
                self._mudar(situacao="erro", tipo="falha", texto=f"Algo falhou: {e}")
        finally:
            with self.trava:
                self._proc = None
            if proc:
                proc.fechar()

    def _receber(self, d: dict) -> None:
        if "aviso" in d:
            self._mudar(avisos=[*self.tarefa["avisos"], d["aviso"]])
        elif "erro" in d:
            self._mudar(situacao="erro", texto=d["erro"], tipo=d["tipo"])
        elif "pronto" in d:
            self._mudar(situacao="pronta", id=d["pronto"])
        elif "etapa" in d:
            self._mudar(etapa=d["etapa"], texto=d["texto"], parte=d.get("parte"))

    def prompt(self, ident: str) -> dict:
        """Guardado na pasta do post: some junto com ele e abre de novo sem gastar o plano."""
        post = nota.atual(BIBLIOTECA / ident)
        if not post:
            raise Aviso("Este post não está mais guardado. Leia o link de novo.")
        if not self.criando.acquire(blocking=False):
            raise Aviso("Já estou criando um prompt. Espere terminar.")
        try:
            feito = prompt.criar(post)
            if nota.atual(BIBLIOTECA / ident) == post:  # pode ter sido relido ou descartado enquanto isso
                temp = BIBLIOTECA / ident / "prompt.tmp"
                temp.write_text(json.dumps(feito, ensure_ascii=False), encoding="utf-8")
                os.replace(temp, temp.with_suffix(".json"))
            return feito
        except ia.ErroIA as e:
            raise Aviso(str(e)) from e
        except OSError as e:
            raise Aviso(f"Não consegui criar o prompt: {e}") from e
        finally:
            self.criando.release()

    def cancelar(self) -> None:
        with self.trava:
            if self.tarefa["situacao"] == "lendo" and self._proc:
                self.tarefa = {"situacao": "parada"}
                self._proc.matar()

    def codigo(self, rede: str) -> str:
        """Vale para uma entrega: prova que o pedido nasceu num clique nesta página."""
        with self.trava:
            self._codigo = (secrets.token_urlsafe(32), rede, time.monotonic() + VALIDADE_CODIGO_S)
            return self._codigo[0]

    def receber_sessao(self, rede: str, codigo: str, cookies) -> None:
        with self.trava:
            if self.entrando:
                raise Aviso("Há uma janela de login aberta. Termine nela ou feche-a antes.")
            certo, da_rede, ate = self._codigo
            if not certo or not hmac.compare_digest(codigo.encode(), certo.encode()):
                raise Aviso("Este pedido já foi usado. Feche o aviso e clique de novo em conectar.")
            self._codigo = ("", "", 0.0)
        if da_rede != rede or time.monotonic() > ate:
            raise Aviso("O pedido venceu. Clique de novo em conectar.")
        try:
            login.receber(rede, cookies)
        except login.ErroLogin as e:
            raise Aviso(str(e)) from e
        except OSError as e:
            raise Aviso(f"O Windows não deixou guardar a sessão: {e}") from e

    def conectar(self, rede: str) -> None:
        with self.trava:
            if self.entrando:
                raise Aviso("Já há uma janela de login aberta. Termine nela ou feche-a.")
            self.entrando, self.erro_login = rede, ""
        threading.Thread(target=self._conectar, args=(rede,), daemon=True).start()

    def _conectar(self, rede: str) -> None:
        try:
            login.conectar(rede)
        except Exception as e:
            self.erro_login = str(e)
        finally:
            self.entrando = None

    def escolher_ia(self, qual: str) -> None:
        try:
            if not ia.conectada(qual):
                raise Aviso(f"O {ia.NOMES[qual]} ainda não está conectado.")
            with self.trava:
                if self.tarefa["situacao"] == "lendo":
                    raise Aviso("Espere a leitura terminar para trocar de IA.")
                ia.escolher(qual)
        except (ia.ErroIA, OSError) as e:
            raise Aviso(str(e)) from e

    def entrar_ia(self, qual: str) -> None:
        with self.trava:
            if self.ia_entrando:
                raise Aviso("Já há um login de IA aberto. Termine nele ou cancele.")
            self.ia_entrando, self.erro_ia = qual, ""
        threading.Thread(target=self._entrar_ia, args=(qual,), daemon=True).start()

    def _entrar_ia(self, qual: str) -> None:
        def abriu(proc):
            self._ia_proc = proc
        try:
            ia.entrar(qual, abriu)
            self.escolher_ia(qual)
        except Exception as e:
            self.erro_ia = str(e)
        finally:
            self._ia_proc = self.ia_entrando = None

    def cancelar_ia(self) -> None:
        if proc := self._ia_proc:
            proc.matar()

    def chave_gemini(self, chave: str) -> None:
        """A chave só entra: nenhuma resposta, estado ou registro a devolve."""
        try:
            ia.guardar_chave(chave)
        except (ia.ErroIA, OSError) as e:
            raise Aviso(str(e)) from e
        self.escolher_ia("gemini")

    def apagar_gemini(self) -> None:
        with self.trava:
            if self.tarefa["situacao"] == "lendo" and ia.escolhida() == "gemini":
                raise Aviso("Espere a leitura terminar para desconectar o Gemini.")
            ia.apagar_chave()
            if ia.escolhida() == "gemini":
                ia.escolher("claude")

    def estado(self) -> dict:
        entrando = self.ia_entrando  # antes da escolha: o login pode terminar entre as duas leituras
        escolhida = ia.escolhida()
        return {"ia": {"escolhida": escolhida, "nome": ia.NOMES[escolhida], "entrando": entrando, "erro": self.erro_ia},
                "tarefa": self.tarefa, "contas": login.situacao(), "entrando": self.entrando,
                "erro_login": self.erro_login}


def abrir_no_chrome(endereco: str) -> None:
    """No perfil normal da pessoa, onde a conta dela já está aberta."""
    try:
        subprocess.Popen([login.navegador(), endereco])
    except (login.ErroLogin, OSError) as e:
        raise Aviso(str(e)) from e



def abrir_post(ident: str) -> dict | None:
    post, feito = nota.atual(BIBLIOTECA / ident), BIBLIOTECA / ident / "prompt.json"
    if post and feito.is_file():
        post["prompt"] = json.loads(feito.read_text(encoding="utf-8"))
    return post


class Pedido(BaseHTTPRequestHandler):
    server_version, sys_version, timeout = "Garimposts", "", 20

    def log_message(self, *_):
        pass

    def _responder(self, codigo: int, corpo, tipo="application/json; charset=utf-8") -> None:
        if not isinstance(corpo, bytes):
            corpo = json.dumps(corpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        for nome, valor in {"Content-Type": tipo, "Content-Length": str(len(corpo)), "Cache-Control": "no-store",
                            "Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff",
                            "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                            "Cross-Origin-Resource-Policy": "same-origin",
                            "Cross-Origin-Opener-Policy": "same-origin"}.items():
            self.send_header(nome, valor)
        self.end_headers()
        self.wfile.write(corpo)

    def _da_extensao(self) -> bool:
        return (self.path == "/api/sessao" and self.headers.get_all("Origin") == [EXTENSAO]
                and self.headers.get_all("Host") == [f"127.0.0.1:{self.server.server_address[1]}"])

    def _permitido(self) -> bool:
        """Host exato barra DNS rebinding; origem e token barram pedidos feitos por outros sites abertos no navegador."""
        porta = self.server.server_address[1]
        if self.headers.get_all("Host") != [f"127.0.0.1:{porta}"]:
            return False
        if self.headers.get("Origin") not in (None, f"http://127.0.0.1:{porta}"):
            return False
        site = self.headers.get("Sec-Fetch-Site")
        if self.path in ESTATICOS:
            return self.path == "/" or site in (None, "same-origin", "none")
        if self.path.startswith("/midia/"):
            return site == "same-origin"
        return site in (None, "same-origin") and hmac.compare_digest(
            self.headers.get("X-Ledor", "").encode(), self.server.token.encode())

    def do_GET(self):
        if not self._permitido():
            return self._responder(403, {"erro": "Pedido bloqueado."})
        if self.path in ESTATICOS:
            nome, tipo = ESTATICOS[self.path]
            corpo = (AQUI / "pagina" / nome).read_bytes()
            return self._responder(200, corpo.replace(b"%TOKEN%", self.server.token.encode()) if nome == "index.html" else corpo, tipo)
        if self.path == "/api/estado":
            return self._responder(200, self.server.central.estado())
        if self.path == "/api/ia":  # separado do estado: pergunta a cada programa se há login, o que demora
            return self._responder(200, ia.situacao())
        if m := re.fullmatch(rf"/api/post/({ID})", self.path, re.A):
            if post := abrir_post(m[1]):
                return self._responder(200, post)
        elif m := re.fullmatch(rf"/midia/({ID})/(\d{{1,3}})", self.path, re.A):
            post = abrir_post(m[1]) or {}
            imagens = post.get("imagens", [])
            if int(m[2]) < len(imagens):
                nome = imagens[int(m[2])]["arquivo"]
                if re.fullmatch(r"[\w-]+\.jpg", nome, re.A):
                    return self._responder(200, (BIBLIOTECA / m[1] / nome).read_bytes(), "image/jpeg")
        self._responder(404, {"erro": "Não encontrado."})

    def do_POST(self):
        extensao = self._da_extensao()
        if not extensao and (self.path == "/api/sessao" or not self._permitido()):
            self.close_connection = True
            return self._responder(403, {"erro": "Pedido bloqueado."})
        tamanho = self.headers.get("Content-Length", "")
        if not tamanho.isdigit() or int(tamanho) > (262144 if extensao else 4096) or self.headers.get("Content-Type") != "application/json":
            self.close_connection = True
            return self._responder(400, {"erro": "Pedido inválido."})
        try:
            d = json.loads(self.rfile.read(int(tamanho)))
            if not isinstance(d, dict):
                raise ValueError
            c, rede = self.server.central, d.get("rede")
            if self.path == "/api/ler" and isinstance(d.get("link"), str):
                c.ler(d["link"], d.get("refazer") is True)
            elif self.path == "/api/prompt" and isinstance(d.get("id"), str) and re.fullmatch(ID, d["id"], re.A):
                return self._responder(200, c.prompt(d["id"]))
            elif self.path == "/api/ia" and d.get("ia") in ia.NOMES:
                c.escolher_ia(d["ia"])
            elif self.path == "/api/ia/entrar" and d.get("ia") in ("claude", "chatgpt", "grok"):
                c.entrar_ia(d["ia"])
            elif self.path == "/api/ia/cancelar":
                c.cancelar_ia()
            elif self.path == "/api/ia/chave" and isinstance(d.get("chave"), str):
                c.chave_gemini(d["chave"])
            elif self.path == "/api/ia/apagar-chave":
                c.apagar_gemini()
            elif self.path == "/api/cancelar":
                c.cancelar()
            elif extensao and rede in login.REDES and isinstance(d.get("codigo"), str):
                c.receber_sessao(rede, d["codigo"], d.get("cookies"))
            elif self.path == "/api/codigo" and rede in login.REDES:
                return self._responder(200, {"codigo": c.codigo(rede), "pasta": str(RAIZ / "extensao")})
            elif self.path == "/api/abrir-chrome" and rede in login.REDES:
                abrir_no_chrome(f"http://127.0.0.1:{self.server.server_address[1]}/#conectar-{rede}")
            elif self.path == "/api/conectar" and rede in ("instagram", "tiktok"):
                c.conectar(rede)
            elif self.path == "/api/desconectar" and rede in ("instagram", "tiktok"):
                login.desconectar(rede)
            else:
                return self._responder(404, {"erro": "Não encontrado."})
        except Aviso as e:
            return self._responder(409, {"erro": str(e)})
        except ValueError:
            return self._responder(400, {"erro": "Pedido inválido."})
        self._responder(200, {"ok": True})


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # no Windows, reutilizar deixaria outro programa ocupar a mesma porta

    def __init__(self, porta: int = PORTA):
        self.token, self.central = secrets.token_urlsafe(32), Central()
        super().__init__(("127.0.0.1", porta), Pedido)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main() -> int:
    endereco = f"http://127.0.0.1:{PORTA}/"
    try:
        s = Servidor()
    except OSError:
        print(f"O Garimposts já parece estar aberto em {endereco}")
        webbrowser.open(endereco)
        return 0
    login.limpar_sobras()
    print(f"Garimposts aberto em {endereco}\nDeixe esta janela aberta enquanto usa. Para encerrar, feche-a.")
    if "--sem-abrir" not in sys.argv:
        webbrowser.open(endereco)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
