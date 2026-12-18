"""Uso:

    python -m clasificador procesar                          (usa las carpetas de config.yaml)
        Los PDF sueltos en la carpeta madre se procesan en un lote por día ("Escaneo 2026-12-11");
        cada subcarpeta de la carpeta madre es un lote aparte.
    python -m clasificador procesar --entrada "D:/Escaneos/Reclamo cencosud DIC 26" --salida D:/Salida
    python -m clasificador procesar --madre D:/Escaneos --salida D:/Salida   (cada subcarpeta es un lote)
    python -m clasificador --empresa cals procesar --madre D:/Escaneos_CALS --salida D:/Escaneos_Salida_CALS
        (la otra empresa: su CUIT y punto de venta 7; las carpetas también se pueden poner en config.yaml)
    python -m clasificador verificar                         (controla que todo esté instalado)
    python -m clasificador nuevo-documento <carpeta>         (asistente para sumar un documento de un cliente)
    python -m clasificador guardar-muestra <carpeta>         (guarda escaneos reales con su resultado correcto)
    python -m clasificador probar-muestras                   (controla que las muestras sigan dando lo mismo)
    python -m clasificador resumen-mensual [--salida D:/Salida]  (Excel por mes y cliente; también se arma
        solo después de procesar)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .config import cargar_config
from .escaneo import listar
from .lotes import Candado, YaEnProceso, lotes_por_dia
from .procesar import MANIFIESTO, _escribir_json, _leer_json, hay_que_rehacer, procesar_lote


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
    ap = argparse.ArgumentParser(prog="clasificador", description="songscan: clasificador de comprobantes escaneados")
    ap.add_argument("--config", type=Path, default=None, help="config.yaml (por defecto, el del programa)")
    ap.add_argument("--empresa", default="song", help="song (por defecto) o cals: CUIT, puntos de venta y carpetas")
    sub = ap.add_subparsers(dest="comando", required=True)
    pr = sub.add_parser("procesar", help="Procesa un lote o todos los lotes de la carpeta madre")
    g = pr.add_mutually_exclusive_group()
    g.add_argument("--entrada", type=Path, help="Carpeta de un lote")
    g.add_argument("--madre", type=Path, help="Carpeta madre: un lote por día con los PDF sueltos y uno por subcarpeta")
    pr.add_argument("--salida", type=Path, help="Carpeta de salida (por defecto, carpeta_salida de config.yaml)")
    pr.add_argument("--forzar", action="store_true", help="Rehacer aunque el lote no haya cambiado")
    sub.add_parser("verificar", help="Controla que Tesseract y los lectores de QR estén instalados")
    nd = sub.add_parser("nuevo-documento", help="Asistente para sumar un documento de un cliente a partir de ejemplos")
    nd.add_argument("carpeta", type=Path, help="Carpeta con facturas escaneadas, cada una seguida de su documento")
    nd.add_argument("--cliente", default="")
    nd.add_argument("--documento", default="", help="Nombre del documento, p. ej. \"Remito conformado\"")
    nd.add_argument("--sin-preguntas", action="store_true", help="No preguntar nada (guarda si la prueba sale bien)")
    gm = sub.add_parser("guardar-muestra", help="Guarda una carpeta de escaneos como muestra, con su resultado correcto")
    gm.add_argument("carpeta", type=Path)
    gm.add_argument("--nombre", default="", help="Nombre de la muestra (por defecto, el de la carpeta)")
    gm.add_argument("--sin-preguntas", action="store_true")
    sub.add_parser("probar-muestras", help="Vuelve a procesar todas las muestras y muestra qué cambió")
    rm = sub.add_parser("resumen-mensual", help="Arma el Excel con el resumen por mes y cliente")
    rm.add_argument("--salida", type=Path, help="Carpeta de salida (por defecto, la de config.yaml)")
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # consola de Windows
    cfg = cargar_config(args.config, args.empresa)
    if args.comando == "verificar":
        return verificar(cfg)
    if args.comando == "nuevo-documento":
        from .asistente import asistente
        r = asistente(args.carpeta, cfg, args.cliente, args.documento,
                      interactivo=not args.sin_preguntas and sys.stdin.isatty())
        return 0 if r else 1
    if args.comando == "guardar-muestra":
        from .muestras import guardar_muestra
        return 0 if guardar_muestra(args.carpeta, args.nombre, cfg,
                                    interactivo=not args.sin_preguntas and sys.stdin.isatty()) else 1
    if args.comando == "probar-muestras":
        from .muestras import probar_muestras
        return 0 if probar_muestras(cfg) else 1

    if args.comando == "resumen-mensual":
        return _resumen(args.salida or cfg.carpeta_salida)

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


def _resumen(salida: Path | None) -> int:
    from .resumen import escribir
    if salida is None:
        print("Falta la carpeta de salida (--salida o carpeta_salida en config.yaml)", file=sys.stderr)
        return 1
    try:
        ruta = escribir(salida)
    except Exception as e:  # el resumen nunca frena el procesamiento
        print(f"AVISO: no se pudo armar el resumen mensual: {e}", file=sys.stderr)
        return 1
    if ruta:
        print(f"Resumen mensual por cliente: {ruta}")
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
    # Una NC que quedó en «NC sin factura» porque su factura se escaneó en una tanda que se procesó
    # después en esta misma corrida: se rehace su tanda (procesar_lote no hace nada si no hace falta).
    for nombre, kw in trabajos:
        man = _leer_json(salida / nombre / MANIFIESTO)
        if man and hay_que_rehacer(man, salida, nombre):
            print(f"== Lote: {nombre} (cambió algo en otra tanda que la afecta)")
            try:
                procesar_lote(salida=salida, cfg=cfg, espera_min=espera, memo=memo, **kw)
            except Exception as e:
                errores += 1
                print(f"ERROR en el lote {nombre}: {e}", file=sys.stderr)
    _resumen(salida)
    # olvidar los archivos que ya no existen, para que el memo no crezca para siempre
    memo = {k: v for k, v in memo.items() if Path(k).exists()}
    _escribir_json(ruta_memo, memo)
    return 1 if errores else 0

if __name__ == "__main__":
    sys.exit(main())
