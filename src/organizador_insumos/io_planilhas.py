import csv
import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook

from .configuracao import Entrada


@dataclass(frozen=True)
class Item:
    id: str
    descricao: str
    codigo: object
    unidade: object
    origem: object
    aba: str | None
    linha: int
    grupo_servico: object = None
    familia_codigo: object = None


@dataclass(frozen=True)
class Descarte:
    aba: str | None
    linha: int
    motivo: str


@dataclass(frozen=True)
class Importacao:
    itens: list[Item]
    descartes: list[Descarte]
    abas: list[str]


@dataclass(frozen=True)
class Registro:
    linha: int
    valores: tuple
    celulas_invalidas: frozenset[int] = frozenset()


def _registros_csv(leitor) -> Iterator[Registro]:
    while True:
        linha = leitor.line_num + 1
        valores = next(leitor, None)
        if valores is None:
            return
        yield Registro(linha, tuple(valores))


def _registros_excel(aba) -> Iterator[Registro]:
    for linha, celulas in enumerate(aba.iter_rows(), 1):
        yield Registro(
            linha,
            tuple(celula.value for celula in celulas),
            frozenset(
                indice for indice, celula in enumerate(celulas) if celula.data_type in ("f", "e")
            ),
        )


def _tem_valor(valor: object) -> bool:
    return valor is not None and (not isinstance(valor, str) or bool(valor.strip()))


def _valor(valores: tuple, indice: int) -> object:
    return valores[indice] if indice < len(valores) else None


def _id_gerado(arquivo: Path, aba: str | None, linha: int, descricao: str, metadados: dict) -> str:
    origem = json.dumps(
        [str(arquivo), aba, linha, descricao, metadados], ensure_ascii=False, default=str
    )
    return "I-" + hashlib.sha256(origem.encode()).hexdigest()[:24]


def _ler_registros(
    registros: Iterator[Registro],
    arquivo: Path,
    aba: str | None,
    entrada: Entrada,
    resultado: Importacao,
) -> None:
    cabecalho = None
    for ordinal, registro in enumerate(registros, 1):
        if ordinal == entrada.linha_cabecalho:
            cabecalho = registro.valores
            break
    local = f"aba {aba!r}" if aba is not None else "CSV"
    if cabecalho is None:
        raise ValueError(f"Cabeçalho ausente em {local}. Confira linha_cabecalho.")

    nomes = [str(valor).strip() if valor is not None else "" for valor in cabecalho]
    indices = {}
    for campo in (
        "descricao",
        "codigo",
        "unidade",
        "origem",
        "id",
        "grupo_servico",
        "familia_codigo",
    ):
        coluna = getattr(entrada, campo)
        if coluna is None:
            continue
        if nomes.count(coluna) != 1:
            situacao = "ausente" if coluna not in nomes else "repetida"
            raise ValueError(f"Coluna {coluna!r} {situacao} em {local}. Confira [entrada].")
        indices[campo] = nomes.index(coluna)

    for registro in registros:
        valores = registro.valores
        motivo = ""
        if not any(map(_tem_valor, valores)):
            motivo = "linha vazia"
        elif aba is None and len(valores) != len(cabecalho):
            motivo = "número de campos diferente do cabeçalho CSV"
        elif indices["descricao"] in registro.celulas_invalidas:
            motivo = "descrição contém fórmula ou erro do Excel"
        else:
            descricao = _valor(valores, indices["descricao"])
            if not isinstance(descricao, str) or not descricao.strip():
                motivo = "descrição ausente ou não textual"
        if motivo:
            resultado.descartes.append(Descarte(aba, registro.linha, motivo))
            continue

        metadados = {
            campo: _valor(valores, indices[campo]) if campo in indices else None
            for campo in ("codigo", "unidade", "origem")
        }
        id_original = _valor(valores, indices["id"]) if "id" in indices else None
        grupo_servico = (
            _valor(valores, indices["grupo_servico"]) if "grupo_servico" in indices else None
        )
        familia_codigo = (
            _valor(valores, indices["familia_codigo"]) if "familia_codigo" in indices else None
        )
        # A configuração KOR712 já incluía GRUPO na origem dos IDs gerados.
        dados_id = metadados
        if entrada.grupo_servico is not None and entrada.grupo_servico != entrada.origem:
            dados_id = {**metadados, "grupo_servico": grupo_servico}
        identificador = (
            str(id_original)
            if _tem_valor(id_original)
            else _id_gerado(arquivo, aba, registro.linha, descricao, dados_id)
        )
        resultado.itens.append(
            Item(
                identificador,
                descricao,
                aba=aba,
                linha=registro.linha,
                grupo_servico=grupo_servico,
                familia_codigo=familia_codigo,
                **metadados,
            )
        )


def importar(arquivo: Path, entrada: Entrada) -> Importacao:
    arquivo = arquivo.resolve()
    resultado = Importacao([], [], [])
    extensao = arquivo.suffix.lower()
    if extensao == ".csv":
        if entrada.abas:
            raise ValueError("Remova a opção abas para importar CSV.")
        with arquivo.open(encoding=entrada.codificacao_csv, newline="") as stream:
            leitor = csv.reader(stream, delimiter=entrada.separador_csv, strict=True)
            try:
                _ler_registros(_registros_csv(leitor), arquivo, None, entrada, resultado)
            except csv.Error as erro:
                raise ValueError(f"CSV inválido perto da linha {leitor.line_num}: {erro}") from erro
    elif extensao in (".xlsx", ".xlsm"):
        workbook = load_workbook(arquivo, read_only=True)
        try:
            abas = entrada.abas or [workbook.worksheets[0].title]
            for nome in abas:
                if nome not in workbook.sheetnames:
                    raise ValueError(f"Aba {nome!r} ausente. Disponíveis: {workbook.sheetnames}.")
                aba = workbook[nome]
                aba.reset_dimensions()
                # A leitura sem dimensão declarada pode produzir tuplas de larguras diferentes.
                linhas = _registros_excel(aba)
                _ler_registros(linhas, arquivo, nome, entrada, resultado)
                resultado.abas.append(nome)
        finally:
            workbook.close()
    else:
        raise ValueError("Formato de entrada inválido. Use .csv, .xlsx ou .xlsm.")

    ids = {}
    for item in resultado.itens:
        if item.id in ids:
            anterior = ids[item.id]
            raise ValueError(
                f"ID repetido {item.id!r} em {anterior.aba or 'CSV'} linha {anterior.linha} "
                f"e {item.aba or 'CSV'} linha {item.linha}. Confira a coluna id."
            )
        ids[item.id] = item
    return resultado
