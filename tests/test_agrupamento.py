import pytest

from organizador_insumos.agrupamento import agrupar
from organizador_insumos.io_planilhas import Item


def item(id_, descricao, unidade="UN"):
    return Item(id_, descricao, None, unidade, None, None, 2)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("BOMBA DE AERAÇÃO", "bomba de aeracao."),
        ("BOMBA, SUBMERSÍVEL", "Bomba: submersivel!"),
        ("TERMINAL CABO 6 MM2", "terminal cabo 6,0 MM²"),
        ("TERMINAL CABO 6 MM2", "terminal cabo 6.0 MM 2,"),
        ("ME - TAMPA CEGA", "TAMPA CEGA"),
        (
            "SISTEMA DE AERAÇÃO 30 M³/H (KOR 125-2024)",
            "SISTEMA DE AERACAO 30 M3/H (145-2021)",
        ),
    ],
)
def test_coincidencia_exata(normalizador, a, b):
    (grupo,) = agrupar([item("A", a), item("B", b)], normalizador)
    assert (grupo.tipo, grupo.status) == ("exato", "automático")
    assert [m.original.descricao for m in grupo.itens] == [a, b]


def test_ordem_e_conectivos_geram_proposta_revisavel(normalizador):
    descricoes = [
        "TERMINAL DE COMPRESSÃO DE COBRE PARA CABO DE 6 MM2",
        "TERMINAL DE COMPRESSAO DE COBRE P/ CABO 6,0 MM²",
        "PARA CABO DE 6 MM² TERMINAL DE COMPRESSAO DE COBRE",
    ]
    (grupo,) = agrupar([item(str(i), d) for i, d in enumerate(descricoes)], normalizador)
    assert grupo.status == "revisar"
    assert grupo.tipo == "fingerprint"
    assert len(grupo.itens) == 3
    assert len({m.chave_item for m in grupo.itens}) == 3


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("TERMINAL 6 MM2", "TERMINAL 35 MM2"),
        ("FLANGE DN 50", "FLANGE DN 80"),
        ("MOTOR 220 V", "MOTOR 380 V"),
        ("MOTOR 2 KW", "MOTOR 3 KW"),
        ("BOMBA 10 M³/H", "BOMBA 15 M³/H"),
        ("TUBO DE AÇO", "TUBO DE COBRE"),
        ("TAMPA DE ALUMÍNIO", "TAMPA CEGA DE ALUMÍNIO"),
        ("BOMBA SUBMERSÍVEL 220 V", "BOMBA SUBMERSÍVEL"),
        ("BOMBA (INOX)", "BOMBA"),
        ("TUBO DN 40-50", "TUBO DN 4050"),
        ("TANQUE 7.500 L", "TANQUE 7,5 L"),
        ("TUBO 1.000 MM", "TUBO 1 MM"),
        ('TAMPA 3/4"', 'TAMPA 1"'),
    ],
)
def test_especificacao_distinta_nao_agrupa(normalizador, a, b):
    grupos = agrupar([item("A", a), item("B", b)], normalizador)
    assert [grupo.tipo for grupo in grupos] == ["individual", "individual"]


@pytest.mark.parametrize("unidade", ["M", None, 0])
def test_unidades_de_fornecimento_distintas(normalizador, unidade):
    grupos = agrupar([item("A", "TUBO DN 50"), item("B", "TUBO DN 50", unidade)], normalizador)
    assert len(grupos) == 2


def test_representante_e_identificador_deterministicos(normalizador):
    itens = [item("C", "ME - TUBO"), item("B", "TUBO"), item("A", "TUBO")]
    (grupo,) = agrupar(itens, normalizador)
    (grupo_invertido,) = agrupar(itens[::-1], normalizador)
    assert grupo.id == grupo_invertido.id
    assert grupo.representante.original.id == grupo_invertido.representante.original.id == "A"


def test_ambiguidade_do_fingerprint_fica_em_revisao(normalizador):
    (grupo,) = agrupar(
        [item("A", "ENTRADA DN 50 SAIDA DN 100"), item("B", "ENTRADA DN 100 SAIDA DN 50")],
        normalizador,
    )
    assert grupo.status == "revisar"


def test_resultados_vazios_nao_se_fundem(normalizador):
    grupos = agrupar([item("A", "ME -"), item("B", "!!!")], normalizador)
    assert len(grupos) == 2
    assert all(grupo.status == "pendente" for grupo in grupos)


def test_revisao_configuravel_de_unidade_ausente(normalizador):
    itens = [item("A", "EQUIPAMENTOS", None), item("B", "EQUIPAMENTOS", " ")]
    grupos = agrupar(itens, normalizador, revisar_sem_unidade=True)
    assert len(grupos) == 2
    assert all(grupo.status == "pendente" and "ausente" in grupo.motivo for grupo in grupos)
