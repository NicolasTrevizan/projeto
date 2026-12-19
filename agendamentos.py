import re
import sqlite3
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from banco import conectar


PRAZO_CANCELAMENTO = timedelta(hours=24)


def horarios_disponiveis(servico_id, profissional_id, data, agora=None):
    try:
        servico_id = int(servico_id)
        profissional_id = int(profissional_id)
        dia = date.fromisoformat(data)
    except (ValueError, TypeError):
        return []

    agora = agora or datetime.now()
    if dia < agora.date() or dia > agora.date() + timedelta(days=90):
        return []

    with conectar() as banco:
        servico = banco.execute(
            """SELECT s.duracao_minutos FROM servicos s
            JOIN profissionais_servicos ps ON ps.servico_id = s.id
            JOIN profissionais p ON p.id = ps.profissional_id
            WHERE s.id = ? AND ps.profissional_id = ? AND p.ativo = 1""",
            (servico_id, profissional_id),
        ).fetchone()
        horario = banco.execute(
            "SELECT abre, fecha, fechado FROM horarios_funcionamento WHERE dia_semana = ?",
            (dia.weekday(),),
        ).fetchone()
        if not servico or not horario or horario["fechado"]:
            return []

        abre = datetime.combine(dia, time.fromisoformat(horario["abre"]))
        fecha = datetime.combine(dia, time.fromisoformat(horario["fecha"]))
        duracao = timedelta(minutes=servico["duracao_minutos"])
        agendamentos = banco.execute(
            """SELECT inicio, fim FROM agendamentos
            WHERE profissional_id = ? AND LOWER(situacao) != 'cancelado'
              AND inicio < ? AND fim > ?""",
            (
                profissional_id,
                fecha.strftime("%Y-%m-%d %H:%M"),
                abre.strftime("%Y-%m-%d %H:%M"),
            ),
        ).fetchall()

    intervalos = [
        (datetime.strptime(linha["inicio"], "%Y-%m-%d %H:%M"),
         datetime.strptime(linha["fim"], "%Y-%m-%d %H:%M"))
        for linha in agendamentos
    ]
    disponiveis = []
    inicio = abre
    while inicio + duracao <= fecha:
        fim = inicio + duracao
        conflito = any(inicio < fim_existente and fim > inicio_existente
                       for inicio_existente, fim_existente in intervalos)
        if not conflito and (dia > agora.date() or inicio > agora):
            disponiveis.append(inicio.strftime("%H:%M"))
        inicio += timedelta(minutes=15)
    return disponiveis


def _validar_cupom(banco, codigo, preco_centavos, dia):
    codigo = codigo.strip().upper()
    if not codigo:
        return None, 0
    if len(codigo) > 40 or not re.fullmatch(r"[A-Z0-9_-]+", codigo):
        raise ValueError("O código do cupom não é válido.")
    cupom = banco.execute(
        """SELECT * FROM cupons WHERE codigo = ? COLLATE NOCASE
        AND ativo = 1 AND (expira_em IS NULL OR expira_em >= ?)
        AND (limite_usos IS NULL OR usos < limite_usos)""",
        (codigo, dia.isoformat()),
    ).fetchone()
    if not cupom:
        raise ValueError("Cupom inválido, expirado ou sem usos disponíveis.")
    if cupom["tipo"] == "percentual":
        desconto = (preco_centavos * cupom["valor"] + 50) // 100
    else:
        desconto = min(preco_centavos, cupom["valor"])
    return cupom, desconto


def criar_agendamento(dados, cliente_id):
    try:
        servico_id = int(dados.get("servico", ""))
        profissional_id = int(dados.get("profissional", ""))
        inicio = datetime.strptime(
            f"{dados.get('data', '')} {dados.get('hora', '')}", "%Y-%m-%d %H:%M"
        )
    except (ValueError, TypeError):
        raise ValueError("Confira o serviço, o profissional, a data e o horário selecionados.")

    if inicio <= datetime.now():
        raise ValueError("Escolha uma data e horário futuros.")
    if inicio.date() > date.today() + timedelta(days=90):
        raise ValueError("Os agendamentos podem ser feitos com até 90 dias de antecedência.")
    if inicio.minute % 15 != 0:
        raise ValueError("Escolha um horário em intervalos de 15 minutos.")

    with conectar() as banco:
        banco.execute("BEGIN IMMEDIATE")
        cliente = banco.execute(
            "SELECT nome, email, telefone FROM clientes WHERE id = ?",
            (cliente_id,),
        ).fetchone()
        if not cliente:
            raise ValueError("Sua sessão expirou. Entre novamente para agendar.")
        servico = banco.execute(
            """SELECT s.* FROM servicos s
            JOIN profissionais_servicos ps ON ps.servico_id = s.id
            JOIN profissionais p ON p.id = ps.profissional_id
            WHERE s.id = ? AND ps.profissional_id = ? AND p.ativo = 1""",
            (servico_id, profissional_id),
        ).fetchone()
        if not servico:
            raise ValueError("Esse profissional não atende o serviço escolhido.")

        horario = banco.execute(
            "SELECT * FROM horarios_funcionamento WHERE dia_semana = ?",
            (inicio.weekday(),),
        ).fetchone()
        fim = inicio + timedelta(minutes=servico["duracao_minutos"])
        if (
            not horario
            or horario["fechado"]
            or inicio.time() < time.fromisoformat(horario["abre"])
            or fim.date() != inicio.date()
            or fim.time() > time.fromisoformat(horario["fecha"])
        ):
            raise ValueError("Esse horário fica fora do funcionamento do salão.")

        inicio_texto = inicio.strftime("%Y-%m-%d %H:%M")
        fim_texto = fim.strftime("%Y-%m-%d %H:%M")
        conflito = banco.execute(
            """SELECT 1 FROM agendamentos
            WHERE profissional_id = ? AND LOWER(situacao) != 'cancelado'
            AND inicio < ? AND fim > ? LIMIT 1""",
            (profissional_id, fim_texto, inicio_texto),
        ).fetchone()
        if conflito:
            raise ValueError("Esse horário acabou de ser reservado. Escolha outro horário.")

        cupom, desconto = _validar_cupom(
            banco, dados.get("cupom", ""), servico["preco_centavos"], inicio.date()
        )
        banco.execute(
            """INSERT INTO agendamentos
            (servico_id, profissional_id, cliente_id, nome_cliente, email_cliente, telefone_cliente,
             inicio, fim, duracao_minutos, preco_centavos, desconto_centavos, cupom_codigo,
             situacao)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Confirmado')""",
            (
                servico_id,
                profissional_id,
                cliente_id,
                cliente["nome"],
                cliente["email"],
                cliente["telefone"],
                inicio_texto,
                fim_texto,
                servico["duracao_minutos"],
                servico["preco_centavos"],
                desconto,
                cupom["codigo"] if cupom else "",
            ),
        )
        if cupom:
            banco.execute("UPDATE cupons SET usos = usos + 1 WHERE id = ?", (cupom["id"],))


def agendamentos_do_cliente(cliente_id):
    with conectar() as banco:
        return banco.execute(
            """SELECT a.*, s.nome AS servico_nome, p.nome AS profissional_nome,
                r.nota AS avaliacao_nota, r.comentario AS avaliacao_comentario
            FROM agendamentos a
            JOIN servicos s ON s.id = a.servico_id
            JOIN profissionais p ON p.id = a.profissional_id
            LEFT JOIN avaliacoes_agendamentos r ON r.agendamento_id = a.id
            WHERE a.cliente_id = ?
            ORDER BY CASE WHEN a.situacao = 'Confirmado' THEN 0 ELSE 1 END,
                a.inicio DESC""",
            (cliente_id,),
        ).fetchall()


def cancelar_agendamento_cliente(agendamento_id, cliente_id, agora=None):
    try:
        agendamento_id = int(agendamento_id)
    except (ValueError, TypeError):
        raise ValueError("Não foi possível identificar o agendamento.")
    agora = agora or datetime.now()
    with conectar() as banco:
        banco.execute("BEGIN IMMEDIATE")
        agendamento = banco.execute(
            """SELECT inicio, situacao FROM agendamentos
            WHERE id = ? AND cliente_id = ?""",
            (agendamento_id, cliente_id),
        ).fetchone()
        if not agendamento:
            raise ValueError("Não encontramos esse agendamento.")
        if agendamento["situacao"] != "Confirmado":
            raise ValueError("Só é possível cancelar agendamentos confirmados.")
        inicio = datetime.strptime(agendamento["inicio"], "%Y-%m-%d %H:%M")
        if inicio - agora < PRAZO_CANCELAMENTO:
            raise ValueError("O cancelamento pelo site precisa ser feito com pelo menos 24 horas de antecedência.")
        banco.execute(
            "UPDATE agendamentos SET situacao = 'Cancelado' WHERE id = ?",
            (agendamento_id,),
        )


def atualizar_situacao_agendamento(agendamento_id, situacao, agora=None):
    if situacao == "Concluido":
        situacao = "Concluído"
    if situacao not in {"Concluído", "Cancelado"}:
        raise ValueError("Estado de agendamento inválido.")
    try:
        agendamento_id = int(agendamento_id)
    except (ValueError, TypeError):
        raise ValueError("Não foi possível identificar o agendamento.")
    agora = agora or datetime.now()
    with conectar() as banco:
        banco.execute("BEGIN IMMEDIATE")
        agendamento = banco.execute(
            "SELECT fim, situacao FROM agendamentos WHERE id = ?",
            (agendamento_id,),
        ).fetchone()
        if not agendamento:
            raise ValueError("Não encontramos esse agendamento.")
        if agendamento["situacao"] != "Confirmado":
            raise ValueError("Este agendamento já foi finalizado ou cancelado.")
        if situacao == "Concluído" and datetime.strptime(
            agendamento["fim"], "%Y-%m-%d %H:%M"
        ) > agora:
            raise ValueError("O atendimento só pode ser concluído após o horário marcado.")
        banco.execute(
            "UPDATE agendamentos SET situacao = ? WHERE id = ?",
            (situacao, agendamento_id),
        )


def registrar_avaliacao_agendamento(dados, cliente_id):
    try:
        agendamento_id = int(dados.get("agendamento_id", ""))
        nota = int(dados.get("nota", ""))
    except (ValueError, TypeError):
        raise ValueError("Escolha uma avaliação de 1 a 5 estrelas.")
    comentario = dados.get("comentario", "").strip()
    if not 1 <= nota <= 5:
        raise ValueError("A avaliação precisa ser de 1 a 5 estrelas.")
    if len(comentario) > 500:
        raise ValueError("O comentário deve ter até 500 caracteres.")
    with conectar() as banco:
        agendamento = banco.execute(
            """SELECT situacao FROM agendamentos
            WHERE id = ? AND cliente_id = ?""",
            (agendamento_id, cliente_id),
        ).fetchone()
        if not agendamento or agendamento["situacao"] != "Concluído":
            raise ValueError("Só é possível avaliar um atendimento concluído da sua conta.")
        try:
            banco.execute(
                """INSERT INTO avaliacoes_agendamentos(agendamento_id, nota, comentario)
                VALUES (?, ?, ?)""",
                (agendamento_id, nota, comentario),
            )
        except sqlite3.IntegrityError as erro:
            if "UNIQUE constraint failed" in str(erro):
                raise ValueError("Você já avaliou este atendimento.") from erro
            raise


def criar_cupom(dados):
    codigo = dados.get("codigo", "").strip().upper()
    tipo = dados.get("tipo", "")
    validade = dados.get("expira_em", "").strip() or None
    limite_texto = dados.get("limite_usos", "").strip()
    try:
        valor_decimal = Decimal(dados.get("valor", ""))
        limite = int(limite_texto) if limite_texto else None
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Informe um valor e limite de uso válidos.")
    if not re.fullmatch(r"[A-Z0-9_-]{3,40}", codigo):
        raise ValueError("O código deve ter de 3 a 40 letras, números, hífens ou sublinhados.")
    if tipo not in {"percentual", "fixo"}:
        raise ValueError("Escolha um tipo de cupom válido.")
    if not valor_decimal.is_finite() or valor_decimal <= 0:
        raise ValueError("Informe um valor de desconto positivo.")
    if tipo == "percentual":
        if valor_decimal != valor_decimal.to_integral_value() or valor_decimal > 50:
            raise ValueError("O percentual deve ser um número inteiro de 1% a 50%.")
        valor = int(valor_decimal)
    else:
        centavos = valor_decimal * 100
        if centavos != centavos.to_integral_value() or centavos > 99999999:
            raise ValueError("O desconto fixo deve ter até duas casas decimais.")
        valor = int(centavos)
    if tipo == "percentual" and not 1 <= valor <= 50:
        raise ValueError("O percentual deve ser de 1% a 50%; o valor fixo deve ser positivo.")
    if limite is not None and not 1 <= limite <= 100000:
        raise ValueError("O limite de usos deve ser entre 1 e 100.000.")
    if validade:
        try:
            date.fromisoformat(validade)
        except ValueError:
            raise ValueError("Informe uma data de validade válida.")
        if date.fromisoformat(validade) < date.today():
            raise ValueError("A validade do cupom não pode estar no passado.")
    with conectar() as banco:
        try:
            banco.execute(
                """INSERT INTO cupons(codigo, tipo, valor, expira_em, limite_usos)
                VALUES (?, ?, ?, ?, ?)""",
                (codigo, tipo, valor, validade, limite),
            )
        except sqlite3.IntegrityError as erro:
            if "UNIQUE constraint failed" in str(erro):
                raise ValueError("Já existe um cupom com esse código.") from erro
            raise


def listar_cupons():
    with conectar() as banco:
        return banco.execute("SELECT * FROM cupons ORDER BY criado_em DESC, codigo").fetchall()


def desativar_cupom(cupom_id):
    try:
        cupom_id = int(cupom_id)
    except (ValueError, TypeError):
        raise ValueError("Não foi possível identificar o cupom.")
    with conectar() as banco:
        resultado = banco.execute(
            "UPDATE cupons SET ativo = 0 WHERE id = ? AND ativo = 1",
            (cupom_id,),
        )
        if resultado.rowcount == 0:
            raise ValueError("Cupom não encontrado ou já desativado.")
