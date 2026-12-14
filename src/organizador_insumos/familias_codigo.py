import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from .agrupamento import Grupo
from .atributos import Atributos, extrair


@dataclass(frozen=True)
class Votacao:
    codigo: int | None
    situacao: str
    votos: int = 0
    codigos_validos: int = 0


def codigo_numerico(valor: object) -> int | None:
    if type(valor) is int and valor >= 0:
        return valor
    if type(valor) is float and valor >= 0 and valor.is_integer():
        return int(valor)
    if isinstance(valor, str) and re.fullmatch(r"[0-9]+", valor.strip()):
        return int(valor.strip())
    return None


def sugerir_familias(
    grupos: list[Grupo],
    fichas: dict[str, Atributos],
    nomes_confirmados: dict[str, str] | None = None,
) -> dict[str, Votacao]:
    por_chave: dict[tuple[str, str, str, str], Counter[int]] = defaultdict(Counter)
    chave_por_item: dict[str, tuple[str, str, str, str]] = {}
    nomes_confirmados = nomes_confirmados or {}
    resultado = {}
    for grupo in grupos:
        for item in grupo.itens:
            original = item.original
            ficha = fichas.get(original.id) or extrair(item.chave_item)
            if not ficha.base:
                resultado[original.id] = Votacao(None, "sem descrição-base")
                continue
            nome = nomes_confirmados.get(original.id)
            chave = (
                "subfamilia" if nome else "base",
                nome or ficha.base,
                item.unidade_comparacao,
                item.grupo_servico_comparacao,
            )
            chave_por_item[original.id] = chave
            codigo = codigo_numerico(original.familia_codigo)
            if codigo is not None:
                por_chave[chave][codigo] += 1

    votacoes = {}
    for chave in set(chave_por_item.values()):
        contagem = por_chave[chave]
        if not contagem:
            votacoes[chave] = Votacao(None, "sem código válido")
            continue
        mais_frequentes = contagem.most_common(2)
        codigo, votos = mais_frequentes[0]
        total = contagem.total()
        if len(mais_frequentes) > 1 and mais_frequentes[1][1] == votos:
            votacoes[chave] = Votacao(None, "empate", votos, total)
        else:
            votacoes[chave] = Votacao(codigo, "sugerida", votos, total)
    resultado.update(
        (identificador, votacoes[chave]) for identificador, chave in chave_por_item.items()
    )
    return resultado
