from pathlib import Path

import pytest
from openpyxl import load_workbook
from typer.testing import CliRunner

from organizador_insumos.agrupamento import agrupar
from organizador_insumos.analise import _componentes, analisar
from organizador_insumos.atributos import extrair
from organizador_insumos.cli import app
from organizador_insumos.configuracao import Similaridade
from organizador_insumos.io_planilhas import Item
from organizador_insumos.similaridade import Avaliacao, avaliar


def _base(normalizador, descricao):
    return extrair(normalizador.aplicar(descricao).descricao)


@pytest.mark.parametrize(
    ("descricao", "base"),
    [
        ("MOTOR ELÉTRICO 220V 2,5 KW", "MOTOR ELETRICO"),
        ("TERMINAL DE COBRE PARA CABO DE 6,0 MM²", "TERMINAL DE COBRE PARA CABO"),
        ("TANQUE DE CONCRETO 7.500 L", "TANQUE DE CONCRETO"),
        ("BOMBA COM CARCAÇA DE AÇO, Q=708 L / S E AMT=49,1 MCA", "BOMBA COM CARCACA DE ACO"),
        ("TUBO DE PVC DN100 6 M", "TUBO DE PVC"),
        ('LUVA DE AÇO 1.1/4"', "LUVA DE ACO"),
        ("PLACA DE AÇO 1,20 X 2,40 M", "PLACA DE ACO"),
        ("CABO DE COBRE 3X25 MM2, 70°C", "CABO DE COBRE 3 CONDUTORES"),
        ("TELHA 3 M²", "TELHA"),
        ("REFLETOR DE 240 W ATÉ 350 W", "REFLETOR"),
        ("MOTOR 220 VCA", "MOTOR CA"),
        ("MOTOR 220 VCC", "MOTOR CC"),
        ("MOTOR MODELO AX-500 DE 220 V", "MOTOR MODELO AX-500"),
        ("CONEXÃO DE PRESSÃO PN 16", "CONEXAO DE PRESSAO PN 16"),
    ],
)
def test_extrai_medidas_sem_remover_descricao_tecnica(normalizador, descricao, base):
    assert _base(normalizador, descricao).base == base


def _analisar(normalizador, descricoes, ignorar=True):
    itens = [Item(str(i), d, None, u, None, None, i + 2) for i, (d, u) in enumerate(descricoes)]
    return analisar(
        agrupar(itens, normalizador),
        Similaridade(ativa=True, ignorar_medidas=ignorar),
        normalizador,
    )


def test_diferenca_so_de_medida_gera_um_representante_proposto(normalizador):
    resultado = _analisar(
        normalizador,
        [
            ("TERMINAL DE COMPRESSÃO DE COBRE PARA CABO DE 6 MM2", "UN"),
            ("TERMINAL DE COMPRESSÃO DE COBRE PARA CABO DE 35 MM2", "UN"),
        ],
    )
    (grupo,) = resultado.grupos
    assert (grupo.tipo, grupo.status, len(grupo.itens)) == ("medidas", "revisar", 2)
    assert {f.medidas for f in resultado.atributos.values()} == {("6 MM2",), ("35 MM2",)}


@pytest.mark.parametrize(
    ("a", "b", "motivo"),
    [
        ("TERMINAL DE COBRE 6 MM2", "TERMINAL DE AÇO 10 MM2", "material"),
        ("MOTOR MODELO ZX-120 220 V", "MOTOR MODELO ZX-121 380 V", "referências"),
        ("TAMPA DE ALUMÍNIO 1 POL", "TAMPA CEGA DE ALUMÍNIO 2 POL", "atributos críticos"),
        ("MOTOR 220 VCA", "MOTOR 220 VCC", "atributos críticos"),
        ("CABO DE COBRE 3X25 MM2", "CABO DE COBRE 1X25 MM2", "referências"),
        (
            "CONJUNTO DE SUSPENSÃO PARA CABO OPGW GRAMPO DE ANCORAGEM",
            "CONJUNTO DE ANCORAGEM PARA CABO OPGW GRAMPO DE SUSPENSÃO",
            "atributos críticos",
        ),
    ],
)
def test_vetos_impedem_fusao(normalizador, a, b, motivo):
    resultado = _analisar(normalizador, [(a, "UN"), (b, "UN")])
    assert len(resultado.grupos) == 2
    (par,) = resultado.pares
    assert not par.avaliacao.agrupavel
    # A troca pode deixar o par abaixo do limiar padrão. Verifica o veto mesmo nesse caso.
    reavaliado = avaliar(
        _base(normalizador, a),
        _base(normalizador, b),
        "UN",
        "UN",
        True,
        Similaridade(ignorar_medidas=True),
    )
    assert not reavaliado.agrupavel
    assert motivo in reavaliado.motivo


def test_informacao_incompleta_e_unidade_de_fornecimento(normalizador):
    a, b = "BOMBA SUBMERSÍVEL 220 V", "BOMBA SUBMERSÍVEL"
    resultado = _analisar(normalizador, [(a, "UN"), (b, "UN"), (a, "KIT")])
    assert len(resultado.grupos) == 3
    assert {p.avaliacao.status for p in resultado.pares} == {"conflito", "revisar"}


def test_modo_estrito_veta_diferenca_de_medida(normalizador):
    resultado = _analisar(
        normalizador,
        [
            ("MOTOR ELÉTRICO DE ALTO RENDIMENTO 220 V", "UN"),
            ("MOTOR ELÉTRICO DE ALTO RENDIMENTO 380 V", "UN"),
        ],
        ignorar=False,
    )
    assert len(resultado.grupos) == 2
    (par,) = resultado.pares
    assert (par.avaliacao.status, par.avaliacao.motivo) == ("conflito", "medidas")


def test_nao_agrupar_por_encadeamento():
    avaliacoes = {
        (0, 1): Avaliacao(99, "revisar", "compatível", True),
        (1, 2): Avaliacao(98, "revisar", "compatível", True),
        (0, 2): Avaliacao(91, "conflito", "material"),
    }
    assert _componentes(3, avaliacoes) == [[0, 1], [2]]


def test_faixas_de_similaridade_e_grafia_configurada(normalizador):
    a = _base(normalizador, "TERMINAL DE COMPRESSÃO DE COBRE INDUSTRIAL")
    b = _base(normalizador, "TERMINAL DE COMPRESSÃO DE COBRE INDUSTTRIAL")
    assert avaliar(a, b, "UN", "UN", False, Similaridade()).status == "revisar"
    assert (
        avaliar(
            a,
            b,
            "UN",
            "UN",
            False,
            Similaridade(
                grafias_equivalentes=(("INDUSTRIAL", "INDUSTTRIAL"),), limiar_automatico=97
            ),
        ).status
        == "automático"
    )
    c = _base(normalizador, "REFLETOR LED PARA VIA PÚBLICA")
    assert avaliar(a, c, "UN", "UN", False, Similaridade()).status == "não agrupar"


def test_excel_fase2_prioriza_base_e_preserva_variantes(tmp_path):
    entrada = tmp_path / "insumos.csv"
    entrada.write_text(
        "Descricao;Codigo;Unidade;Origem;Grupo\n"
        "MOTOR INDUSTRIAL 220 V;01;UN;TESTE;EQ\nMOTOR INDUSTRIAL 380 V;02;UN;TESTE; eq \n"
        "MOTOR INDUSTRIAL 220 V;03;CHP;TESTE;EQ\n"
        "MOTOR INDUSTRIAL 220 V;04;UN;TESTE;LI\n"
        "MOTOR INDUSTRIAL 380 V;05;CHI;TESTE;EQ\n"
        "MOTOR INDUSTRIAL 220 V;06;M;TESTE;EQ\n"
        "MOTOR INDUSTRIAL 220 V;07;UN;TESTE;\n"
        "MOTOR INDUSTRIAL 220 V;08;UN;TESTE;\n",
        encoding="utf-8",
    )
    regras = Path(__file__).resolve().parents[1] / "config/regras.toml"
    config = tmp_path / "regras.toml"
    config.write_text(
        'formato_saida = "detalhada"\n'
        + regras.read_text(encoding="utf-8")
        .replace("[entrada]", '[entrada]\ngrupo_servico = "Grupo"')
        .replace('taxonomia = "taxonomia.toml"\n', ""),
        encoding="utf-8",
    )
    resultado = CliRunner().invoke(
        app,
        [
            "processar",
            str(entrada),
            "--config",
            str(config),
            "--saida",
            str(tmp_path),
        ],
    )
    assert resultado.exit_code == 0, resultado.output
    workbook = load_workbook(next(tmp_path.glob("*/revisao_insumos.xlsx")))
    revisao = workbook["grupos_revisao"]
    assert [revisao[f"{coluna}1"].value for coluna in "CDE"] == [
        "unidade",
        "grupo_servico",
        "descricao_base",
    ]
    assert [revisao[f"{coluna}2"].value for coluna in "BCDEFG"] == [
        "medidas",
        "UN",
        "EQ",
        "MOTOR INDUSTRIAL",
        2,
        "aprovar",
    ]
    grupos = list(revisao.values)[1:]
    assert {grupo[2:4] for grupo in grupos} == {
        ("UN", "EQ"),
        ("CHP", "EQ"),
        ("CHI", "EQ"),
        ("M", "EQ"),
        ("UN", "LI"),
        ("UN", None),
    }
    assert len(grupos) == 7
    assert [grupo[0] for grupo in grupos].count("pendente") == 2
    linhas = list(workbook["itens_processados"].values)
    assert linhas[1][1] == "MOTOR INDUSTRIAL 220 V"
    assert linhas[2][1] == "MOTOR INDUSTRIAL 380 V"
    status_pares = list(workbook["pares_candidatos"].values)[1:]
    assert any(par[0] == "conflito" and par[5] == "grupo de serviços" for par in status_pares)
    assert any(par[0] == "conflito" and par[5] == "unidade de fornecimento" for par in status_pares)
    for aba in workbook:
        assert aba.sheet_format.defaultRowHeight == 12
        assert all(d.height == 12 for d in aba.row_dimensions.values())
        assert all(not celula.alignment.wrap_text for linha in aba for celula in linha)


def test_fase1_respeita_unidade_e_grupo_servico(normalizador):
    itens = [
        Item(str(i), "MOTOR INDUSTRIAL 220 V", None, u, None, None, i + 2, g)
        for i, (u, g) in enumerate(
            [
                ("CHI", "EQ"),
                ("CHP", "EQ"),
                ("CHI", "LI"),
                ("CHI", "eq "),
            ]
        )
    ]
    grupos = agrupar(itens, normalizador)
    assert sorted(len(grupo.itens) for grupo in grupos) == [1, 1, 2]
