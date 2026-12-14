import sqlite3
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Annotated
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import typer
from openpyxl.utils.exceptions import InvalidFileException
from rich.console import Console
from rich.table import Table

from .agrupamento import agrupar
from .analise import analisar
from .comparacao_catalogo import comparar_catalogo
from .configuracao import carregar_configuracao
from .familias_codigo import sugerir_familias
from .io_planilhas import importar
from .memoria import (
    BANCO_PADRAO,
    aplicar,
    carregar,
    consolidar,
    extrair_decisoes,
    ler_revisao,
    referencias_externas,
    salvar,
    votar_memoria,
)
from .normalizacao import Normalizador
from .relatorio import STATUS, exportar, exportar_catalogo, sha256_arquivo
from .taxonomia import carregar_dicionario, classificar_grupos

app = typer.Typer(add_completion=False, no_args_is_help=True)
console = Console()


@app.callback()
def organizador() -> None:
    """Organize descrições técnicas e gere um Excel de revisão."""


@app.command("importar-revisao")
def importar_revisao(
    revisao: Annotated[Path, typer.Argument(help="Excel revisado ou a pasta que o contém.")],
    config: Annotated[Path | None, typer.Option(help="Configuração da base de origem.")] = None,
    entrada: Annotated[Path | None, typer.Option(help="Caminho da base de origem.")] = None,
    memoria: Annotated[Path, typer.Option(help="Banco SQLite de decisões.")] = BANCO_PADRAO,
) -> None:
    """Guarda as decisões e correções da planilha de revisão."""
    try:
        if revisao.is_dir():
            planilhas = [p for p in revisao.glob("*.xlsx") if not p.name.startswith("~$")]
            if len(planilhas) != 1:
                raise ValueError("Informe o arquivo .xlsx revisado dentro da pasta.")
            revisao = planilhas[0]
        revisao = revisao.resolve()
        hash_revisao = sha256_arquivo(revisao)
        props, registros = ler_revisao(revisao)
        caminho_entrada = entrada or Path(props["arquivo_entrada"])
        caminho_config = config or Path(props["arquivo_configuracao"])
        if sha256_arquivo(caminho_entrada) != props.get("sha256_entrada"):
            raise ValueError("A base precisa ser a mesma versão usada para gerar a revisão.")
        origem = importar(caminho_entrada, carregar_configuracao(caminho_config).entrada)
        if sha256_arquivo(caminho_entrada) != props.get("sha256_entrada"):
            raise ValueError("A base de origem mudou durante a leitura.")
        decisoes = extrair_decisoes(registros, origem.itens)
        if sha256_arquivo(revisao) != hash_revisao:
            raise ValueError("A planilha de revisão mudou durante a leitura.")
        gravadas = salvar(memoria, revisao, decisoes)
    except (
        ValueError,
        OSError,
        LookupError,
        BadZipFile,
        InvalidFileException,
        ParseError,
        sqlite3.Error,
    ) as erro:
        typer.echo(f"Erro: {erro}", err=True)
        raise typer.Exit(1) from erro
    console.print(f"Decisões encontradas: {len(decisoes)} | novas no banco: {gravadas}")
    if gravadas:
        console.print(str(memoria.resolve()), markup=False, soft_wrap=True)


@app.command()
def processar(
    entrada: Annotated[Path, typer.Argument(help="Arquivo .csv, .xlsx ou .xlsm.")],
    config: Annotated[Path, typer.Option(help="Arquivo TOML com o mapeamento e as regras.")] = Path(
        "config/regras.toml"
    ),
    saida: Annotated[
        Path, typer.Option(help="Pasta que receberá uma subpasta por execução.")
    ] = Path("dados/saida"),
    memoria: Annotated[Path, typer.Option(help="Banco SQLite de decisões.")] = BANCO_PADRAO,
    catalogo: Annotated[bool, typer.Option(help="Gera também o catálogo aprovado.")] = False,
) -> None:
    """Importa os itens, agrupa coincidências e exporta a revisão."""
    entrada = entrada.resolve()
    try:
        configuracao = carregar_configuracao(config)
        dicionario = (
            carregar_dicionario(configuracao.taxonomia)
            if configuracao.taxonomia is not None
            else None
        )
        with console.status("Importando e agrupando as descrições…"):
            hash_entrada = sha256_arquivo(entrada)
            importacao = importar(entrada, configuracao.entrada)
            if sha256_arquivo(entrada) != hash_entrada:
                raise ValueError("O arquivo mudou durante a leitura. Execute novamente.")
            normalizador = Normalizador(configuracao.regras)
            decisoes = carregar(memoria)
            aplicacao = aplicar(importacao.itens, decisoes)
            grupos = agrupar(
                aplicacao.itens,
                normalizador,
                revisar_sem_unidade=configuracao.entrada.revisar_sem_unidade,
                exigir_grupo_servico=configuracao.entrada.grupo_servico is not None,
            )
        analise = None
        if configuracao.similaridade.ativa:
            with console.status("Comparando descrições-base e verificando regras técnicas…"):
                analise = analisar(
                    grupos, configuracao.similaridade, normalizador, dicionario, aplicacao.familias
                )
                grupos = analise.grupos
        if aplicacao.decisoes or aplicacao.avisos:
            grupos = consolidar(grupos, aplicacao)
        if analise is not None:
            referencias, origem_referencia = referencias_externas(decisoes, importacao.itens)
            grupos = comparar_catalogo(
                grupos,
                referencias,
                origem_referencia,
                configuracao.similaridade,
                normalizador,
                dicionario,
            )
            analise = replace(analise, grupos=grupos)
        fichas = analise.atributos if analise else {}
        taxonomia = None
        if dicionario is not None:
            with console.status("Classificando famílias e subfamílias…"):
                taxonomia = classificar_grupos(grupos, dicionario, fichas)
        familias_codigo = None
        if configuracao.entrada.familia_codigo is not None:
            nomes_confirmados = (
                {
                    identificador: local.subfamilia
                    for identificador, local in taxonomia.por_item.items()
                    if local.subfamilia
                }
                if taxonomia and configuracao.formato_saida == "unica"
                else None
            )
            familias_codigo = sugerir_familias(grupos, fichas, nomes_confirmados)
            votar_memoria(familias_codigo, aplicacao)
        with console.status("Gerando a planilha de revisão…"):
            relatorio = exportar(
                saida.resolve(),
                entrada,
                hash_entrada,
                configuracao,
                importacao,
                grupos,
                analise,
                taxonomia,
                familias_codigo,
            )
            if catalogo:
                caminho_catalogo = relatorio.with_name("catalogo_aprovado.xlsx")
                quantidade = exportar_catalogo(
                    caminho_catalogo,
                    entrada,
                    hash_entrada,
                    configuracao,
                    importacao,
                    grupos,
                    analise,
                    taxonomia,
                    familias_codigo,
                )
                if quantidade:
                    console.print(f"Catálogo aprovado: {quantidade} descrições consolidadas.")
                    console.print(str(caminho_catalogo), markup=False, soft_wrap=True)
                else:
                    console.print("Catálogo sem grupos aprovados.")
    except (
        ValueError,
        OSError,
        LookupError,
        BadZipFile,
        InvalidFileException,
        ParseError,
        sqlite3.Error,
    ) as erro:
        typer.echo(f"Erro: {erro}", err=True)
        raise typer.Exit(1) from erro

    contagem_grupos = Counter(grupo.status for grupo in grupos)
    contagem_itens: Counter[str] = Counter()
    for grupo in grupos:
        contagem_itens[grupo.status] += len(grupo.itens)
    resumo = Table(title="Resumo da revisão")
    resumo.add_column("Status")
    resumo.add_column("Itens", justify="right")
    resumo.add_column("Grupos", justify="right")
    for status in STATUS:
        resumo.add_row(status, str(contagem_itens[status]), str(contagem_grupos[status]))
    resumo.add_row("Total", str(len(importacao.itens)), str(len(grupos)))
    console.print(resumo)
    console.print(f"Linhas vazias ou inválidas: {len(importacao.descartes)}")
    if taxonomia is not None:
        classificacoes = list(taxonomia.por_item.values())
        familias = {c.familia for c in classificacoes if c.familia}
        sem_familia = sum(not c.familia for c in classificacoes)
        console.print(f"Famílias identificadas: {len(familias)} | Itens sem família: {sem_familia}")
    console.print(str(relatorio), markup=False, soft_wrap=True)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
