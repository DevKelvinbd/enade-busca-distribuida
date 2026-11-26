"""CLI: python -m enade.coleta --dados ../../data [--anos 2021 2023] [--cursos regex]"""
from __future__ import annotations

import argparse
import json
import logging
from dataclasses import asdict
from pathlib import Path

from .coletor import coletar


def main() -> None:
    ap = argparse.ArgumentParser(description="Coleta provas, gabaritos e diretrizes do ENADE no portal do INEP")
    ap.add_argument("--dados", type=Path, required=True, help="diretório de dados (manifesto.jsonl e raw/)")
    ap.add_argument("--anos", type=int, nargs="*", help="edições a coletar (padrão: todas)")
    ap.add_argument("--cursos", help="expressão regular sobre o nome do curso")
    ap.add_argument("--so-manifesto", action="store_true", help="só lista, não baixa")
    ap.add_argument("--sem-diretrizes", action="store_true")
    ap.add_argument(
        "--variantes-acessiveis",
        action="store_true",
        help="baixa também as versões ampliada/superampliada/ledor (mesmo conteúdo da prova regular)",
    )
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    r = coletar(
        a.dados,
        anos=a.anos or None,
        cursos=a.cursos,
        so_manifesto=a.so_manifesto,
        diretrizes=not a.sem_diretrizes,
        variantes_acessiveis=a.variantes_acessiveis,
        workers=a.workers,
    )
    print(json.dumps(asdict(r), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
