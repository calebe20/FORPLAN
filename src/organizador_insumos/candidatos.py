import re
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from sklearn.feature_extraction.text import TfidfVectorizer

from .configuracao import Similaridade
from .lexico import palavras_conteudo


@dataclass
class Vizinhanca:
    metodos: set[str] = field(default_factory=set)
    tfidf: float | None = None


def gerar(
    textos: list[str],
    nucleos: list[str],
    fingerprints: list[str],
    config: Similaridade,
    familias: list[str] | None = None,
) -> dict[tuple[int, int], Vizinhanca]:
    pares: dict[tuple[int, int], Vizinhanca] = defaultdict(Vizinhanca)
    indices: dict[tuple[str, str], list[int]] = defaultdict(list)
    postagem: dict[str, list[int]] = defaultdict(list)
    palavras = [set(re.findall(r"[A-Z]{3,}", texto)) for texto in textos]
    for i, (nucleo, fingerprint) in enumerate(zip(nucleos, fingerprints, strict=True)):
        if nucleo:
            indices["núcleo", nucleo].append(i)
        if fingerprint:
            indices["fingerprint da base", fingerprint].append(i)
        if familias and familias[i]:
            indices["família revisada", familias[i]].append(i)
        for palavra in palavras[i]:
            postagem[palavra].append(i)
    for (metodo, _), bloco in indices.items():
        for posicao, a in enumerate(bloco):
            alcance = config.vizinhos if metodo.startswith("fingerprint") else 2
            for b in bloco[posicao + 1 : posicao + 1 + alcance]:
                pares[a, b].metodos.add(metodo)
    termos = set()
    for tokens in palavras:
        raros = [t for t in tokens if 2 <= len(postagem[t]) <= config.max_frequencia_rara]
        termos.update(sorted(raros, key=lambda t: (len(postagem[t]), t))[:6])
    for termo in sorted(termos):
        for a, b in combinations(postagem[termo], 2):
            pares[a, b].metodos.add("termo raro")

    if len(textos) < 2 or not any(re.search(r"\w", texto) for texto in textos):
        return dict(pares)
    _adicionar_vizinhos(
        pares,
        textos,
        TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4)),
        "TF-IDF caracteres",
        config,
    )
    documentos = [" ".join(palavras_conteudo(texto)) for texto in textos]
    if any(documentos):
        _adicionar_vizinhos(
            pares,
            documentos,
            TfidfVectorizer(ngram_range=(1, 3), token_pattern=r"(?u)\b\w+\b"),
            "TF-IDF palavras",
            config,
        )
    return dict(pares)


def _adicionar_vizinhos(
    pares: dict[tuple[int, int], Vizinhanca],
    documentos: list[str],
    vetorizador: TfidfVectorizer,
    metodo: str,
    config: Similaridade,
) -> None:
    vetores = vetorizador.fit_transform(documentos)
    tamanho = config.tamanho_bloco
    # Blocos limitados e sobrepostos incluem pares próximos às fronteiras.
    for inicio in range(0, len(documentos), tamanho // 2):
        fim = min(inicio + tamanho, len(documentos))
        bloco = vetores[inicio:fim]
        similaridades = (bloco @ bloco.T).toarray()
        for i, linha in enumerate(similaridades):
            relevantes = (j for j in range(len(linha)) if j != i and linha[j] > 0)
            vizinhos = sorted(relevantes, key=lambda j: (-linha[j], j))[: config.vizinhos]
            for j in vizinhos:
                a, b = sorted((inicio + i, inicio + j))
                candidato = pares[a, b]
                candidato.metodos.add(metodo)
                pontuacao = round(min(1.0, float(linha[j])), 4)
                candidato.tfidf = max(candidato.tfidf or 0.0, pontuacao)
        if fim == len(documentos):
            break
