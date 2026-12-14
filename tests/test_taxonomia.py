import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook
from typer.testing import CliRunner

from organizador_insumos.agrupamento import agrupar
from organizador_insumos.analise import analisar
from organizador_insumos.atributos import extrair
from organizador_insumos.candidatos import gerar
from organizador_insumos.cli import app
from organizador_insumos.configuracao import Similaridade
from organizador_insumos.io_planilhas import Item
from organizador_insumos.lexico import chave_lexical, limpar_nome
from organizador_insumos.taxonomia import carregar_dicionario, nome_base

CONFIG = Path(__file__).resolve().parents[1] / "config"


@pytest.fixture
def dicionario():
    return carregar_dicionario(CONFIG / "taxonomia.toml")


@pytest.mark.parametrize(
    ("texto", "familia", "subfamilia"),
    [
        ("tampa cega de alumínio para condulete 2 POL", "TAMPA", "TAMPA CEGA DE ALUMÍNIO"),
        ("ME - TERMINAL DE COMPRESSÃO DE COBRE 6 MM2", "TERMINAL", "TERMINAL DE COMPRESSÃO"),
        ("QUADRO DE COMANDO DE MOTORES", "QUADRO DE COMANDO", "QUADRO DE COMANDO DE MOTORES"),
        ("CONJUNTO MOTOBOMBA CENTRÍFUGA TRIFÁSICA", "BOMBA", "BOMBA CENTRÍFUGA"),
        ("CONJUNTO MOTOR-BOMBA CENTRÍFUGA", "BOMBA", "BOMBA CENTRÍFUGA"),
        ("SMO - FORNECIMENTO E MONTAGEM DE BOMBA SUBMERSA", "BOMBA", "BOMBA SUBMERSÍVEL"),
        ("TAMPA COMPOSTA POR CABO DE COBRE", "TAMPA", ""),
        ("ITEM COM CABO DE COBRE", "", ""),
    ],
)
def test_dicionario_prioriza_prefixo_especifico(
    normalizador, dicionario, texto, familia, subfamilia
):
    descricao = normalizador.aplicar(texto).descricao
    resultado = dicionario.classificar(descricao, extrair(descricao))
    assert (resultado.familia, resultado.subfamilia) == (familia, subfamilia)
    assert bool(resultado.motivo) == (not familia or not subfamilia)


def test_varia_material_sem_reintroduzir_medidas(dicionario):
    a = "TERMINAL DE COMPRESSAO DE COBRE 6 MM2"
    b = "TERMINAL DE COMPRESSAO DE COBRE 35 MM2"
    resultado = dicionario.classificar(a, extrair(a))
    assert resultado == dicionario.classificar(b, extrair(b))
    assert resultado.variacao == "COBRE"


@pytest.mark.parametrize(
    "texto",
    [
        "COM O AMORTCEDORES DE VIBRAÇÃO STOCKBRIDE PARA USO COM CABOS DE 9.42 A 12,45MM",
        "ME - AMORTCEDORES DE VIBRAÇÃO DO TIPO STOCKBRIDGE DOGBONE, PARA USO COM CABOS DE 18,05 MM",
    ],
)
def test_nome_por_conceito_corrige_stockbridge(normalizador, dicionario, texto):
    descricao = normalizador.aplicar(texto).descricao
    ficha = extrair(descricao)
    local = dicionario.classificar(descricao, ficha)
    assert local.familia == "AMORTECEDOR"
    assert nome_base(ficha.base, local) == "AMORTECEDOR VIBRAÇÃO STOCKBRIDGE"


def test_nome_residual_elimina_especificacao_sem_limite_de_sete_palavras():
    base = "ARTEFATO PILOTO CABO LIGA FERRO RESISTENTE DUPLA CAMADA EXTRA PARA USO COM TUBO"
    assert nome_base(base, None) == "ARTEFATO PILOTO CABO LIGA FERRO RESISTENTE DUPLA CAMADA EXTRA"
    assert limpar_nome("ABRAÇADEIRA DE FERRO GALVANIZADO PARA CABO") == (
        "ABRAÇADEIRA FERRO GALVANIZADO CABO"
    )
    assert chave_lexical("CAIXA COM TAMPA") == chave_lexical("CAIXA TAMPA")
    assert chave_lexical("CAIXA SEM TAMPA") != chave_lexical("CAIXA COM TAMPA")
    assert chave_lexical("CAIXA TIPO A") != chave_lexical("CAIXA TIPO B")


def test_vizinhos_por_combinacoes_de_palavras():
    candidatos = gerar(
        ["BOMBA DE DIAFRAGMA PARA DOSAGEM", "BOMBA DIAFRAGMA DOSAGEM"],
        ["BOMBA", "BOMBA"],
        ["A", "B"],
        Similaridade(),
    )
    assert "TF-IDF palavras" in candidatos[0, 1].metodos


def test_abraçadeiras_preservam_formato_unidade_e_grupo(normalizador, dicionario):
    prefixo = "ME - ABRAÇADEIRA DE FERRO GALVANIZADO ELETROLÍTICO TIPO "
    exemplos = [
        ('U PARA ELETRODUTO 1"', "UN", "EI"),
        ('U PARA ELETRODUTO 4"', "UN", "EI"),
        ('OMEGA PARA ELETRODUTO 1/2"', "UN", "EI"),
        ('OMEGA PARA ELETRODUTO 3/4"', "UN", "EI"),
        ('U PARA ELETRODUTO 1"', "UN", "LI"),
    ]
    itens = [
        Item(str(i), prefixo + texto, None, unidade, None, None, i + 2, grupo)
        for i, (texto, unidade, grupo) in enumerate(exemplos)
    ]
    analise = analisar(
        agrupar(itens, normalizador),
        Similaridade(ignorar_medidas=True),
        normalizador,
        dicionario,
    )
    assert {frozenset(i.original.id for i in g.itens) for g in analise.grupos} == {
        frozenset(("0", "1")),
        frozenset(("2", "3")),
        frozenset(("4",)),
    }


def test_buchas_com_medidas_em_polegadas_coladas(normalizador):
    a = 'BUCHA DE REDUÇÃO GALVANIZADA A FOGO COM ROSCA 2 1/2"X1"'
    b = 'BUCHA DE REDUÇÃO GALVANIZADA A FOGO COM ROSCA 2"X1"'
    chaves = [extrair(normalizador.aplicar(texto).descricao) for texto in (a, b)]
    assert chaves[0].base == chaves[1].base == "BUCHA DE REDUCAO GALVANIZADA A FOGO COM ROSCA"
    assert chaves[0].medidas != chaves[1].medidas


def test_reles_ignoram_faixa_mas_preservam_contatos(normalizador):
    a = "RELÉ TÉRMICO BIMETÁLICO 1NA + 1NF COM FAIXA DE AJUSTE DE 20 32A"
    b = "RELÉ TÉRMICO BIMETÁLICO 1NA + 1NF COM FAIXA DE AJUSTE DE 1 1,60A"
    c = "RELÉ TÉRMICO BIMETÁLICO 2NA + 1NF COM FAIXA DE AJUSTE DE 1 1,60A"
    fichas = [extrair(normalizador.aplicar(texto).descricao) for texto in (a, b, c)]
    assert fichas[0].base == fichas[1].base == "RELE TERMICO BIMETALICO 1NA + 1NF"
    assert fichas[2].base != fichas[1].base


def test_caso_kor712_compactadores_e_vetos(normalizador, dicionario):
    a = (
        "ROLO COMPACTADOR VIBRATORIO PE DE CARNEIRO PARA SOLOS, "
        "POTENCIA 80HP,PESO MÁXIMO OPERACIONAL 8,8T"
    )
    b = (
        "ROLO COMPACTADOR VIBRATÓRIO PÉ DE CARNEIRO, POTÊNCIA 150HP, "
        "PESO OPERACIONAL 9,8 T, IMPACTO DINÂMICO 31,75 T"
    )
    c = "ROLO COMPACTADOR VIBRATÓRIO TANDEM AÇO LISO, POTÊNCIA 58CV, PESO SEM/COM LASTRO 6,5/9,4 T"
    d = (
        "COMPACTADOR DE SOLO TIPO PLACA VIBRATÓRIA REVERSÍVEL, "
        "PESO: 125 E 150 KG, POTENCIA ENTRE 5,5 E 6,0 HP"
    )
    itens = [
        Item(str(i), descricao, None, unidade, None, None, i + 2, servico)
        for i, (descricao, unidade, servico) in enumerate(
            [
                (a, "UN", "EQ"),
                (b, "UN", "EQ"),
                (c, "UN", "EQ"),
                (d, "UN", "EQ"),
                (a, "CHI", "EQ"),
                (b, "UN", "LI"),
            ]
        )
    ]
    analise = analisar(
        agrupar(itens, normalizador),
        Similaridade(ativa=True, ignorar_medidas=True),
        normalizador,
        dicionario,
    )
    assert {frozenset(i.original.id for i in g.itens) for g in analise.grupos} == {
        frozenset(("0", "1")),
        frozenset(("2",)),
        frozenset(("3",)),
        frozenset(("4",)),
        frozenset(("5",)),
    }
    assert (
        analise.atributos["0"].base
        == analise.atributos["1"].base
        == ("ROLO COMPACTADOR VIBRATORIO PE DE CARNEIRO")
    )
    assert analise.atributos["3"].base == "COMPACTADOR DE SOLO TIPO PLACA VIBRATORIA REVERSIVEL"
    assert [
        dicionario.classificar(
            normalizador.aplicar(i.descricao).descricao, analise.atributos[i.id]
        ).subfamilia
        for i in itens[:4]
    ] == [
        "ROLO COMPACTADOR VIBRATÓRIO PÉ DE CARNEIRO",
        "ROLO COMPACTADOR VIBRATÓRIO PÉ DE CARNEIRO",
        "ROLO COMPACTADOR TANDEM",
        "COMPACTADOR DE PLACA VIBRATÓRIA",
    ]


def test_dicionario_rejeita_termo_ambiguo(tmp_path):
    arquivo = tmp_path / "taxonomia.toml"
    arquivo.write_text(
        '[familias."CABO"]\ntermos = ["CABÓ"]\n[familias."FIO"]\ntermos = ["cabo"]\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Termo ambíguo"):
        carregar_dicionario(arquivo)


def _linhas(aba):
    linhas = iter(aba.values)
    cabecalho = next(linhas)
    return [dict(zip(cabecalho, linha, strict=True)) for linha in linhas]


def test_excel_fase3_arvore_contagens_e_pendencias(tmp_path):
    arquivo = tmp_path / "entrada.csv"
    arquivo.write_text(
        "Descricao;Codigo;Unidade;Origem;Grupo\n"
        "TAMPA CEGA DE ALUMINIO 1 POL;01;UN;TESTE;EQ\n"
        "TAMPA CEGA DE ALUMINIO 2 POL;02;UN;TESTE;EQ\n"
        "TAMPA CEGA DE ALUMINIO 2 POL;03;UN;TESTE;LI\n"
        "TAMPA CEGA DE ALUMINIO 2 POL;04;CHP;TESTE;EQ\n"
        "TAMPA COMPOSTA POR COBRE;05;UN;TESTE;EQ\n"
        "ARTEFATO PILOTO COBRE;06;UN;TESTE;EQ\n"
        "ARTEFATO PILOTO ALUMINIO;07;UN;TESTE;EQ\n",
        encoding="utf-8",
    )
    config = tmp_path / "regras.toml"
    config.write_text(
        'formato_saida = "detalhada"\n'
        + (CONFIG / "regras.toml")
        .read_text(encoding="utf-8")
        .replace("[entrada]", '[entrada]\ngrupo_servico = "Grupo"'),
        encoding="utf-8",
    )
    shutil.copyfile(CONFIG / "taxonomia.toml", tmp_path / "taxonomia.toml")
    resultado = CliRunner().invoke(
        app,
        [
            "processar",
            str(arquivo),
            "--config",
            str(config),
            "--saida",
            str(tmp_path),
        ],
    )
    assert resultado.exit_code == 0, resultado.output
    workbook = load_workbook(next(tmp_path.glob("*/revisao_insumos.xlsx")))
    assert workbook.sheetnames[:3] == ["grupos_revisao", "arvore", "pendencias"]
    arvore = _linhas(workbook["arvore"])
    assert sum(r["quantidade_itens"] for r in arvore) == 5
    assert sum(r["quantidade_representantes"] for r in arvore) == 4
    tampas = [r for r in arvore if r["subfamilia"] == "TAMPA CEGA DE ALUMÍNIO"]
    assert {(r["unidade"], r["grupo_servico"], r["quantidade_itens"]) for r in tampas} == {
        ("UN", "EQ", 2),
        ("UN", "LI", 1),
        ("CHP", "EQ", 1),
    }
    assert [r["subfamilia"] for r in arvore].count(None) == 1
    pendencias = _linhas(workbook["pendencias"])
    assert sum(r["tipo"] == "núcleo desconhecido" for r in pendencias) == 2
    assert sum(r["tipo"] == "subtipo desconhecido" for r in pendencias) == 1
    assert any(
        r["tipo"] == "termo frequente"
        and r["termo_sugerido"] == "ARTEFATO PILOTO"
        and r["quantidade"] == 2
        for r in pendencias
    )
    auditoria = {r["campo"]: r["valor"] for r in _linhas(workbook["auditoria"])}
    assert auditoria["itens_na_arvore"] + auditoria["itens_sem_familia"] == 7
    for aba in workbook:
        assert aba.sheet_format.defaultRowHeight == 12
        assert all(d.height == 12 for d in aba.row_dimensions.values())
