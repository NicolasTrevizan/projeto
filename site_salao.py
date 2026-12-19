import html
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
from email import policy
from email.parser import BytesParser
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from string import Template
from urllib.parse import parse_qs, urlencode, urlparse

from agendamentos import (
    agendamentos_do_cliente,
    atualizar_situacao_agendamento,
    cancelar_agendamento_cliente,
    criar_agendamento,
    criar_cupom,
    desativar_cupom,
    horarios_disponiveis,
    listar_cupons,
    registrar_avaliacao_agendamento,
)
from autenticacao import (
    TEMPO_SESSAO_SEGUNDOS,
    autenticar_administrador,
    autenticar_cliente,
    buscar_administrador_da_sessao,
    buscar_cliente_da_sessao,
    cadastrar_cliente,
    criar_sessao,
    criar_sessao_administrador,
    encerrar_sessao,
    encerrar_sessao_administrador,
)
from banco import buscar_dados_da_pagina, conectar
from cadastros import (
    atualizar_localizacao,
    atualizar_profissional,
    cadastrar_profissional,
    remover_foto_profissional,
    remover_profissional,
    remover_servico_profissional,
)


PASTA_PROJETO = Path(__file__).resolve().parent
PASTA_STATIC = PASTA_PROJETO / "static"
PASTA_TEMPLATES = PASTA_PROJETO / "templates"
FOTO_PADRAO = "/static/imagens/foto-ilustrativa.svg"
_TOKEN_CSRF = re.compile(r"^[A-Za-z0-9_-]{40,64}$")
_TENTATIVAS_LOGIN = defaultdict(deque)
_TENTATIVAS_LOCK = threading.Lock()
_JANELA_TENTATIVAS = 15 * 60
_MAX_TENTATIVAS_LOGIN = 8


def dinheiro(centavos):
    reais, centavos = divmod(centavos, 100)
    return f"R$ {reais:,}".replace(",", ".") + f",{centavos:02d}"


def criar_cartoes_profissionais(profissionais):
    cartoes = []
    for profissional in profissionais:
        fotos = profissional["fotos"] or [profissional["foto"] or FOTO_PADRAO]
        fotos = [
            html.escape(foto if foto.startswith("/static/imagens/") else FOTO_PADRAO, quote=True)
            for foto in fotos[:5]
        ]
        nome = html.escape(profissional["nome"])
        especialidade = html.escape(profissional["especialidade"])
        apresentacao = html.escape(profissional["apresentacao"])
        nota = profissional["avaliacao"]
        servicos = "".join(
            f"""<li class="service-item">
              <span>{html.escape(servico['nome'])}<small class="service-duration">{servico['duracao_minutos']} min</small></span>
              <strong>{dinheiro(servico['preco_centavos'])}</strong>
            </li>"""
            for servico in profissional["servicos"]
        ) or '<li class="service-item"><span>Serviços em breve</span></li>'
        total_avaliacoes = profissional["total_avaliacoes"]
        estado_nota = (
            f'{nota:.1f} de 5 · {total_avaliacoes} '
            f'{"avaliação" if total_avaliacoes == 1 else "avaliações"}'
            if total_avaliacoes
            else "Ainda sem avaliação"
        )
        comentarios = "".join(
            f'<blockquote class="customer-review"><span aria-label="{comentario["nota"]} de 5 estrelas">{"★" * comentario["nota"]}</span><p>{html.escape(comentario["comentario"])}</p></blockquote>'
            for comentario in profissional["comentarios"]
        )
        if len(fotos) > 1:
            galeria = f"""<div class="photo-carousel" data-photo-carousel aria-label="Fotos de {nome}">
              <div class="carousel-images">
                {''.join(f'<img class="expert-photo{" is-active" if indice == 0 else ""}" src="{foto}" alt="Foto {indice + 1} de {nome}"{" hidden" if indice else ""} data-carousel-image>' for indice, foto in enumerate(fotos))}
              </div>
              <div class="carousel-controls">
                <button class="carousel-button" type="button" data-carousel-previous aria-label="Foto anterior de {nome}">‹</button>
                <span class="carousel-status" aria-live="polite">1 de {len(fotos)}</span>
                <button class="carousel-button" type="button" data-carousel-next aria-label="Próxima foto de {nome}">›</button>
              </div>
            </div>"""
        else:
            galeria = f'<img class="expert-photo" src="{fotos[0]}" alt="Foto ou imagem ilustrativa de {nome}">'
        cartoes.append(
            f"""<article class="expert-card">
              {galeria}
              <div class="expert-details">
                <h3>{nome}</h3>
                <p class="expert-specialty">{especialidade}</p>
                {f'<p class="expert-bio">{apresentacao}</p>' if apresentacao else ''}
                <div class="rating">
                  <span class="rating-stars" aria-hidden="true">{"★" * int(nota + 0.5)}</span>
                  <span class="rating-status">{estado_nota}</span>
                </div>
                <ul class="service-list">{servicos}</ul>
                {comentarios}
              </div>
            </article>"""
        )
    return "".join(cartoes) or '<p class="empty-state">Ainda não há especialistas cadastrados. Acesse a aba Cadastros para adicionar os seus.</p>'


def criar_editores_profissionais(profissionais, categorias):
    editores = []
    for profissional in profissionais:
        fotos = profissional["fotos"] or [profissional["foto"] or FOTO_PADRAO]
        fotos_removiveis = profissional["fotos"] or (
            [profissional["foto"]] if profissional["foto"] else []
        )
        fotos_atuais = "".join(
            f"""<div class="edit-photo-item">
              <img class="edit-current-photo" src="{html.escape(foto if foto.startswith("/static/imagens/") else FOTO_PADRAO, quote=True)}"
                alt="Foto {indice + 1} atual de {html.escape(profissional["nome"], quote=True)}">
              <label>Trocar esta foto
                <input type="file" name="substituir_foto_{indice}" accept="image/png,image/jpeg,image/gif,image/webp" multiple>
              </label>
              {f'<button class="button-delete photo-delete-button" type="submit" form="excluir-foto-{profissional["id"]}-{indice}" data-confirm-delete="Excluir esta foto?">Excluir foto</button>' if indice < len(fotos_removiveis) else ""}
            </div>"""
            for indice, foto in enumerate(fotos[:5])
        )
        formularios_exclusao_fotos = "".join(
            f"""<form id="excluir-foto-{profissional['id']}-{indice}" class="hidden-delete-form"
              action="/editar/foto/excluir" method="post">
              <input type="hidden" name="profissional_id" value="{profissional['id']}">
              <input type="hidden" name="indice_foto" value="{indice}">
            </form>"""
            for indice in range(min(len(fotos_removiveis), 5))
        )
        linhas_servicos = []
        servicos = profissional["servicos"]
        for numero in range(1, 6):
            servico = servicos[numero - 1] if numero <= len(servicos) else None
            linhas_servicos.append(
                f"""<div class="service-entry" data-service-entry{' hidden' if servico is None and numero > max(1, len(servicos)) else ''}>
                  <input type="hidden" name="servico_id_{numero}" value="{servico['id'] if servico else ''}">
                  <label>Serviço {numero}
                    <input data-service-name name="servico_{numero}" maxlength="120"
                      value="{html.escape(servico['nome'], quote=True) if servico else ''}"
                      placeholder="Ex.: Corte de cabelo"{' required' if servico else ''}>
                  </label>
                  <label>Preço
                    <input data-service-price name="preco_{numero}" type="number" min="0" step="0.01"
                      value="{f'{servico["preco_centavos"] / 100:.2f}' if servico else ''}" placeholder="Ex.: 65,00"{' required' if servico else ''}>
                  </label>
                  <label>Área
                    <select data-service-category name="categoria_{numero}"{' required' if servico is None and numero <= len(servicos) else ''}>
                      <option value="">{'Manter área atual' if servico else 'Escolha uma área'}</option>
                      {''.join(f'<option value="{categoria["id"]}"{" selected" if servico and categoria["id"] == servico["categoria_id"] else ""}>{html.escape(categoria["nome"])}</option>' for categoria in categorias)}
                    </select>
                  </label>
                  {f'<button class="button-delete service-delete-button" type="submit" name="servico_para_excluir" value="{servico["id"]}" formaction="/editar/servico/excluir" formmethod="post" formnovalidate data-confirm-delete="Excluir este serviço? Agendamentos antigos serão preservados.">Excluir serviço</button>' if servico else ""}
                </div>"""
            )

        editores.append(
            f"""<form class="edit-card" action="/editar/salvar" method="post" enctype="multipart/form-data">
              <input type="hidden" name="profissional_id" value="{profissional['id']}">
              <h3>{html.escape(profissional['nome'])}</h3>
              <div class="edit-photo-gallery">{fotos_atuais}</div>
              <div class="edit-profile-fields">
                <label>Nome
                  <input name="nome" maxlength="120" value="{html.escape(profissional['nome'], quote=True)}" required>
                </label>
                <label>Especialidade
                  <input name="especialidade" maxlength="100" value="{html.escape(profissional['especialidade'], quote=True)}" required>
                </label>
                <label class="field-wide">Apresentação
                  <input name="apresentacao" maxlength="240" value="{html.escape(profissional['apresentacao'], quote=True)}">
                </label>
                <label class="field-wide">Adicionar fotos à galeria (opcional)
                  <input type="file" name="fotos" accept="image/png,image/jpeg,image/gif,image/webp" multiple>
                  <span class="field-help">Em um campo de troca, a primeira foto selecionada substitui a foto atual e as demais são adicionadas. Também é possível adicionar fotos novas. O total da galeria pode ser de até cinco imagens.</span>
                </label>
              </div>
              <fieldset class="service-fields">
                <legend>Serviços e preços</legend>
                {''.join(linhas_servicos)}
                <button class="add-service-button" type="button" data-add-service hidden>＋ Adicionar outro serviço</button>
              </fieldset>
              <button class="button button-submit" type="submit">Salvar alterações</button>
            </form>
            {formularios_exclusao_fotos}
            <form class="delete-specialist-form" action="/editar/especialista/excluir" method="post" data-confirm-delete-form="Excluir este especialista do cadastro? O histórico de agendamentos será preservado.">
              <input type="hidden" name="profissional_id" value="{profissional['id']}">
              <button class="button-delete" type="submit">Excluir especialista</button>
            </form>"""
        )
    return "".join(editores) or '<p class="empty-state">Ainda não há especialistas para editar. Adicione um pela aba Cadastros.</p>'


def montar_pagina(
    inicio, aviso="", erro=False, editar=False, cliente=None, administrador=None
):
    _, profissionais, _, endereco, mapa = buscar_dados_da_pagina()
    opcoes_servicos = []
    opcoes_profissionais = []
    opcoes_categorias = []
    categorias = []
    with conectar() as banco:
        for servico in banco.execute(
            """SELECT DISTINCT s.id, s.nome, s.preco_centavos, s.duracao_minutos
            FROM servicos s
            JOIN profissionais_servicos ps ON ps.servico_id = s.id
            JOIN profissionais p ON p.id = ps.profissional_id
            WHERE p.ativo = 1 ORDER BY s.nome"""
        ).fetchall():
            opcoes_servicos.append(
                f'<option value="{servico["id"]}" data-duracao="{servico["duracao_minutos"]}">{html.escape(servico["nome"])} — {dinheiro(servico["preco_centavos"])} · {servico["duracao_minutos"]} min</option>'
            )
        for profissional in banco.execute(
            """SELECT p.id, p.nome, p.especialidade,
                GROUP_CONCAT(ps.servico_id) AS servicos
            FROM profissionais p
            JOIN profissionais_servicos ps ON ps.profissional_id = p.id
            WHERE p.ativo = 1 GROUP BY p.id ORDER BY p.nome"""
        ).fetchall():
            opcoes_profissionais.append(
                f'<option value="{profissional["id"]}" data-servicos="{html.escape(profissional["servicos"], quote=True)}">{html.escape(profissional["nome"])} — {html.escape(profissional["especialidade"])}</option>'
            )
        for categoria in banco.execute(
            "SELECT id, nome FROM categorias ORDER BY nome"
        ).fetchall():
            categorias.append(dict(categoria))
            opcoes_categorias.append(
                f'<option value="{categoria["id"]}">{html.escape(categoria["nome"])}</option>'
            )

    if profissionais and opcoes_servicos and cliente:
        area_agendamento = f"""<form class="booking-form" id="formulario" action="/agendar" method="post">
          <p class="booking-customer">Agendando como <strong>{html.escape(cliente["nome"])}</strong> · {html.escape(cliente["email"])} · {html.escape(cliente["telefone"])}</p>
          <label>Serviço<select name="servico" data-booking-service required><option value="">Escolha um serviço</option>{''.join(opcoes_servicos)}</select></label>
          <label>Profissional<select name="profissional" data-booking-professional required><option value="">Escolha um profissional</option>{''.join(opcoes_profissionais)}</select></label>
          <label>Data<input type="date" name="data" data-booking-date min="{datetime.now().date().isoformat()}" max="{(datetime.now().date() + timedelta(days=90)).isoformat()}" required></label>
          <label>Horário<select name="hora" data-booking-time required disabled><option value="">Selecione serviço, profissional e data</option></select></label>
          <p class="slot-status field-wide" data-slot-status aria-live="polite"></p>
          <label>Cupom (opcional)<input name="cupom" maxlength="40" autocomplete="off" placeholder="Ex.: BEMVINDO"></label>
          <button class="button button-submit" type="submit">Confirmar agendamento</button>
        </form>"""
    elif profissionais and opcoes_servicos:
        area_agendamento = """<div class="login-required">
          <p>Para agendar, entre na sua conta ou crie um cadastro de cliente.</p>
          <a class="button" href="/entrar">Entrar</a>
          <a class="button button-secondary" href="/cadastro-cliente">Criar conta</a>
        </div>"""
    else:
        area_agendamento = """<p class="empty-booking">
          Para habilitar o formulário, primeiro <a href="/cadastro#novo">cadastre um especialista e os serviços dele</a>.
        </p>"""

    if aviso:
        classe = "message error" if erro else "message"
        aviso_html = f'<p class="{classe}" role="status">{html.escape(aviso)}</p>'
    else:
        aviso_html = ""

    substituicoes = {
        "profissionais": criar_cartoes_profissionais(profissionais),
        "editores_profissionais": criar_editores_profissionais(profissionais, categorias),
        "opcoes_categorias": "".join(opcoes_categorias),
        "endereco": html.escape(endereco),
        "mapa": html.escape(mapa, quote=True) if mapa else "#localizacao",
        "mapa_oculto": "" if mapa else "hidden",
        "mapa_input": html.escape(mapa, quote=True),
        "aviso": aviso_html,
        "area_agendamento": area_agendamento,
        "conta_cliente": (
            f"""<a class="nav-link" href="/meus-agendamentos">Meus agendamentos</a>
            <span class="account-greeting">Olá, {html.escape(cliente["nome"])}</span>
            <form action="/sair" method="post"><button class="nav-link account-logout" type="submit">Sair</button></form>"""
            if cliente
            else '<a class="nav-link" href="/entrar">Entrar</a><a class="nav-link" href="/cadastro-cliente">Criar conta</a>'
        ),
        "conta_administrador": (
            f"""<a class="nav-link" href="/admin/agenda">Agenda</a>
            <a class="nav-link" href="/admin/relatorios">Relatórios</a>
            <a class="nav-link" href="/admin/cupons">Cupons</a>
            <span class="account-greeting">Admin: {html.escape(administrador["nome"])}</span>
            <form action="/admin/sair" method="post"><button class="nav-link account-logout" type="submit">Sair</button></form>"""
            if administrador
            else ""
        ),
        "campos_servicos": "".join(
            f"""<div class="service-entry" data-service-entry{' hidden' if numero > 1 else ''}>
              <label>Serviço {numero}
                <input data-service-name name="servico_{numero}" maxlength="120" placeholder="Ex.: Corte de cabelo"{' required' if numero == 1 else ''}>
              </label>
              <label>Preço
                <input data-service-price name="preco_{numero}" type="number" min="0" step="0.01" placeholder="Ex.: 65,00"{' required' if numero == 1 else ''}>
              </label>
            </div>"""
            for numero in range(1, 6)
        ),
    }
    nome_template = "inicio.html" if inicio else "editar.html" if editar else "cadastro.html"
    modelo = Template((PASTA_TEMPLATES / nome_template).read_text(encoding="utf-8"))
    return modelo.safe_substitute(substituicoes)


def montar_pagina_autenticacao(nome_template, aviso="", erro=False):
    classe = "message error" if erro else "message"
    aviso_html = (
        f'<p class="{classe}" role="status">{html.escape(aviso)}</p>'
        if aviso
        else ""
    )
    modelo = Template((PASTA_TEMPLATES / nome_template).read_text(encoding="utf-8"))
    return modelo.safe_substitute({"aviso": aviso_html})


def montar_painel(titulo, descricao, conteudo, administrador=None, aviso="", erro=False):
    classe = "message error" if erro else "message"
    aviso_html = (
        f'<p class="{classe}" role="status">{html.escape(aviso)}</p>' if aviso else ""
    )
    if administrador:
        navegacao = """<a class="nav-link" href="/admin/agenda">Agenda</a>
          <a class="nav-link" href="/admin/relatorios">Relatórios</a>
          <a class="nav-link" href="/admin/cupons">Cupons</a>
          <form action="/admin/sair" method="post"><button class="nav-link account-logout" type="submit">Sair</button></form>"""
    else:
        navegacao = """<a class="nav-link" href="/meus-agendamentos">Meus agendamentos</a>
          <form action="/sair" method="post"><button class="nav-link account-logout" type="submit">Sair</button></form>"""
    modelo = Template((PASTA_TEMPLATES / "painel.html").read_text(encoding="utf-8"))
    return modelo.safe_substitute(
        {
            "titulo": html.escape(titulo),
            "descricao": html.escape(descricao),
            "conteudo": conteudo,
            "navegacao": navegacao,
            "aviso": aviso_html,
        }
    )


def montar_meus_agendamentos(cliente, aviso="", erro=False):
    agendamentos = list(agendamentos_do_cliente(cliente["id"]))
    agora = datetime.now()
    futuros = []
    historico = []
    for agendamento in agendamentos:
        inicio = datetime.strptime(agendamento["inicio"], "%Y-%m-%d %H:%M")
        destino = (
            futuros
            if agendamento["situacao"] == "Confirmado" and inicio > agora
            else historico
        )
        destino.append(agendamento)
    futuros.sort(key=lambda linha: linha["inicio"])
    historico.sort(key=lambda linha: linha["inicio"], reverse=True)

    lembrete = ""
    for agendamento in futuros:
        inicio = datetime.strptime(agendamento["inicio"], "%Y-%m-%d %H:%M")
        if agora <= inicio <= agora + timedelta(hours=24):
            lembrete = (
                f'<p class="reminder-banner">Lembrete: você tem um atendimento nas próximas 24 horas, '
                f'{inicio.strftime("%d/%m às %H:%M")}.</p>'
            )
            break

    def cartao(agendamento):
        inicio = datetime.strptime(agendamento["inicio"], "%Y-%m-%d %H:%M")
        fim = datetime.strptime(agendamento["fim"], "%Y-%m-%d %H:%M")
        valor_final = agendamento["preco_centavos"] - agendamento["desconto_centavos"]
        situacao_classe = {
            "Confirmado": "status-confirmado",
            "Concluído": "status-concluido",
            "Cancelado": "status-cancelado",
        }.get(agendamento["situacao"], "")
        controles = ""
        if agendamento["situacao"] == "Confirmado":
            if inicio - agora >= timedelta(hours=24):
                controles = f"""<form action="/agendamento/cancelar" method="post"
                  data-confirm-delete-form="Cancelar este agendamento?">
                  <input type="hidden" name="agendamento_id" value="{agendamento['id']}">
                  <button class="button-delete" type="submit">Cancelar agendamento</button>
                </form>"""
            else:
                controles = '<p class="field-help">Para cancelar com menos de 24 horas, entre em contato com o salão.</p>'
        elif agendamento["situacao"] == "Concluído":
            if agendamento["avaliacao_nota"] is None:
                controles = f"""<form class="review-form" action="/avaliar" method="post">
                  <input type="hidden" name="agendamento_id" value="{agendamento['id']}">
                  <label>Avaliação
                    <select name="nota" required>
                      <option value="">Escolha de 1 a 5 estrelas</option>
                      <option value="5">5 — Amei</option><option value="4">4 — Muito bom</option>
                      <option value="3">3 — Bom</option><option value="2">2 — Regular</option>
                      <option value="1">1 — Precisa melhorar</option>
                    </select>
                  </label>
                  <label>Comentário (opcional)
                    <textarea name="comentario" maxlength="500" rows="3"></textarea>
                  </label>
                  <button class="button button-submit" type="submit">Enviar avaliação</button>
                </form>"""
            else:
                controles = (
                    f'<p class="field-help">Sua avaliação: {agendamento["avaliacao_nota"]} de 5'
                    f'{(" · " + html.escape(agendamento["avaliacao_comentario"])) if agendamento["avaliacao_comentario"] else ""}</p>'
                )
        cupom = (
            f'<p class="field-help">Cupom {html.escape(agendamento["cupom_codigo"])}: '
            f'desconto de {dinheiro(agendamento["desconto_centavos"])}</p>'
            if agendamento["cupom_codigo"]
            else ""
        )
        return f"""<article class="appointment-card">
          <div class="appointment-heading">
            <h3>{html.escape(agendamento['servico_nome'])}</h3>
            <span class="status-badge {situacao_classe}">{html.escape(agendamento['situacao'])}</span>
          </div>
          <p><strong>{inicio.strftime("%d/%m/%Y")} · {inicio.strftime("%H:%M")}–{fim.strftime("%H:%M")}</strong></p>
          <p>Profissional: {html.escape(agendamento['profissional_nome'])} · {agendamento['duracao_minutos']} min</p>
          <p>Valor: <strong>{dinheiro(valor_final)}</strong></p>{cupom}{controles}
        </article>"""

    conteudo_futuro = "".join(cartao(linha) for linha in futuros)
    conteudo_historico = "".join(cartao(linha) for linha in historico)
    conteudo_futuro = conteudo_futuro or (
        '<p class="empty-state">Você ainda não tem atendimentos futuros.</p>'
    )
    conteudo_historico = conteudo_historico or (
        '<p class="empty-state">Seu histórico aparecerá aqui.</p>'
    )
    conteudo = (
        f'{lembrete}<h2>Próximos atendimentos</h2>{conteudo_futuro}'
        f'<h2 class="panel-subheading">Histórico</h2>{conteudo_historico}'
    )
    return montar_painel(
        "Meus agendamentos",
        f"Olá, {cliente['nome']}. Consulte seus horários, cancelamentos e avaliações.",
        conteudo,
        aviso=aviso,
        erro=erro,
    )


def montar_agenda_administrativa(consulta, aviso="", erro=False, administrador=None):
    hoje = date.today()
    try:
        selecionada = date.fromisoformat(consulta.get("data", [hoje.isoformat()])[0])
    except ValueError:
        selecionada = hoje
    visao = consulta.get("visao", ["dia"])[0]
    inicio = selecionada - timedelta(days=selecionada.weekday()) if visao == "semana" else selecionada
    fim = inicio + timedelta(days=7 if visao == "semana" else 1)
    with conectar() as banco:
        linhas = banco.execute(
            """SELECT a.*, s.nome AS servico_nome, p.nome AS profissional_nome
            FROM agendamentos a
            JOIN servicos s ON s.id = a.servico_id
            JOIN profissionais p ON p.id = a.profissional_id
            WHERE a.inicio >= ? AND a.inicio < ?
            ORDER BY a.inicio, p.nome""",
            (inicio.strftime("%Y-%m-%d 00:00"), fim.strftime("%Y-%m-%d 00:00")),
        ).fetchall()
    cards = []
    agora = datetime.now()
    for linha in linhas:
        inicio_agendamento = datetime.strptime(linha["inicio"], "%Y-%m-%d %H:%M")
        fim_agendamento = datetime.strptime(linha["fim"], "%Y-%m-%d %H:%M")
        situacao_classe = {
            "Confirmado": "status-confirmado",
            "Concluído": "status-concluido",
            "Cancelado": "status-cancelado",
        }.get(linha["situacao"], "")
        botoes = ""
        if linha["situacao"] == "Confirmado":
            botoes = f"""<form class="appointment-actions" action="/admin/agendamento/status" method="post">
              <input type="hidden" name="agendamento_id" value="{linha['id']}">
              {f'<button class="button button-submit" name="situacao" value="Concluido">Marcar concluído</button>' if fim_agendamento <= agora else ""}
              <button class="button-delete" name="situacao" value="Cancelado">Cancelar</button>
            </form>"""
        valor_final = linha["preco_centavos"] - linha["desconto_centavos"]
        cards.append(
            f"""<article class="appointment-card">
              <div class="appointment-heading">
                <h3>{inicio_agendamento.strftime("%d/%m")} · {inicio_agendamento.strftime("%H:%M")} · {html.escape(linha['servico_nome'])}</h3>
                <span class="status-badge {situacao_classe}">{html.escape(linha['situacao'])}</span>
              </div>
              <p>{html.escape(linha['profissional_nome'])} · {linha['duracao_minutos']} min · {dinheiro(valor_final)}</p>
              <p>Cliente: {html.escape(linha['nome_cliente'])} · {html.escape(linha['telefone_cliente'])} · {html.escape(linha['email_cliente'])}</p>
              {botoes}
            </article>"""
        )
    campo_data = f'<input type="date" name="data" value="{selecionada.isoformat()}" required>'
    seletor_visao = f'<input type="hidden" name="visao" value="{html.escape(visao, quote=True)}">'
    controles = f"""<form class="date-filter" action="/admin/agenda" method="get">
      {campo_data}{seletor_visao}<button class="button button-submit" type="submit">Ver agenda</button>
    </form>
    <div class="view-switch">
      <a class="button button-secondary" href="/admin/agenda?{urlencode({'data': selecionada.isoformat(), 'visao': 'dia'})}">Dia</a>
      <a class="button button-secondary" href="/admin/agenda?{urlencode({'data': selecionada.isoformat(), 'visao': 'semana'})}">Semana</a>
    </div>
    <h2>{inicio.strftime("%d/%m/%Y")} – {(fim - timedelta(days=1)).strftime("%d/%m/%Y") if visao == "semana" else inicio.strftime("%d/%m/%Y")}</h2>
    {''.join(cards) or '<p class="empty-state">Nenhum agendamento neste período.</p>'}"""
    return montar_painel(
        "Agenda administrativa",
        "Consulte a agenda por dia ou semana e atualize o status dos atendimentos.",
        controles,
        administrador=administrador,
        aviso=aviso,
        erro=erro,
    )


def montar_relatorios(administrador):
    hoje = date.today()
    inicio_mes = hoje.replace(day=1)
    if hoje.month == 12:
        proximo_mes = date(hoje.year + 1, 1, 1)
    else:
        proximo_mes = date(hoje.year, hoje.month + 1, 1)
    with conectar() as banco:
        resumo = banco.execute(
            """SELECT situacao, COUNT(*) AS quantidade,
                SUM(CASE WHEN situacao = 'Concluído'
                    THEN preco_centavos - desconto_centavos ELSE 0 END) AS receita
            FROM agendamentos WHERE inicio >= ? AND inicio < ?
            GROUP BY situacao""",
            (inicio_mes.isoformat(), proximo_mes.isoformat()),
        ).fetchall()
        servicos = banco.execute(
            """SELECT s.nome, COUNT(*) AS quantidade,
                SUM(a.preco_centavos - a.desconto_centavos) AS receita
            FROM agendamentos a JOIN servicos s ON s.id = a.servico_id
            WHERE a.situacao = 'Concluído' AND a.inicio >= ? AND a.inicio < ?
            GROUP BY s.id ORDER BY quantidade DESC, s.nome""",
            (inicio_mes.isoformat(), proximo_mes.isoformat()),
        ).fetchall()
    totais = {linha["situacao"]: linha for linha in resumo}
    concluidos = totais.get("Concluído")
    receita = concluidos["receita"] or 0 if concluidos else 0
    confirmados = totais.get("Confirmado")
    cancelados = totais.get("Cancelado")
    tabela = "".join(
        f"<tr><td>{html.escape(linha['nome'])}</td><td>{linha['quantidade']}</td><td>{dinheiro(linha['receita'] or 0)}</td></tr>"
        for linha in servicos
    )
    conteudo = f"""<p class="report-period">Resumo de {inicio_mes.strftime("%m/%Y")}</p>
      <div class="report-grid">
        <article class="report-card"><span>Atendimentos concluídos</span><strong>{concluidos['quantidade'] if concluidos else 0}</strong></article>
        <article class="report-card"><span>Reservas confirmadas</span><strong>{confirmados['quantidade'] if confirmados else 0}</strong></article>
        <article class="report-card"><span>Cancelamentos</span><strong>{cancelados['quantidade'] if cancelados else 0}</strong></article>
        <article class="report-card"><span>Valor dos atendimentos concluídos</span><strong>{dinheiro(receita)}</strong></article>
      </div>
      <h2 class="panel-subheading">Desempenho por serviço</h2>
      <div class="table-wrap"><table><thead><tr><th>Serviço</th><th>Atendimentos</th><th>Valor registrado</th></tr></thead>
      <tbody>{tabela or '<tr><td colspan="3">Nenhum atendimento concluído neste mês.</td></tr>'}</tbody></table></div>"""
    return montar_painel(
        "Relatórios",
        "Acompanhe atendimentos, cancelamentos e receita dos serviços.",
        conteudo,
        administrador=administrador,
    )


def montar_cupons(administrador, aviso="", erro=False):
    form = """<form class="registration-form coupon-form" action="/admin/cupom/criar" method="post">
      <label>Código<input name="codigo" maxlength="40" pattern="[A-Za-z0-9_-]{3,40}" required></label>
      <label>Tipo<select name="tipo" data-coupon-type><option value="percentual">Percentual</option><option value="fixo">Valor fixo</option></select></label>
      <label>Desconto <span data-coupon-unit>(%)</span><input name="valor" type="number" min="1" max="50" step="1" data-coupon-value required></label>
      <label>Validade<input name="expira_em" type="date"></label>
      <label>Limite de usos<input name="limite_usos" type="number" min="1" max="100000" placeholder="Sem limite"></label>
      <button class="button button-submit" type="submit">Criar cupom</button>
    </form>"""
    cupons = []
    for cupom in listar_cupons():
        valor = f"{cupom['valor']}%" if cupom["tipo"] == "percentual" else dinheiro(cupom["valor"])
        validade = cupom["expira_em"] or "Sem validade"
        limite = f"{cupom['usos']} / {cupom['limite_usos']}" if cupom["limite_usos"] else f"{cupom['usos']} usos"
        acao = (
            f"""<form action="/admin/cupom/desativar" method="post"
              data-confirm-delete-form="Desativar o cupom {html.escape(cupom['codigo'])}?">
              <input type="hidden" name="cupom_id" value="{cupom['id']}">
              <button class="button-delete" type="submit">Desativar</button>
            </form>"""
            if cupom["ativo"]
            else "Desativado"
        )
        cupons.append(
            f"""<article class="coupon-card">
              <div><h3>{html.escape(cupom['codigo'])}</h3><p>{valor} de desconto · Válido até {html.escape(validade)}</p>
              <p class="field-help">Usos: {limite}</p></div><div>{acao}</div>
            </article>"""
        )
    conteudo = f"""<h2>Criar cupom de desconto</h2>{form}
      <h2 class="panel-subheading">Cupons cadastrados</h2>
      {''.join(cupons) or '<p class="empty-state">Nenhum cupom cadastrado.</p>'}
      <p class="field-help">Cupons de percentual aceitam de 1% a 50%. Descontos fixos não ultrapassam o preço do serviço.</p>"""
    return montar_painel(
        "Cupons",
        "Crie descontos percentuais ou de valor fixo para clientes.",
        conteudo,
        administrador=administrador,
        aviso=aviso,
        erro=erro,
    )


def proteger_formularios_html(conteudo, token):
    campo = (
        '<input type="hidden" name="_csrf" value="'
        + html.escape(token, quote=True)
        + '">'
    )
    padrao = re.compile(
        r"(<form\b(?=[^>]*\bmethod\s*=\s*['\"]?post\b)[^>]*>)",
        re.IGNORECASE,
    )
    return padrao.sub(lambda correspondencia: correspondencia.group(1) + campo, conteudo)


def ler_formulario(conteudo, tipo_conteudo):
    if tipo_conteudo.startswith("multipart/form-data"):
        if "boundary=" not in tipo_conteudo.lower():
            raise ValueError("O formulário enviado é inválido.")
        cabecalho = (
            f"Content-Type: {tipo_conteudo}\r\nMIME-Version: 1.0\r\n\r\n".encode("ascii")
            + conteudo
        )
        mensagem = BytesParser(policy=policy.default).parsebytes(cabecalho)
        if not mensagem.is_multipart():
            raise ValueError("O formulário enviado é inválido.")
        campos = {}
        arquivos = {}
        total_arquivos = 0
        for parte in mensagem.iter_parts():
            nome = parte.get_param("name", header="content-disposition")
            if not nome:
                continue
            valor = parte.get_payload(decode=True) or b""
            if parte.get_filename():
                if valor:
                    if len(valor) > 5 * 1024 * 1024:
                        raise ValueError("Cada foto deve ter no máximo 5 MB.")
                    arquivos.setdefault(nome, []).append(valor)
                    total_arquivos += 1
                    if total_arquivos > 5:
                        raise ValueError("Você pode enviar até cinco fotos por especialista.")
                continue
            charset = parte.get_content_charset() or "utf-8"
            if nome in campos:
                raise ValueError("O formulário contém campos duplicados.")
            campos[nome] = valor.decode(charset).strip()
        return campos, arquivos

    if tipo_conteudo.split(";", 1)[0].strip().lower() != "application/x-www-form-urlencoded":
        raise ValueError("Tipo de formulário não aceito.")
    valores_por_campo = parse_qs(
        conteudo.decode("utf-8"), keep_blank_values=True
    )
    if any(len(valores) != 1 for valores in valores_por_campo.values()):
        raise ValueError("O formulário contém campos duplicados.")
    campos = {
        nome: valores[0] for nome, valores in valores_por_campo.items()
    }
    return campos, {}


class SiteDoSalao(BaseHTTPRequestHandler):
    server_version = "Salao"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def token_cookie(self, nome):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        morsel = cookie.get(nome)
        return morsel.value if morsel else ""

    def cliente_atual(self):
        token = self.token_cookie("salao_sessao")
        return buscar_cliente_da_sessao(token) if token else None

    def administrador_atual(self):
        token = self.token_cookie("salao_admin")
        return buscar_administrador_da_sessao(token) if token else None

    def cookie_sessao(
        self, token, nome="salao_sessao", max_age=TEMPO_SESSAO_SEGUNDOS
    ):
        cookie = SimpleCookie()
        cookie[nome] = token
        cookie[nome]["path"] = "/"
        cookie[nome]["httponly"] = True
        cookie[nome]["samesite"] = "Lax"
        cookie[nome]["max-age"] = max_age
        if os.environ.get("SALAO_COOKIE_SECURE") == "1":
            cookie[nome]["secure"] = True
        return cookie[nome].OutputString()

    def cookie_csrf(self, token):
        cookie = SimpleCookie()
        cookie["salao_csrf"] = token
        cookie["salao_csrf"]["path"] = "/"
        cookie["salao_csrf"]["httponly"] = True
        cookie["salao_csrf"]["samesite"] = "Strict"
        cookie["salao_csrf"]["max-age"] = TEMPO_SESSAO_SEGUNDOS
        if os.environ.get("SALAO_COOKIE_SECURE") == "1":
            cookie["salao_csrf"]["secure"] = True
        return cookie["salao_csrf"].OutputString()

    def csrf_atual(self):
        token = self.token_cookie("salao_csrf")
        return token if _TOKEN_CSRF.fullmatch(token) else secrets.token_urlsafe(32)

    def validar_csrf(self, dados):
        token_cookie = self.token_cookie("salao_csrf")
        token_formulario = dados.get("_csrf", "")
        if (
            not _TOKEN_CSRF.fullmatch(token_cookie)
            or not _TOKEN_CSRF.fullmatch(token_formulario)
            or not hmac.compare_digest(token_cookie, token_formulario)
        ):
            return False

        origem = self.headers.get("Origin")
        if origem:
            origem_url = urlparse(origem)
            host = self.headers.get("Host", "")
            if (
                origem_url.scheme not in {"http", "https"}
                or not origem_url.netloc
                or origem_url.netloc.lower() != host.lower()
            ):
                return False
        else:
            referer = self.headers.get("Referer")
            if referer and urlparse(referer).netloc.lower() != self.headers.get(
                "Host", ""
            ).lower():
                return False

        fetch_site = self.headers.get("Sec-Fetch-Site", "").lower()
        return fetch_site not in {"cross-site", "same-site"}

    def limitar_tentativas(self, caminho, limite):
        agora = time.monotonic()
        chave = (caminho, self.client_address[0])
        with _TENTATIVAS_LOCK:
            for chave_antiga in tuple(_TENTATIVAS_LOGIN):
                tentativas_antigas = _TENTATIVAS_LOGIN[chave_antiga]
                while (
                    tentativas_antigas
                    and agora - tentativas_antigas[0] >= _JANELA_TENTATIVAS
                ):
                    tentativas_antigas.popleft()
                if not tentativas_antigas:
                    del _TENTATIVAS_LOGIN[chave_antiga]
            tentativas = _TENTATIVAS_LOGIN[chave]
            if len(tentativas) >= limite:
                return max(1, int(_JANELA_TENTATIVAS - (agora - tentativas[0])))
            tentativas.append(agora)
        return 0

    def redirecionar_admin(self, destino="/editar"):
        if destino not in {
            "/editar",
            "/cadastro",
            "/admin/agenda",
            "/admin/relatorios",
            "/admin/cupons",
        }:
            destino = "/editar"
        parametros = urlencode({"proxima": destino})
        self.send_response(303)
        self.send_header("Location", f"/admin/entrar?{parametros}")
        self.adicionar_cabecalhos_seguranca()
        self.end_headers()

    def adicionar_cabecalhos_seguranca(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", (
            "default-src 'self'; base-uri 'none'; object-src 'none'; "
            "frame-ancestors 'none'; form-action 'self'; "
            "script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; upgrade-insecure-requests"
        ))
        if os.environ.get("SALAO_COOKIE_SECURE") == "1":
            self.send_header("Strict-Transport-Security", "max-age=31536000")

    def responder_tentativas_excedidas(self, espera):
        corpo = "Muitas tentativas. Aguarde antes de tentar novamente.".encode("utf-8")
        self.send_response(429)
        self.send_header("Retry-After", str(espera))
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.adicionar_cabecalhos_seguranca()
        self.end_headers()
        self.wfile.write(corpo)

    def responder(self, status, conteudo, tipo="text/html; charset=utf-8"):
        token_csrf = None
        if tipo.startswith("text/html"):
            token_csrf = self.csrf_atual()
            if isinstance(conteudo, bytes):
                conteudo = conteudo.decode("utf-8")
            conteudo = proteger_formularios_html(conteudo, token_csrf)
        corpo = conteudo if isinstance(conteudo, bytes) else conteudo.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.adicionar_cabecalhos_seguranca()
        if token_csrf:
            self.send_header("Set-Cookie", self.cookie_csrf(token_csrf))
        self.end_headers()
        self.wfile.write(corpo)

    def redirecionar(self, mensagem="", destino="/", erro=False, cookie=None):
        parametros = urlencode(
            ({"erro": mensagem} if erro else {"ok": mensagem}) if mensagem else {}
        )
        pagina = urlparse(destino)
        local = f"{pagina.path}?{parametros}" if parametros else pagina.path
        if pagina.fragment:
            local += f"#{pagina.fragment}"
        self.send_response(303)
        self.send_header("Location", local)
        self.adicionar_cabecalhos_seguranca()
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def do_GET(self):
        caminho = urlparse(self.path)
        if len(caminho.query) > 512:
            self.responder(414, "Consulta muito longa.", "text/plain; charset=utf-8")
            return
        if caminho.path.startswith("/static/"):
            relativo = caminho.path.removeprefix("/static/")
            arquivo = (PASTA_STATIC / relativo).resolve()
            try:
                arquivo.relative_to(PASTA_STATIC.resolve())
                conteudo = arquivo.read_bytes()
            except (OSError, ValueError):
                self.responder(404, "Arquivo não encontrado.", "text/plain; charset=utf-8")
                return
            tipo, _ = mimetypes.guess_type(arquivo.name)
            self.responder(200, conteudo, tipo or "application/octet-stream")
            return

        if caminho.path == "/disponibilidade":
            espera = self.limitar_tentativas("/disponibilidade", 120)
            if espera:
                self.send_response(429)
                self.send_header("Retry-After", str(espera))
                self.adicionar_cabecalhos_seguranca()
                self.end_headers()
                return
            consulta = parse_qs(caminho.query)
            horarios = horarios_disponiveis(
                consulta.get("servico", [""])[0],
                consulta.get("profissional", [""])[0],
                consulta.get("data", [""])[0],
            )
            self.responder(
                200, json.dumps(horarios), "application/json; charset=utf-8"
            )
            return

        if caminho.path == "/admin/entrar":
            if self.administrador_atual():
                self.redirecionar(destino="/editar")
                return
            consulta = parse_qs(caminho.query)
            proxima = consulta.get("proxima", ["/editar"])[0]
            if proxima not in {
                "/editar",
                "/cadastro",
                "/admin/agenda",
                "/admin/relatorios",
                "/admin/cupons",
            }:
                proxima = "/editar"
            self.responder(
                200,
                montar_pagina_autenticacao(
                    "entrar-admin.html",
                    consulta.get("erro", [""])[0],
                    "erro" in consulta,
                ).replace("$proxima", html.escape(proxima, quote=True)),
            )
            return
        if caminho.path == "/meus-agendamentos":
            cliente = self.cliente_atual()
            if not cliente:
                self.redirecionar(destino="/entrar")
                return
            consulta = parse_qs(caminho.query)
            erro = consulta.get("erro", [""])[0]
            mensagens = {
                "agendamento_cancelado": "Seu agendamento foi cancelado.",
                "avaliacao_salva": "Obrigado! Sua avaliação foi registrada.",
            }
            self.responder(
                200,
                montar_meus_agendamentos(
                    cliente,
                    erro or mensagens.get(consulta.get("ok", [""])[0], ""),
                    bool(erro),
                ),
            )
            return
        if caminho.path.startswith("/admin/"):
            administrador = self.administrador_atual()
            if not administrador:
                self.redirecionar_admin(caminho.path)
                return
            consulta = parse_qs(caminho.query)
            erro = consulta.get("erro", [""])[0]
            mensagens = {
                "situacao_atualizada": "O status do atendimento foi atualizado.",
                "cupom_criado": "Cupom criado com sucesso.",
                "cupom_desativado": "Cupom desativado.",
            }
            aviso = erro or mensagens.get(consulta.get("ok", [""])[0], "")
            if caminho.path == "/admin/agenda":
                pagina = montar_agenda_administrativa(
                    consulta, aviso, bool(erro), administrador
                )
            elif caminho.path == "/admin/relatorios":
                pagina = montar_relatorios(administrador)
            elif caminho.path == "/admin/cupons":
                pagina = montar_cupons(administrador, aviso, bool(erro))
            else:
                self.responder(404, "Página não encontrada.", "text/plain; charset=utf-8")
                return
            self.responder(200, pagina)
            return
        if caminho.path in {"/entrar", "/cadastro-cliente"}:
            cliente = self.cliente_atual()
            if cliente:
                self.redirecionar(destino="/")
                return
            consulta = parse_qs(caminho.query)
            erro = consulta.get("erro", [""])[0]
            sucesso = consulta.get("ok", [""])[0]
            if sucesso == "conta_criada":
                sucesso = "Conta criada. Você já está conectado."
            self.responder(
                200,
                montar_pagina_autenticacao(
                    "entrar.html" if caminho.path == "/entrar" else "cadastro-cliente.html",
                    erro or sucesso,
                    bool(erro),
                ),
            )
            return
        if caminho.path in {"/cadastro", "/editar"} and not self.administrador_atual():
            self.redirecionar_admin(caminho.path)
            return
        if caminho.path not in {"/", "/cadastro", "/exemplos", "/editar"}:
            self.responder(404, "Página não encontrada.", "text/plain; charset=utf-8")
            return
        if caminho.path == "/exemplos":
            self.send_response(301)
            self.send_header("Location", "/cadastro")
            self.end_headers()
            return
        consulta = parse_qs(caminho.query)
        erro = consulta.get("erro", [""])[0]
        sucesso = consulta.get("ok", [""])[0]
        inicio = caminho.path == "/"
        if sucesso == "nota_salva":
            sucesso = "Obrigada! Sua avaliação foi salva neste computador."
        elif sucesso == "cadastro_salvo":
            sucesso = "Especialista e serviços adicionados à página principal."
        elif sucesso == "localizacao_salva":
            sucesso = "Endereço do salão atualizado."
        elif sucesso == "edicao_salva":
            sucesso = "As alterações do especialista foram salvas."
        elif sucesso == "foto_removida":
            sucesso = "A foto foi excluída."
        elif sucesso == "servico_removido":
            sucesso = "O serviço foi excluído deste especialista. Agendamentos antigos foram preservados."
        elif sucesso == "profissional_removido":
            sucesso = "O especialista foi excluído do cadastro. O histórico de agendamentos foi preservado."
        elif sucesso == "agendamento_salvo":
            sucesso = "Agendamento confirmado! Confira em Meus agendamentos."
        if sucesso == "login_ok":
            sucesso = "Você entrou na sua conta."
        elif sucesso == "conta_criada":
            sucesso = "Sua conta foi criada e você já está conectado."
        elif sucesso == "logout_ok":
            sucesso = "Você saiu da sua conta."
        elif sucesso == "admin_login":
            sucesso = "Acesso administrativo autorizado."
        elif sucesso == "admin_logout":
            sucesso = "Você saiu da área administrativa."
        self.responder(
            200,
            montar_pagina(
                inicio,
                erro or sucesso,
                bool(erro),
                editar=caminho.path == "/editar",
                cliente=self.cliente_atual(),
                administrador=self.administrador_atual(),
            ),
        )

    def do_POST(self):
        caminho = urlparse(self.path).path
        caminho = {
            "/exemplos/adicionar": "/cadastro/adicionar",
            "/exemplos/localizacao": "/cadastro/localizacao",
        }.get(caminho, caminho)
        destinos = {
            "/sair": "/",
            "/admin/sair": "/",
            "/avaliar": "/meus-agendamentos",
            "/agendar": "/#agendar",
            "/agendamento/cancelar": "/meus-agendamentos",
            "/admin/agendamento/status": "/admin/agenda",
            "/admin/cupom/criar": "/admin/cupons",
            "/admin/cupom/desativar": "/admin/cupons",
            "/cadastro/adicionar": "/cadastro#novo",
            "/cadastro/localizacao": "/cadastro#localizacao",
            "/editar/salvar": "/editar",
            "/editar/foto/excluir": "/editar",
            "/editar/servico/excluir": "/editar",
            "/editar/especialista/excluir": "/editar",
            "/entrar": "/entrar",
            "/cadastro-cliente": "/cadastro-cliente",
            "/admin/entrar": "/admin/entrar",
        }
        if caminho not in destinos:
            self.responder(404, "Página não encontrada.", "text/plain; charset=utf-8")
            return
        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.responder(400, "Requisição inválida.", "text/plain; charset=utf-8")
            return
        if self.headers.get("Transfer-Encoding"):
            self.responder(400, "Transfer-Encoding não aceito.", "text/plain; charset=utf-8")
            return
        limite = 25 * 1024 * 1024 + 128 * 1024 if caminho in {"/cadastro/adicionar", "/editar/salvar", "/editar/servico/excluir"} else 10_000
        if tamanho <= 0 or tamanho > limite:
            self.responder(413, "Formulário inválido ou muito grande.", "text/plain; charset=utf-8")
            return
        try:
            dados, arquivos = ler_formulario(
                self.rfile.read(tamanho),
                self.headers.get("Content-Type", "application/x-www-form-urlencoded"),
            )
        except (UnicodeDecodeError, ValueError) as erro:
            self.redirecionar(str(erro), destinos[caminho], erro=True)
            return

        if not self.validar_csrf(dados):
            self.responder(403, "Formulário expirado ou origem não autorizada.")
            return

        if caminho == "/admin/sair":
            token = self.token_cookie("salao_admin")
            if token:
                encerrar_sessao_administrador(token)
            self.redirecionar(
                "admin_logout",
                "/",
                cookie=self.cookie_sessao("", nome="salao_admin", max_age=0),
            )
            return
        if caminho == "/sair":
            token = self.token_cookie("salao_sessao")
            if token:
                encerrar_sessao(token)
            self.redirecionar(
                "logout_ok",
                "/",
                cookie=self.cookie_sessao("", max_age=0),
            )
            return

        if caminho == "/admin/entrar":
            espera = self.limitar_tentativas("/admin/entrar", _MAX_TENTATIVAS_LOGIN)
            if espera:
                self.responder_tentativas_excedidas(espera)
                return
            try:
                administrador = autenticar_administrador(dados)
            except ValueError as erro:
                self.redirecionar(str(erro), "/admin/entrar", erro=True)
                return
            token = criar_sessao_administrador(administrador["id"])
            destino = dados.get("proxima", "/editar")
            if destino not in {
                "/editar",
                "/cadastro",
                "/admin/agenda",
                "/admin/relatorios",
                "/admin/cupons",
            }:
                destino = "/editar"
            self.redirecionar(
                "admin_login",
                destino,
                cookie=self.cookie_sessao(token, nome="salao_admin"),
            )
            return

        rotas_administrativas = {
            "/cadastro/adicionar",
            "/cadastro/localizacao",
            "/editar/salvar",
            "/editar/foto/excluir",
            "/editar/servico/excluir",
            "/editar/especialista/excluir",
            "/admin/agendamento/status",
            "/admin/cupom/criar",
            "/admin/cupom/desativar",
        }
        if caminho in rotas_administrativas and not self.administrador_atual():
            self.redirecionar_admin(
                "/cadastro"
                if caminho.startswith("/cadastro/")
                else "/admin/agenda"
                if caminho.startswith("/admin/")
                else "/editar"
            )
            return

        try:
            if caminho == "/entrar":
                espera = self.limitar_tentativas("/entrar", _MAX_TENTATIVAS_LOGIN)
                if espera:
                    self.responder_tentativas_excedidas(espera)
                    return
                cliente = autenticar_cliente(dados)
                cookie = self.cookie_sessao(criar_sessao(cliente["id"]))
                self.redirecionar("login_ok", "/", cookie=cookie)
                return
            if caminho == "/cadastro-cliente":
                espera = self.limitar_tentativas("/cadastro-cliente", 5)
                if espera:
                    self.responder_tentativas_excedidas(espera)
                    return
                cliente = cadastrar_cliente(dados)
                cookie = self.cookie_sessao(criar_sessao(cliente["id"]))
                self.redirecionar("conta_criada", "/", cookie=cookie)
                return
            if caminho == "/avaliar":
                cliente = self.cliente_atual()
                if not cliente:
                    self.redirecionar(
                        "Entre na sua conta para avaliar um atendimento.",
                        "/entrar",
                        erro=True,
                    )
                    return
                registrar_avaliacao_agendamento(dados, cliente["id"])
                sucesso = "avaliacao_salva"
            elif caminho == "/agendar":
                cliente = self.cliente_atual()
                if not cliente:
                    self.redirecionar(
                        "Entre ou crie uma conta para agendar.",
                        "/entrar",
                        erro=True,
                    )
                    return
                criar_agendamento(dados, cliente["id"])
                sucesso = "agendamento_salvo"
            elif caminho == "/agendamento/cancelar":
                cliente = self.cliente_atual()
                if not cliente:
                    self.redirecionar(destino="/entrar")
                    return
                cancelar_agendamento_cliente(dados.get("agendamento_id"), cliente["id"])
                sucesso = "agendamento_cancelado"
            elif caminho == "/admin/agendamento/status":
                atualizar_situacao_agendamento(
                    dados.get("agendamento_id"), dados.get("situacao")
                )
                sucesso = "situacao_atualizada"
            elif caminho == "/admin/cupom/criar":
                criar_cupom(dados)
                sucesso = "cupom_criado"
            elif caminho == "/admin/cupom/desativar":
                desativar_cupom(dados.get("cupom_id"))
                sucesso = "cupom_desativado"
            elif caminho == "/cadastro/adicionar":
                cadastrar_profissional(dados, arquivos.get("fotos", []))
                sucesso = "cadastro_salvo"
            elif caminho == "/editar/salvar":
                atualizar_profissional(dados, arquivos)
                sucesso = "edicao_salva"
            elif caminho == "/editar/foto/excluir":
                remover_foto_profissional(dados)
                sucesso = "foto_removida"
            elif caminho == "/editar/servico/excluir":
                remover_servico_profissional(dados)
                sucesso = "servico_removido"
            elif caminho == "/editar/especialista/excluir":
                remover_profissional(dados)
                sucesso = "profissional_removido"
            else:
                atualizar_localizacao(dados)
                sucesso = "localizacao_salva"
        except ValueError as erro:
            self.redirecionar(str(erro), destinos[caminho], erro=True)
            return
        except sqlite3.Error as erro:
            self.log_error("Não foi possível salvar os dados no SQLite: %s", erro)
            self.redirecionar(
                "Não foi possível salvar os dados. Tente novamente.",
                destinos[caminho],
                erro=True,
            )
            return
        self.redirecionar(sucesso, destinos[caminho])

    def log_message(self, formato, *args):
        print(f"[site] {self.address_string()} - {formato % args}")
