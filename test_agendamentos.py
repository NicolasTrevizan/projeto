import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import banco
from agendamentos import (
    atualizar_situacao_agendamento,
    cancelar_agendamento_cliente,
    criar_agendamento,
    criar_cupom,
    horarios_disponiveis,
    registrar_avaliacao_agendamento,
)


class TestMecanicasAgendamento(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.patch_banco = patch.object(
            banco, "ARQUIVO_BANCO", Path(self.pasta.name) / "teste.sqlite"
        )
        self.patch_banco.start()
        banco.preparar_banco()
        with banco.conectar() as conexao:
            categoria = conexao.execute(
                "SELECT id FROM categorias WHERE slug = 'cabelo'"
            ).fetchone()["id"]
            self.cliente_id = conexao.execute(
                """INSERT INTO clientes(nome, email, telefone, senha_hash)
                VALUES ('Cliente', 'cliente@exemplo.com', '11999999999', 'hash')"""
            ).lastrowid
            self.outro_cliente_id = conexao.execute(
                """INSERT INTO clientes(nome, email, telefone, senha_hash)
                VALUES ('Outra pessoa', 'outra@exemplo.com', '11888888888', 'hash')"""
            ).lastrowid
            self.profissional_id = conexao.execute(
                """INSERT INTO profissionais(nome, especialidade, eh_exemplo)
                VALUES ('Profissional teste', 'Cabeleireira', 0)"""
            ).lastrowid
            self.servico_id = conexao.execute(
                """INSERT INTO servicos(categoria_id, nome, slug, descricao,
                    duracao_minutos, preco_centavos)
                VALUES (?, 'Corte teste', 'corte-teste', 'Serviço de teste', 60, 10000)""",
                (categoria,),
            ).lastrowid
            conexao.execute(
                "INSERT INTO profissionais_servicos(profissional_id, servico_id) VALUES (?, ?)",
                (self.profissional_id, self.servico_id),
            )
        self.dia = date.today() + timedelta(days=2)
        while self.dia.weekday() == 6:
            self.dia += timedelta(days=1)
        self.hora = "11:00"

    def tearDown(self):
        self.patch_banco.stop()
        self.pasta.cleanup()

    def dados_agendamento(self, dia=None, hora=None, cupom=""):
        return {
            "servico": str(self.servico_id),
            "profissional": str(self.profissional_id),
            "data": (dia or self.dia).isoformat(),
            "hora": hora or self.hora,
            "cupom": cupom,
        }

    def test_disponibilidade_respeita_reserva_e_duracao(self):
        slots = horarios_disponiveis(
            self.servico_id, self.profissional_id, self.dia.isoformat()
        )
        self.assertIn("11:00", slots)
        criar_agendamento(self.dados_agendamento(), self.cliente_id)
        slots = horarios_disponiveis(
            self.servico_id, self.profissional_id, self.dia.isoformat()
        )
        self.assertNotIn("11:00", slots)
        self.assertNotIn("11:15", slots)
        self.assertIn("12:00", slots)

    def test_cupom_percentual_e_preco_final_sao_salvos(self):
        criar_cupom(
            {
                "codigo": "BEMVINDO",
                "tipo": "percentual",
                "valor": "10",
                "limite_usos": "1",
            }
        )
        criar_agendamento(
            self.dados_agendamento(cupom="bemvindo"), self.cliente_id
        )
        with banco.conectar() as conexao:
            reserva = conexao.execute(
                "SELECT situacao, preco_centavos, desconto_centavos, cupom_codigo FROM agendamentos"
            ).fetchone()
            cupom = conexao.execute(
                "SELECT usos FROM cupons WHERE codigo = 'BEMVINDO'"
            ).fetchone()
        self.assertEqual(reserva["situacao"], "Confirmado")
        self.assertEqual(reserva["desconto_centavos"], 1000)
        self.assertEqual(reserva["preco_centavos"] - reserva["desconto_centavos"], 9000)
        self.assertEqual(reserva["cupom_codigo"], "BEMVINDO")
        self.assertEqual(cupom["usos"], 1)
        with self.assertRaisesRegex(ValueError, "Cupom inválido"):
            criar_agendamento(
                self.dados_agendamento(dia=self.dia + timedelta(days=1), cupom="BEMVINDO"),
                self.cliente_id,
            )

    def test_cupom_fixo_nao_ultrapassa_o_preco(self):
        criar_cupom(
            {"codigo": "DESCONTO", "tipo": "fixo", "valor": "150.00"}
        )
        criar_agendamento(
            self.dados_agendamento(cupom="DESCONTO"), self.cliente_id
        )
        with banco.conectar() as conexao:
            desconto = conexao.execute(
                "SELECT desconto_centavos FROM agendamentos"
            ).fetchone()["desconto_centavos"]
        self.assertEqual(desconto, 10000)

    def test_cancelamento_e_avaliacao_tem_regras_de_acesso(self):
        criar_agendamento(self.dados_agendamento(), self.cliente_id)
        with banco.conectar() as conexao:
            agendamento_id = conexao.execute(
                "SELECT id FROM agendamentos"
            ).fetchone()["id"]
        inicio = datetime.strptime(
            f"{self.dia.isoformat()} {self.hora}", "%Y-%m-%d %H:%M"
        )
        with self.assertRaisesRegex(ValueError, "24 horas"):
            cancelar_agendamento_cliente(
                agendamento_id, self.cliente_id, agora=inicio - timedelta(hours=12)
            )
        cancelar_agendamento_cliente(agendamento_id, self.cliente_id)
        with banco.conectar() as conexao:
            situacao = conexao.execute(
                "SELECT situacao FROM agendamentos WHERE id = ?", (agendamento_id,)
            ).fetchone()["situacao"]
        self.assertEqual(situacao, "Cancelado")
        with self.assertRaisesRegex(ValueError, "atendimento concluído"):
            registrar_avaliacao_agendamento(
                {"agendamento_id": str(agendamento_id), "nota": "5"},
                self.cliente_id,
            )

    def test_atendimento_concluido_pode_ser_avaliado_uma_vez(self):
        criar_agendamento(self.dados_agendamento(), self.cliente_id)
        with banco.conectar() as conexao:
            agendamento_id = conexao.execute(
                "SELECT id, fim FROM agendamentos"
            ).fetchone()
        fim = datetime.strptime(agendamento_id["fim"], "%Y-%m-%d %H:%M")
        with self.assertRaisesRegex(ValueError, "após o horário"):
            atualizar_situacao_agendamento(
                agendamento_id["id"], "Concluído", agora=fim - timedelta(minutes=1)
            )
        atualizar_situacao_agendamento(
            agendamento_id["id"], "Concluído", agora=fim + timedelta(minutes=1)
        )
        dados = {
            "agendamento_id": str(agendamento_id["id"]),
            "nota": "5",
            "comentario": "Atendimento excelente",
        }
        registrar_avaliacao_agendamento(dados, self.cliente_id)
        with self.assertRaisesRegex(ValueError, "da sua conta"):
            registrar_avaliacao_agendamento(dados, self.outro_cliente_id)
        with self.assertRaisesRegex(ValueError, "já avaliou"):
            registrar_avaliacao_agendamento(dados, self.cliente_id)
        profissional = banco.buscar_dados_da_pagina()[1][0]
        self.assertEqual(profissional["avaliacao"], 5)
        self.assertEqual(profissional["total_avaliacoes"], 1)
        self.assertEqual(profissional["comentarios"][0]["comentario"], "Atendimento excelente")


if __name__ == "__main__":
    unittest.main()
