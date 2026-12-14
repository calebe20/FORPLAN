from dataclasses import replace
from pathlib import Path

from openpyxl import load_workbook
from typer.testing import CliRunner

from organizador_insumos.agrupamento import agrupar
from organizador_insumos.cli import app
from organizador_insumos.familias_codigo import Votacao
from organizador_insumos.io_planilhas import Item
from organizador_insumos.memoria import aplicar, carregar, consolidar, extrair_decisoes
from organizador_insumos.relatorio import _linhas_catalogo
from organizador_insumos.taxonomia import carregar_dicionario, classificar_grupos


def _linhas(aba):
    linhas = iter(aba.values)
    cabecalho = next(linhas)
    return [dict(zip(cabecalho, linha, strict=True)) for linha in linhas]


def test_importa_aprovacao_corrige_grupo_e_reavalia_nova_uniao(tmp_path):
    origem = tmp_path / "origem.csv"
    origem.write_text(
        "Descricao;Codigo;Unidade;Grupo;Familia\n"
        "TERMINAL DE COMPRESSAO DE COBRE 6 MM2;01;UN;EQ;19\n"
        "TERMINAL DE COMPRESSAO DE COBRE 6 MM2;02;UN;MI;42\n",
        encoding="utf-8",
    )
    config = tmp_path / "regra.toml"
    config.write_text(
        '[entrada]\ndescricao = "Descricao"\ncodigo = "Codigo"\nunidade = "Unidade"\n'
        'grupo_servico = "Grupo"\nfamilia_codigo = "Familia"\n'
        "[similaridade]\nativa = true\nignorar_medidas = true\n",
        encoding="utf-8",
    )
    memoria = tmp_path / "decisoes.sqlite3"
    saida = tmp_path / "saida"
    argumentos = [
        "processar",
        str(origem),
        "--config",
        str(config),
        "--memoria",
        str(memoria),
        "--saida",
        str(saida),
    ]
    cli = CliRunner()
    resultado = cli.invoke(app, argumentos)
    assert resultado.exit_code == 0, resultado.output
    (arquivo,) = saida.glob("*/revisao_insumos.xlsx")
    revisão = load_workbook(arquivo)
    aba = revisão["insumos"]
    colunas = {c.value: c.column for c in aba[1]}
    aba.cell(1, colunas["status"], "aprovar")
    aba.cell(2, colunas["status"], "aprovar ")
    aba.cell(3, colunas["status"]).value = None
    aba.cell(2, colunas["grupo_servico"], "MI")
    aba.cell(2, colunas["familia_codigo"], 42)
    revisão.save(arquivo)
    comando = ["importar-revisao", str(arquivo), "--memoria", str(memoria)]
    for novos in (1, 0):
        resultado = cli.invoke(app, comando)
        assert resultado.exit_code == 0, resultado.output
        assert f"novas no banco: {novos}" in resultado.output
    assert len(carregar(memoria)) == 1
    resultado = cli.invoke(app, [*argumentos, "--catalogo"])
    assert resultado.exit_code == 0, resultado.output
    (catalogo,) = saida.glob("*/catalogo_aprovado.xlsx")
    catalogo_wb = load_workbook(catalogo)
    assert catalogo_wb["catalogo"]["G1"].hyperlink.target == "abrir_assistente_ia.html"
    assert catalogo.with_name("abrir_assistente_ia.html").is_file()
    (linha,) = _linhas(catalogo_wb["catalogo"])
    assert (linha["codigo"], linha["familia_codigo"], linha["grupo_servico"]) == ("01", 42, "MI")
    assert linha["quantidade_no_grupo"] == 1
    revisado = load_workbook(catalogo.with_name("revisao_insumos.xlsx"))
    linhas = _linhas(revisado["insumos"])
    assert {i["status"] for i in linhas} == {"aprovado", "revisar"}
    assert all("Possível união" in i["motivo"] for i in linhas)
    nova = tmp_path / "nova.csv"
    nova.write_text(
        "Descricao;Codigo;Unidade;Grupo;Familia\n"
        "TERMINAL DE COMPRESSAO DE COBRE 6 MM2;03;UN;MI;42\n",
        encoding="utf-8",
    )
    novos = tmp_path / "novos"
    resultado = cli.invoke(
        app,
        [
            "processar",
            str(nova),
            "--config",
            str(config),
            "--memoria",
            str(memoria),
            "--saida",
            str(novos),
        ],
    )
    assert resultado.exit_code == 0, resultado.output
    (novo,) = novos.glob("*/revisao_insumos.xlsx")
    nova_revisao = load_workbook(novo)
    (novo_item,) = _linhas(nova_revisao["insumos"])
    assert novo_item["codigo"] == "03"
    assert novo_item["status"] == "revisar"
    assert "Correspondência possível no catálogo" in novo_item["motivo"]
    aba = revisado["insumos"]
    cab = {c.value: c.column for c in aba[1]}
    aprovacao = next(i["id_grupo"] for i in linhas if i["status"] == "aprovado")
    linha_nova = next(i for i, linha in enumerate(linhas, 2) if linha["status"] == "revisar")
    aba.cell(linha_nova, cab["unir_com"], aprovacao)
    arquivo_uniao = tmp_path / "uniao.xlsx"
    revisado.save(arquivo_uniao)
    resultado = cli.invoke(app, ["importar-revisao", str(arquivo_uniao), "--memoria", str(memoria)])
    assert resultado.exit_code == 0, resultado.output
    assert len(carregar(memoria)[0].membros) == 2
    resultado = cli.invoke(app, [*argumentos, "--catalogo"])
    assert resultado.exit_code == 0, resultado.output
    catalogos = [load_workbook(p) for p in saida.glob("*/catalogo_aprovado.xlsx")]
    assert any(_linhas(w["catalogo"])[0]["quantidade_no_grupo"] == 2 for w in catalogos)


def test_separacao_manual_impede_reagrupamento(normalizador):
    itens = [
        Item(str(i), "TAMPA CEGA DE AÇO", str(i), "UN", None, None, i + 2, "EQ") for i in range(2)
    ]
    grupos = agrupar(itens, normalizador)
    (grupo,) = grupos
    decisoes = extrair_decisoes(
        [
            {
                "id_grupo": grupo.id,
                "id_representante": grupo.representante.original.id,
                "decisao_humana": "separar",
                "quantidade_no_grupo": 2,
                "linhas_originais": "CSV: 2–3",
                "grupo_servico": "EQ",
            }
        ],
        itens,
    )
    resultado = consolidar(grupos, aplicar(itens, decisoes))
    assert len(resultado) == 2
    assert all(g.status == "revisar" and len(g.itens) == 1 for g in resultado)


def test_catalogo_consolida_formatos_e_bitolas_da_abracadeira(normalizador):
    prefixo = "ME - ABRAÇADEIRA DE FERRO GALVANIZADO ELETROLÍTICO "
    exemplos = [
        ('TIPO U PARA ELETRODUTO 4"', "UN", "LI"),
        ('TIPO U PARA ELETRODUTO 2"', "UN", "LI"),
        ('TIPO ÔMEGA PARA ELETRODUTO 3/4"', "UN", "LI"),
        ('TIPO U PARA ELETRODUTO 2"', "UN", "EI"),
    ]
    itens = [
        Item(str(i), prefixo + descricao, str(i), unidade, None, None, i + 2, servico)
        for i, (descricao, unidade, servico) in enumerate(exemplos)
    ]
    grupos = [replace(g, status="aprovado") for g in agrupar(itens, normalizador)]
    assert len(grupos) == 4
    config = Path(__file__).resolve().parents[1] / "config/taxonomia.toml"
    taxonomia = classificar_grupos(grupos, carregar_dicionario(config), {})
    votos = {i.id: Votacao(20, "decisão humana") for i in itens}
    linhas = list(_linhas_catalogo(grupos, None, taxonomia, votos))
    assert [r[2] for r in linhas] == ["ME - ABRAÇADEIRA FERRO GALVANIZADO"] * 2
    assert [(r[3], r[4], r[5], r[8], r[9], r[11]) for r in linhas] == [
        ("UN", 20, "EI", 1, 1, "CSV: 5"),
        ("UN", 20, "LI", 3, 3, "CSV: 2–4"),
    ]


def test_catalogo_bomba_nome_generico_e_codigo_de_familia_separado(normalizador):
    descricoes = [
        "BOMBA CENTRÍFUGA HORIZONTAL RADIAL 4 POLOS",
        "BOMBA CENTRÍFUGA HORIZONTAL BIPARTIDA 6 POLOS",
        "BOMBA CENTRÍFUGA RADIAL 2 POLOS",
        "BOMBA CENTRÍFUGA HORIZONTAL 4 POLOS",
    ]
    itens = [
        Item(str(i), d, str(i), u, None, None, i + 2, "EQ")
        for i, (d, u) in enumerate(zip(descricoes, ("UN", "UN", "CJ", "UN"), strict=True))
    ]
    grupos = [replace(g, status="aprovado") for g in agrupar(itens, normalizador)]
    config = Path(__file__).resolve().parents[1] / "config/taxonomia.toml"
    taxonomia = classificar_grupos(grupos, carregar_dicionario(config), {})
    votos = {i.id: Votacao(19 if i.id == "3" else 5, "decisão humana") for i in itens}
    linhas = list(_linhas_catalogo(grupos, None, taxonomia, votos))
    assert {r[2] for r in linhas} == {"BOMBA CENTRÍFUGA"}
    assert {(r[3], r[4], r[8]) for r in linhas} == {("UN", 5, 2), ("CJ", 5, 1), ("UN", 19, 1)}
    assert next(r[10] for r in linhas if r[3:5] == ("UN", 5)) in descricoes[:2]
