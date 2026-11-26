"""CLI: python -m enade.extracao --dados ../../data [--anos 2021 2023] [--cursos regex]"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .pipeline import extrair_lote


def main() -> None:
    ap = argparse.ArgumentParser(description="Extrai as questões das provas do ENADE já coletadas")
    ap.add_argument("--dados", type=Path, required=True, help="diretório com manifesto.jsonl e raw/")
    ap.add_argument("--anos", type=int, nargs="*")
    ap.add_argument("--cursos", help="expressão regular sobre o nome do curso")
    ap.add_argument("--workers", type=int)
    ap.add_argument("--sem-recortes", action="store_true", help="não grava os PNGs das figuras")
    ap.add_argument("--carimbo", help="valor fixo de extraido_em (ISO 8601), para saída byte a byte reprodutível")
    a = ap.parse_args()
    r = extrair_lote(a.dados, a.anos or None, a.cursos, a.workers, not a.sem_recortes, a.carimbo)
    resumo = {k: v for k, v in r.items() if k not in ("por_pdf",)}
    resumo["pdfs_sem_questoes"] = resumo["pdfs_sem_questoes"][:20]
    print(json.dumps(resumo, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
