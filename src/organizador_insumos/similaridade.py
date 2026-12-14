import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from .atributos import Atributos
from .configuracao import Similaridade
from .lexico import chave_lexical
from .normalizacao import dobrar_texto


@dataclass(frozen=True)
class Avaliacao:
    score: float
    status: str
    motivo: str
    agrupavel: bool = False
    vetos: tuple[str, ...] = ()


def avaliar(
    a: Atributos,
    b: Atributos,
    unidade_a: str,
    unidade_b: str,
    mesmo_fingerprint: bool,
    config: Similaridade,
    *,
    grupo_a: str = "",
    grupo_b: str = "",
    subtipo_a: str = "",
    subtipo_b: str = "",
) -> Avaliacao:
    texto_a, texto_b = a.base, b.base
    if config.ignorar_medidas:
        texto_a, texto_b = chave_lexical(texto_a), chave_lexical(texto_b)
    if not config.ignorar_medidas:
        texto_a = " ".join((a.base, *a.medidas))
        texto_b = " ".join((b.base, *b.medidas))
    score = round(
        max(fuzz.ratio(texto_a, texto_b), 0.98 * fuzz.token_sort_ratio(texto_a, texto_b)), 2
    )
    if score < config.limiar_revisao and not mesmo_fingerprint:
        return Avaliacao(score, "não agrupar", "Similaridade abaixo da faixa de revisão.")
    motivos = []
    incompletos = []
    if subtipo_a and subtipo_b and subtipo_a != subtipo_b:
        motivos.append("subfamília")
    for rotulo, x, y in (
        ("unidade de fornecimento", unidade_a, unidade_b),
        ("grupo de serviços", grupo_a, grupo_b),
        ("material", a.materiais, b.materiais),
        ("atributos críticos", a.criticos, b.criticos),
        ("números ou referências fora de medidas", a.referencias, b.referencias),
    ):
        if x != y:
            (motivos if x and y else incompletos).append(rotulo)
    if not config.ignorar_medidas and a.medidas and b.medidas:
        if a.medidas != b.medidas:
            motivos.append("medidas")
    elif bool(a.medidas) != bool(b.medidas):
        incompletos.append("medidas declaradas")
    if motivos:
        return Avaliacao(score, "conflito", "; ".join(motivos + incompletos), vetos=tuple(motivos))
    if incompletos:
        return Avaliacao(score, "revisar", "Informação ausente: " + ", ".join(incompletos))

    if (
        score >= config.limiar_automatico
        and unidade_a
        and a.evidencia
        and b.evidencia
        and _grafias_aprovadas(a.base, b.base, config)
    ):
        return Avaliacao(score, "automático", "Grafias configuradas e atributos compatíveis.", True)
    if not (a.evidencia and b.evidencia):
        return Avaliacao(score, "revisar", "Evidência técnica limitada; confira o par.")
    return Avaliacao(score, "revisar", "Similaridade textual com atributos compatíveis.", True)


def _grafias_aprovadas(a: str, b: str, config: Similaridade) -> bool:
    if not config.grafias_equivalentes:
        return False
    tokens_a, tokens_b = re.findall(r"\w+|[^\w\s]", a), re.findall(r"\w+|[^\w\s]", b)
    if len(tokens_a) != len(tokens_b):
        return False
    aprovadas = {frozenset(map(dobrar_texto, par)) for par in config.grafias_equivalentes}
    mudancas = [frozenset((x, y)) for x, y in zip(tokens_a, tokens_b, strict=True) if x != y]
    return bool(mudancas) and all(par in aprovadas for par in mudancas)
