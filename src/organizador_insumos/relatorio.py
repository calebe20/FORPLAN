import hashlib
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.metadata import version
from itertools import groupby
from pathlib import Path
from tempfile import mkdtemp

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import IllegalCharacterError
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from .agrupamento import Grupo, Processado, representante
from .analise import Analise
from .assistente_ia import NOME_ASSISTENTE, gerar_assistente
from .atributos import extrair
from .configuracao import Configuracao
from .familias_codigo import Votacao, codigo_numerico
from .io_planilhas import Importacao
from .lexico import chave_lexical, limpar_nome
from .pendencias import linhas_pendencias
from .taxonomia import Classificacao, ResultadoTaxonomia, linhas_arvore, nome_base

_CABECALHO = PatternFill("solid", fgColor="17324D")
_ENTRADA = PatternFill("solid", fgColor="E4F1FF")
_FAIXA = PatternFill("solid", fgColor="F3F6FA")
_FONTE_CABECALHO = Font(name="Calibri", size=10, color="FFFFFF", bold=True)
_FONTE_DADOS = Font(name="Calibri", size=10, color="1A2735")
_ALINHAMENTO = Alignment(vertical="center", wrap_text=False)
_ALTURA_LINHA = 12  # pontos no Excel, equivalentes a 16 px a 96 dpi
STATUS = ("aprovado", "automático", "revisar", "pendente")


def sha256_arquivo(arquivo: Path) -> str:
    with arquivo.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _itens_ordenados(grupos: list[Grupo], abas: list[str]) -> list[tuple[Grupo, Processado]]:
    ordem_abas = {aba: indice for indice, aba in enumerate(abas)}
    pares = ((grupo, item) for grupo in grupos for item in grupo.itens)
    return sorted(
        pares, key=lambda par: (ordem_abas.get(par[1].original.aba, 0), par[1].original.linha)
    )


def _linhas_itens(
    grupos: list[Grupo],
    entrada: Path,
    abas: list[str],
    analise: Analise | None,
    taxonomia: ResultadoTaxonomia | None,
    familias_codigo: dict[str, Votacao] | None,
) -> Iterable[tuple]:
    for grupo, item in _itens_ordenados(grupos, abas):
        original = item.original
        linha = (
            original.id,
            original.descricao,
            grupo.status,
            grupo.id,
            grupo.representante.original.id,
            original.codigo,
            original.unidade,
            original.origem,
            str(entrada),
            original.aba,
            original.linha,
            item.texto.descricao,
            item.chave_item,
            item.texto.fingerprint,
            item.unidade_comparacao,
            " | ".join(item.texto.transformacoes),
            grupo.motivo,
            original.grupo_servico,
        )
        if analise is not None:
            ficha = analise.atributos[original.id]
            linha += (
                ficha.base,
                ficha.nucleo,
                " | ".join(ficha.medidas),
                " | ".join(ficha.materiais),
                " | ".join(ficha.criticos),
                " | ".join(ficha.referencias),
            )
        if taxonomia is not None:
            local = taxonomia.por_item[original.id]
            linha += (local.familia, local.subfamilia, local.variacao, local.motivo)
        if familias_codigo is not None:
            voto = familias_codigo[original.id]
            linha += (
                original.familia_codigo,
                voto.codigo,
                voto.situacao,
                voto.votos or None,
                voto.codigos_validos or None,
            )
        yield linha


def _variantes(grupo: Grupo) -> tuple[int, str]:
    variantes = Counter(item.original.descricao for item in grupo.itens)
    trechos = []
    for descricao, quantidade in variantes.most_common(4):
        resumo = " ".join(descricao.split())
        if len(resumo) > 150:
            resumo = resumo[:147] + "…"
        trechos.append(f"{quantidade} × {resumo}")
    if len(variantes) > len(trechos):
        trechos.append(f"+{len(variantes) - len(trechos)} (consulte itens_processados)")
    return len(variantes), "\n".join(trechos)


def _linhas_grupos(
    grupos: list[Grupo],
    analise: Analise | None,
    taxonomia: ResultadoTaxonomia | None,
    familias_codigo: dict[str, Votacao] | None,
) -> Iterable[tuple]:
    sugestoes = {
        "exato": "aprovar",
        "individual": "manter todos",
        "fingerprint": "revisar depois",
        "pendente": "revisar depois",
        "medidas": "aprovar",
        "revisado": "revisar depois",
        "aproximado": "revisar depois",
    }
    ordem_status = {"revisar": 0, "pendente": 1, "automático": 2, "aprovado": 3}
    for grupo in sorted(
        grupos, key=lambda g: (ordem_status[g.status], g.tipo != "medidas", -len(g.itens), g.id)
    ):
        quantidade, variantes = _variantes(grupo)
        original = grupo.representante.original
        descricao = original.descricao
        if analise is not None:
            descricao = analise.atributos[original.id].base or descricao
        voto = familias_codigo[original.id] if familias_codigo is not None else None
        linha = (
            grupo.status,
            grupo.tipo,
            grupo.representante.unidade_comparacao,
            grupo.representante.grupo_servico_comparacao,
            descricao,
            *((voto.codigo,) if voto is not None else ()),
            len(grupo.itens),
            sugestoes[grupo.tipo],
            None,
            grupo.id,
            grupo.representante.original.id,
            quantidade,
            variantes,
            len({item.chave_item for item in grupo.itens}),
            grupo.motivo,
        )
        if analise is not None:
            linha += (grupo.menor_score_bases, original.descricao)
        if taxonomia is not None:
            local = taxonomia.por_item[original.id]
            linha += (local.familia, local.subfamilia)
        if voto is not None:
            linha += (voto.situacao, voto.votos or None, voto.codigos_validos or None)
        yield linha


def _linhas_pares(analise: Analise) -> Iterable[tuple]:
    grupos = {item.original.id: grupo.id for grupo in analise.grupos for item in grupo.itens}
    prioridade = {"revisar": 0, "conflito": 1, "automático": 2, "não agrupar": 3}
    for par in sorted(
        analise.pares, key=lambda p: (prioridade[p.avaliacao.status], -p.avaliacao.score)
    ):
        id_a, id_b = par.a.original.id, par.b.original.id
        unido = grupos[id_a] == grupos[id_b]
        if unido:
            efeito = "mesmo grupo"
        elif par.avaliacao.agrupavel:
            efeito = "separados pela validação do grupo"
        else:
            efeito = "grupos separados"
        yield (
            par.avaliacao.status,
            par.avaliacao.score,
            analise.atributos[id_a].base,
            analise.atributos[id_b].base,
            efeito,
            par.avaliacao.motivo,
            ", ".join(sorted(par.vizinhanca.metodos)),
            par.vizinhanca.tfidf,
            id_a,
            id_b,
            grupos[id_a],
            grupos[id_b],
            par.a.unidade_comparacao,
            par.b.unidade_comparacao,
            par.a.grupo_servico_comparacao,
            par.b.grupo_servico_comparacao,
        )


def _linhas_auditoria(
    entrada: Path,
    hash_entrada: str,
    instante: datetime,
    config: Configuracao,
    importacao: Importacao,
    grupos: list[Grupo],
    analise: Analise | None,
    taxonomia: ResultadoTaxonomia | None,
    familias_codigo: dict[str, Votacao] | None,
) -> Iterable[tuple]:
    grupos_por_status = Counter(grupo.status for grupo in grupos)
    itens_por_status: Counter[str] = Counter()
    for grupo in grupos:
        itens_por_status[grupo.status] += len(grupo.itens)
    dados = {
        "arquivo_entrada": str(entrada),
        "sha256_entrada": hash_entrada,
        "data_hora_utc": instante.isoformat(timespec="seconds"),
        "versao_programa": version("organizador-insumos"),
        "versao_configuracao": config.versao,
        "arquivo_configuracao": str(config.arquivo),
        "sha256_configuracao": config.sha256,
        "abas_lidas": " | ".join(importacao.abas),
        "linhas_de_dados": len(importacao.itens) + len(importacao.descartes),
        "itens_importados": len(importacao.itens),
        "linhas_descartadas": len(importacao.descartes),
        "grupos_totais": len(grupos),
        "grupos_exatos": sum(grupo.tipo == "exato" for grupo in grupos),
        "grupos_fingerprint": sum(grupo.tipo == "fingerprint" for grupo in grupos),
        "representantes_propostos": len(grupos),
    }
    yield from (("execução", nome, valor) for nome, valor in dados.items())
    for status in STATUS:
        yield ("contagem", f"grupos_{status}", grupos_por_status[status])
        yield ("contagem", f"itens_{status}", itens_por_status[status])
    for campo in (
        "descricao",
        "codigo",
        "unidade",
        "origem",
        "grupo_servico",
        "id",
        "linha_cabecalho",
    ):
        yield ("parâmetro", f"entrada.{campo}", getattr(config.entrada, campo))
    yield ("parâmetro", "entrada.revisar_sem_unidade", config.entrada.revisar_sem_unidade)
    if entrada.suffix.lower() == ".csv":
        yield ("parâmetro", "entrada.separador_csv", config.entrada.separador_csv)
        yield ("parâmetro", "entrada.codificacao_csv", config.entrada.codificacao_csv)
    if analise is None:
        yield ("parâmetro", "limiar_similaridade", "Fase 1 usa igualdade, sem limiar numérico.")
    else:
        for nome, valor in asdict(config.similaridade).items():
            yield (
                "parâmetro",
                f"similaridade.{nome}",
                str(valor) if isinstance(valor, (list, tuple)) else valor,
            )
        yield ("contagem", "pares_avaliados", len(analise.pares))
        for status, quantidade in sorted(
            Counter(p.avaliacao.status for p in analise.pares).items()
        ):
            yield ("contagem", f"pares_{status}", quantidade)
        yield ("contagem", "grupos_com_medidas", sum(g.tipo == "medidas" for g in grupos))
        yield ("contagem", "grupos_aproximados", sum(g.tipo == "aproximado" for g in grupos))
        yield (
            "regra",
            "encadeamento",
            "Toda comparação entre bases do grupo precisa ser compatível.",
        )
    yield ("regra", "chave_item", "Descrição normalizada completa e unidade ao agrupar.")
    yield ("regra", "veto", "Unidades ou grupos de serviços distintos ficam em grupos separados.")
    yield ("regra", "fingerprint", "Tokens ordenados com multiplicidade e unidade ao agrupar.")
    ignorados = ", ".join(config.regras.ignorar_no_fingerprint)
    yield ("parâmetro", "ignorar_no_fingerprint", ignorados)
    for nome, expressao in config.regras.remocoes.items():
        yield ("remoção", nome, expressao)
    for chave, valor in config.regras.aliases.items():
        yield ("alias", chave, valor)
    yield ("regra", "normalização", "Caixa, acentos, espaços, pontuação e formatos de medida.")
    yield ("regra", "representante", "Maior frequência original, menos remoções, menor ID.")
    for descarte in importacao.descartes:
        yield ("descarte", "linha não importada", descarte.motivo, descarte.aba, descarte.linha)
    if taxonomia is not None:
        dicionario = taxonomia.dicionario
        yield ("taxonomia", "arquivo_taxonomia", str(dicionario.arquivo))
        yield ("taxonomia", "versao_taxonomia", dicionario.versao)
        yield ("taxonomia", "sha256_taxonomia", dicionario.sha256)
        classificacoes = list(taxonomia.por_item.values())
        familias = {local.familia for local in classificacoes if local.familia}
        subfamilias = {
            (local.familia, local.subfamilia) for local in classificacoes if local.subfamilia
        }
        yield ("taxonomia", "familias_identificadas", len(familias))
        yield ("taxonomia", "subfamilias_identificadas", len(subfamilias))
        yield ("taxonomia", "itens_na_arvore", sum(bool(local.familia) for local in classificacoes))
        yield ("taxonomia", "itens_sem_familia", sum(not local.familia for local in classificacoes))
        yield (
            "taxonomia",
            "itens_com_familia_sem_subfamilia",
            sum(bool(local.familia and not local.subfamilia) for local in classificacoes),
        )
    if familias_codigo is not None:
        yield ("família numérica", "coluna_familia_codigo", config.entrada.familia_codigo)
        yield (
            "família numérica",
            "regra_familia_codigo",
            "Código mais frequente por descrição-base, unidade e grupo de serviço. "
            "Sem código válido ou empate, fica em branco.",
        )
        for situacao, quantidade in sorted(
            Counter(v.situacao for v in familias_codigo.values()).items()
        ):
            yield ("família numérica", f"itens_{situacao.replace(' ', '_')}", quantidade)
        contagem_grupos = Counter(
            familias_codigo[g.representante.original.id].situacao for g in grupos
        )
        for situacao, quantidade in sorted(contagem_grupos.items()):
            yield ("família numérica", f"grupos_{situacao.replace(' ', '_')}", quantidade)


def _preencher(
    aba: Worksheet,
    colunas: dict[str, int],
    linhas: Iterable[tuple],
    congelar: str = "A2",
) -> None:
    aba.sheet_format.defaultRowHeight = _ALTURA_LINHA
    aba.sheet_view.showGridLines = False
    aba.sheet_view.zoomScale = 100
    for indice, (rotulo, largura) in enumerate(colunas.items(), 1):
        celula = aba.cell(1, indice, rotulo)
        celula.fill = _CABECALHO
        celula.font = _FONTE_CABECALHO
        celula.alignment = _ALINHAMENTO
        aba.column_dimensions[get_column_letter(indice)].width = max(largura, len(rotulo) + 4)
    aba.row_dimensions[1].height = _ALTURA_LINHA
    aba.freeze_panes = congelar
    for linha, valores in enumerate(linhas, 2):
        if linha > 1_048_576:
            raise ValueError(f"A aba {aba.title} excede o limite de linhas do Excel.")
        for indice, valor in enumerate(valores, 1):
            if isinstance(valor, str):
                if len(valor.encode("utf-16-le")) // 2 > 32_767:
                    raise ValueError(
                        f"Texto excede o limite do Excel em {aba.title}, linha {linha}, "
                        f"coluna {indice}. A entrada foi preservada."
                    )
            try:
                celula = aba.cell(linha, indice, valor)
            except IllegalCharacterError as erro:
                raise ValueError(
                    f"Caractere incompatível com Excel em {aba.title}, linha {linha}, "
                    f"coluna {indice}."
                ) from erro
            if isinstance(valor, str):
                # Texto de origem continua literal, inclusive se começar com '='.
                celula.data_type = "s"
            celula.alignment = _ALINHAMENTO
            celula.font = _FONTE_DADOS
            if linha % 2 == 0:
                celula.fill = _FAIXA
    aba.auto_filter.ref = aba.dimensions


def _validar_decisoes(aba: Worksheet, indice: int) -> None:
    if aba.max_row == 1:
        return
    validacao = DataValidation(
        type="list",
        formula1='"aprovar,separar,manter todos,revisar depois"',
        allow_blank=True,
        showErrorMessage=True,
        errorTitle="Decisão inválida",
        error="Escolha uma das decisões disponíveis na lista.",
    )
    aba.add_data_validation(validacao)
    coluna = get_column_letter(indice)
    validacao.add(f"{coluna}2:{coluna}{aba.max_row}")
    for linha in range(2, aba.max_row + 1):
        aba.cell(linha, indice).fill = _ENTRADA


def _montar_abas_detalhadas(
    workbook: Workbook,
    instante: datetime,
    entrada: Path,
    hash_entrada: str,
    config: Configuracao,
    importacao: Importacao,
    grupos: list[Grupo],
    analise: Analise | None,
    taxonomia: ResultadoTaxonomia | None,
    familias_codigo: dict[str, Votacao] | None,
) -> None:
    revisao = workbook.active
    revisao.title = "grupos_revisao"
    _preencher(
        revisao,
        {
            "status": 15,
            "tipo_grupo": 16,
            "unidade": 12,
            "grupo_servico": 18,
            ("descricao_base" if analise is not None else "descricao_representante"): 58,
            **({"familia_codigo": 18} if familias_codigo is not None else {}),
            "quantidade_itens": 19,
            "decisao_sugerida": 21,
            "decisao_humana": 21,
            "id_grupo": 30,
            "id_representante": 30,
            "quantidade_variantes": 23,
            "variantes_amostra": 68,
            "quantidade_chaves_exatas": 25,
            "motivo": 54,
            **({"menor_score_bases": 23, "descricao_representante": 60} if analise else {}),
            **({"familia": 27, "subfamilia": 33} if taxonomia else {}),
            **(
                {"familia_situacao": 24, "familia_votos": 17, "familia_codigos_validos": 24}
                if familias_codigo is not None
                else {}
            ),
        },
        _linhas_grupos(grupos, analise, taxonomia, familias_codigo),
        "E2",
    )
    colunas_revisao = {celula.value: celula.column for celula in revisao[1]}
    _validar_decisoes(revisao, colunas_revisao["decisao_humana"])
    if familias_codigo is not None:
        for linha in range(2, revisao.max_row + 1):
            revisao.cell(linha, colunas_revisao["familia_codigo"]).fill = _ENTRADA
    if analise is not None:
        variantes = get_column_letter(colunas_revisao["variantes_amostra"])
        revisao.column_dimensions[variantes].hidden = True
    _preencher(
        workbook.create_sheet("itens_processados"),
        {
            "id": 30,
            "descricao_original": 58,
            "status": 15,
            "id_grupo": 30,
            "id_representante": 30,
            "codigo_original": 21,
            "unidade_original": 22,
            "origem_original": 29,
            "arquivo_entrada": 58,
            "aba_entrada": 24,
            "linha_entrada": 17,
            "descricao_normalizada": 55,
            "chave_item": 55,
            "fingerprint": 55,
            "unidade_comparacao": 22,
            "transformacoes": 48,
            "motivo": 54,
            "grupo_servico_original": 25,
            **(
                {
                    "descricao_base": 55,
                    "nucleo_busca": 22,
                    "medidas_extraidas": 48,
                    "materiais": 26,
                    "atributos_criticos": 33,
                    "referencias_residuais": 31,
                }
                if analise
                else {}
            ),
            **(
                {"familia": 27, "subfamilia": 33, "variacao": 46, "motivo_taxonomia": 39}
                if taxonomia
                else {}
            ),
            **(
                {
                    "familia_codigo_original": 25,
                    "familia_codigo_sugerido": 25,
                    "familia_situacao": 24,
                    "familia_votos": 17,
                    "familia_codigos_validos": 24,
                }
                if familias_codigo is not None
                else {}
            ),
        },
        _linhas_itens(grupos, entrada, importacao.abas, analise, taxonomia, familias_codigo),
        "B2",
    )
    _preencher(
        workbook.create_sheet("auditoria"),
        {"tipo": 15, "campo": 32, "valor": 78, "aba": 20, "linha": 13},
        _linhas_auditoria(
            entrada,
            hash_entrada,
            instante,
            config,
            importacao,
            grupos,
            analise,
            taxonomia,
            familias_codigo,
        ),
    )
    if analise is not None:
        _preencher(
            workbook.create_sheet("pares_candidatos"),
            {
                "status": 16,
                "score": 12,
                "descricao_base_a": 52,
                "descricao_base_b": 52,
                "efeito": 34,
                "motivo": 45,
                "metodos": 32,
                "similaridade_tfidf": 21,
                "id_a": 30,
                "id_b": 30,
                "id_grupo_a": 30,
                "id_grupo_b": 30,
                "unidade_a": 14,
                "unidade_b": 14,
                "grupo_servico_a": 19,
                "grupo_servico_b": 19,
            },
            _linhas_pares(analise),
            "C2",
        )
    if taxonomia is not None:
        _preencher(
            workbook.create_sheet("arvore", index=1),
            {
                "familia": 26,
                **({"familia_codigo": 18} if familias_codigo is not None else {}),
                "subfamilia": 37,
                "grupo_servico": 17,
                "unidade": 12,
                "variacao": 43,
                "quantidade_itens": 21,
                "quantidade_representantes": 30,
                "exemplos": 78,
            },
            linhas_arvore(grupos, taxonomia, familias_codigo),
            "C2",
        )
        _preencher(
            workbook.create_sheet("pendencias", index=2),
            {
                "tipo": 26,
                "familia": 26,
                "termo_sugerido": 27,
                "quantidade": 14,
                "motivo": 65,
                "descricao_original": 60,
                "id_item": 30,
                "id_grupo": 30,
                "unidade": 12,
                "grupo_servico": 18,
                "aba_entrada": 24,
                "linha_entrada": 17,
            },
            linhas_pendencias(grupos, taxonomia, analise),
            "B2",
        )


def _ordem_taxonomia(local: Classificacao) -> tuple[bool, str, bool, str]:
    return not local.familia, local.familia, not local.subfamilia, local.subfamilia


def _referencias_origem(itens: Iterable[Processado]) -> str:
    por_aba: dict[str, list[int]] = defaultdict(list)
    for item in itens:
        original = item.original
        por_aba[original.aba or "CSV"].append(original.linha)
    referencias = []
    for aba, linhas in por_aba.items():
        intervalos = []
        for _, bloco in groupby(enumerate(sorted(linhas)), key=lambda par: par[1] - par[0]):
            numeros = [linha for _, linha in bloco]
            inicio, fim = numeros[0], numeros[-1]
            intervalos.append(str(inicio) if inicio == fim else f"{inicio}–{fim}")
        referencias.append(f"{aba}: {', '.join(intervalos)}")
    return " | ".join(referencias)


def _linhas_aba_unica(
    grupos: list[Grupo],
    abas: list[str],
    analise: Analise | None,
    taxonomia: ResultadoTaxonomia | None,
    familias_codigo: dict[str, Votacao] | None,
) -> Iterable[tuple]:
    ordem_abas = {aba: indice for indice, aba in enumerate(abas)}
    representantes = sorted(
        grupos,
        key=lambda grupo: (
            ordem_abas.get(grupo.representante.original.aba, 0),
            grupo.representante.original.linha,
        ),
    )
    if taxonomia is not None:
        classificacoes = taxonomia.por_item
        representantes.sort(
            key=lambda grupo: _ordem_taxonomia(classificacoes[grupo.representante.original.id])
        )
    for grupo in representantes:
        item = grupo.representante
        original = item.original
        ficha = analise.atributos[original.id] if analise is not None else None
        base = ficha.base if ficha else extrair(item.chave_item).base
        local = taxonomia.por_item[original.id] if taxonomia is not None else None
        nome_definido = (
            taxonomia.dicionario.nome_catalogo(item.chave_item, local.familia, local.subfamilia)
            if taxonomia and local
            else ""
        )
        base = limpar_nome(nome_definido) if nome_definido else nome_base(base, local)
        voto = familias_codigo[original.id] if familias_codigo is not None else None
        motivo = " ".join(m for m in (grupo.motivo, local.motivo if local else "") if m)
        yield (
            *((local.familia, local.subfamilia) if local is not None else ()),
            base,
            item.unidade_comparacao,
            *((voto.codigo,) if voto is not None else ()),
            item.grupo_servico_comparacao,
            original.codigo,
            grupo.status,
            original.descricao,
            grupo.tipo,
            len(grupo.itens),
            _referencias_origem(grupo.itens),
            None,
            None,
            motivo,
            *((local.variacao,) if local is not None else ()),
            *(
                (
                    original.familia_codigo,
                    voto.situacao,
                    voto.votos or None,
                    voto.codigos_validos or None,
                )
                if voto is not None
                else ()
            ),
            *((" | ".join(ficha.medidas),) if ficha is not None else ()),
            item.texto.descricao,
            " | ".join(item.texto.transformacoes),
            original.origem,
            original.aba,
            original.linha,
            grupo.id,
            original.id,
            None,
            *((voto.codigo,) if voto is not None else ()),
            item.grupo_servico_comparacao,
        )


def _montar_aba_unica(
    workbook: Workbook,
    instante: datetime,
    entrada: Path,
    hash_entrada: str,
    config: Configuracao,
    importacao: Importacao,
    grupos: list[Grupo],
    analise: Analise | None,
    taxonomia: ResultadoTaxonomia | None,
    familias_codigo: dict[str, Votacao] | None,
) -> None:
    aba = workbook.active
    aba.title = "insumos"
    colunas = {
        **({"familia": 24, "subfamilia": 32} if taxonomia is not None else {}),
        "descricao_base": 54,
        "unidade": 12,
        **({"familia_codigo": 18} if familias_codigo is not None else {}),
        "grupo_servico": 18,
        "codigo": 16,
        "status": 15,
        "descricao_original": 62,
        "tipo_grupo": 16,
        "quantidade_no_grupo": 23,
        "linhas_originais": 40,
        "decisao_humana": 21,
        "unir_com": 27,
        "motivo": 56,
        **({"variacao": 37} if taxonomia is not None else {}),
        **(
            {
                "familia_codigo_original": 26,
                "familia_situacao": 23,
                "familia_votos": 17,
                "familia_codigos_validos": 25,
            }
            if familias_codigo is not None
            else {}
        ),
        **({"medidas_extraidas": 39} if analise is not None else {}),
        "descricao_normalizada": 55,
        "transformacoes": 43,
        "origem": 22,
        "aba_origem": 23,
        "linha_origem": 17,
        "id_grupo": 30,
        "id_representante": 30,
        "representante_escolhido": 27,
        **({"familia_codigo_inicial": 26} if familias_codigo is not None else {}),
        "grupo_servico_inicial": 24,
    }
    _preencher(
        aba,
        colunas,
        _linhas_aba_unica(grupos, importacao.abas, analise, taxonomia, familias_codigo),
        "C2",
    )
    indices = {nome: indice for indice, nome in enumerate(colunas, 1)}
    for nome in ("familia_codigo_inicial", "grupo_servico_inicial"):
        if nome in indices:
            aba.column_dimensions[get_column_letter(indices[nome])].hidden = True
    _validar_decisoes(aba, indices["decisao_humana"])
    if familias_codigo is not None:
        for linha in range(2, aba.max_row + 1):
            aba.cell(linha, indices["familia_codigo"]).fill = _ENTRADA
    campos = _linhas_auditoria(
        entrada,
        hash_entrada,
        instante,
        config,
        importacao,
        grupos,
        analise,
        taxonomia,
        familias_codigo,
    )
    metadados = [f"{campo}: {valor}" for tipo, campo, valor, *_ in campos if tipo != "descarte"]
    for motivo, quantidade in sorted(Counter(d.motivo for d in importacao.descartes).items()):
        metadados.append(f"{motivo}: {quantidade}")
    workbook.properties.description = "\n".join(metadados)


def exportar(
    pasta_saida: Path,
    entrada: Path,
    hash_entrada: str,
    config: Configuracao,
    importacao: Importacao,
    grupos: list[Grupo],
    analise: Analise | None = None,
    taxonomia: ResultadoTaxonomia | None = None,
    familias_codigo: dict[str, Votacao] | None = None,
) -> Path:
    instante = datetime.now(UTC)
    workbook = Workbook()
    montar = _montar_aba_unica if config.formato_saida == "unica" else _montar_abas_detalhadas
    montar(
        workbook,
        instante,
        entrada,
        hash_entrada,
        config,
        importacao,
        grupos,
        analise,
        taxonomia,
        familias_codigo,
    )
    pasta_saida.mkdir(parents=True, exist_ok=True)
    pasta = Path(mkdtemp(prefix=instante.strftime("%Y%m%dT%H%M%SZ_"), dir=pasta_saida))
    arquivo = pasta / "revisao_insumos.xlsx"
    temporario = pasta / "revisao_insumos.tmp"
    try:
        workbook.save(temporario)
        temporario.replace(arquivo)
    except Exception:
        temporario.unlink(missing_ok=True)
        pasta.rmdir()
        raise
    return arquivo


def _linhas_catalogo(
    aprovados: list[Grupo],
    analise: Analise | None,
    taxonomia: ResultadoTaxonomia | None,
    familias_codigo: dict[str, Votacao] | None,
) -> Iterable[tuple]:
    conjuntos: dict[tuple[str, str, str, str, str, int], list[tuple[Grupo, list[Processado]]]] = (
        defaultdict(list)
    )
    subfamilias = {}
    for grupo in aprovados:
        item = grupo.representante
        local = taxonomia.por_item[item.original.id] if taxonomia is not None else None
        familia = local.familia if local else ""
        subfamilia = local.subfamilia if local else ""
        nome_definido = (
            taxonomia.dicionario.nome_catalogo(item.chave_item, familia, subfamilia)
            if taxonomia
            else ""
        )
        ficha = analise.atributos[item.original.id] if analise is not None else None
        base = ficha.base if ficha else extrair(item.chave_item).base
        nome = (
            limpar_nome(nome_definido or subfamilia)
            if nome_definido or subfamilia
            else nome_base(base, local)
        )
        # Um nome provisório só reúne variantes com a mesma chave completa de comparação.
        discriminador = "" if nome_definido or subfamilia else chave_lexical(base) or grupo.id
        por_codigo: dict[int, list[Processado]] = defaultdict(list)
        for membro in grupo.itens:
            voto = familias_codigo.get(membro.original.id) if familias_codigo is not None else None
            codigo = voto.codigo if voto else codigo_numerico(membro.original.familia_codigo)
            por_codigo[codigo if codigo is not None else -1].append(membro)
        for codigo, membros in por_codigo.items():
            chave = (
                familia,
                nome,
                item.unidade_comparacao,
                item.grupo_servico_comparacao,
                discriminador,
                codigo,
            )
            conjuntos[chave].append((grupo, membros))
            subfamilias[chave] = (
                nome_definido.removeprefix("ME - ") if nome_definido else subfamilia
            )
    for chave, grupos in sorted(conjuntos.items(), key=lambda bloco: (not bloco[0][0], bloco[0])):
        familia, nome, unidade, servico, _, codigo = chave
        referencias = [item for _, membros in grupos for item in membros]
        principal = representante(
            [
                grupo.representante if grupo.representante in membros else representante(membros)
                for grupo, membros in grupos
            ]
        )
        yield (
            familia,
            subfamilias[chave],
            nome,
            unidade,
            None if codigo == -1 else codigo,
            servico,
            principal.original.codigo,
            "aprovado",
            len(referencias),
            len(grupos),
            principal.original.descricao,
            _referencias_origem(referencias),
            ", ".join(sorted(g.id for g, _ in grupos)),
        )


def exportar_catalogo(
    arquivo: Path,
    entrada: Path,
    hash_entrada: str,
    config: Configuracao,
    importacao: Importacao,
    grupos: list[Grupo],
    analise: Analise | None,
    taxonomia: ResultadoTaxonomia | None,
    familias_codigo: dict[str, Votacao] | None,
) -> int:
    aprovados = [g for g in grupos if g.status == "aprovado"]
    if not aprovados:
        return 0
    workbook = Workbook()
    aba = workbook.active
    aba.title = "catalogo"
    linhas = list(_linhas_catalogo(aprovados, analise, taxonomia, familias_codigo))
    _preencher(
        aba,
        {
            "familia": 24,
            "subfamilia": 32,
            "descricao_base": 54,
            "unidade": 12,
            "familia_codigo": 18,
            "grupo_servico": 18,
            "assistente_ia": 22,
            "codigo": 16,
            "status": 15,
            "quantidade_no_grupo": 23,
            "grupos_consolidados": 23,
            "descricao_original": 62,
            "linhas_originais": 40,
            "grupos_aprovados": 45,
        },
        ((*linha[:6], None, *linha[6:]) for linha in linhas),
        "C2",
    )
    link = aba["G1"]
    link.value = "Abrir assistente IA"
    link.hyperlink = NOME_ASSISTENTE
    link.font = Font(name="Calibri", size=10, color="FFFFFF", bold=True, underline="single")
    auditoria = _linhas_auditoria(
        entrada,
        hash_entrada,
        datetime.now(UTC),
        config,
        importacao,
        aprovados,
        analise,
        taxonomia,
        familias_codigo,
    )
    workbook.properties.description = "\n".join(
        [f"linhas_catalogo: {len(linhas)}"]
        + [f"{campo}: {valor}" for tipo, campo, valor, *_ in auditoria if tipo != "descarte"]
    )
    temporario = arquivo.with_suffix(".tmp")
    try:
        workbook.save(temporario)
        gerar_assistente(arquivo.with_name(NOME_ASSISTENTE), linhas)
        temporario.replace(arquivo)
    finally:
        temporario.unlink(missing_ok=True)
    return len(linhas)
