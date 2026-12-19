from http.server import ThreadingHTTPServer
from getpass import getpass
import sys
import threading
import webbrowser

from autenticacao import cadastrar_administrador
from banco import preparar_banco
from site_salao import SiteDoSalao


ENDERECO = "127.0.0.1"
PORTA = 8000


def criar_admin_pelo_terminal():
    nome = input("Nome do administrador: ")
    email = input("E-mail administrativo: ")
    senha = getpass("Senha (mínimo de 12 caracteres): ")
    confirmar = getpass("Repita a senha: ")
    if senha != confirmar:
        raise SystemExit("As senhas não são iguais.")
    try:
        cadastrar_administrador(nome, email, senha)
    except ValueError as erro:
        raise SystemExit(str(erro)) from erro
    print("Administrador criado. Acesse /admin/entrar para gerenciar o salão.")


def main():
    preparar_banco()
    if sys.argv[1:] == ["criar-admin"]:
        criar_admin_pelo_terminal()
        return
    if sys.argv[1:]:
        raise SystemExit("Uso: python salao.py [criar-admin]")

    servidor = ThreadingHTTPServer((ENDERECO, PORTA), SiteDoSalao)
    endereco_site = f"http://{ENDERECO}:{PORTA}/"
    print("O site do salão está funcionando.")
    print(f"Abra no navegador: {endereco_site}")
    print("Para fechar o site, volte aqui e pressione Ctrl+C.")
    threading.Timer(1, lambda: webbrowser.open(endereco_site)).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nSite encerrado.")
    finally:
        servidor.server_close()


if __name__ == "__main__":
    main()
