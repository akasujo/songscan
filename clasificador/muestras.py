"""Biblioteca de muestras: escaneos reales con su resultado correcto, para comprobar que un cambio
(un documento nuevo en el catálogo, una mejora del programa) no rompe lo que ya andaba.

- `guardar_muestra`: copia una carpeta de escaneos a tests/muestras/<nombre>/, la procesa y, si quien la
  revisa confirma que el resultado es el correcto, lo guarda como esperado en
  tests/aceptacion/<nombre>_esperado.csv y lo anota en tests/aceptacion/muestras.yaml.
- `probar_muestras`: vuelve a procesar todas y cuenta, en castellano, qué cambió.

Los escaneos de muestra NO van al repositorio (.gitignore): quedan solo en la PC. El CSV esperado
sí (solo tiene nombres de archivo, tipos y números de factura).
"""
from __future__ import annotations

import csv
import os
import shutil
from pathlib import Path, PurePosixPath
from typing import Callable

import yaml

from .agrupar import Resultado
from .config import RAIZ, Config

ESPERADOS = RAIZ / "tests" / "aceptacion"
INDICE = ESPERADOS / "muestras.yaml"
COLUMNAS = ["archivo", "tipo", "copia", "factura", "nota"]


def carpeta_muestras() -> Path:
    return Path(os.environ.get("SONGSCAN_MUESTRAS") or RAIZ / "tests" / "muestras")


def leer_indice() -> dict[str, dict]:
    if not INDICE.exists():
        return {}
    return yaml.safe_load(INDICE.read_text(encoding="utf-8")) or {}


def _escribir_indice(indice: dict) -> None:
    cabecera = ("# Muestras de escaneos reales con su resultado esperado (las agrega guardar_muestra.bat).\n"
                "# Los escaneos están en tests/muestras/<carpeta>/ (solo en la PC, no en el repositorio).\n")
    INDICE.write_text(cabecera + yaml.safe_dump(indice, allow_unicode=True, sort_keys=True), encoding="utf-8")


def clave_hoja(p) -> str:
    """Nombre del archivo y, desde la segunda hoja, «#n»: «lote.pdf», «lote.pdf#2», «lote.pdf#3»…
    Así un PDF con muchas facturas se controla hoja por hoja y las muestras de una hoja por archivo
    siguen igual que antes."""
    nombre = PurePosixPath(p.archivo).name
    return nombre if p.pagina == 0 else f"{nombre}#{p.pagina + 1}"


def por_archivo(res: Resultado) -> dict[str, tuple[str, str, str]]:
    """hoja -> (tipo, número de la operación, copia). Es la "foto" que se compara."""
    out = {}
    for g in res.grupos:
        for p in g.copias:
            out[clave_hoja(p)] = ("nota_credito" if p.es_nota else "factura", g.numero, p.copia or "")
        for d in g.documentos:
            for p in d.paginas:
                out[clave_hoja(p)] = ("nota_credito" if p.es_nota else p.tipo, g.numero, "")
    for d in res.otros + res.sin_asignar:
        for p in d.paginas:
            out.setdefault(clave_hoja(p), (p.tipo, "", ""))
    return out


def filas_esperadas(res: Resultado) -> list[dict]:
    problemas = {g.numero for g in res.grupos if g.tiene_problemas}
    filas = []
    for archivo, (tipo, factura, copia) in sorted(por_archivo(res).items()):
        filas.append({"archivo": archivo, "tipo": tipo, "copia": copia, "factura": factura,
                      "nota": ("PROBLEMA" if factura in problemas else "OK") if factura else ""})
    return filas


def leer_esperado(nombre_csv: str) -> list[dict]:
    with open(ESPERADOS / nombre_csv, encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter=";"))


def comparar(esperado: list[dict], res: Resultado) -> list[str]:
    """Diferencias entre lo esperado y lo obtenido, explicadas en castellano."""
    obtenido = por_archivo(res)
    out = []
    for fila in esperado:
        tipo, factura, copia = obtenido.get(fila["archivo"], ("(no apareció)", "", ""))
        if tipo != fila["tipo"] or factura != fila["factura"]:
            antes = f"{fila['tipo']} de {fila['factura']}" if fila["factura"] else fila["tipo"]
            ahora = f"{tipo} de {factura}" if factura else tipo
            out.append(f"{fila['archivo']}: tenía que ser {antes}, y salió {ahora}")
        elif fila["copia"] and copia != fila["copia"]:
            out.append(f"{fila['archivo']}: tenía que ser la copia {fila['copia']}, y salió {copia or 'sin indicar'}")
    marcadas = {f["factura"] for f in esperado if f.get("nota") == "PROBLEMA"}
    if any(f.get("nota") in ("OK", "PROBLEMA") for f in esperado):  # las muestras viejas no lo anotan
        problemas = {g.numero for g in res.grupos if g.tiene_problemas}
        for n in sorted(problemas - marcadas):
            out.append(f"{n}: ahora va a Otros (antes no tenía problemas)")
        for n in sorted(marcadas - problemas):
            out.append(f"{n}: antes iba a Otros y ahora no")
    return out


def _procesar(carpeta: Path, cfg: Config, salida: Path) -> Resultado | None:
    from .procesar import procesar_lote
    res, _ = procesar_lote(carpeta, salida, cfg, forzar=True, aviso=lambda *_: None)
    return res


def _trabajo(cfg: Config) -> Path:
    """Carpeta de trabajo con la caché de las muestras: probar dos veces no repite la lectura."""
    from .asistente import carpeta_trabajo
    return carpeta_trabajo(cfg).parent / "Muestras"


def guardar_muestra(carpeta: Path, nombre: str, cfg: Config, interactivo: bool = True,
                    aviso: Callable[[str], None] = print,
                    confirmar: Callable[[str, bool], bool] | None = None) -> bool:
    """`confirmar(pregunta, defecto)` reemplaza la pregunta por consola (la ventana muestra un Sí/No)."""
    from .asistente import _si as _si_consola, slug
    from .procesar import resumir

    def _si(pregunta: str, interactivo: bool, defecto: bool) -> bool:
        return confirmar(pregunta, defecto) if confirmar else _si_consola(pregunta, interactivo, defecto)
    carpeta = Path(carpeta)
    pdfs = [p for p in carpeta.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"]
    if not pdfs:
        aviso(f"No hay PDF en {carpeta}")
        return False
    nombre = slug(nombre or carpeta.name)
    destino = carpeta_muestras() / nombre
    indice = leer_indice()
    if nombre in indice or destino.exists():
        if not _si(f"Ya hay una muestra llamada «{nombre}». ¿Reemplazarla?", interactivo, defecto=False):
            return False
        shutil.rmtree(destino, ignore_errors=True)
    aviso(f"Copiando {len(pdfs)} PDF a {destino} (los originales no se tocan)…")
    for p in pdfs:
        q = destino / p.relative_to(carpeta)
        q.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, q)
    aviso("Procesando la muestra (puede tardar unos minutos)…")
    salida = _trabajo(cfg)
    res = _procesar(destino, cfg, salida)
    if res is None:
        aviso("No se pudo procesar la muestra.")
        return False
    for linea in resumir(res):
        aviso("  " + linea)
    aviso(f"  El resultado para revisar está en {salida / nombre}")
    aviso("  (abrí los PDF y el LEEME de Otros: lo que salga ahora queda como «lo correcto»).")
    if not _si("¿El resultado es el correcto y se guarda como esperado?", interactivo, defecto=True):
        aviso("No se guardó. Los escaneos copiados quedaron en tests/muestras por si se quiere reintentar.")
        return False
    ESPERADOS.mkdir(parents=True, exist_ok=True)
    nombre_csv = f"{nombre}_esperado.csv"
    with open(ESPERADOS / nombre_csv, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, COLUMNAS, delimiter=";")
        w.writeheader()
        w.writerows(filas_esperadas(res))
    indice[nombre] = {"carpeta": nombre, "esperado": nombre_csv}
    _escribir_indice(indice)
    aviso(f"Guardada la muestra «{nombre}». Desde ahora probar_muestras.bat la controla.")
    return True


def probar_muestras(cfg: Config, aviso: Callable[[str], None] = print, salida: Path | None = None) -> bool:
    """Procesa todas las muestras y compara. Devuelve True si todas dan lo esperado."""
    indice = leer_indice()
    if not indice:
        aviso("Todavía no hay muestras guardadas (usar guardar_muestra.bat).")
        return True
    salida = salida or _trabajo(cfg)
    bien = True
    faltan = []
    for nombre, datos in sorted(indice.items()):
        carpeta = carpeta_muestras() / datos["carpeta"]
        if not carpeta.exists():
            faltan.append(nombre)
            continue
        aviso(f"== {nombre}…")
        res = _procesar(carpeta, cfg, salida)
        diferencias = comparar(leer_esperado(datos["esperado"]), res) if res else ["no se pudo procesar"]
        if diferencias:
            bien = False
            aviso(f"   ✘ {len(diferencias)} diferencia(s):")
            for d in diferencias:
                aviso(f"     - {d}")
        else:
            aviso("   ✔ igual que lo esperado")
    if faltan:
        aviso(f"Sin los escaneos en esta PC (se saltean): {', '.join(faltan)}")
    aviso("Todas las muestras dan lo esperado." if bien else
          "Hay diferencias: si el cambio era para mejorar esos casos, volver a guardar la muestra; "
          "si no, algo se rompió.")
    return bien

