import re
import tempfile
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlencode

import banco
import site_salao
from autenticacao import _verificar_senha
from site_salao import SiteDoSalao, ler_formulario, proteger_formularios_html


class TestSegurancaSite(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.patch_banco = patch.object(
            banco, "ARQUIVO_BANCO", Path(self.pasta.name) / "seguranca.sqlite"
        )
        self.patch_banco.start()
        banco.preparar_banco()
        site_salao._TENTATIVAS_LOGIN.clear()
        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), SiteDoSalao)
        self.thread = Thread(target=self.servidor.serve_forever, daemon=True)
        self.thread.start()
        self.cookie_csrf, self.token_csrf = self.buscar_csrf()

    def tearDown(self):
        self.servidor.shutdown()
        self.servidor.server_close()
        self.thread.join()
        self.patch_banco.stop()
        self.pasta.cleanup()
        site_salao._TENTATIVAS_LOGIN.clear()

    def requisitar(self, caminho, metodo="GET", dados=None, cookie=None, origem=None):
        conexao = HTTPConnection("127.0.0.1", self.servidor.server_port, timeout=5)
        cabecalhos = {}
        if cookie:
            cabecalhos["Cookie"] = cookie
        if origem:
            cabecalhos["Origin"] = origem
        corpo = None
        if dados is not None:
            corpo = urlencode(dados)
            cabecalhos["Content-Type"] = "application/x-www-form-urlencoded"
        conexao.request(metodo, caminho, body=corpo, headers=cabecalhos)
        resposta = conexao.getresponse()
        resultado = (
            resposta.status,
            dict(resposta.getheaders()),
            resposta.read(),
        )
        conexao.close()
        return resultado

    def buscar_csrf(self):
        conexao = HTTPConnection("127.0.0.1", self.servidor.server_port, timeout=5)
        conexao.request("GET", "/entrar")
        resposta = conexao.getresponse()
        pagina = resposta.read().decode("utf-8")
        cookies = resposta.getheaders()
        conexao.close()
        cookie = next(valor for nome, valor in cookies if nome.lower() == "set-cookie")
        token_cookie = re.search(r"salao_csrf=([^;]+)", cookie).group(1)
        token_formulario = re.search(
            r'name="_csrf" value="([^"]+)"', pagina
        ).group(1)
        self.assertEqual(token_cookie, token_formulario)
        return f"salao_csrf={token_cookie}", token_cookie

    def test_respostas_incluem_cabecalhos_de_seguranca(self):
        status, cabecalhos, _ = self.requisitar("/")
        self.assertEqual(status, 200)
        self.assertEqual(cabecalhos["X-Content-Type-Options"], "nosniff")
        self.assertEqual(cabecalhos["X-Frame-Options"], "DENY")
        self.assertEqual(cabecalhos["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertEqual(cabecalhos["Cache-Control"], "no-store")
        self.assertIn("frame-ancestors 'none'", cabecalhos["Content-Security-Policy"])
        self.assertNotIn("Python", cabecalhos.get("Server", ""))

    def test_post_exige_token_csrf_valido_e_origem_local(self):
        status, _, _ = self.requisitar(
            "/sair",
            "POST",
            {"_csrf": self.token_csrf},
            cookie=self.cookie_csrf,
            origem="https://exemplo.invalid",
        )
        self.assertEqual(status, 403)

        status, _, _ = self.requisitar(
            "/sair",
            "POST",
            {"_csrf": "token-invalido"},
            cookie=self.cookie_csrf,
            origem=f"http://127.0.0.1:{self.servidor.server_port}",
        )
        self.assertEqual(status, 403)

    def test_logout_aceita_token_csrf_valido(self):
        status, cabecalhos, _ = self.requisitar(
            "/sair",
            "POST",
            {"_csrf": self.token_csrf},
            cookie=self.cookie_csrf,
            origem=f"http://127.0.0.1:{self.servidor.server_port}",
        )
        self.assertEqual(status, 303)
        self.assertEqual(cabecalhos["Location"], "/?ok=logout_ok")

    def test_login_tem_limite_de_tentativas(self):
        origem = f"http://127.0.0.1:{self.servidor.server_port}"
        for _ in range(site_salao._MAX_TENTATIVAS_LOGIN):
            status, _, _ = self.requisitar(
                "/entrar",
                "POST",
                {"_csrf": self.token_csrf, "email": "nao@existe.com", "senha": "errada"},
                cookie=self.cookie_csrf,
                origem=origem,
            )
            self.assertEqual(status, 303)
        status, cabecalhos, corpo = self.requisitar(
            "/entrar",
            "POST",
            {"_csrf": self.token_csrf, "email": "nao@existe.com", "senha": "errada"},
            cookie=self.cookie_csrf,
            origem=origem,
        )
        self.assertEqual(status, 429)
        self.assertGreater(int(cabecalhos["Retry-After"]), 0)
        self.assertIn(b"Muitas tentativas", corpo)

    def test_formularios_post_recebem_token_e_campos_duplicados_sao_rejeitados(self):
        pagina = proteger_formularios_html(
            '<form action="/teste" method="post"><button>Enviar</button></form>',
            self.token_csrf,
        )
        self.assertIn(f'name="_csrf" value="{self.token_csrf}"', pagina)
        with self.assertRaisesRegex(ValueError, "campos duplicados"):
            ler_formulario(
                b"_csrf=um&_csrf=dois",
                "application/x-www-form-urlencoded",
            )

    def test_painel_admin_exige_autenticacao(self):
        status, cabecalhos, _ = self.requisitar("/admin/cupons")
        self.assertEqual(status, 303)
        self.assertIn("/admin/entrar", cabecalhos["Location"])
        self.assertIn("proxima=%2Fadmin%2Fcupons", cabecalhos["Location"])

    def test_login_admin_aceita_usuario_sem_arroba(self):
        status, _, corpo = self.requisitar("/admin/entrar")
        self.assertEqual(status, 200)
        self.assertIn(b'name="email"', corpo)
        self.assertIn(b'type="text"', corpo)
        self.assertNotIn(b'<input type="email" name="email"', corpo)

    def test_corpo_post_acima_do_limite_e_rejeitado(self):
        conexao = HTTPConnection("127.0.0.1", self.servidor.server_port, timeout=5)
        conexao.request(
            "POST",
            "/entrar",
            body=b"x" * 10_001,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        resposta = conexao.getresponse()
        self.assertEqual(resposta.status, 413)
        resposta.read()
        conexao.close()

    def test_hash_de_senha_com_iteracoes_excessivas_e_rejeitado(self):
        hash_invalido = "pbkdf2_sha256$999999999$" + "00" * 16 + "$" + "00" * 32
        self.assertFalse(_verificar_senha("senha", hash_invalido))


if __name__ == "__main__":
    unittest.main()
