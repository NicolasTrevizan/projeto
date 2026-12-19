import sqlite3
from contextlib import contextmanager
from pathlib import Path


PASTA_DADOS = Path(__file__).resolve().parent / "dados"
ARQUIVO_BANCO = PASTA_DADOS / "salao.db"


@contextmanager
def conectar():
    PASTA_DADOS.mkdir(exist_ok=True)
    banco = sqlite3.connect(ARQUIVO_BANCO, timeout=15)
    banco.row_factory = sqlite3.Row
    banco.execute("PRAGMA foreign_keys = ON")
    try:
        yield banco
        banco.commit()
    except Exception:
        banco.rollback()
        raise
    finally:
        banco.close()


def preparar_banco():
    with conectar() as banco:
        banco.executescript(
            """
            CREATE TABLE IF NOT EXISTS categorias (
                id INTEGER PRIMARY KEY,
                nome TEXT NOT NULL UNIQUE,
                slug TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS profissionais (
                id INTEGER PRIMARY KEY,
                nome TEXT NOT NULL UNIQUE,
                especialidade TEXT NOT NULL,
                apresentacao TEXT NOT NULL DEFAULT '',
                foto TEXT NOT NULL DEFAULT '',
                avaliacao INTEGER NOT NULL DEFAULT 0 CHECK(avaliacao BETWEEN 0 AND 5),
                eh_exemplo INTEGER NOT NULL DEFAULT 1,
                ativo INTEGER NOT NULL DEFAULT 1 CHECK(ativo IN (0, 1))
            );
            CREATE TABLE IF NOT EXISTS servicos (
                id INTEGER PRIMARY KEY,
                categoria_id INTEGER NOT NULL REFERENCES categorias(id),
                nome TEXT NOT NULL,
                slug TEXT NOT NULL UNIQUE,
                descricao TEXT NOT NULL,
                duracao_minutos INTEGER NOT NULL CHECK(duracao_minutos > 0),
                preco_centavos INTEGER NOT NULL CHECK(preco_centavos >= 0)
            );
            CREATE TABLE IF NOT EXISTS profissionais_servicos (
                profissional_id INTEGER NOT NULL REFERENCES profissionais(id),
                servico_id INTEGER NOT NULL REFERENCES servicos(id),
                PRIMARY KEY(profissional_id, servico_id)
            );
            CREATE TABLE IF NOT EXISTS horarios_funcionamento (
                dia_semana INTEGER PRIMARY KEY CHECK(dia_semana BETWEEN 0 AND 6),
                abre TEXT,
                fecha TEXT,
                fechado INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS configuracoes (
                chave TEXT PRIMARY KEY,
                valor TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS clientes (
                id INTEGER PRIMARY KEY,
                nome TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                telefone TEXT NOT NULL,
                senha_hash TEXT NOT NULL,
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS sessoes_clientes (
                token_hash TEXT PRIMARY KEY,
                cliente_id INTEGER NOT NULL REFERENCES clientes(id) ON DELETE CASCADE,
                expira_em INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS administradores (
                id INTEGER PRIMARY KEY,
                nome TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                senha_hash TEXT NOT NULL,
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS sessoes_administradores (
                token_hash TEXT PRIMARY KEY,
                administrador_id INTEGER NOT NULL REFERENCES administradores(id) ON DELETE CASCADE,
                expira_em INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS fotos_profissionais (
                id INTEGER PRIMARY KEY,
                profissional_id INTEGER NOT NULL REFERENCES profissionais(id) ON DELETE CASCADE,
                caminho TEXT NOT NULL,
                UNIQUE(profissional_id, caminho)
            );
            CREATE TABLE IF NOT EXISTS agendamentos (
                id INTEGER PRIMARY KEY,
                servico_id INTEGER NOT NULL REFERENCES servicos(id),
                profissional_id INTEGER NOT NULL REFERENCES profissionais(id),
                cliente_id INTEGER REFERENCES clientes(id) ON DELETE SET NULL,
                nome_cliente TEXT NOT NULL,
                email_cliente TEXT NOT NULL,
                telefone_cliente TEXT NOT NULL,
                inicio TEXT NOT NULL,
                fim TEXT NOT NULL,
                duracao_minutos INTEGER NOT NULL,
                preco_centavos INTEGER NOT NULL,
                desconto_centavos INTEGER NOT NULL DEFAULT 0,
                cupom_codigo TEXT NOT NULL DEFAULT '',
                situacao TEXT NOT NULL DEFAULT 'Confirmado',
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS cupons (
                id INTEGER PRIMARY KEY,
                codigo TEXT NOT NULL UNIQUE COLLATE NOCASE,
                tipo TEXT NOT NULL CHECK(tipo IN ('percentual', 'fixo')),
                valor INTEGER NOT NULL CHECK(valor > 0),
                expira_em TEXT,
                limite_usos INTEGER CHECK(limite_usos IS NULL OR limite_usos > 0),
                usos INTEGER NOT NULL DEFAULT 0 CHECK(usos >= 0),
                ativo INTEGER NOT NULL DEFAULT 1 CHECK(ativo IN (0, 1)),
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS avaliacoes_agendamentos (
                id INTEGER PRIMARY KEY,
                agendamento_id INTEGER NOT NULL UNIQUE
                    REFERENCES agendamentos(id) ON DELETE CASCADE,
                nota INTEGER NOT NULL CHECK(nota BETWEEN 1 AND 5),
                comentario TEXT NOT NULL DEFAULT '',
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_agendamentos_profissional_horario
                ON agendamentos(profissional_id, inicio, fim);
            CREATE INDEX IF NOT EXISTS idx_sessoes_clientes_expira
                ON sessoes_clientes(expira_em);
            CREATE INDEX IF NOT EXISTS idx_sessoes_administradores_expira
                ON sessoes_administradores(expira_em);
            """
        )
        colunas_agendamentos = {
            coluna["name"]
            for coluna in banco.execute("PRAGMA table_info(agendamentos)").fetchall()
        }
        if "cliente_id" not in colunas_agendamentos:
            banco.execute(
                "ALTER TABLE agendamentos ADD COLUMN cliente_id INTEGER REFERENCES clientes(id) ON DELETE SET NULL"
            )
        if "desconto_centavos" not in colunas_agendamentos:
            banco.execute(
                "ALTER TABLE agendamentos ADD COLUMN desconto_centavos INTEGER NOT NULL DEFAULT 0"
            )
        if "cupom_codigo" not in colunas_agendamentos:
            banco.execute(
                "ALTER TABLE agendamentos ADD COLUMN cupom_codigo TEXT NOT NULL DEFAULT ''"
            )
        banco.execute(
            "CREATE INDEX IF NOT EXISTS idx_agendamentos_cliente_inicio ON agendamentos(cliente_id, inicio)"
        )
        banco.execute(
            "CREATE INDEX IF NOT EXISTS idx_agendamentos_status_inicio ON agendamentos(situacao, inicio)"
        )
        banco.execute(
            "CREATE INDEX IF NOT EXISTS idx_avaliacoes_agendamento ON avaliacoes_agendamentos(agendamento_id)"
        )
        colunas_profissionais = {
            coluna["name"]
            for coluna in banco.execute("PRAGMA table_info(profissionais)").fetchall()
        }
        if "foto" not in colunas_profissionais:
            banco.execute(
                "ALTER TABLE profissionais ADD COLUMN foto TEXT NOT NULL DEFAULT ''"
            )
        if "avaliacao" not in colunas_profissionais:
            banco.execute(
                "ALTER TABLE profissionais ADD COLUMN avaliacao INTEGER NOT NULL DEFAULT 0"
            )
        if "eh_exemplo" not in colunas_profissionais:
            banco.execute(
                "ALTER TABLE profissionais ADD COLUMN eh_exemplo INTEGER NOT NULL DEFAULT 1"
            )
        if "ativo" not in colunas_profissionais:
            banco.execute(
                "ALTER TABLE profissionais ADD COLUMN ativo INTEGER NOT NULL DEFAULT 1"
            )
        banco.execute(
            """INSERT OR IGNORE INTO configuracoes(chave, valor)
            VALUES ('endereco', 'Adicione o endereço do salão na aba Cadastros')"""
        )
        banco.execute(
            """UPDATE configuracoes
            SET valor = 'Adicione o endereço do salão na aba Cadastros'
            WHERE chave = 'endereco'
              AND valor = 'Adicione o endereço do salão na aba Exemplos'"""
        )
        banco.executemany(
            "INSERT OR IGNORE INTO categorias(nome, slug) VALUES (?, ?)",
            [
                ("Cabelo", "cabelo"),
                ("Unhas", "unhas"),
                ("Estética facial", "estetica-facial"),
                ("Massagens", "massagens"),
            ],
        )
        banco.execute(
            """INSERT OR IGNORE INTO fotos_profissionais(profissional_id, caminho)
            SELECT id, foto FROM profissionais WHERE foto != ''"""
        )
        for dia in range(7):
            fechado = int(dia == 6)
            fecha = "14:00" if dia == 5 else "19:00"
            banco.execute(
                """INSERT OR IGNORE INTO horarios_funcionamento(dia_semana, abre, fecha, fechado)
                VALUES (?, ?, ?, ?)""",
                (dia, None if fechado else "09:00", None if fechado else fecha, fechado),
            )


def buscar_dados_da_pagina():
    with conectar() as banco:
        servicos = banco.execute(
            """SELECT s.*, c.nome AS categoria
            FROM servicos s JOIN categorias c ON c.id = s.categoria_id
            ORDER BY c.nome, s.nome"""
        ).fetchall()
        profissionais = banco.execute(
            """            SELECT p.*, COALESCE(AVG(r.nota), 0) AS media_avaliacao,
                COUNT(r.id) AS total_avaliacoes
            FROM profissionais p
            LEFT JOIN agendamentos a ON a.profissional_id = p.id
            LEFT JOIN avaliacoes_agendamentos r ON r.agendamento_id = a.id
            WHERE p.ativo = 1
            GROUP BY p.id
            ORDER BY p.eh_exemplo DESC, p.nome"""
        ).fetchall()
        fotos_por_profissional = {}
        for foto in banco.execute(
            """SELECT profissional_id, caminho FROM fotos_profissionais
            ORDER BY id"""
        ).fetchall():
            fotos_por_profissional.setdefault(foto["profissional_id"], []).append(foto["caminho"])
        categorias = banco.execute("SELECT nome FROM categorias ORDER BY nome").fetchall()
        servicos_por_profissional = {}
        for linha in banco.execute(
            """SELECT ps.profissional_id, s.id, s.nome, s.preco_centavos,
                s.duracao_minutos,
                s.categoria_id
            FROM profissionais_servicos ps
            JOIN servicos s ON s.id = ps.servico_id
            JOIN profissionais p ON p.id = ps.profissional_id
            WHERE p.ativo = 1
            ORDER BY s.nome"""
        ).fetchall():
            servicos_por_profissional.setdefault(linha["profissional_id"], []).append(linha)
        avaliacoes_por_profissional = {}
        for linha in banco.execute(
            """SELECT a.profissional_id, r.nota, r.comentario
            FROM avaliacoes_agendamentos r
            JOIN agendamentos a ON a.id = r.agendamento_id
            WHERE r.comentario != ''
            ORDER BY r.criado_em DESC, r.id DESC"""
        ).fetchall():
            avaliacoes_por_profissional.setdefault(linha["profissional_id"], []).append(
                {"nota": linha["nota"], "comentario": linha["comentario"]}
            )
        endereco = banco.execute(
            "SELECT valor FROM configuracoes WHERE chave = 'endereco'"
        ).fetchone()["valor"]
        mapa = banco.execute(
            "SELECT valor FROM configuracoes WHERE chave = 'mapa'"
        ).fetchone()
        mapa = mapa["valor"] if mapa else ""
        profissionais = [
            {
                **dict(profissional),
                "avaliacao": profissional["media_avaliacao"],
                "servicos": servicos_por_profissional.get(profissional["id"], [])[:5],
                "fotos": fotos_por_profissional.get(profissional["id"], []),
                "comentarios": avaliacoes_por_profissional.get(profissional["id"], [])[:3],
            }
            for profissional in profissionais
        ]
    return servicos, profissionais, categorias, endereco, mapa
