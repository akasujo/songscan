"""Uso:

    python -m clasificador procesar --entrada "Escaneos/Reclamo cencosud DIC 26" --salida Salida
    python -m clasificador procesar --madre Escaneos --salida Salida     (cada subcarpeta es un lote)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import cargar_config
from .procesar import procesar_lote


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="clasificador", description="Clasificador de comprobantes escaneados")
    sub = ap.add_subparsers(dest="comando", required=True)
    pr = sub.add_parser("procesar", help="Procesa un lote (o todos los lotes de la carpeta madre)")
    g = pr.add_mutually_exclusive_group(required=True)
    g.add_argument("--entrada", type=Path, help="Carpeta de un lote")
    g.add_argument("--madre", type=Path, help="Carpeta madre: cada subcarpeta es un lote")
    pr.add_argument("--salida", type=Path, required=True)
    pr.add_argument("--config", type=Path, default=None, help="config.yaml (por defecto, el del programa)")
    pr.add_argument("--forzar", action="store_true", help="Rehacer aunque el lote no haya cambiado")
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # consola de Windows
    cfg = cargar_config(args.config)
    lotes = [args.entrada] if args.entrada else sorted(p for p in args.madre.iterdir() if p.is_dir())
    errores = 0
    for lote in lotes:
        print(f"== Lote: {lote.name}")
        try:
            procesar_lote(lote, args.salida, cfg, forzar=args.forzar)
        except Exception as e:  # un lote con problemas no frena a los demás
            errores += 1
            print(f"ERROR en el lote {lote.name}: {e}", file=sys.stderr)
    return 1 if errores else 0


if __name__ == "__main__":
    sys.exit(main())
