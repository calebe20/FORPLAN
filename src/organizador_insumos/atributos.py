import re
from dataclasses import dataclass

_NUMERO = r"[+\-±]?\d+(?:[.,/]\d+)*"
_UNIDADES = (
    "MM2 CM2 M2 MM3 CM3 M3/H M3/S M3 L/S L/MIN L/H GPM LITROS LITRO L ML "
    "MM CM KM METROS METRO M POL AWG KCMIL "
    "KVA MVA VA KVAR KW MW WP W HP CV KV MV VCA VCC VAC VDC V KA MA A GHZ MHZ KHZ HZ "
    "KGF/CM2 KG/CM2 KGF/M KG/M MCA M.C.A MPA KPA PA PSI BAR MBAR MMBAR KG KGF KN DAN G MG T "
    "RPM OHM PCM CFM BTU BTUS BTU/H GRAUS GRAU °C ºC °F ºF ° º"
).split()
_UNIDADE = "|".join(map(re.escape, sorted(_UNIDADES, key=len, reverse=True)))
_ROTULO = (
    r"PESO(?:\s+MAXIMO)?\s+OPERACIONAL(?:\s+SEM/COM\s+LASTRO)?"
    r"|PESO\s+SEM/COM\s+LASTRO|PESO\s+BRUTO\s+TOTAL|PESO(?:\s+MAXIMO)?"
    r"|IMPACTO\s+DINAMICO|FORCA\s+CENTRIF(?:UGA)?|CARGA\s+DE\s+RUPTURA"
    r"|LARG(?:URA)?\s+(?:DE\s+)?(?:TRABALHO|ROLAGEM)"
    r"|ALTURA\s+MANOMETRICA(?:\s+TOTAL)?|NIVEL\s+DINAMICO\s+DO\s+POCO"
    r"|PRESSAO\s+OPERACIONAL|CORRENTE\s+NOMINAL|VAZAO(?:\s+(?:MEDIA|MAXIMA))?"
    r"|POT(?:ENCIA)?(?:\s+(?:LIQUIDA|NOMINAL|ESTIMADA|COMERCIAL|REFERENCIAL))?"
    r"|DIAMETRO|DN|BITOLA|TENSAO|VOLTAGEM"
    r"|COMPRIMENTO|LARGURA|ALTURA|ESPESSURA"
)
_PREF = rf"(?:(?:\b(?:{_ROTULO}|AMT|Q)\s*(?:[:,=]\s*)?(?:DE\s+|ENTRE\s+)?)|\bDN(?=\d))"
_MEDIDA = re.compile(
    rf"\b(?:COM\s+)?FAIXA\s+DE\s+AJUSTE\s+(?:DE\s+)?{_NUMERO}\s+{_NUMERO}\s*(?:MA|A)(?![\w/])"
    rf"|(?:{_PREF}|(?<![\w.,/]))"
    rf"{_NUMERO}(?:\s*(?:X|×|-|\s(?:A|E|ATE)\s)\s*{_NUMERO})*\s*(?:{_UNIDADE})(?![\w/])"
    rf"|(?<!\w)(?:DN|DIAMETRO|BITOLA)\s*[:=]?\s*{_NUMERO}(?![\w.,/])"
)
_IDENTIFICADOR = re.compile(
    r"\b(?:MODELO|TIPO|CLASSE|SERIE|REF|CODIGO|NORMA|NBR|IP|PN)\s*[:=]?\s*$"
)
_MATERIAL = re.compile(
    r"\b(?:ACO[ -]INOX(?:IDAVEL)?|ACO[ -]CARBONO|FERRO[ -]FUNDIDO|ACO|ALUMINIO|COBRE|LATAO|"
    r"BRONZE|INOX|PVC|CPVC|PEAD|PRFV|NYLON|BORRACHA|CONCRETO|POLIETILENO|"
    r"POLIPROPILENO|POLICARBONATO|MADEIRA|VIDRO)\b"
)
_CRITICO = re.compile(
    r"\b(?:CEGA|CEGO|SUBMERSIVEL|SUBMERSO|AEREO|AEREA|PRESSAO|"
    r"SUSPENSAO|ANCORAGEM|COMPRESSAO|ENTRADA|SAIDA|MACHO|FEMEA|"
    r"MONOFASIC[OA]|BIFASIC[OA]|TRIFASIC[OA]|NORMALMENTE|ABERT[OA]|FECHAD[OA]|"
    r"ESTATIC[OA]|VIBRATORI[OA]|REVERSIVEL|PERCUSSAO|TANDEM|GASOLINA|DIESEL|"
    r"CA|CC|SEM|OU|EXCETO)\b"
)
_NUMEROS_RESIDUAIS = re.compile(r"[A-Z0-9_./+-]*\d[A-Z0-9_./+-]*")
_CONDUTORES = re.compile(rf"\b(\d+)\s*[X×]\s*{_NUMERO}\s*(?:MM2|AWG|KCMIL)$")
_IGNORAR_NUCLEO = {"DE", "DO", "DA", "E", "COM", "PARA", "FORNECIMENTO", "INSTALACAO", "MONTAGEM"}


@dataclass(frozen=True)
class Atributos:
    base: str
    nucleo: str
    medidas: tuple[str, ...]
    materiais: tuple[str, ...]
    criticos: tuple[str, ...]
    referencias: tuple[str, ...]

    @property
    def evidencia(self) -> bool:
        return bool(self.medidas or self.materiais or self.criticos or self.referencias)

    def com_base(self, base: str) -> "Atributos":
        return _atributos_da_base(base, self.medidas)


def extrair(descricao: str) -> Atributos:
    descricao = re.sub(r"(?<=[A-Z])\s*/\s*(?=[A-Z])", "/", descricao)
    medidas = []
    marcador = "\x00"
    cabo = re.search(r"\bCABOS?\b", descricao)

    def remover(captura: re.Match[str]) -> str:
        if _IDENTIFICADOR.search(descricao[: captura.start()]):
            return captura[0]
        medidas.append(captura[0])
        condutores = _CONDUTORES.search(captura[0]) if cabo else None
        if condutores:
            return f" {marcador} {condutores[1]} CONDUTORES "
        if captura[0].endswith(("VCA", "VAC")):
            return f" {marcador} CA "
        if captura[0].endswith(("VCC", "VDC")):
            return f" {marcador} CC "
        return f" {marcador} "

    resto = _MEDIDA.sub(remover, descricao)
    if medidas:
        resto = re.sub(r"\s+", " ", resto)
        resto = re.sub(r"(?:\b(?:DE|DA|DO|EM)\s+|[:=]\s*)?\x00", marcador, resto)
        resto = re.sub(r"(?<=\x00)\s*(?:E|A|ATE|X|×|[-/])\s*(?=\x00)", " ", resto)
        resto = resto.replace(marcador, " ")
    base = " ".join(resto.split()).strip(" -:/,")
    return _atributos_da_base(base, tuple(medidas))


def _atributos_da_base(base: str, medidas: tuple[str, ...]) -> Atributos:
    palavras = re.findall(r"[A-Z]{2,}", base)
    nucleo = next((palavra for palavra in palavras if palavra not in _IGNORAR_NUCLEO), "")
    return Atributos(
        base,
        nucleo,
        medidas,
        tuple(sorted(termo.replace("-", " ") for termo in _MATERIAL.findall(base))),
        tuple(_CRITICO.findall(base)),
        tuple(sorted(_NUMEROS_RESIDUAIS.findall(base))),
    )
