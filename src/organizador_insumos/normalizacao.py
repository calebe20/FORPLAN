import re
import unicodedata
from dataclasses import dataclass
from fractions import Fraction

from .configuracao import Regras

_POLEGADA = re.compile(
    r"(?<![\w.,/])(?:(?P<inteira>\d+)[. ](?=\d+\s*/))?"
    r'(?P<medida>\d+(?:\s*/\s*\d+|[.,]\d+)?)\s*(?:"|″|”|POL(?:EGADAS?)?\b)'
)
_SEPARADOR_POLEGADAS = re.compile(r'(["″”])\s*[X×]\s*(?=\d)')
_DECIMAL = re.compile(r"(?<![\w.,/])\d+[.,]\d+(?![\w/]|[.,]\d)")
_PONTO_AMBIGUO = re.compile(r"\d{1,3}\.\d{3}")
_UNIDADE_ELEVADA = re.compile(r"(?<![A-Z])([CM]?M)\s*([23²³])(?!\w)")
_SEP = re.compile(r"(?<!\w)[.,:]|[.,:](?!\w)|[()[\]{};!?]|(?<!\S)[–—-](?!\S)")
_TOKEN = re.compile(r"\w+(?:[.,:/-]\w+)*|[^\w\s]")


def dobrar_texto(texto: str) -> str:
    return "".join(
        caractere
        for caractere in unicodedata.normalize("NFD", texto.upper())
        if not unicodedata.combining(caractere)
    )


def _polegadas(captura: re.Match[str]) -> str:
    medida = re.sub(r"\s+", "", captura["medida"])
    if _PONTO_AMBIGUO.fullmatch(medida):
        return captura[0]
    try:
        valor = Fraction(medida.replace(",", ".")) + int(captura["inteira"] or 0)
    except ZeroDivisionError:
        return captura[0]
    return f"{valor} POL"


def _decimal(captura: re.Match[str]) -> str:
    texto = captura[0]
    if _PONTO_AMBIGUO.fullmatch(texto):
        return texto
    return texto.replace(",", ".").rstrip("0").rstrip(".")


@dataclass(frozen=True)
class Normalizado:
    descricao: str
    fingerprint: str
    transformacoes: tuple[str, ...]
    remocoes: int


class Normalizador:
    def __init__(self, regras: Regras) -> None:
        self.remocoes = [
            (nome, re.compile(expressao)) for nome, expressao in regras.remocoes.items()
        ]
        self.aliases = [
            (
                chave,
                re.compile(
                    rf"(?<!\w){re.escape(dobrar_texto(chave))}"
                    + (r"(?!\w)" if chave[-1].isalnum() else "")
                ),
                dobrar_texto(valor),
            )
            for chave, valor in sorted(regras.aliases.items(), key=lambda ajuste: -len(ajuste[0]))
        ]
        self.ignorar = {dobrar_texto(termo) for termo in regras.ignorar_no_fingerprint}

    def aplicar(self, original: str) -> Normalizado:
        texto = " ".join(dobrar_texto(original).split())
        transformacoes = []
        remocoes = 0
        for nome, expressao in self.remocoes:
            texto, ocorrencias = expressao.subn(" ", texto.strip())
            if ocorrencias:
                transformacoes.append(f"remoção {nome} × {ocorrencias}")
                remocoes += ocorrencias
        for chave, expressao, valor in self.aliases:
            texto, ocorrencias = expressao.subn(lambda _, valor=valor: f" {valor} ", texto)
            if ocorrencias:
                transformacoes.append(f"alias {chave} → {valor}")
        antes_das_medidas = texto
        texto = _SEPARADOR_POLEGADAS.sub(r"\1 X ", texto)
        texto = _POLEGADA.sub(_polegadas, texto)
        texto = _UNIDADE_ELEVADA.sub(
            lambda m: f"{m[1]}{m[2].translate(str.maketrans('²³', '23'))}", texto
        )
        texto = _DECIMAL.sub(_decimal, texto)
        if texto != antes_das_medidas:
            transformacoes.append("padronização de medidas")
        descricao = " ".join(_SEP.sub(" ", texto).split())
        tokens = _TOKEN.findall(descricao)
        fingerprint = " ".join(sorted(token for token in tokens if token not in self.ignorar))
        return Normalizado(descricao, fingerprint, tuple(transformacoes), remocoes)
