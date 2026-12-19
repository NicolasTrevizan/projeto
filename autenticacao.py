import hashlib
import hmac
import secrets
import sqlite3
import time

from banco import conectar


ITERACOES_SENHA = 310_000
TEMPO_SESSAO_SEGUNDOS = 7 * 24 * 60 * 60
ITERACOES_SENHA_MINIMAS = 100_000
ITERACOES_SENHA_MAXIMAS = 1_000_000
_SALT_FICTICIO = b"demo-salao-login-salt"
_HASH_FICTICIO = (
    f"pbkdf2_sha256${ITERACOES_SENHA}${_SALT_FICTICIO.hex()}$"
    + hashlib.pbkdf2_hmac(
        "sha256", b"senha-ficticia", _SALT_FICTICIO, ITERACOES_SENHA
    ).hex()
)


def _validar_email(email):
    local, dominio = email.rsplit("@", 1) if email.count("@") == 1 else ("", "")
    return (
        len(email) <= 254
        and bool(local)
        and not any(caractere.isspace() for caractere in email)
        and "." in dominio
        and all(dominio.split("."))
    )


def _hash_senha(senha, salt=None):
    salt = salt or secrets.token_bytes(16)
    derivada = hashlib.pbkdf2_hmac(
        "sha256", senha.encode("utf-8"), salt, ITERACOES_SENHA
    )
    return f"pbkdf2_sha256${ITERACOES_SENHA}${salt.hex()}${derivada.hex()}"


def _verificar_senha(senha, senha_hash):
    try:
        algoritmo, iteracoes, salt_hex, hash_esperado = senha_hash.split("$")
        if algoritmo != "pbkdf2_sha256":
            return False
        iteracoes = int(iteracoes)
        salt = bytes.fromhex(salt_hex)
        bytes.fromhex(hash_esperado)
        if (
            not ITERACOES_SENHA_MINIMAS <= iteracoes <= ITERACOES_SENHA_MAXIMAS
            or len(salt) != 16
            or len(hash_esperado) != 64
        ):
            return False
        derivada = hashlib.pbkdf2_hmac(
            "sha256",
            senha.encode("utf-8"),
            salt,
            iteracoes,
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(derivada.hex(), hash_esperado)


def cadastrar_cliente(dados):
    nome = dados.get("nome", "").strip()
    email = dados.get("email", "").strip().lower()
    telefone = dados.get("telefone", "").strip()
    senha = dados.get("senha", "")
    confirmar_senha = dados.get("confirmar_senha", "")

    if not nome or len(nome) > 120:
        raise ValueError("Informe seu nome (até 120 caracteres).")
    if not _validar_email(email):
        raise ValueError("Informe um e-mail válido.")
    if not telefone or len(telefone) > 24:
        raise ValueError("Informe seu telefone (até 24 caracteres).")
    if len(senha) < 8 or len(senha) > 128:
        raise ValueError("A senha precisa ter entre 8 e 128 caracteres.")
    if senha != confirmar_senha:
        raise ValueError("As senhas não são iguais.")

    senha_hash = _hash_senha(senha)
    try:
        with conectar() as banco:
            cursor = banco.execute(
                """INSERT INTO clientes(nome, email, telefone, senha_hash)
                VALUES (?, ?, ?, ?)""",
                (nome, email, telefone, senha_hash),
            )
            return {
                "id": cursor.lastrowid,
                "nome": nome,
                "email": email,
                "telefone": telefone,
            }
    except sqlite3.IntegrityError as erro:
        if "UNIQUE constraint failed: clientes.email" in str(erro):
            raise ValueError("Já existe uma conta com esse e-mail. Entre ou use outro e-mail.") from erro
        raise


def autenticar_cliente(dados):
    email = dados.get("email", "").strip().lower()
    senha = dados.get("senha", "")
    if len(email) > 254 or len(senha) > 128 or not senha:
        raise ValueError("E-mail ou senha inválidos.")

    with conectar() as banco:
        cliente = banco.execute(
            """SELECT id, nome, email, telefone, senha_hash
            FROM clientes WHERE email = ? COLLATE NOCASE""",
            (email,),
        ).fetchone()
    hash_conta = cliente["senha_hash"] if cliente else _HASH_FICTICIO
    senha_valida = _verificar_senha(senha, hash_conta)
    if not cliente or not senha_valida:
        raise ValueError("E-mail ou senha inválidos.")
    return {
        "id": cliente["id"],
        "nome": cliente["nome"],
        "email": cliente["email"],
        "telefone": cliente["telefone"],
    }


def criar_sessao(cliente_id):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    expira_em = int(time.time()) + TEMPO_SESSAO_SEGUNDOS
    with conectar() as banco:
        banco.execute("DELETE FROM sessoes_clientes WHERE expira_em <= ?", (int(time.time()),))
        banco.execute(
            """INSERT INTO sessoes_clientes(token_hash, cliente_id, expira_em)
            VALUES (?, ?, ?)""",
            (token_hash, cliente_id, expira_em),
        )
    return token


def buscar_cliente_da_sessao(token):
    if not token or len(token) > 128:
        return None
    token_hash = hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest()
    with conectar() as banco:
        cliente = banco.execute(
            """SELECT c.id, c.nome, c.email, c.telefone
            FROM sessoes_clientes s
            JOIN clientes c ON c.id = s.cliente_id
            WHERE s.token_hash = ? AND s.expira_em > ?""",
            (token_hash, int(time.time())),
        ).fetchone()
    return dict(cliente) if cliente else None


def encerrar_sessao(token):
    if not token or len(token) > 128:
        return
    token_hash = hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest()
    with conectar() as banco:
        banco.execute(
            "DELETE FROM sessoes_clientes WHERE token_hash = ?", (token_hash,)
        )


def cadastrar_administrador(nome, email, senha):
    nome = nome.strip()
    email = email.strip().lower()
    if not nome or len(nome) > 120:
        raise ValueError("Informe o nome do administrador (até 120 caracteres).")
    if not _validar_email(email):
        raise ValueError("Informe um e-mail válido.")
    if len(senha) < 12 or len(senha) > 128:
        raise ValueError("A senha administrativa precisa ter entre 12 e 128 caracteres.")
    try:
        with conectar() as banco:
            banco.execute(
                "INSERT INTO administradores(nome, email, senha_hash) VALUES (?, ?, ?)",
                (nome, email, _hash_senha(senha)),
            )
    except sqlite3.IntegrityError as erro:
        if "UNIQUE constraint failed: administradores.email" in str(erro):
            raise ValueError("Já existe um administrador com esse e-mail.") from erro
        raise


def autenticar_administrador(dados):
    email = dados.get("email", "").strip().lower()
    senha = dados.get("senha", "")
    if len(email) > 254 or len(senha) > 128 or not senha:
        raise ValueError("E-mail ou senha inválidos.")
    with conectar() as banco:
        administrador = banco.execute(
            """SELECT id, nome, email, senha_hash FROM administradores
            WHERE email = ? COLLATE NOCASE""",
            (email,),
        ).fetchone()
    hash_senha = (
        administrador["senha_hash"] if administrador else _HASH_FICTICIO
    )
    senha_valida = _verificar_senha(senha, hash_senha)
    if not administrador or not senha_valida:
        raise ValueError("E-mail ou senha inválidos.")
    return {
        "id": administrador["id"],
        "nome": administrador["nome"],
        "email": administrador["email"],
    }


def criar_sessao_administrador(administrador_id):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    agora = int(time.time())
    with conectar() as banco:
        banco.execute(
            "DELETE FROM sessoes_administradores WHERE expira_em <= ?", (agora,)
        )
        banco.execute(
            """INSERT INTO sessoes_administradores
            (token_hash, administrador_id, expira_em) VALUES (?, ?, ?)""",
            (token_hash, administrador_id, agora + TEMPO_SESSAO_SEGUNDOS),
        )
    return token


def buscar_administrador_da_sessao(token):
    if not token or len(token) > 128:
        return None
    token_hash = hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest()
    with conectar() as banco:
        administrador = banco.execute(
            """SELECT a.id, a.nome, a.email
            FROM sessoes_administradores s
            JOIN administradores a ON a.id = s.administrador_id
            WHERE s.token_hash = ? AND s.expira_em > ?""",
            (token_hash, int(time.time())),
        ).fetchone()
    return dict(administrador) if administrador else None


def encerrar_sessao_administrador(token):
    if not token or len(token) > 128:
        return
    token_hash = hashlib.sha256(token.encode("ascii", errors="ignore")).hexdigest()
    with conectar() as banco:
        banco.execute(
            "DELETE FROM sessoes_administradores WHERE token_hash = ?",
            (token_hash,),
        )
