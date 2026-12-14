import json
from collections import defaultdict
from dataclasses import dataclass
from itertools import product

from .agrupamento import Grupo, Processado, identificar_grupo, representante
from .atributos import Atributos, extrair
from .candidatos import Vizinhanca, gerar
from .configuracao import Similaridade
from .lexico import chave_lexical
from .normalizacao import Normalizador
from .similaridade import Avaliacao, avaliar
from .taxonomia import Dicionario


@dataclass(frozen=True)
class Par:
    a: Processado
    b: Processado
    vizinhanca: Vizinhanca
    avaliacao: Avaliacao


@dataclass(frozen=True)
class Analise:
    grupos: list[Grupo]
    atributos: dict[str, Atributos]
    pares: list[Par]


def analisar(
    grupos_iniciais: list[Grupo],
    config: Similaridade,
    normalizador: Normalizador,
    dicionario: Dicionario | None = None,
    familias_revisadas: dict[str, int] | None = None,
) -> Analise:
    atributos = {}
    caixas = defaultdict(list)
    pendentes = []
    for grupo in grupos_iniciais:
        for item in grupo.itens:
            ficha = extrair(item.chave_item)
            if dicionario is not None and config.ignorar_medidas:
                ficha = dicionario.canonizar_base(ficha)
            atributos[item.original.id] = ficha
            if grupo.status == "pendente":
                pendentes.append(grupo)
            elif config.ignorar_medidas and not ficha.base:
                pendentes.append(
                    Grupo(
                        identificar_grupo(("sem_base", item.original.id)),
                        [item],
                        item,
                        "pendente",
                        "pendente",
                        "Descrição-base vazia.",
                    )
                )
            else:
                chave = chave_lexical(ficha.base) if config.ignorar_medidas else item.chave_item
                # Descrições genéricas ficam separadas quando só um lado explicita medidas.
                chave = (
                    chave,
                    item.unidade_comparacao,
                    item.grupo_servico_comparacao,
                    str(bool(ficha.medidas)),
                )
                caixas[chave].append(item)

    chaves = sorted(caixas)
    sementes = [caixas[chave] for chave in chaves]
    reps = [representante(itens) for itens in sementes]
    fichas = [atributos[item.original.id] for item in reps]
    subtipos = [
        dicionario.classificar(item.chave_item, ficha).subfamilia if dicionario is not None else ""
        for item, ficha in zip(reps, fichas, strict=True)
    ]
    textos = [ficha.base or item.chave_item for ficha, item in zip(fichas, reps, strict=True)]
    fingerprints = [normalizador.aplicar(base).fingerprint for base in textos]
    familias = None
    if familias_revisadas:
        familias = []
        for r in reps:
            familia = familias_revisadas.get(r.original.id, r.original.familia_codigo)
            familias.append(
                json.dumps([str(familia), r.unidade_comparacao, r.grupo_servico_comparacao])
                if str(familia).strip().isdigit()
                else ""
            )
    candidatos = gerar(textos, [f.nucleo for f in fichas], fingerprints, config, familias)
    avaliacoes = {
        (a, b): avaliar(
            fichas[a],
            fichas[b],
            reps[a].unidade_comparacao,
            reps[b].unidade_comparacao,
            bool(fingerprints[a] and fingerprints[a] == fingerprints[b]),
            config,
            grupo_a=reps[a].grupo_servico_comparacao,
            grupo_b=reps[b].grupo_servico_comparacao,
            subtipo_a=subtipos[a],
            subtipo_b=subtipos[b],
        )
        for a, b in candidatos
    }
    componentes = _componentes(len(reps), avaliacoes)
    grupos = [_grupo(indices, chaves, sementes, avaliacoes) for indices in componentes] + pendentes
    pares = [
        Par(reps[a], reps[b], vizinhanca, avaliacoes[a, b])
        for (a, b), vizinhanca in sorted(candidatos.items())
    ]
    return Analise(grupos, atributos, pares)


def _componentes(tamanho: int, avaliacoes: dict[tuple[int, int], Avaliacao]) -> list[list[int]]:
    donos = list(range(tamanho))
    grupos = {i: {i} for i in donos}
    arestas = sorted(
        (par for par, resultado in avaliacoes.items() if resultado.agrupavel),
        key=lambda par: (avaliacoes[par].status != "automático", -avaliacoes[par].score, par),
    )
    for a, b in arestas:
        origem, destino = sorted((donos[a], donos[b]))
        if origem == destino:
            continue
        cruzadas = (
            avaliacoes.get(tuple(sorted((i, j))))
            for i, j in product(grupos[origem], grupos[destino])
        )
        if all(resultado is not None and resultado.agrupavel for resultado in cruzadas):
            for i in grupos[destino]:
                donos[i] = origem
            grupos[origem].update(grupos.pop(destino))
    return [sorted(membros) for _, membros in sorted(grupos.items())]


def _grupo(
    indices: list[int],
    chaves: list[tuple[str, ...]],
    sementes: list[list[Processado]],
    avaliacoes: dict[tuple[int, int], Avaliacao],
) -> Grupo:
    itens = [item for i in indices for item in sementes[i]]
    representante_grupo = representante(itens)
    chaves_originais = {item.chave_item for item in itens}
    status = "automático"
    minimo = None
    if len(indices) > 1:
        pares = [
            avaliacoes[a, b] for posicao, a in enumerate(indices) for b in indices[posicao + 1 :]
        ]
        minimo = min(p.score for p in pares)
        tipo = "aproximado"
        status = "revisar" if any(p.status != "automático" for p in pares) else "automático"
        motivo = "Comparações diretas compatíveis entre todas as descrições-base do grupo."
    elif len(chaves_originais) > 1:
        tipo, status = "medidas", "revisar"
        motivo = "Mesma descrição de comparação, unidade e grupo de serviços após a padronização."
    elif len(itens) > 1:
        tipo = "exato"
        motivo = "Chave do item, unidade de fornecimento e grupo de serviços coincidem."
    else:
        tipo = "individual"
        motivo = "Item mantido individualmente. Consulte os pares para ver alternativas avaliadas."
    if any(len({item.chave_item for item in sementes[i]}) > 1 for i in indices):
        status = "revisar"
    chave = tuple(valor for i in indices for valor in chaves[i])
    return Grupo(
        identificar_grupo(("fase2", *chave)),
        itens,
        representante_grupo,
        tipo,
        status,
        motivo,
        minimo,
    )
