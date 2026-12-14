from collections import defaultdict
from dataclasses import replace

from .agrupamento import Grupo, agrupar
from .analise import analisar
from .configuracao import Similaridade
from .io_planilhas import Item
from .normalizacao import Normalizador
from .taxonomia import Dicionario


def comparar_catalogo(
    grupos: list[Grupo],
    referencias: list[Item],
    origem_referencia: dict[str, str],
    config: Similaridade,
    normalizador: Normalizador,
    dicionario: Dicionario | None,
) -> list[Grupo]:
    candidatos = [
        g
        for g in grupos
        if g.status != "aprovado" and not g.motivo.startswith("Decisão registrada:")
    ]
    if not referencias or not candidatos:
        return grupos
    historico = agrupar(
        referencias,
        normalizador,
        revisar_sem_unidade=True,
        exigir_grupo_servico=True,
    )
    comparacao = analisar([*candidatos, *historico], config, normalizador, dicionario)
    propostas: dict[str, set[str]] = defaultdict(set)
    for grupo in comparacao.grupos:
        ids = {i.original.id for i in grupo.itens}
        conhecidos = {origem_referencia[i] for i in ids if i in origem_referencia}
        if conhecidos:
            for i in ids - origem_referencia.keys():
                propostas[i].update(conhecidos)

    resultado = []
    for grupo in grupos:
        alvos = set().union(*(propostas[i.original.id] for i in grupo.itens))
        if alvos:
            motivo = " Correspondência possível no catálogo: " + ", ".join(sorted(alvos))
            grupo = replace(grupo, status="revisar", motivo=grupo.motivo + motivo)
        resultado.append(grupo)
    return resultado
