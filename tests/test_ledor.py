import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).parents[1] / ".claude/skills/ledor-reels/scripts"
sys.path.insert(0, str(SCRIPTS))
import ledor


class Indice(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        p = mock.patch.object(ledor, "BIBLIOTECA", self.dir)
        p.start()
        self.addCleanup(p.stop)

    def nota(self, nome, texto):
        (self.dir / nome).write_text(texto, encoding="utf-8")

    def gerar(self):
        with contextlib.redirect_stdout(io.StringIO()):
            ledor.indice()
        return (self.dir / "INDICE.md").read_text(encoding="utf-8")

    def test_mais_recente_primeiro_e_url_inteira(self):
        self.nota("a.md", "---\ntitulo: Velha\ndata: 2026-01-01\nurl: https://x.com/a?b=1:2\n---\n")
        self.nota("b.md", "---\ntitulo: Nova | parte 2\ndata: 2026-02-01\nurl: https://x.com/b\n---\n")
        self.gerar()
        t = self.gerar()  # a segunda vez não pode indexar o próprio índice
        self.assertLess(t.index("Nova"), t.index("Velha"))
        self.assertIn("(https://x.com/a?b=1:2)", t)
        self.assertIn("Nova \\| parte 2", t)

    def test_nota_sem_cabecalho_da_erro(self):
        self.nota("ruim.md", "# sem cabeçalho")
        with self.assertRaisesRegex(ledor.Erro, "ruim.md"):
            ledor.indice()


class Linha(unittest.TestCase):
    def test_fonte_invalida_falha_com_mensagem(self):
        p = subprocess.run([sys.executable, str(SCRIPTS / "ledor.py"), "ver", "nao-existe.mp4"],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 1)
        self.assertIn("nem um arquivo existente", p.stderr)

    def test_link_recusado_tambem_pela_skill(self):
        for link in ["https://www.youtube.com/watch?v=D1i45zi-j50", "https://golpe.com/a.mp4", "file:///C:/Windows/win.ini"]:
            p = subprocess.run([sys.executable, str(SCRIPTS / "ledor.py"), "ver", link],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(p.returncode, 1, link)
            self.assertRegex(p.stderr, r"^ERRO: \S")
            self.assertNotIn("Traceback", p.stderr)


if __name__ == "__main__":
    unittest.main()
