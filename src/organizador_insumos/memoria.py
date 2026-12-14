import hashlib
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from openpyxl import load_workbook

from .agrupamento import Grupo, identificar_grupo, representante
from .familias_codigo import Votacao, codigo_numerico
from .io_planilhas import Item
from .normalizacao import dobrar_texto

DECISOES = {"aprovar", "separar", "manter todos", "revisar depois", "corrigir"}
BANCO_PADRAO = Path("dados/memoria.sqlite3")


@dataclass(frozen=True)
class Membro:
    id: str
    chave: str


@dataclass(frozen=True)
class Decisao:
    grupo: str
    decisao: str
    familia: int | None
    servico: str
    representante: str
    membros: list[Membro]


def _chave(item: Item) -> str:
    valores = (item.codigo, item.descricao, item.unidade, item.grupo_servico)
    texto = [" ".join(dobrar_texto(str(v)).split()) if v is not None else "" for v in valores]
    return json.dumps(texto, ensure_ascii=False)


def ler_revisao(arquivo: Path) -> tuple[dict[str, str], list[dict]]:
    workbook = load_workbook(arquivo, read_only=True)
    try:
        aba = (
            workbook["insumos"] if "insumos" in workbook.sheetnames else workbook["grupos_revisao"]
        )
        linhas = iter(aba.values)
        cabecalhos = next(linhas, ())
        obrigatorios = {"id_grupo", "id_representante", "decisao_humana"}
        if not obrigatorios.issubset(cabecalhos):
            raise ValueError("Use um Excel de revisão gerado pelo organizador.")
        props = dict(
            linha.split(": ", 1)
            for linha in (workbook.properties.description or "").splitlines()
            if ": " in linha
        )
        registros = [
            dict(zip(cabecalhos, linha, strict=True))
            for linha in linhas
            if any(v is not None for v in linha)
        ]
        return props, registros
    finally:
        workbook.close()


def _localizadores(texto: str) -> list[tuple[str | None, int]]:
    resultado = []
    for bloco in texto.split(" | "):
        aba, lista = bloco.rsplit(": ", 1)
        for intervalo in lista.split(", "):
            limites = [int(x) for x in intervalo.split("–")]
            inicio, fim = limites[0], limites[-1]
            if not 2 <= inicio <= fim <= 1_048_576:
                raise ValueError(f"Intervalo de linhas inválido: {intervalo}.")
            resultado.extend((None if aba == "CSV" else aba, n) for n in range(inicio, fim + 1))
    return resultado


def _aplicar_unioes(registros: list[dict]) -> list[dict]:
    por_grupo = {linha["id_grupo"]: linha for linha in registros}
    unioes: dict[str, list[dict]] = defaultdict(list)
    movidos = {linha["id_grupo"] for linha in registros if linha.get("unir_com")}
    if not movidos:
        return registros
    for grupo in movidos:
        linha = por_grupo[grupo]
        destino = str(linha["unir_com"]).strip()
        if destino not in por_grupo or destino in movidos:
            raise ValueError(
                f"Informe um grupo de destino da mesma aba, sem cadeia de uniões: {grupo}."
            )
        unioes[destino].append(linha)

    revistos = {}
    for destino, adicionais in unioes.items():
        principal = por_grupo[destino]
        membros = [principal, *adicionais]
        limites = {
            (
                str(linha.get("unidade") or "").strip().upper(),
                str(linha.get("grupo_servico") or "").strip().upper(),
            )
            for linha in membros
        }
        if len(limites) != 1 or not all(next(iter(limites))):
            raise ValueError(f"União com unidade ou grupo de serviço divergente: {destino}.")
        familias = {codigo_numerico(linha.get("familia_codigo")) for linha in membros} - {None}
        if len(familias) > 1:
            raise ValueError(
                f"Resolva os códigos de família divergentes antes da união: {destino}."
            )
        if any(
            str(linha.get("decisao_humana") or "").strip().lower() in {"separar", "manter todos"}
            for linha in membros
        ):
            raise ValueError(f"A união conflita com uma decisão de separação: {destino}.")
        if any(not linha.get("linhas_originais") for linha in membros):
            raise ValueError("Para unir grupos, use uma planilha com as linhas originais.")
        revistos[destino] = {
            **principal,
            "decisao_humana": "aprovar",
            "familia_codigo": next(iter(familias), None),
            "linhas_originais": " | ".join(linha["linhas_originais"] for linha in membros),
            "quantidade_no_grupo": sum(linha["quantidade_no_grupo"] for linha in membros),
        }
    return [
        revistos.get(linha["id_grupo"], linha)
        for linha in registros
        if linha["id_grupo"] not in movidos
    ]


def extrair_decisoes(registros: list[dict], origem: list[Item]) -> list[Decisao]:
    registros = _aplicar_unioes(registros)
    por_id = {i.id: i for i in origem}
    por_linha = {(i.aba, i.linha): i for i in origem}
    membros_antigos: dict[str, list[str]] = defaultdict(list)
    for linha in registros:
        if linha.get("id_item"):
            membros_antigos[linha["id_grupo"]].append(linha["id_item"])
    decisoes = {}
    for linha in registros:
        grupo = linha["id_grupo"]
        acao = str(linha["decisao_humana"] or linha.get("aprovar") or "").strip().lower()
        familia = codigo_numerico(linha.get("familia_codigo"))
        servico = str(linha.get("grupo_servico") or "").strip().upper()
        if not acao and (
            (
                "familia_codigo_inicial" in linha
                and familia != codigo_numerico(linha["familia_codigo_inicial"])
            )
            or (
                "grupo_servico_inicial" in linha
                and servico != (linha["grupo_servico_inicial"] or "")
            )
            or linha.get("representante_escolhido")
        ):
            acao = "corrigir"
        if not acao:
            continue
        if acao not in DECISOES:
            raise ValueError(f"Decisão desconhecida no grupo {grupo}: {acao!r}.")
        try:
            if linha.get("linhas_originais"):
                membros = [por_linha[k] for k in _localizadores(linha["linhas_originais"])]
            else:
                membros = [por_id[i] for i in membros_antigos[grupo] or [linha["id_representante"]]]
        except KeyError as erro:
            raise ValueError(f"Linha ou ID de origem ausente para {grupo}: {erro}.") from erro
        representante_id = str(linha.get("representante_escolhido") or linha["id_representante"])
        representantes = [i for i in membros if i.id == representante_id]
        if not representantes:
            representantes = [
                i for i in membros if str(i.codigo).strip() == representante_id.strip()
            ]
        if len(representantes) != 1:
            raise ValueError(f"Representante inválido ou ambíguo no grupo {grupo}.")
        n = linha.get("quantidade_no_grupo")
        if n is not None and n != len(membros):
            raise ValueError(f"Quantidade de origens divergente no grupo {grupo}.")
        decisao = Decisao(
            grupo,
            acao,
            familia,
            servico,
            representantes[0].id,
            [Membro(i.id, _chave(i)) for i in sorted(membros, key=lambda i: i.id)],
        )
        if grupo in decisoes and decisoes[grupo] != decisao:
            raise ValueError(f"Decisões incompatíveis na revisão do grupo {grupo}.")
        decisoes[grupo] = decisao
    usados = set()
    for decisao in decisoes.values():
        ids = {m.id for m in decisao.membros}
        if len(ids) != len(decisao.membros) or usados.intersection(ids):
            raise ValueError(f"Origem repetida nas decisões do grupo {decisao.grupo}.")
        usados.update(ids)
    return list(decisoes.values())


def salvar(banco: Path, arquivo: Path, decisoes: list[Decisao]) -> int:
    if not decisoes:
        return 0
    with arquivo.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    banco.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(banco)) as con, con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS importacoes (
                sha256 TEXT PRIMARY KEY, arquivo TEXT NOT NULL,
                importado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS decisoes (
                sequencia INTEGER PRIMARY KEY, importacao TEXT NOT NULL, dados TEXT NOT NULL
            )
        """)
        gravou = con.execute(
            "INSERT OR IGNORE INTO importacoes (sha256, arquivo) VALUES (?, ?)",
            (digest, str(arquivo)),
        )
        if not gravou.rowcount:
            return 0
        con.executemany(
            "INSERT INTO decisoes (importacao, dados) VALUES (?, ?)",
            [(digest, json.dumps(asdict(d), ensure_ascii=False)) for d in decisoes],
        )
    return len(decisoes)


def carregar(banco: Path) -> list[Decisao]:
    if not banco.is_file():
        return []
    with closing(sqlite3.connect(f"{banco.resolve().as_uri()}?mode=ro", uri=True)) as con:
        registros = con.execute("SELECT dados FROM decisoes ORDER BY sequencia DESC")
        decisoes = []
        for (texto,) in registros:
            dados = json.loads(texto)
            dados["membros"] = [Membro(**m) for m in dados["membros"]]
            decisoes.append(Decisao(**dados))
        return decisoes


@dataclass
class Aplicacao:
    itens: list[Item]
    decisoes: list[tuple[Decisao, set[str], str]]
    familias: dict[str, int]
    avisos: dict[str, str]


def aplicar(itens: list[Item], decisoes: list[Decisao]) -> Aplicacao:
    por_id = {i.id: i for i in itens}
    alternativas: dict[str, list[Item]] = defaultdict(list)
    for item in itens:
        alternativas[_chave(item)].append(item)
    selecionados = set()
    edicoes = {}
    familias = {}
    efeitos = []
    avisos = {}
    acoes_por_membros = {}
    for d in decisoes:
        if d.decisao != "corrigir":
            acoes_por_membros.setdefault(frozenset(m.id for m in d.membros), d.decisao)
    for d in decisoes:
        if d.decisao == "corrigir":
            acao = acoes_por_membros.get(frozenset(m.id for m in d.membros), d.decisao)
            d = replace(d, decisao=acao)
        encontrados = {}
        for membro in d.membros:
            item = por_id.get(membro.id)
            if item is not None and _chave(item) != membro.chave:
                item = None
            if item is None and len(alternativas[membro.chave]) == 1:
                item = alternativas[membro.chave][0]
            if item is not None:
                encontrados[membro.id] = item
        ids = {i.id for i in encontrados.values()}
        if not ids or ids.issubset(selecionados):
            continue
        if len(ids) != len(d.membros) or ids.intersection(selecionados):
            for i in ids - selecionados:
                avisos[i] = "Decisão anterior com membros ausentes, ambíguos ou alterados."
            selecionados.update(ids)
            continue
        selecionados.update(ids)
        for item in encontrados.values():
            if d.familia is not None:
                familias[item.id] = d.familia
            edicoes[item.id] = replace(
                item,
                grupo_servico=d.servico or item.grupo_servico,
                familia_codigo=d.familia if d.familia is not None else item.familia_codigo,
            )
        if d.decisao != "corrigir":
            efeitos.append((d, ids, encontrados[d.representante].id))
    return Aplicacao([edicoes.get(i.id, i) for i in itens], efeitos, familias, avisos)


def consolidar(grupos: list[Grupo], aplicacao: Aplicacao) -> list[Grupo]:
    itens = {i.original.id: i for g in grupos for i in g.itens}
    vinculados = set()
    separados = set()
    saida = []
    for d, ids, principal in aplicacao.decisoes:
        membros = [itens[i] for i in sorted(ids)]
        limites = {(i.unidade_comparacao, i.grupo_servico_comparacao) for i in membros}
        if len(limites) != 1:
            for i in ids:
                aplicacao.avisos[i] = "A decisão anterior abrange unidades ou serviços divergentes."
            continue
        vinculados.update(ids)
        if d.decisao in {"separar", "manter todos"}:
            separados.update(ids)
            for item in membros:
                chave = (d.decisao, item.original.id)
                status = "revisar" if d.decisao == "separar" else "aprovado"
                saida.append(
                    Grupo(
                        identificar_grupo(chave),
                        [item],
                        item,
                        "individual",
                        status,
                        f"Decisão registrada: {d.decisao}.",
                    )
                )
        else:
            status = "aprovado" if d.decisao == "aprovar" else "revisar"
            saida.append(
                Grupo(
                    d.grupo,
                    membros,
                    itens[principal],
                    "revisado",
                    status,
                    f"Decisão registrada: {d.decisao}.",
                )
            )
    for g in grupos:
        membros = [i for i in g.itens if i.original.id not in vinculados]
        if membros:
            saida.append(
                g
                if len(membros) == len(g.itens)
                else Grupo(
                    identificar_grupo(("nova revisão", *(i.original.id for i in membros))),
                    membros,
                    representante(membros),
                    g.tipo,
                    "revisar",
                    "Proposta após reaplicar as decisões anteriores.",
                )
            )
    donos = {i.original.id: g for g in saida for i in g.itens}
    propostas: dict[str, set[str]] = defaultdict(set)
    for g in grupos:
        encontrados = {
            donos[i.original.id].id: donos[i.original.id]
            for i in g.itens
            if i.original.id not in separados
        }
        if len(encontrados) > 1 and any(p.status == "aprovado" for p in encontrados.values()):
            for i in encontrados:
                propostas[i].update(encontrados.keys() - {i})
    resultado = []
    for g in saida:
        motivos = sorted(
            {aplicacao.avisos[i.original.id] for i in g.itens if i.original.id in aplicacao.avisos}
        )
        if propostas[g.id]:
            motivos.append("Possível união a revisar com: " + ", ".join(sorted(propostas[g.id])))
        if motivos:
            resultado.append(
                replace(
                    g,
                    status="revisar" if g.status != "aprovado" else g.status,
                    motivo=" ".join((g.motivo, *motivos)),
                )
            )
        else:
            resultado.append(g)
    return resultado


def votar_memoria(votos: dict[str, Votacao], aplicacao: Aplicacao) -> None:
    for identificador, familia in aplicacao.familias.items():
        votos[identificador] = Votacao(familia, "decisão humana")


def referencias_externas(
    decisoes: list[Decisao], origem: list[Item]
) -> tuple[list[Item], dict[str, str]]:
    ids_presentes = {item.id for item in origem}
    chaves_presentes = {_chave(item) for item in origem}
    utilizados = set()
    referencias = []
    grupos = {}
    acoes = {}
    for d in decisoes:
        if d.decisao != "corrigir":
            acoes.setdefault(frozenset(m.id for m in d.membros), d.decisao)
    for d in decisoes:
        membros = {m.id for m in d.membros}
        if membros & utilizados:
            utilizados.update(membros)
            continue
        utilizados.update(membros)
        acao = acoes.get(frozenset(membros)) if d.decisao == "corrigir" else d.decisao
        if acao != "aprovar" or membros & ids_presentes:
            continue
        if any(m.chave in chaves_presentes for m in d.membros):
            continue
        for membro in d.membros:
            codigo, descricao, unidade, servico = json.loads(membro.chave)
            id_referencia = f"catalogo:{membro.id}"
            referencias.append(
                Item(
                    id_referencia,
                    descricao,
                    codigo,
                    unidade,
                    None,
                    None,
                    len(referencias) + 2,
                    d.servico or servico,
                    d.familia,
                )
            )
            grupos[id_referencia] = d.grupo
    return referencias, grupos
