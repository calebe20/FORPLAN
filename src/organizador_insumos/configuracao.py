import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Entrada:
    descricao: str
    codigo: str | None = None
    unidade: str | None = None
    origem: str | None = None
    id: str | None = None
    linha_cabecalho: int = 1
    separador_csv: str = ";"
    codificacao_csv: str = "utf-8-sig"
    abas: tuple[str, ...] = ()
    revisar_sem_unidade: bool = False
    grupo_servico: str | None = None
    familia_codigo: str | None = None

    def __post_init__(self) -> None:
        campos = (
            self.descricao,
            self.codigo,
            self.unidade,
            self.origem,
            self.id,
            self.grupo_servico,
            self.familia_codigo,
        )
        if not self.descricao or any(
            valor is not None and (not isinstance(valor, str) or not valor.strip())
            for valor in campos
        ):
            raise ValueError("Informe nomes de coluna não vazios em [entrada].")
        if type(self.linha_cabecalho) is not int or self.linha_cabecalho < 1:
            raise ValueError("linha_cabecalho deve ser um número inteiro positivo.")
        if not isinstance(self.separador_csv, str) or len(self.separador_csv) != 1:
            raise ValueError("separador_csv deve conter exatamente um caractere.")
        if not isinstance(self.abas, (list, tuple)) or any(
            not isinstance(aba, str) or not aba.strip() for aba in self.abas
        ):
            raise ValueError("abas deve ser uma lista de nomes de planilhas.")
        if len(set(self.abas)) != len(self.abas):
            raise ValueError("Informe cada aba uma única vez.")
        if not isinstance(self.revisar_sem_unidade, bool):
            raise ValueError("revisar_sem_unidade deve ser true ou false.")
        if self.revisar_sem_unidade and self.unidade is None:
            raise ValueError("Mapeie uma coluna de unidade para revisar itens sem unidade.")


@dataclass(frozen=True)
class Regras:
    remocoes: dict[str, str] = field(default_factory=dict)
    aliases: dict[str, str] = field(default_factory=dict)
    ignorar_no_fingerprint: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for nome, secao in (("remocoes", self.remocoes), ("aliases", self.aliases)):
            if not isinstance(secao, dict) or any(
                not chave.strip() or not isinstance(valor, str) or not valor.strip()
                for chave, valor in secao.items()
            ):
                raise ValueError(f"{nome} deve conter pares de textos não vazios.")
        for nome, expressao in self.remocoes.items():
            try:
                re.compile(expressao)
            except re.error as erro:
                raise ValueError(f"Expressão inválida na regra {nome!r}: {erro}") from erro
        if not isinstance(self.ignorar_no_fingerprint, (list, tuple)) or any(
            not isinstance(termo, str) or not termo.strip() for termo in self.ignorar_no_fingerprint
        ):
            raise ValueError("ignorar_no_fingerprint deve ser uma lista de palavras.")


@dataclass(frozen=True)
class Similaridade:
    ativa: bool = False
    ignorar_medidas: bool = False
    limiar_revisao: float = 87
    limiar_automatico: float = 98
    vizinhos: int = 5
    tamanho_bloco: int = 128
    max_frequencia_rara: int = 7
    grafias_equivalentes: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if type(self.ativa) is not bool or type(self.ignorar_medidas) is not bool:
            raise ValueError(
                "similaridade.ativa e similaridade.ignorar_medidas aceitam true/false."
            )
        a, b = self.limiar_revisao, self.limiar_automatico
        if type(a) not in (int, float) or type(b) not in (int, float) or not 0 < a <= b <= 100:
            raise ValueError("Use 0 < limiar_revisao <= limiar_automatico <= 100.")
        limites = (
            (self.vizinhos, 1, 20),
            (self.tamanho_bloco, 4, 256),
            (self.max_frequencia_rara, 2, 20),
        )
        if any(type(v) is not int or not minimo <= v <= maximo for v, minimo, maximo in limites):
            raise ValueError("Parâmetros de tamanho ou vizinhança fora dos limites.")
        if not isinstance(self.grafias_equivalentes, (list, tuple)) or any(
            not isinstance(par, (list, tuple))
            or len(par) != 2
            or any(not isinstance(t, str) or not t.isalpha() for t in par)
            for par in self.grafias_equivalentes
        ):
            raise ValueError("grafias_equivalentes aceita pares de palavras.")


@dataclass(frozen=True)
class Configuracao:
    entrada: Entrada
    regras: Regras
    similaridade: Similaridade
    versao: str
    arquivo: Path
    sha256: str
    taxonomia: Path | None = None
    formato_saida: str = "unica"


def carregar_configuracao(arquivo: Path) -> Configuracao:
    arquivo = arquivo.resolve()
    conteudo = arquivo.read_bytes()
    dados = tomllib.loads(conteudo.decode("utf-8-sig"))
    desconhecidas = dados.keys() - {
        "versao",
        "entrada",
        "normalizacao",
        "similaridade",
        "taxonomia",
        "formato_saida",
    }
    if desconhecidas:
        raise ValueError(f"Configuração desconhecida: {', '.join(sorted(desconhecidas))}.")
    try:
        dicionario = dados.get("taxonomia")
        if dicionario is not None and (not isinstance(dicionario, str) or not dicionario.strip()):
            raise ValueError("taxonomia deve indicar o caminho do dicionário TOML.")
        formato_saida = dados.get("formato_saida", "unica")
        if formato_saida not in ("unica", "detalhada"):
            raise ValueError('formato_saida deve ser "unica" ou "detalhada".')
        return Configuracao(
            Entrada(**dados.get("entrada", {})),
            Regras(**dados.get("normalizacao", {})),
            Similaridade(**dados.get("similaridade", {})),
            str(dados.get("versao", "1")),
            arquivo,
            hashlib.sha256(conteudo).hexdigest(),
            (arquivo.parent / dicionario).resolve() if dicionario else None,
            formato_saida,
        )
    except TypeError as erro:
        raise ValueError(f"Confira os campos do TOML: {erro}") from erro
