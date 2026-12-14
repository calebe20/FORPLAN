import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass

from .io_planilhas import Item
from .normalizacao import Normalizado, Normalizador, dobrar_texto


@dataclass(frozen=True)
class Processado:
    original: Item
    texto: Normalizado
    unidade_comparacao: str
    grupo_servico_comparacao: str

    @property
    def chave_item(self) -> str:
        return self.texto.descricao


@dataclass(frozen=True)
class Grupo:
    id: str
    itens: list[Processado]
    representante: Processado
    tipo: str
    status: str
    motivo: str
    menor_score_bases: float | None = None

    def __post_init__(self) -> None:
        if any(
            (item.unidade_comparacao, item.grupo_servico_comparacao)
            != (self.representante.unidade_comparacao, self.representante.grupo_servico_comparacao)
            for item in self.itens
        ):
            raise ValueError(
                "Grupo inválido: mistura unidades de fornecimento ou grupos de serviços."
            )


def representante(itens: list[Processado]) -> Processado:
    frequencias = Counter(item.original.descricao for item in itens)
    return min(
        itens,
        key=lambda item: (
            -frequencias[item.original.descricao],
            item.texto.remocoes,
            item.original.id,
        ),
    )


def identificar_grupo(chave: tuple[str, ...]) -> str:
    serializacao = json.dumps(chave, ensure_ascii=False).encode()
    return "G-" + hashlib.sha256(serializacao).hexdigest()[:24]


def agrupar(
    itens: list[Item],
    normalizador: Normalizador,
    *,
    revisar_sem_unidade: bool = False,
    exigir_grupo_servico: bool = False,
) -> list[Grupo]:
    caixas: dict[tuple[str, ...], list[Processado]] = defaultdict(list)
    for original in itens:
        texto = normalizador.aplicar(original.descricao)
        unidade_original = "" if original.unidade is None else str(original.unidade)
        unidade = " ".join(dobrar_texto(unidade_original).split())
        grupo_servico = (
            "" if original.grupo_servico is None else str(original.grupo_servico).strip().upper()
        )
        item = Processado(original, texto, unidade, grupo_servico)
        if not texto.descricao:
            chave = ("pendente", original.id)
        elif revisar_sem_unidade and not unidade:
            chave = ("sem_unidade", original.id)
        elif exigir_grupo_servico and not grupo_servico:
            chave = ("sem_grupo_servico", original.id)
        elif texto.fingerprint:
            chave = ("fingerprint", unidade, grupo_servico, texto.fingerprint)
        else:
            chave = ("exato", unidade, grupo_servico, item.chave_item)
        caixas[chave].append(item)

    grupos = []
    for chave, membros in caixas.items():
        if chave[0] == "pendente":
            tipo = status = "pendente"
            motivo = "A descrição ficou vazia após a normalização."
        elif chave[0] == "sem_unidade":
            tipo = status = "pendente"
            motivo = "Unidade de fornecimento ausente. Confira se a linha é um insumo."
        elif chave[0] == "sem_grupo_servico":
            tipo = status = "pendente"
            motivo = "Grupo de serviços ausente. Confira a categoria da linha."
        elif len(membros) == 1:
            tipo, status = "individual", "automático"
            motivo = (
                "Nenhuma coincidência de chave ou fingerprint na mesma unidade e grupo de serviços."
            )
        elif len({item.chave_item for item in membros}) == 1:
            tipo, status = "exato", "automático"
            motivo = "Chave do item, unidade de fornecimento e grupo de serviços coincidem."
        else:
            tipo, status = "fingerprint", "revisar"
            motivo = (
                "Fingerprint igual na mesma unidade e grupo de serviços, com textos diferentes."
            )
        grupos.append(
            Grupo(identificar_grupo(chave), membros, representante(membros), tipo, status, motivo)
        )
    return grupos
