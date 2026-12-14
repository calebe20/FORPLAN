import re

from .normalizacao import dobrar_texto

_CONECTIVOS = frozenset(
    {"A", "AS", "O", "OS", "E", "DE", "DA", "DO", "DAS", "DOS", "PARA", "COM", "EM"}
)
_QUALIFICADORES = re.compile(
    r"\b(?:PARA\s+USO|PARA\s+(?:MONTAGEM|INSTALACAO|FIXACAO|INTERLIGACAO)"
    r"|COM\s+(?:CAPACIDADE|DIMENSOES|DIAMETRO|COMPRIMENTO)"
    r"|CONFORME|INCLUSIVE|EXCLUSIVE|REF(?:ERENCIA)?\b|"
    r"MEDIDAS\s+INTERNAS|DIMENSOES|PESO(?:\s+OPERACIONAL)?|POTENCIA|CAPACIDADE)\b"
)
_PALAVRAS = re.compile(r"[^\W_]+(?:[-/][^\W_]+)*", re.UNICODE)
_ROTULOS_DE_CODIGO = {"TIPO", "CLASSE", "MODELO", "CATEGORIA"}


def palavras_conteudo(texto: str) -> list[str]:
    return [t for t in _PALAVRAS.findall(texto) if dobrar_texto(t) not in _CONECTIVOS]


def chave_lexical(texto: str) -> str:
    # Mantém números de modelo, sinais e a ordem usada na comparação.
    termos = re.findall(r"\w+(?:[.,:/+-]\w+)*|[^\s\w]", texto)
    return " ".join(
        t
        for i, t in enumerate(termos)
        if dobrar_texto(t) not in _CONECTIVOS
        or (i > 0 and len(t) == 1 and dobrar_texto(termos[i - 1]) in _ROTULOS_DE_CODIGO)
    )


def limpar_nome(texto: str) -> str:
    prefixo = "ME - " if texto.startswith("ME - ") else ""
    sem_prefixo = texto.removeprefix(prefixo) if prefixo else texto
    return prefixo + " ".join(palavras_conteudo(sem_prefixo))


def nome_residual(base: str) -> str:
    # Separa complementos conhecidos, mantendo a expressão nominal de comprimento variável.
    trechos = _QUALIFICADORES.split(dobrar_texto(base), maxsplit=1)
    termos = palavras_conteudo(trechos[0]) or palavras_conteudo(base)
    uteis = [t for t in termos if any(c.isalpha() for c in t) and t not in {"TIPO", "MODELO"}]
    return " ".join(uteis) or limpar_nome(base)
