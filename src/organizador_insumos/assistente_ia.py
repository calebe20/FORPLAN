import hashlib
import json
from importlib.resources import files
from pathlib import Path

NOME_ASSISTENTE = "abrir_assistente_ia.html"


def gerar_assistente(arquivo: Path, descricoes: list[tuple]) -> None:
    linhas = []
    for _, _, descricao, unidade, familia, servico, *_ in descricoes:
        linhas.append([" ".join(descricao.split()), unidade or "", familia, servico or ""])
    serializado = json.dumps(linhas, ensure_ascii=False, separators=(",", ":"))
    dados = {
        "catalogo": hashlib.sha256(serializado.encode()).hexdigest(),
        "linhas": linhas,
    }
    dados_html = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    recursos = files("organizador_insumos")
    template = recursos.joinpath("assistente_ia.html").read_text(encoding="utf-8")
    script = recursos.joinpath("xlsx_assistente.js").read_text(encoding="utf-8")
    pagina = template.replace("__SCRIPT_XLSX__", script, 1)
    arquivo.write_text(pagina.replace("__DADOS_CATALOGO__", dados_html, 1), encoding="utf-8")
