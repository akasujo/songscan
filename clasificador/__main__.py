"""Uso:

    python -m clasificador procesar                          (usa las carpetas de config.yaml)
        Los PDF sueltos en la carpeta madre se procesan en un lote por día ("Escaneo 2026-12-11");
        cada subcarpeta de la carpeta madre es un lote aparte.
    python -m clasificador procesar --entrada "D:/Escaneos/Reclamo cencosud DIC 26" --salida D:/Salida
    python -m clasificador procesar --madre D:/Escaneos --salida D:/Salida   (cada subcarpeta es un lote)
    python -m clasificador verificar                         (controla que todo esté instalado)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import cargar_config
from .escaneo import listar
from .lotes import Candado, YaEnProceso, lotes_por_dia
from .procesar import _escribir_json, _leer_json, procesar_lote


def verificar(cfg) -> int:
    """Revisa Tesseract, el idioma español y los lectores de QR. Devuelve 0 si está todo bien."""
    import pytesseract

    from . import ocr, qr
    ok = True
    ocr.configurar(cfg.tesseract_cmd)
    try:
        v = pytesseract.get_tesseract_version()
        idiomas = pytesseract.get_languages()
        print(f"[OK] Tesseract {v}")
        if cfg.idioma_ocr in idiomas:
            print(f"[OK] Idioma '{cfg.idioma_ocr}' instalado")
        else:
            ok = False
            print(f"[FALTA] Idioma '{cfg.idioma_ocr}' (hay: {', '.join(idiomas)}). "
                  "Reinstalar Tesseract marcando 'Spanish' en 'Additional language data'.")
    except Exception as e:
        ok = False
        print(f"[FALTA] Tesseract no encontrado ({e}). Instalarlo o poner la ruta en config.yaml (tesseract_cmd).")
    lectores = [n for n, m in (("zxing-cpp", qr.zxingcpp), ("pyzbar", qr.pyzbar)) if m is not None]
    if lectores:
        print(f"[OK] Lectores de QR: {', '.join(lectores)} (+ OpenCV)")
    else:
        print("[AVISO] Solo está OpenCV para leer QR: instalar zxing-cpp con  pip install zxing-cpp")
    for nombre, carpeta in (("carpeta_madre", cfg.carpeta_madre), ("carpeta_salida", cfg.carpeta_salida)):
        if carpeta is None:
            print(f"[AVISO] {nombre} no está configurada en config.yaml")
        elif not carpeta.exists():
            print(f"[AVISO] {nombre} = {carpeta} todavía no existe")
        else:
            print(f"[OK] {nombre} = {carpeta}")
    print("Todo listo." if ok else "Hay que corregir lo marcado como FALTA.")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="clasificador", description="Clasificador de comprobantes escaneados")
    ap.add_argument("--config", type=Path, default=None, help="config.yaml (por defecto, el del programa)")
    sub = ap.add_subparsers(dest="comando", required=True)
    pr = sub.add_parser("procesar", help="Procesa un lote o todos los lotes de la carpeta madre")
    g = pr.add_mutually_exclusive_group()
    g.add_argument("--entrada", type=Path, help="Carpeta de un lote")
    g.add_argument("--madre", type=Path, help="Carpeta madre: un lote por día con los PDF sueltos y uno por subcarpeta")
    pr.add_argument("--salida", type=Path, help="Carpeta de salida (por defecto, carpeta_salida de config.yaml)")
    pr.add_argument("--forzar", action="store_true", help="Rehacer aunque el lote no haya cambiado")
    sub.add_parser("verificar", help="Controla que Tesseract y los lectores de QR estén instalados")
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # consola de Windows
    cfg = cargar_config(args.config)
    if args.comando == "verificar":
        return verificar(cfg)

    salida = args.salida or cfg.carpeta_salida
    madre = args.madre or (None if args.entrada else cfg.carpeta_madre)
    if salida is None or (madre is None and args.entrada is None):
        ap.error("Indicar --entrada o --madre y --salida, o configurar carpeta_madre y carpeta_salida en config.yaml")
    if madre is not None and not madre.is_dir():
        print(f"No existe la carpeta madre: {madre}", file=sys.stderr)
        return 1
    if args.entrada is not None and not args.entrada.is_dir():
        print(f"No existe la carpeta de entrada: {args.entrada}", file=sys.stderr)
        return 1
    try:
        with Candado(salida):
            return _procesar(args, cfg, madre, salida)
    except YaEnProceso as e:
        print(f"AVISO: {e}")
        return 0


def _procesar(args, cfg, madre: Path | None, salida: Path) -> int:
    """Procesa todos los lotes: un lote por día con los PDF sueltos de la carpeta madre y un lote por
    subcarpeta. Un lote con problemas no frena a los demás."""
    ruta_memo = salida / ".archivos.json"
    memo = _leer_json(ruta_memo)
    espera = cfg.minutos_espera
    trabajos: list[tuple[str, dict]] = []
    if args.entrada:
        trabajos.append((args.entrada.name, {"entrada": args.entrada}))
    else:
        sueltos = listar(madre, recursivo=False, espera_min=espera, memo=memo)
        for nombre, entradas in lotes_por_dia(sueltos).items():
            trabajos.append((nombre, {"entrada": madre, "entradas": entradas, "nombre": nombre}))
        for sub in sorted(p for p in madre.iterdir() if p.is_dir() and not p.name.startswith(".")):
            trabajos.append((sub.name, {"entrada": sub}))
    if not trabajos:
        print(f"No hay escaneos para procesar en {madre}")
    errores = 0
    for nombre, kw in trabajos:
        print(f"== Lote: {nombre}")
        try:
            procesar_lote(salida=salida, cfg=cfg, forzar=args.forzar, espera_min=espera, memo=memo, **kw)
        except Exception as e:
            errores += 1
            print(f"ERROR en el lote {nombre}: {e}", file=sys.stderr)
    # olvidar los archivos que ya no existen, para que el memo no crezca para siempre
    memo = {k: v for k, v in memo.items() if Path(k).exists()}
    _escribir_json(ruta_memo, memo)
    return 1 if errores else 0

if __name__ == "__main__":
    sys.exit(main())
