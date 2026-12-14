from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from typer.testing import CliRunner

from organizador_insumos.agrupamento import agrupar
from organizador_insumos.cli import app
from organizador_insumos.familias_codigo import Votacao, sugerir_familias
from organizador_insumos.io_planilhas import Item


def test_votacao_por_descricao_base_unidade_e_grupo(normalizador):
    dados = [
        ("TERMINAL DE COBRE 6 MM2", "UN", "LI", 42),
        ("TERMINAL DE COBRE 10 MM2", "UN", "LI", "42"),
        ("TERMINAL DE COBRE 35 MM2", "UN", "LI", 19),
        ("TERMINAL DE COBRE 50 MM2", "UN", "LI", "#N/A"),
        ("TERMINAL DE COBRE 25 MM2", "UN", "EQ", "ND"),
        ("TERMINAL DE COBRE 70 MM2", "M", "LI", None),
        ("BOMBA SUBMERSÍVEL 220 V", "UN", "EQ", 4),
        ("BOMBA SUBMERSÍVEL 380 V", "UN", "EQ", 11),
        ("BOMBA SUBMERSÍVEL 440 V", "UN", "EQ", "ND"),
    ]
    itens = [
        Item(str(i), descricao, None, unidade, None, None, i + 2, servico, codigo)
        for i, (descricao, unidade, servico, codigo) in enumerate(dados)
    ]
    votos = sugerir_familias(agrupar(itens, normalizador), {})
    assert {votos[str(i)] for i in range(4)} == {Votacao(42, "sugerida", 2, 3)}
    assert {votos["4"], votos["5"]} == {Votacao(None, "sem código válido")}
    assert {votos[str(i)] for i in range(6, 9)} == {Votacao(None, "empate", 1, 2)}


def _linhas(aba):
    linhas = iter(aba.values)
    cabecalho = next(linhas)
    return [dict(zip(cabecalho, linha, strict=True)) for linha in linhas]


@pytest.mark.parametrize("formato", ["detalhada", "unica"])
def test_relatorio_linha_sem_familia_fica_em_branco(tmp_path, formato):
    arquivo = tmp_path / "entrada.xlsx"
    wb = Workbook()
    aba = wb.active
    for linha in (
        ["Descricao", "Unidade", "Grupo", "FAMILIA"],
        ["TERMINAL DE COMPRESSÃO DE COBRE 6 MM2", "UN", "LI", 42],
        ["TERMINAL DE COMPRESSÃO DE COBRE 10 MM2", "UN", "LI", "#N/A"],
        ["TERMINAL DE COMPRESSÃO DE COBRE 50 MM2", "UN", "EQ", "#N/A"],
    ):
        aba.append(linha)
    assert aba["D3"].data_type == "e"
    wb.save(arquivo)
    original = arquivo.read_bytes()
    config = tmp_path / "regras.toml"
    dicionario = Path(__file__).resolve().parents[1] / "config/taxonomia.toml"
    config.write_text(
        f'formato_saida = "{formato}"\ntaxonomia = "{dicionario.as_posix()}"\n'
        '[entrada]\ndescricao = "Descricao"\nunidade = "Unidade"\n'
        'grupo_servico = "Grupo"\nfamilia_codigo = "FAMILIA"\n'
        "[similaridade]\nativa = true\nignorar_medidas = true\n",
        encoding="utf-8",
    )
    resultado = CliRunner().invoke(
        app, ["processar", str(arquivo), "--config", str(config), "--saida", str(tmp_path)]
    )
    assert resultado.exit_code == 0, resultado.output
    assert arquivo.read_bytes() == original
    relatorio = load_workbook(next(tmp_path.glob("*/revisao_insumos.xlsx")))
    if formato == "unica":
        assert relatorio.sheetnames == ["insumos"]
        aba = relatorio["insumos"]
        assert [c.value for c in aba[1][:5]] == [
            "familia",
            "subfamilia",
            "descricao_base",
            "unidade",
            "familia_codigo",
        ]
        assert aba["E2"].fill.fgColor.rgb == aba["E3"].fill.fgColor.rgb
        assert aba.sheet_format.defaultRowHeight == 12
        assert aba.auto_filter.ref == aba.dimensions
        linhas = _linhas(aba)
        assert len(linhas) == 2
        assert [r["familia_codigo"] for r in linhas] == [42, None]
        assert sorted(r["quantidade_no_grupo"] for r in linhas) == [1, 2]
        assert linhas[0]["linhas_originais"] == "Sheet: 2–3"
        assert linhas[1]["linhas_originais"] == "Sheet: 4"
        assert {r["descricao_base"] for r in linhas} == {"TERMINAL COMPRESSÃO"}
        assert {r["familia"] for r in linhas} == {"TERMINAL"}
        assert linhas[0]["id_grupo"] != linhas[1]["id_grupo"]
        assert linhas[0]["grupo_servico"] != linhas[1]["grupo_servico"]
        assert "sha256_entrada" in relatorio.properties.description
        return
    revisao = relatorio["grupos_revisao"]
    assert revisao["F1"].value == "familia_codigo"
    assert {r["grupo_servico"]: r["familia_codigo"] for r in _linhas(revisao)} == {
        "LI": 42,
        "EQ": None,
    }
    assert revisao["F3"].fill.fgColor.rgb == revisao["F2"].fill.fgColor.rgb
    itens = _linhas(relatorio["itens_processados"])
    assert itens[1]["familia_codigo_original"] == "#N/A"
    assert itens[1]["familia_codigo_sugerido"] == 42
    assert itens[2]["familia_codigo_sugerido"] is None
    assert {r["grupo_servico"]: r["familia_codigo"] for r in _linhas(relatorio["arvore"])} == {
        "LI": 42,
        "EQ": None,
    }
