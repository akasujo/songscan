"""Procesamiento completo de un lote, sin tocar nunca los escaneos originales."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable

from .agrupar import Resultado, agrupar, ordenar_grupos
from . import tango
from .catalogo import cargar_catalogo
from .clientes import Directorio, completar_clientes
from .config import Config
from .escaneo import Cache, Entrada, analizar_entradas, listar
from .exportar import exportar
from .reportar import escribir_indice, escribir_leeme, escribir_log

MANIFIESTO = ".manifiesto.json"
# Subir cuando cambia cómo se arman las carpetas de salida: las tandas ya procesadas se rehacen solas.
# 2: facturas sin problemas en Día / Cliente (antes "Con documentos" / "Sin documentos").
VERSION_SALIDA = 2


def _leer_json(ruta: Path) -> dict:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _escribir_json(ruta: Path, datos: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ruta)


def _limpiar_salida_anterior(destino: Path, manifiesto: dict) -> None:
    """Borra SOLO los archivos que generó este programa en la corrida anterior."""
    for rel in manifiesto.get("archivos", []):
        ruta = (destino / rel).resolve()
        if destino.resolve() in ruta.parents and ruta.is_file():
            ruta.unlink()
    for sub in sorted(destino.rglob("*"), reverse=True):
        if sub.is_dir() and not any(sub.iterdir()):
            sub.rmdir()


def procesar_lote(entrada: Path, salida: Path, cfg: Config, forzar: bool = False,
                  aviso: Callable[[str], None] = print,
                  progreso: Callable[[int, int], None] | None = None,
                  entradas: list[Entrada] | None = None, nombre: str | None = None,
                  espera_min: float = 0, memo: dict | None = None) -> tuple[Resultado | None, Path]:
    """Procesa un lote.

    Normalmente el lote es la carpeta `entrada` entera. Para los lotes por día, `entradas` trae los
    archivos de ese día (sueltos en `entrada`, la carpeta madre) y `nombre` el nombre del lote.
    """
    entrada, salida = Path(entrada).resolve(), Path(salida).resolve()
    if salida == entrada or entrada in salida.parents:
        raise ValueError("La carpeta de salida no puede estar dentro de la de entrada.")
    lote = nombre or entrada.name
    destino = salida / lote
    t0 = time.time()

    if entradas is None:
        entradas = listar(entrada, espera_min=espera_min, memo=memo, aviso=aviso)
    if not entradas:
        aviso(f"No hay PDF en {entrada}")
        return None, destino

    # Registro global de archivos ya procesados (por hash), para no duplicar entre lotes.
    ruta_registro = salida / ".registro.json"
    registro = _leer_json(ruta_registro)
    duplicados = [e for e in entradas if registro.get(e.hash, lote) != lote]
    for e in duplicados:
        aviso(f"  Se omite {e.rel}: el mismo archivo ya se procesó en el lote \"{registro[e.hash]}\".")
    entradas = [e for e in entradas if e not in duplicados]
    if not entradas:
        aviso("No quedan archivos nuevos para procesar en este lote.")
        return None, destino

    hashes = sorted(e.hash for e in entradas)
    manifiesto = _leer_json(destino / MANIFIESTO)
    facturas_tango, firma_tango = tango.cargar(salida)  # solo lectura del Excel exportado de Tango
    if (not forzar and manifiesto.get("hashes") == hashes and manifiesto.get("version_salida") == VERSION_SALIDA
            and manifiesto.get("tango", "") == firma_tango):
        aviso(f"El lote \"{lote}\" ya está procesado y no cambió: no se hace nada (usar --forzar para rehacerlo).")
        return None, destino

    cache = Cache(salida / ".cache_analisis.json")
    paginas = analizar_entradas(entradas, cfg, cache, aviso, progreso)
    tipos = cargar_catalogo(cfg.catalogo)
    res = agrupar(paginas, tipos, cfg.pistas_carpeta, cfg.tolerar_digito_faltante)
    if firma_tango:
        aviso(f"Cuenta corriente de Tango: {firma_tango.split('|')[0]} ({len(facturas_tango)} facturas)")
    completar_clientes(res, cfg, Directorio(salida), facturas_tango)
    _cruzar_con_tango(res)
    ordenar_grupos(res)  # el nombre del cliente o la fecha pudieron completarse recién

    if manifiesto:
        _limpiar_salida_anterior(destino, manifiesto)
    destino.mkdir(parents=True, exist_ok=True)
    rutas = exportar(res, entrada, destino)
    creados = list(rutas["grupos"].values()) + list(set(rutas["documentos"].values()))
    creados.append(escribir_indice(res, rutas, destino))
    leeme = escribir_leeme(res, rutas, destino, lote)
    if leeme:
        creados.append(leeme)
    resumen = resumir(res)
    extra = [f"Entrada: {entrada}" + ("" if lote == entrada.name else f" (archivos sueltos del lote {lote})"), f"Archivos: {len(entradas)} ({len(paginas)} páginas)",
             *(f"Omitido (ya procesado en otro lote): {e.rel}" for e in duplicados),
             *resumen, f"Tiempo: {time.time() - t0:.0f} s"]
    creados.append(escribir_log(paginas, res, rutas, destino, extra))

    _escribir_json(destino / MANIFIESTO, {
        "lote": lote, "entrada": str(entrada), "hashes": hashes, "version_salida": VERSION_SALIDA,
        "tango": firma_tango, "archivos_entrada": [e.rel for e in entradas],
        "archivos": sorted(str(p.relative_to(destino)) for p in creados),
    })
    for e in entradas:
        registro[e.hash] = lote
    _escribir_json(ruta_registro, registro)
    for linea in resumen:
        aviso(linea)
    aviso(f"Listo en {time.time() - t0:.0f} s. Resultado en: {destino}")
    return res, destino


def _cruzar_con_tango(res: Resultado) -> None:
    """Completa lo que no se pudo leer (fecha, importe) y avisa si el importe no coincide.
    Nunca manda a Otros por esto: es una observación."""
    for g in res.grupos:
        t = g.tango
        if t is None:
            continue
        f = g.factura
        for p in g.copias:
            if not p.fecha and t.fecha:
                p.fecha = t.fecha
            if p.importe is None and t.importe is not None:
                p.importe = abs(t.importe)
        if t.importe is not None and f.importe is not None and abs(abs(t.importe) - f.importe) > 0.5:
            g.observaciones.append(f"En Tango figura con un importe de {tango.importe_texto(abs(t.importe))}, "
                                   f"distinto del de la factura ({tango.importe_texto(f.importe)}).")


def resumir(res: Resultado) -> list[str]:
    con = sum(1 for g in res.grupos if not g.tiene_problemas and g.documentos)
    sin = sum(1 for g in res.grupos if not g.tiene_problemas and not g.documentos)
    otros = sum(1 for g in res.grupos if g.tiene_problemas)
    return [
        f"Facturas: {len(res.grupos)} (con documentos: {con}, sin documentos: {sin}, con problemas: {otros})",
        f"Documentos sin asociar: {len(res.sin_asignar)}. Otros (listados, etc.): {len(res.otros)}",
    ]
