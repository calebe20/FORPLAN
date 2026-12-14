import pytest

from organizador_insumos.configuracao import Regras
from organizador_insumos.normalizacao import Normalizador


@pytest.mark.parametrize(
    ("original", "esperado"),
    [
        ('TAMPA 1"', "TAMPA 1 POL"),
        ('TAMPA 3/4"', "TAMPA 3/4 POL"),
        ('TAMPA 1.1/4"', "TAMPA 5/4 POL"),
        ("Tampa 1 1 / 4 polegada", "TAMPA 5/4 POL"),
        ("TAMPA 1,25″", "TAMPA 5/4 POL"),
        ('TAMPA 3/0"', 'TAMPA 3/0"'),
        (" ME - terminal:  6,10 mm²  ", "TERMINAL 6.1 MM2"),
        ("BOMBA (AÇO INOX), 1,25 M³/H;  3 KW", "BOMBA ACO INOX 1.25 M3/H 3 KW"),
        ("TUBO (DN 50-100)", "TUBO DN 50-100"),
        ("MOTOR (110-2021 V)", "MOTOR 110-2021 V"),
        ("CAIXA CONFORME ESPECIFICAÇÃO TÉCNICA", "CAIXA"),
        ("CABO 1,5 MM2 / CABO 2,5 MM2", "CABO 1.5 MM2 / CABO 2.5 MM2"),
    ],
)
def test_normalizacao(normalizador, original, esperado):
    assert normalizador.aplicar(original).descricao == esperado


def test_remocoes_dependem_da_configuracao():
    resultado = Normalizador(Regras()).aplicar("ME - BOMBA (145-2021)")
    assert resultado.descricao == "ME BOMBA 145-2021"
    assert resultado.remocoes == 0


def test_auditabilidade(normalizador):
    resultado = normalizador.aplicar("ME - TERMINAL P/ CABO 6,0 MM² (KOR 125-2024)")
    assert resultado.transformacoes == (
        "remoção prefixo_me × 1",
        "remoção codigo_kor_final × 1",
        "alias P/ → PARA",
        "padronização de medidas",
    )
