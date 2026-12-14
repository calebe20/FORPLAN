from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook
from typer.testing import CliRunner

from organizador_insumos.cli import app
from organizador_insumos.configuracao import Entrada
from organizador_insumos.io_planilhas import importar

RAIZ = Path(__file__).resolve().parents[1]


def test_csv_preserva_campos_e_linha_fisica(tmp_path):
    arquivo = tmp_path / "multilinha.csv"
    arquivo.write_text(
        'Título\nTexto;Código;Origem;ID\n" Bomba\nsubmersível ";0001;N/A;REF-01\n'
        "\n;0002;N/A;\nCaixa;0003;N/A;\nInválida;0004\n",
        encoding="utf-8-sig",
        newline="\n",
    )
    config = Entrada("Texto", "Código", origem="Origem", id="ID", linha_cabecalho=2)
    primeira = importar(arquivo, config)
    segunda = importar(arquivo, config)
    assert primeira == segunda
    bomba, caixa = primeira.itens
    assert (bomba.id, bomba.descricao, bomba.codigo, bomba.origem, bomba.linha) == (
        "REF-01",
        " Bomba\nsubmersível ",
        "0001",
        "N/A",
        3,
    )
    assert caixa.linha == 7
    assert caixa.id.startswith("I-")
    assert [(linha.linha, linha.motivo) for linha in primeira.descartes] == [
        (5, "linha vazia"),
        (6, "descrição ausente ou não textual"),
        (8, "número de campos diferente do cabeçalho CSV"),
    ]


def test_excel_multiplas_abas_com_lacunas_e_formulas(tmp_path):
    arquivo = tmp_path / "insumos.xlsx"
    workbook = Workbook()
    capa = workbook.active
    capa.title = "Capa"
    capa.append(["Título"])
    for nome in ["Materiais", "Equipamentos"]:
        aba = workbook.create_sheet(nome)
        aba.append(["Inventário"])
        aba.append(["Referência", "Descrição", "Código"])
        aba.append([f"{nome}-1", " Aço inox (DN 50) ", "0005"])
        aba.append([])
        aba.append([f"{nome}-2", '="Descrição"'])
        aba.append([f"{nome}-3"])
        aba.append([None, "Caixa"])
    workbook.save(arquivo)
    config = Entrada(
        "Descrição",
        codigo="Código",
        id="Referência",
        linha_cabecalho=2,
        abas=("Equipamentos", "Materiais"),
    )
    original = arquivo.read_bytes()
    resultado = importar(arquivo, config)
    assert arquivo.read_bytes() == original
    assert resultado.abas == ["Equipamentos", "Materiais"]
    assert [(i.aba, i.linha, i.descricao, i.codigo) for i in resultado.itens] == [
        ("Equipamentos", 3, " Aço inox (DN 50) ", "0005"),
        ("Equipamentos", 7, "Caixa", None),
        ("Materiais", 3, " Aço inox (DN 50) ", "0005"),
        ("Materiais", 7, "Caixa", None),
    ]
    assert resultado.itens[0].id == "Equipamentos-1"
    assert [(i.linha, i.motivo) for i in resultado.descartes[:3]] == [
        (4, "linha vazia"),
        (5, "descrição contém fórmula ou erro do Excel"),
        (6, "descrição ausente ou não textual"),
    ]


def test_colunas_e_ids_ambiguos_falham_com_contexto(tmp_path):
    arquivo = tmp_path / "entrada.csv"
    arquivo.write_text("Descrição;ID\nBomba;REF\nCaixa;REF\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Coluna 'Texto' ausente"):
        importar(arquivo, Entrada("Texto"))
    with pytest.raises(ValueError, match=r"ID repetido 'REF'.*linha 2.*linha 3"):
        importar(arquivo, Entrada("Descrição", id="ID"))


def _linhas(aba):
    colunas, *dados = aba.values
    return [dict(zip(colunas, linha, strict=True)) for linha in dados]


def test_cli_amostra_contagens_rastreabilidade_e_reexecucao(tmp_path):
    entrada = RAIZ / "dados/entrada/amostra_sintetica.csv"
    original = entrada.read_bytes()
    config = tmp_path / "fase1.toml"
    regras = (RAIZ / "config/regras.toml").read_text(encoding="utf-8")
    regras = regras.replace('taxonomia = "taxonomia.toml"\n', "")
    config.write_text(
        'formato_saida = "detalhada"\n' + regras.replace("ativa = true", "ativa = false"),
        encoding="utf-8",
    )
    argumentos = [
        "processar",
        str(entrada),
        "--config",
        str(config),
        "--saida",
        str(tmp_path),
    ]
    for _ in range(2):
        resultado = CliRunner().invoke(app, argumentos)
        assert resultado.exit_code == 0, resultado.output
    arquivos = sorted(tmp_path.glob("*/revisao_insumos.xlsx"))
    assert len(arquivos) == 2
    assert entrada.read_bytes() == original
    primeira, segunda = (load_workbook(arquivo) for arquivo in arquivos)
    assert primeira.sheetnames == ["grupos_revisao", "itens_processados", "auditoria"]
    itens = _linhas(primeira["itens_processados"])
    grupos = _linhas(primeira["grupos_revisao"])
    auditoria = {linha["campo"]: linha["valor"] for linha in _linhas(primeira["auditoria"])}
    assert (len(itens), len(grupos)) == (16, 12)
    assert auditoria["linhas_de_dados"] == 18
    assert auditoria["linhas_descartadas"] == 2
    assert auditoria["itens_importados"] == 16
    assert auditoria["grupos_exatos"] == 2
    assert auditoria["grupos_fingerprint"] == 1
    assert sum(grupo["quantidade_itens"] for grupo in grupos) == len(itens)
    assert sum(auditoria[f"itens_{s}"] for s in ("automático", "revisar", "pendente")) == 16
    assert [item["linha_entrada"] for item in itens] == list(range(2, 18))
    assert itens[0]["codigo_original"] == "0001"
    por_id = {item["id"]: item for item in itens}
    assert len(por_id) == len(itens)
    for item in itens:
        representante = por_id[item["id_representante"]]
        assert representante["id_grupo"] == item["id_grupo"]
    for nome in ("grupos_revisao", "itens_processados", "auditoria"):
        a = [linha for linha in _linhas(primeira[nome]) if linha.get("campo") != "data_hora_utc"]
        b = [linha for linha in _linhas(segunda[nome]) if linha.get("campo") != "data_hora_utc"]
        assert a == b
        assert primeira[nome].auto_filter.ref == primeira[nome].dimensions
        assert primeira[nome].freeze_panes
    (validacao,) = primeira["grupos_revisao"].data_validations.dataValidation
    assert str(validacao.sqref) == "H2:H13"
    assert "manter todos" in validacao.formula1
    primeira["grupos_revisao"]["H2"] = "aprovar"
    primeira.save(arquivos[0])
    assert load_workbook(arquivos[0])["grupos_revisao"]["H2"].value == "aprovar"


def test_cli_excel_gera_revisao_com_texto_literal(tmp_path):
    entrada = tmp_path / "entrada.xlsx"
    workbook = Workbook()
    aba = workbook.active
    aba.append(["Descrição", "Código"])
    aba.append(["=ITEM", "0005"])
    aba["A2"].data_type = "s"
    workbook.save(entrada)
    config = tmp_path / "config.toml"
    config.write_text(
        'formato_saida = "detalhada"\n[entrada]\ndescricao = "Descrição"\ncodigo = "Código"',
        encoding="utf-8",
    )
    resultado = CliRunner().invoke(
        app, ["processar", str(entrada), "--config", str(config), "--saida", str(tmp_path)]
    )
    assert resultado.exit_code == 0, resultado.output
    relatorio = load_workbook(next(tmp_path.glob("*/revisao_insumos.xlsx")))
    celula = relatorio["itens_processados"]["B2"]
    assert (celula.value, celula.data_type) == ("=ITEM", "s")
