import json
import re

from organizador_insumos.assistente_ia import gerar_assistente


def test_assistente_embute_apenas_campos_do_prompt(tmp_path):
    arquivo = tmp_path / "abrir_assistente_ia.html"
    gerar_assistente(
        arquivo,
        [
            (
                "BOMBA",
                "CENTRÍFUGA",
                "BOMBA CENTRÍFUGA",
                "UN",
                5,
                "EQ",
                "codigo_privado",
                "aprovado",
                2,
                1,
                "descricao_privada",
                "Planilha: 2–3",
                "identificador_privado",
            ),
            ("CABO", "", "CABO </script>", "M", 10, "LI", "codigo_privado"),
        ],
    )
    html = arquivo.read_text(encoding="utf-8")
    trecho = re.search(r'<script id="dados" type="application/json">(.*?)</script>', html)[1]
    assert json.loads(trecho)["linhas"] == [
        ["BOMBA CENTRÍFUGA", "UN", 5, "EQ"],
        ["CABO </script>", "M", 10, "LI"],
    ]
    assert "</script>" not in trecho
    assert "codigo_privado" not in html
    assert "descricao_privada" not in html
