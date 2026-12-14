from collections import Counter
from collections.abc import Iterable

from .agrupamento import Grupo
from .analise import Analise
from .taxonomia import ResultadoTaxonomia


def linhas_pendencias(
    grupos: list[Grupo], taxonomia: ResultadoTaxonomia, analise: Analise | None
) -> Iterable[tuple]:
    for (familia, termo), quantidade in sorted(
        taxonomia.termos_frequentes.items(), key=lambda linha: (-linha[1], linha[0])
    ):
        if quantidade >= 2:
            yield (
                "termo frequente",
                familia,
                termo,
                quantidade,
                "Confira se o termo deve entrar no dicionário.",
            )

    conflitos: Counter[str] = Counter()
    motivos: dict[str, set[str]] = {}
    if analise is not None:
        por_item = {item.original.id: grupo.id for grupo in grupos for item in grupo.itens}
        administrativos = {"grupo de serviços", "unidade de fornecimento"}
        for par in analise.pares:
            tecnicos = set(par.avaliacao.vetos) - administrativos
            if tecnicos:
                for identificador in {por_item[par.a.original.id], por_item[par.b.original.id]}:
                    conflitos[identificador] += 1
                    motivos.setdefault(identificador, set()).update(tecnicos)

    for grupo in grupos:
        familias = set()
        subfamilias = set()
        for item in grupo.itens:
            original = item.original
            local = taxonomia.por_item[original.id]
            if local.familia:
                familias.add(local.familia)
            if local.subfamilia:
                subfamilias.add((local.familia, local.subfamilia))
            if local.motivo:
                tipo = "subtipo desconhecido" if local.familia else "núcleo desconhecido"
                yield (
                    tipo,
                    local.familia,
                    local.termo,
                    1,
                    local.motivo,
                    original.descricao,
                    original.id,
                    grupo.id,
                    item.unidade_comparacao,
                    item.grupo_servico_comparacao,
                    original.aba,
                    original.linha,
                )
        representante = grupo.representante
        original = representante.original
        local = taxonomia.por_item[original.id]
        contexto = (
            original.descricao,
            original.id,
            grupo.id,
            representante.unidade_comparacao,
            representante.grupo_servico_comparacao,
            original.aba,
            original.linha,
        )
        if len(familias) > 1 or len(subfamilias) > 1:
            yield (
                "divergência taxonômica",
                local.familia,
                None,
                len(grupo.itens),
                "O grupo de revisão contém classificações diferentes. Confira os membros.",
                *contexto,
            )
        if grupo.status == "pendente" or (grupo.tipo == "aproximado" and grupo.status == "revisar"):
            tipo = (
                "pendência de importação"
                if grupo.status == "pendente"
                else "revisão de similaridade"
            )
            yield (tipo, local.familia, None, len(grupo.itens), grupo.motivo, *contexto)
        if conflitos[grupo.id]:
            yield (
                "conflito técnico",
                local.familia,
                None,
                conflitos[grupo.id],
                "Pares vetados em: " + ", ".join(sorted(motivos[grupo.id])),
                *contexto,
            )
