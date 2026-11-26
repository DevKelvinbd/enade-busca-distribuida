"""Conta o que DEVE estar no índice ao final da ingestão: ids distintos e válidos nos .jsonl.
Uso (na raiz do repositório): .venv/bin/python bench/contar_esperado.py data/processed
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "pipeline"))
from enade.schema import Questao  # noqa: E402

ids, linhas, invalidas = set(), 0, 0
for arq in sorted(Path(sys.argv[1]).rglob("*.jsonl")):
    if arq.name.startswith("_"):
        continue
    for bruta in arq.open(encoding="utf-8"):
        if not bruta.strip():
            continue
        linhas += 1
        try:
            ids.add(Questao.model_validate(json.loads(bruta)).id)
        except Exception:
            invalidas += 1
print(json.dumps({"linhas": linhas, "ids_distintos_validos": len(ids), "invalidas": invalidas}))
