import sqlite3
import unicodedata
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from banco import conectar


PASTA_IMAGENS = Path(__file__).resolve().parent / "static" / "imagens" / "enviadas"


def registrar_avaliacao(dados):
    try:
        profissional_id = int(dados.get("profissional", ""))
        nota = int(dados.get("nota", ""))
    except (ValueError, TypeError):
        raise ValueError("Escolha uma avaliação de 1 a 5 estrelas.")
    if not 1 <= nota <= 5:
        raise ValueError("A avaliação precisa ser de 1 a 5 estrelas.")

    with conectar() as banco:
        resultado = banco.execute(
            "UPDATE profissionais SET avaliacao = ? WHERE id = ? AND ativo = 1",
            (nota, profissional_id),
        )
        if resultado.rowcount == 0:
            raise ValueError("Não encontramos esse profissional.")


def remover_foto_profissional(dados):
    try:
        profissional_id = int(dados.get("profissional_id", ""))
        indice = int(dados.get("indice_foto", ""))
    except (ValueError, TypeError):
        raise ValueError("Não foi possível identificar a foto selecionada.")
    with conectar() as banco:
        profissional = banco.execute(
            "SELECT foto FROM profissionais WHERE id = ? AND ativo = 1",
            (profissional_id,),
        ).fetchone()
        if not profissional:
            raise ValueError("Não encontramos esse especialista.")
        fotos = banco.execute(
            "SELECT id, caminho FROM fotos_profissionais WHERE profissional_id = ? ORDER BY id",
            (profissional_id,),
        ).fetchall()
        caminhos = [foto["caminho"] for foto in fotos]
        if not caminhos and profissional["foto"]:
            caminhos = [profissional["foto"]]
        if not 0 <= indice < len(caminhos):
            raise ValueError("Não encontramos essa foto.")
        caminho_removido = caminhos.pop(indice)
        banco.execute(
            "DELETE FROM fotos_profissionais WHERE profissional_id = ?",
            (profissional_id,),
        )
        banco.executemany(
            "INSERT INTO fotos_profissionais(profissional_id, caminho) VALUES (?, ?)",
            [(profissional_id, caminho) for caminho in caminhos],
        )
        banco.execute(
            "UPDATE profissionais SET foto = ? WHERE id = ?",
            (caminhos[0] if caminhos else "", profissional_id),
        )
    _apagar_fotos_antigas([caminho_removido], caminhos)


def remover_servico_profissional(dados):
    try:
        profissional_id = int(dados.get("profissional_id", ""))
        servico_id = int(dados.get("servico_para_excluir", ""))
    except (ValueError, TypeError):
        raise ValueError("Não foi possível identificar o serviço selecionado.")
    with conectar() as banco:
        associacao = banco.execute(
            """SELECT 1 FROM profissionais_servicos ps
            JOIN profissionais p ON p.id = ps.profissional_id
            WHERE ps.profissional_id = ? AND ps.servico_id = ? AND p.ativo = 1""",
            (profissional_id, servico_id),
        ).fetchone()
        if not associacao:
            raise ValueError("Esse serviço não pertence a esse especialista.")
        banco.execute(
            """DELETE FROM profissionais_servicos
            WHERE profissional_id = ? AND servico_id = ?""",
            (profissional_id, servico_id),
        )
        ainda_associado = banco.execute(
            "SELECT 1 FROM profissionais_servicos WHERE servico_id = ? LIMIT 1",
            (servico_id,),
        ).fetchone()
        if not ainda_associado:
            tem_agendamentos = banco.execute(
                "SELECT 1 FROM agendamentos WHERE servico_id = ? LIMIT 1",
                (servico_id,),
            ).fetchone()
            if not tem_agendamentos:
                banco.execute("DELETE FROM servicos WHERE id = ?", (servico_id,))


def remover_profissional(dados):
    try:
        profissional_id = int(dados.get("profissional_id", ""))
    except (ValueError, TypeError):
        raise ValueError("Não foi possível identificar o especialista.")
    with conectar() as banco:
        profissional = banco.execute(
            "SELECT id FROM profissionais WHERE id = ? AND ativo = 1",
            (profissional_id,),
        ).fetchone()
        if not profissional:
            raise ValueError("Não encontramos esse especialista.")
        fotos = [
            linha["caminho"]
            for linha in banco.execute(
                "SELECT caminho FROM fotos_profissionais WHERE profissional_id = ?",
                (profissional_id,),
            ).fetchall()
        ]
        servicos = [
            linha["servico_id"]
            for linha in banco.execute(
                "SELECT servico_id FROM profissionais_servicos WHERE profissional_id = ?",
                (profissional_id,),
            ).fetchall()
        ]
        banco.execute(
            """UPDATE profissionais SET ativo = 0, foto = ''
            WHERE id = ?""",
            (profissional_id,),
        )
        banco.execute(
            "DELETE FROM fotos_profissionais WHERE profissional_id = ?",
            (profissional_id,),
        )
        banco.execute(
            "DELETE FROM profissionais_servicos WHERE profissional_id = ?",
            (profissional_id,),
        )
        for servico_id in servicos:
            ainda_associado = banco.execute(
                "SELECT 1 FROM profissionais_servicos WHERE servico_id = ? LIMIT 1",
                (servico_id,),
            ).fetchone()
            tem_agendamentos = banco.execute(
                "SELECT 1 FROM agendamentos WHERE servico_id = ? LIMIT 1",
                (servico_id,),
            ).fetchone()
            if not ainda_associado and not tem_agendamentos:
                banco.execute("DELETE FROM servicos WHERE id = ?", (servico_id,))
    _apagar_fotos_antigas(fotos)


def atualizar_localizacao(dados):
    endereco = dados.get("endereco", "").strip()
    mapa = dados.get("mapa", "").strip()
    if not endereco or len(endereco) > 240:
        raise ValueError("Informe o endereço do salão (até 240 caracteres).")
    if mapa:
        partes_url = urlsplit(mapa)
        if partes_url.scheme not in {"http", "https"} or not partes_url.netloc:
            raise ValueError("O link do mapa precisa começar com http:// ou https://.")

    with conectar() as banco:
        banco.execute(
            """INSERT INTO configuracoes(chave, valor) VALUES ('endereco', ?)
            ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor""",
            (endereco,),
        )
        if mapa:
            banco.execute(
                """INSERT INTO configuracoes(chave, valor) VALUES ('mapa', ?)
                ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor""",
                (mapa,),
            )
        else:
            banco.execute("DELETE FROM configuracoes WHERE chave = 'mapa'")


def _slug_seguro(texto):
    normalizado = unicodedata.normalize("NFKD", texto)
    sem_acentos = "".join(caractere for caractere in normalizado if not unicodedata.combining(caractere))
    base = "-".join("".join(caractere.lower() if caractere.isalnum() else " " for caractere in sem_acentos).split())
    return f"{base[:90] or 'servico'}-{uuid.uuid4().hex[:8]}"


def _extensao_imagem(imagem):
    cabecalhos = (
        (b"\x89PNG\r\n\x1a\n", ".png"),
        (b"\xff\xd8\xff", ".jpg"),
        (b"GIF87a", ".gif"),
        (b"GIF89a", ".gif"),
    )
    extensao = next(
        (ext for assinatura, ext in cabecalhos if imagem.startswith(assinatura)),
        None,
    )
    if not extensao and len(imagem) >= 12 and imagem[:4] == b"RIFF" and imagem[8:12] == b"WEBP":
        extensao = ".webp"
    if not extensao:
        raise ValueError("Escolha uma imagem PNG, JPG, GIF ou WEBP.")
    return extensao


def _salvar_imagens(imagens):
    if isinstance(imagens, bytes):
        imagens = [imagens]
    imagens = [imagem for imagem in imagens if imagem]
    if len(imagens) > 5:
        raise ValueError("Você pode enviar até cinco fotos por especialista.")
    for imagem in imagens:
        if len(imagem) > 5 * 1024 * 1024:
            raise ValueError("Cada foto deve ter no máximo 5 MB.")
        _extensao_imagem(imagem)

    PASTA_IMAGENS.mkdir(parents=True, exist_ok=True)
    arquivos = []
    try:
        for imagem in imagens:
            extensao = _extensao_imagem(imagem)
            nome_arquivo = f"{uuid.uuid4().hex}{extensao}"
            caminho = PASTA_IMAGENS / nome_arquivo
            arquivos.append((f"/static/imagens/enviadas/{nome_arquivo}", caminho))
            caminho.write_bytes(imagem)
    except OSError:
        for _, caminho in arquivos:
            caminho.unlink(missing_ok=True)
        raise
    return arquivos


def _remover_imagens(arquivos):
    for _, caminho in arquivos:
        caminho.unlink(missing_ok=True)


def _apagar_fotos_antigas(caminhos, mantidos=()):
    mantidos = set(mantidos)
    caminhos = set(caminhos) - mantidos
    if not caminhos:
        return
    with conectar() as banco:
        em_uso = {
            linha["caminho"]
            for linha in banco.execute(
                "SELECT caminho FROM fotos_profissionais"
            ).fetchall()
        }
    for caminho in caminhos - em_uso:
        if not caminho.startswith("/static/imagens/enviadas/"):
            continue
        nome_arquivo = Path(caminho).name
        (PASTA_IMAGENS / nome_arquivo).unlink(missing_ok=True)


def cadastrar_profissional(dados, imagens=()):
    nome = dados.get("nome", "").strip()
    especialidade = dados.get("especialidade", "").strip()
    apresentacao = dados.get("apresentacao", "").strip()
    categoria_id = dados.get("categoria", "")
    if not nome or len(nome) > 120:
        raise ValueError("Informe o nome do especialista (até 120 caracteres).")
    if not especialidade or len(especialidade) > 100:
        raise ValueError("Informe a especialidade (até 100 caracteres).")
    if len(apresentacao) > 240:
        raise ValueError("A apresentação deve ter até 240 caracteres.")
    try:
        categoria_id = int(categoria_id)
    except (ValueError, TypeError):
        raise ValueError("Escolha a categoria dos serviços.")

    itens_servico = []
    for numero in range(1, 6):
        servico = dados.get(f"servico_{numero}", "").strip()
        preco = dados.get(f"preco_{numero}", "").strip()
        if not servico and not preco:
            continue
        if not servico or not preco:
            raise ValueError(f"Preencha o nome e o preço do serviço {numero}.")
        if len(servico) > 120:
            raise ValueError(f"O nome do serviço {numero} deve ter até 120 caracteres.")
        try:
            valor = Decimal(preco.replace(",", "."))
        except (InvalidOperation, ValueError):
            raise ValueError(f"Confira o preço do serviço {numero}.")
        if not valor.is_finite() or valor < 0 or valor > Decimal("999999.99"):
            raise ValueError(f"O preço do serviço {numero} deve ser entre R$ 0,00 e R$ 999.999,99.")
        centavos = int(valor * 100)
        if valor != Decimal(centavos) / 100:
            raise ValueError(f"O preço do serviço {numero} pode ter no máximo 2 casas decimais.")
        itens_servico.append((servico, centavos))

    if not 1 <= len(itens_servico) <= 5:
        raise ValueError("Adicione pelo menos um serviço; você pode incluir até cinco.")

    arquivos_foto = _salvar_imagens(imagens)
    caminhos_foto = [caminho for caminho, _ in arquivos_foto]
    primeira_foto = caminhos_foto[0] if caminhos_foto else ""
    try:
        with conectar() as banco:
            categoria = banco.execute(
                "SELECT id FROM categorias WHERE id = ?", (categoria_id,)
            ).fetchone()
            if not categoria:
                raise ValueError("A categoria selecionada não existe.")
            existente = banco.execute(
                "SELECT 1 FROM profissionais WHERE nome = ?", (nome,)
            ).fetchone()
            if existente:
                raise ValueError("Já existe um especialista com esse nome.")

            cursor = banco.execute(
                """INSERT INTO profissionais
                (nome, especialidade, apresentacao, foto, avaliacao, eh_exemplo)
                VALUES (?, ?, ?, ?, 0, 1)""",
                (nome, especialidade, apresentacao, primeira_foto),
            )
            profissional_id = cursor.lastrowid
            banco.executemany(
                """INSERT INTO fotos_profissionais(profissional_id, caminho)
                VALUES (?, ?)""",
                [(profissional_id, caminho) for caminho in caminhos_foto],
            )
            for servico, preco_centavos in itens_servico:
                slug = _slug_seguro(servico)
                cursor = banco.execute(
                    """INSERT INTO servicos
                    (categoria_id, nome, slug, descricao, duracao_minutos, preco_centavos)
                    VALUES (?, ?, ?, ?, 60, ?)""",
                    (
                        categoria_id,
                        servico,
                        slug,
                        f"Serviço oferecido por {nome}.",
                        preco_centavos,
                    ),
                )
                banco.execute(
                    """INSERT INTO profissionais_servicos(profissional_id, servico_id)
                    VALUES (?, ?)""",
                    (profissional_id, cursor.lastrowid),
                )
    except sqlite3.IntegrityError as erro:
        _remover_imagens(arquivos_foto)
        raise ValueError("Não foi possível adicionar: confira os dados informados.") from erro
    except Exception:
        _remover_imagens(arquivos_foto)
        raise


def atualizar_profissional(dados, uploads=()):
    try:
        profissional_id = int(dados.get("profissional_id", ""))
    except (ValueError, TypeError):
        raise ValueError("Não foi possível identificar o especialista.")

    nome = dados.get("nome", "").strip()
    especialidade = dados.get("especialidade", "").strip()
    apresentacao = dados.get("apresentacao", "").strip()
    if not nome or len(nome) > 120:
        raise ValueError("Informe o nome do especialista (até 120 caracteres).")
    if not especialidade or len(especialidade) > 100:
        raise ValueError("Informe a especialidade (até 100 caracteres).")
    if len(apresentacao) > 240:
        raise ValueError("A apresentação deve ter até 240 caracteres.")

    itens_servico = []
    for numero in range(1, 6):
        servico_id = dados.get(f"servico_id_{numero}", "").strip()
        servico = dados.get(f"servico_{numero}", "").strip()
        preco = dados.get(f"preco_{numero}", "").strip()
        categoria_id = dados.get(f"categoria_{numero}", "").strip()

        if not servico_id and not servico and not preco and not categoria_id:
            continue
        if not servico or not preco:
            raise ValueError(f"Preencha o nome e o preço do serviço {numero}.")
        if len(servico) > 120:
            raise ValueError(f"O nome do serviço {numero} deve ter até 120 caracteres.")
        try:
            valor = Decimal(preco.replace(",", "."))
            categoria_id = int(categoria_id) if categoria_id else None
            servico_id = int(servico_id) if servico_id else None
        except (InvalidOperation, ValueError):
            raise ValueError(f"Confira os dados do serviço {numero}.")
        if not valor.is_finite() or valor < 0 or valor > Decimal("999999.99"):
            raise ValueError(f"O preço do serviço {numero} deve ser entre R$ 0,00 e R$ 999.999,99.")
        centavos = int(valor * 100)
        if valor != Decimal(centavos) / 100:
            raise ValueError(f"O preço do serviço {numero} pode ter no máximo 2 casas decimais.")
        itens_servico.append((servico_id, servico, centavos, categoria_id))

    if len(itens_servico) > 5:
        raise ValueError("Use no máximo cinco serviços.")

    if isinstance(uploads, dict):
        arquivos_por_campo = {
            nome: imagens for nome, imagens in uploads.items() if imagens
        }
    else:
        arquivos_por_campo = {"fotos": uploads} if uploads else {}
    if sum(len(imagens) for imagens in arquivos_por_campo.values()) > 5:
        raise ValueError("Você pode enviar até cinco fotos por especialista.")

    arquivos_foto = []
    caminhos_por_campo = {}
    foto_anterior = ""
    fotos_anteriores = []
    try:
        for nome_campo, imagens in arquivos_por_campo.items():
            arquivos = _salvar_imagens(imagens)
            arquivos_foto.extend(arquivos)
            caminhos_por_campo[nome_campo] = [caminho for caminho, _ in arquivos]

        with conectar() as banco:
            profissional = banco.execute(
                "SELECT * FROM profissionais WHERE id = ? AND ativo = 1",
                (profissional_id,),
            ).fetchone()
            if not profissional:
                raise ValueError("Não encontramos esse especialista.")
            foto_anterior = profissional["foto"]
            fotos_anteriores = [
                linha["caminho"]
                for linha in banco.execute(
                    "SELECT caminho FROM fotos_profissionais WHERE profissional_id = ?",
                    (profissional_id,),
                ).fetchall()
            ]
            if not fotos_anteriores and foto_anterior:
                fotos_anteriores = [foto_anterior]
            duplicado = banco.execute(
                "SELECT 1 FROM profissionais WHERE nome = ? AND id != ?",
                (nome, profissional_id),
            ).fetchone()
            if duplicado:
                raise ValueError("Já existe outro especialista com esse nome.")

            fotos_finais = list(fotos_anteriores)
            for nome_campo, caminhos in caminhos_por_campo.items():
                if nome_campo == "fotos":
                    fotos_finais.extend(caminhos)
                    continue
                if not nome_campo.startswith("substituir_foto_"):
                    raise ValueError("Não foi possível identificar a foto que deseja trocar.")
                try:
                    indice = int(nome_campo.removeprefix("substituir_foto_"))
                except ValueError:
                    raise ValueError("Não foi possível identificar a foto que deseja trocar.")
                if not 0 <= indice < len(fotos_finais):
                    raise ValueError("A foto selecionada para troca não existe.")
                fotos_finais[indice] = caminhos[0]
                fotos_finais.extend(caminhos[1:])
            if len(fotos_finais) > 5:
                raise ValueError(
                    "A galeria pode ter até cinco fotos. Troque uma foto existente ou envie menos fotos novas."
                )

            banco.execute(
                """UPDATE profissionais
                SET nome = ?, especialidade = ?, apresentacao = ?, foto = ?
                WHERE id = ?""",
                (
                    nome,
                    especialidade,
                    apresentacao,
                    fotos_finais[0] if fotos_finais else "",
                    profissional_id,
                ),
            )
            if caminhos_por_campo:
                banco.execute(
                    "DELETE FROM fotos_profissionais WHERE profissional_id = ?",
                    (profissional_id,),
                )
                banco.executemany(
                    """INSERT INTO fotos_profissionais(profissional_id, caminho)
                    VALUES (?, ?)""",
                    [(profissional_id, caminho) for caminho in fotos_finais],
                )

            servicos_anteriores = banco.execute(
                """SELECT s.id FROM servicos s
                JOIN profissionais_servicos ps ON ps.servico_id = s.id
                WHERE ps.profissional_id = ?""",
                (profissional_id,),
            ).fetchall()
            ids_anteriores = {servico["id"] for servico in servicos_anteriores}
            ids_mantidos = set()
            for servico_id, nome_servico, preco_centavos, categoria_id in itens_servico:
                if servico_id is not None:
                    if servico_id not in ids_anteriores or servico_id in ids_mantidos:
                        raise ValueError("A lista de serviços deste especialista não é válida.")
                    ids_mantidos.add(servico_id)
                    if categoria_id is not None:
                        categoria = banco.execute(
                            "SELECT id FROM categorias WHERE id = ?", (categoria_id,)
                        ).fetchone()
                        if not categoria:
                            raise ValueError("A área de um dos serviços não existe.")
                    else:
                        categoria = banco.execute(
                            "SELECT categoria_id FROM servicos WHERE id = ?", (servico_id,)
                        ).fetchone()
                        categoria_id = categoria["categoria_id"]
                    banco.execute(
                        """UPDATE servicos
                        SET nome = ?, preco_centavos = ?, categoria_id = ?,
                            descricao = ?
                        WHERE id = ?""",
                        (
                            nome_servico,
                            preco_centavos,
                            categoria_id,
                            f"Serviço oferecido por {nome}.",
                            servico_id,
                        ),
                    )
                else:
                    if categoria_id is None:
                        raise ValueError(f"Escolha a área do serviço {nome_servico}.")
                    categoria = banco.execute(
                        "SELECT id FROM categorias WHERE id = ?", (categoria_id,)
                    ).fetchone()
                    if not categoria:
                        raise ValueError("A área de um dos serviços não existe.")
                    cursor = banco.execute(
                        """INSERT INTO servicos
                        (categoria_id, nome, slug, descricao, duracao_minutos, preco_centavos)
                        VALUES (?, ?, ?, ?, 60, ?)""",
                        (
                            categoria_id,
                            nome_servico,
                            _slug_seguro(nome_servico),
                            f"Serviço oferecido por {nome}.",
                            preco_centavos,
                        ),
                    )
                    servico_id = cursor.lastrowid
                    banco.execute(
                        """INSERT INTO profissionais_servicos(profissional_id, servico_id)
                        VALUES (?, ?)""",
                        (profissional_id, servico_id),
                    )

            ids_removidos = ids_anteriores - ids_mantidos
            for servico_id in ids_removidos:
                banco.execute(
                    "DELETE FROM profissionais_servicos WHERE profissional_id = ? AND servico_id = ?",
                    (profissional_id, servico_id),
                )
                ainda_associado = banco.execute(
                    "SELECT 1 FROM profissionais_servicos WHERE servico_id = ? LIMIT 1",
                    (servico_id,),
                ).fetchone()
                tem_agendamentos = banco.execute(
                    "SELECT 1 FROM agendamentos WHERE servico_id = ? LIMIT 1",
                    (servico_id,),
                ).fetchone()
                if not ainda_associado and not tem_agendamentos:
                    banco.execute("DELETE FROM servicos WHERE id = ?", (servico_id,))
    except sqlite3.IntegrityError as erro:
        _remover_imagens(arquivos_foto)
        raise ValueError("Não foi possível salvar as alterações; confira os dados informados.") from erro
    except Exception:
        _remover_imagens(arquivos_foto)
        raise

    if caminhos_por_campo:
        _apagar_fotos_antigas(fotos_anteriores, fotos_finais)
