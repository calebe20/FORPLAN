from pathlib import Path

import pytest

from organizador_insumos.configuracao import carregar_configuracao
from organizador_insumos.normalizacao import Normalizador

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture
def normalizador():
    return Normalizador(carregar_configuracao(RAIZ / "config/regras.toml").regras)
