import hashlib
import re
import tomllib
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .agrupamento import Grupo, Processado
from .atributos import Atributos, extrair
from .familias_codigo import Votacao
from .lexico import limpar_nome, nome_residual
from .normalizacao import dobrar_texto

_PALAVRA = re.compile(r"[A-Z0-9]+")
_CONECTIVOS = {"A", "O", "E", "DE", "DA", "DO", "DAS", "DOS", "EM", "PARA", "COM", "SEM"}
_FILTRO_RESIDUAL = _CONECTIVOS | {
    "COMPOSTA",
    "COMPOSTO",
    "CONFORME",
    "ESPECIFICACAO",
    "FORNECIMENTO",
    "INSTALACAO",
    "INCLUSIVE",
    "MONTAGEM",
    "POR",
    "REF",
    "TIPO",
}
_VARIACAO = re.compile(
    r"\b(?:IP\d+|PN\s*\d+|CLASSE\s+\d+|\d+\s+(?:CONDUTORES|DISJUNTORES|POLOS)"
    r"|\d+\s+ (?:ENTRADAS|SAIDAS)\s+(?:ANALOGICAS|DIGITAIS)"
    r"|[0-9]+\s*(?:NA|NF)(?:\s*\+\s*\d+\s*(?:NA|NF))?"
    r"|DE\s+(?:EMBUTIR|SOBREPOR)|TIPO\s+(?:LR|LL|LB|TB|T|C|X|U|OMEGA)"
    r"|BIPARTIDA|RADIAL)\b",
    re.VERBOSE,
)


def nome_base(base: str, local: "Classificacao | None") -> str:
    return limpar_nome(local.subfamilia) if local and local.subfamilia else nome_residual(base)


def _tokens(valor: str) -> tuple[str, ...]:
    return tuple(_PALAVRA.findall(dobrar_texto(valor)))


def _lista_termos(valores: object, campo: str) -> list[tuple[str, ...]]:
    if not isinstance(valores, list) or any(
        not isinstance(valor, str) or not _tokens(valor) for valor in valores
    ):
        raise ValueError(f"{campo} deve conter uma lista de termos válidos.")
    return [_tokens(valor) for valor in valores]


def _indice(rotulos: dict[str, list], campo: str) -> dict[tuple[str, ...], str]:
    indice = {}
    for rotulo, termos in rotulos.items():
        if not rotulo.strip() or not termos:
            raise ValueError(f"Rótulo ou lista de termos vazia em {campo}: {rotulo!r}.")
        for termo in _lista_termos(termos, f"{campo}.{rotulo}"):
            if termo in indice and indice[termo] != rotulo:
                raise ValueError(f"Termo ambíguo em {campo}: {' '.join(termo)}.")
            indice[termo] = rotulo
    return indice


def _buscar(
    palavras: tuple[str, ...], indice: dict[tuple[str, ...], str], maximo: int
) -> tuple[str, int]:
    for tamanho in range(min(len(palavras), maximo), 0, -1):
        rotulo = indice.get(palavras[:tamanho])
        if rotulo is not None:
            return rotulo, tamanho
    return "", 0


@dataclass(frozen=True)
class Classificacao:
    familia: str
    subfamilia: str
    variacao: str
    termo: str = ""
    motivo: str = ""


@dataclass(frozen=True)
class Dicionario:
    arquivo: Path
    versao: str
    sha256: str
    familias: dict[tuple[str, ...], str]
    subfamilias: dict[str, dict[tuple[str, ...], str]]
    prefixos: dict[tuple[str, ...], str]
    bases_equivalentes: dict[tuple[str, ...], str]
    nomes_consolidados: dict[tuple[str, ...], str]
    maximo: int

    def nome_catalogo(self, descricao: str, familia: str = "", subfamilia: str = "") -> str:
        nome, _ = _buscar(self._sem_prefixos(descricao), self.nomes_consolidados, self.maximo)
        if nome or not subfamilia:
            return nome
        termos = _tokens(subfamilia)
        mais_amplos = []
        for candidato in set(self.subfamilias.get(familia, {}).values()):
            prefixo = _tokens(candidato)
            if 2 <= len(prefixo) < len(termos) and termos[: len(prefixo)] == prefixo:
                mais_amplos.append((len(prefixo), candidato))
        return min(mais_amplos)[1] if mais_amplos else subfamilia

    def canonizar_base(self, ficha: Atributos) -> Atributos:
        tokens = list(_PALAVRA.finditer(ficha.base))
        base, alcance = _buscar(
            tuple(token[0] for token in tokens), self.bases_equivalentes, self.maximo
        )
        if not alcance:
            return ficha
        complemento = ficha.base[tokens[alcance - 1].end() :].strip(" ,;:-")
        return ficha.com_base(f"{dobrar_texto(base)} {complemento}".strip())

    def classificar(self, descricao: str, ficha: Atributos) -> Classificacao:
        # O texto completo conserva nomes compostos que contenham números, como CLASSE 2.
        palavras = self._sem_prefixos(descricao)
        familia, tamanho = _buscar(palavras, self.familias, self.maximo)
        if not familia:
            termo = _termo_residual(palavras)
            return Classificacao("", "", _variacao(ficha), termo, "Núcleo ausente do dicionário.")
        subfamilia, alcance = _buscar(palavras, self.subfamilias[familia], self.maximo)
        prefixo = palavras[: max(tamanho, alcance)]
        if not subfamilia:
            base = self._sem_prefixos(ficha.base)
            familia_base, _ = _buscar(base, self.familias, self.maximo)
            if familia_base == familia:
                subfamilia, alcance = _buscar(base, self.subfamilias[familia], self.maximo)
                if alcance:
                    prefixo = base[:alcance]
        variacao = _variacao(ficha, prefixo)
        if not subfamilia:
            termo = _termo_residual(palavras[tamanho:])
            return Classificacao(familia, "", variacao, termo, "Subtipo ausente do dicionário.")
        return Classificacao(familia, subfamilia, variacao)

    def _sem_prefixos(self, descricao: str) -> tuple[str, ...]:
        palavras = _tokens(descricao)
        while prefixo := _buscar(palavras, self.prefixos, self.maximo)[1]:
            palavras = palavras[prefixo:]
        return palavras


def carregar_dicionario(arquivo: Path) -> Dicionario:
    conteudo = arquivo.read_bytes()
    dados = tomllib.loads(conteudo.decode("utf-8-sig"))
    familias = dados.get("familias")
    if not isinstance(familias, dict) or not familias:
        raise ValueError("Cadastre ao menos uma família no dicionário de taxonomia.")
    if dados.keys() - {
        "versao",
        "prefixos",
        "familias",
        "bases_equivalentes",
        "nomes_consolidados",
    }:
        raise ValueError("Campo desconhecido no dicionário de taxonomia.")
    termos_familias = {}
    subfamilias = {}
    for rotulo, valores in familias.items():
        if not isinstance(valores, dict) or valores.keys() - {"termos", "subfamilias"}:
            raise ValueError(f"Configuração inválida na família {rotulo!r}.")
        termos_familias[rotulo] = valores.get("termos", [rotulo])
        subtipos = valores.get("subfamilias", {})
        if not isinstance(subtipos, dict):
            raise ValueError(f"Subfamílias inválidas em {rotulo!r}.")
        subfamilias[rotulo] = _indice(subtipos, rotulo)
    familias_indexadas = _indice(termos_familias, "familias")
    prefixos = {termo: "prefixo" for termo in _lista_termos(dados.get("prefixos", []), "prefixos")}
    bases = dados.get("bases_equivalentes", {})
    if not isinstance(bases, dict):
        raise ValueError("bases_equivalentes deve mapear uma base para uma lista de prefixos.")
    bases_equivalentes = _indice(bases, "bases_equivalentes")
    nomes = dados.get("nomes_consolidados", {})
    if not isinstance(nomes, dict):
        raise ValueError(
            "nomes_consolidados deve mapear nomes de catálogo para listas de prefixos."
        )
    nomes_consolidados = _indice(nomes, "nomes_consolidados")
    maximo = max(
        map(
            len,
            (
                *familias_indexadas,
                *prefixos,
                *bases_equivalentes,
                *nomes_consolidados,
                *(p for s in subfamilias.values() for p in s),
            ),
        )
    )
    return Dicionario(
        arquivo,
        str(dados.get("versao", "1")),
        hashlib.sha256(conteudo).hexdigest(),
        familias_indexadas,
        subfamilias,
        prefixos,
        bases_equivalentes,
        nomes_consolidados,
        maximo,
    )


def _termo_residual(palavras: tuple[str, ...]) -> str:
    uteis = [p for p in palavras if p.isalpha() and p not in _FILTRO_RESIDUAL]
    return " ".join(uteis[:2])


def _variacao(ficha: Atributos, prefixo: tuple[str, ...] = ()) -> str:
    atributos = (
        *ficha.materiais,
        *(p for p in ficha.criticos if p not in _CONECTIVOS and p not in {"OU", "EXCETO"}),
        *_VARIACAO.findall(ficha.base),
    )
    termo_classificado = " " + " ".join(prefixo) + " "
    return " · ".join(
        atributo
        for atributo in dict.fromkeys(atributos)
        if f" {' '.join(_tokens(atributo))} " not in termo_classificado
    )


@dataclass(frozen=True)
class ResultadoTaxonomia:
    dicionario: Dicionario
    por_item: dict[str, Classificacao]
    termos_frequentes: Counter[tuple[str, str]]


def classificar_grupos(
    grupos: list[Grupo], dicionario: Dicionario, fichas: dict[str, Atributos]
) -> ResultadoTaxonomia:
    classificacoes = {}
    termos: Counter[tuple[str, str]] = Counter()
    for grupo in grupos:
        for item in grupo.itens:
            identificador = item.original.id
            ficha = fichas.get(identificador) or extrair(item.chave_item)
            taxon = dicionario.classificar(item.chave_item, ficha)
            classificacoes[identificador] = taxon
            if taxon.termo:
                termos[taxon.familia, taxon.termo] += 1
    return ResultadoTaxonomia(dicionario, classificacoes, termos)


def linhas_arvore(
    grupos: list[Grupo],
    taxonomia: ResultadoTaxonomia,
    familias_codigo: dict[str, Votacao] | None = None,
) -> list[tuple]:
    ramos: dict[tuple[str, ...], list[tuple[Grupo, Processado]]] = defaultdict(list)
    for grupo in grupos:
        for item in grupo.itens:
            local = taxonomia.por_item[item.original.id]
            if local.familia:
                codigo = (
                    familias_codigo[item.original.id].codigo
                    if familias_codigo is not None
                    else None
                )
                chave = (
                    local.familia,
                    local.subfamilia,
                    item.grupo_servico_comparacao,
                    item.unidade_comparacao,
                    local.variacao,
                    str(codigo) if codigo is not None else "",
                )
                ramos[chave].append((grupo, item))
    linhas = []
    for (familia, subfamilia, servico, unidade, variacao, codigo), itens in sorted(ramos.items()):
        representantes = sum(
            item.original.id == grupo.representante.original.id for grupo, item in itens
        )
        exemplos = list(
            dict.fromkeys(" ".join(item.original.descricao.split()) for _, item in itens)
        )
        exemplos = " | ".join(texto[:170] for texto in exemplos[:2])
        familia_numerica = (int(codigo) if codigo else None,) if familias_codigo is not None else ()
        linhas.append(
            (
                familia,
                *familia_numerica,
                subfamilia,
                servico,
                unidade,
                variacao,
                len(itens),
                representantes,
                exemplos,
            )
        )
    return linhas
