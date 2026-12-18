"""Lectura de la carpeta de entrada, hashes y análisis en paralelo con caché."""
from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pymupdf

from .analizar import analizar_pagina
from .catalogo import firma_de_tipo
from .config import Config
from .modelos import Pagina

VERSION_ANALISIS = 7  # subir cuando cambie el análisis, para invalidar la caché
# 4: CUIT del cliente leído del texto cuando el QR no se puede leer.


@dataclass
class Entrada:
    ruta: Path
    rel: str
    carpeta: str
    hash: str
    paginas: int


def sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def listar(carpeta: Path, recursivo: bool = True, espera_min: float = 0,
           memo: dict | None = None, aviso: Callable[[str], None] = print) -> list[Entrada]:
    """PDF de la carpeta (y subcarpetas, si `recursivo`) en orden de escaneo.

    El escáner nombra los archivos con fecha, hora y secuencia
    (20261211163902806_0001.pdf), así que ordenar por nombre de archivo, sin
    importar la subcarpeta, reproduce el orden de escaneo.

    - `espera_min`: los archivos guardados hace menos de esos minutos se dejan para la próxima
      corrida (el escáner puede estar escribiéndolos).
    - `memo`: hash y cantidad de páginas ya calculados, por ruta, tamaño y fecha de modificación,
      para no releer cada noche todos los escaneos acumulados. Se actualiza en el lugar.
    - Un PDF que no se puede abrir (dañado o a medio guardar) se avisa y se saltea.
    """
    carpeta = Path(carpeta)
    candidatos = carpeta.rglob("*") if recursivo else carpeta.iterdir()
    archivos = [p for p in candidatos if p.is_file() and p.suffix.lower() == ".pdf"]
    archivos.sort(key=lambda p: (p.name.lower(), str(p).lower()))
    limite = time.time() - espera_min * 60
    out = []
    for p in archivos:
        st = p.stat()
        rel = p.relative_to(carpeta).as_posix()
        if espera_min and st.st_mtime > limite:
            aviso(f"  Queda para la próxima corrida: {rel} (se guardó hace menos de {espera_min:g} min).")
            continue
        clave, firma = str(p.resolve()), [st.st_size, st.st_mtime_ns]
        previo = memo.get(clave) if memo is not None else None
        if previo and previo[:2] == firma:
            hash_, n = previo[2], previo[3]
        else:
            try:
                with pymupdf.open(p) as d:
                    n = d.page_count
            except Exception:
                aviso(f"  Se omite {rel}: no se puede abrir (archivo dañado o a medio guardar).")
                continue
            if n == 0:
                aviso(f"  Se omite {rel}: el PDF no tiene páginas.")
                continue
            hash_ = sha256(p)
            if memo is not None:
                memo[clave] = firma + [hash_, n]
        sub = p.parent.relative_to(carpeta).as_posix()
        out.append(Entrada(p, rel, "" if sub == "." else sub, hash_, n))
    return out


class Cache:
    """Resultados del análisis por hash de archivo: correr dos veces no repite el OCR."""

    def __init__(self, ruta: Path, firmas: dict[str, str] | None = None):
        """`firmas`: huellas del catálogo (catalogo.firmas_catalogo). Con ellas, una página se vuelve a
        analizar si cambió el YAML de su tipo, o cualquier YAML si había quedado como desconocida."""
        self.ruta = ruta
        self.firmas = firmas
        self.datos: dict = {}
        if ruta.exists():
            try:
                d = json.loads(ruta.read_text(encoding="utf-8"))
                if d.get("version") == VERSION_ANALISIS:
                    self.datos = d.get("paginas", {})
            except (ValueError, OSError):
                self.datos = {}

    def obtener(self, hash_: str, pagina: int) -> dict | None:
        d = self.datos.get(f"{hash_}#{pagina}")
        if d is None or self.firmas is None:
            return d
        return d if d.get("_firma") == firma_de_tipo(d.get("tipo", ""), self.firmas) else None

    def guardar(self, p: Pagina) -> None:
        d = p.a_dict()
        if self.firmas is not None:
            d["_firma"] = firma_de_tipo(p.tipo, self.firmas)
        self.datos[f"{p.hash}#{p.pagina}"] = d

    def escribir(self) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": VERSION_ANALISIS, "paginas": self.datos}, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(self.ruta)


class Detenido(Exception):
    """El usuario pidió detener el procesamiento. Lo ya leído queda en la caché."""


def _revisar(detener: Callable[[], bool] | None) -> None:
    if detener and detener():
        raise Detenido("Procesamiento detenido por el usuario.")


def _hoja_fallida(args, motivo: str) -> Pagina:
    """Hoja que no se pudo analizar: queda como desconocida (va a Otros con el motivo) y no se guarda
    en la caché, así la próxima corrida la vuelve a intentar."""
    ruta, pagina, rel, hash_, carpeta, _cfg = args
    p = Pagina(archivo=rel, pagina=pagina, hash=hash_, carpeta=carpeta)
    p.avisos.append(f"No se pudo leer esta hoja ({motivo}). Volver a escanearla o probar con «Rehacer».")
    p.fallida = True  # no es un campo: no va a la caché
    return p


def _trabajo(args):
    ruta, pagina, rel, hash_, carpeta, cfg = args
    try:
        return analizar_pagina(Path(ruta), pagina, rel, hash_, carpeta, cfg)
    except Exception as e:  # una hoja rara no tiene que frenar toda la tanda
        return _hoja_fallida(args, f"{type(e).__name__}: {e}"[:200])


def _clave(t) -> tuple[str, int]:
    return t[2], t[1]


def _de_a_una(pendientes: list, guardar: Callable, aviso: Callable[[str], None],
              detener: Callable[[], bool] | None = None) -> None:
    """Analiza las hojas de a una, cada una en un proceso aparte del programa: si el lector se cae con
    una hoja, esa hoja va a Otros y se sigue con la próxima. Si se cae con todas (el problema no es la
    hoja sino la PC), se sigue dentro del mismo programa, sin procesos aparte."""
    seguidas = 0
    ex = None
    try:
        for i, t in enumerate(pendientes):
            _revisar(detener)
            if seguidas >= 3:
                aviso("Los procesos aparte no andan en esta PC: se sigue sin ellos (más lento).")
                for t2 in pendientes[i:]:
                    _revisar(detener)
                    guardar(_trabajo(t2))
                return
            if ex is None:
                ex = ProcessPoolExecutor(1, mp_context=mp.get_context("spawn"))
            try:
                guardar(ex.submit(_trabajo, t).result())
                seguidas = 0
            except BrokenProcessPool:
                aviso(f"El lector se cerró de golpe con {t[2]}, hoja {t[1] + 1}: va a Otros.")
                guardar(_hoja_fallida(t, "el lector se cerró de golpe"))
                ex.shutdown(wait=False, cancel_futures=True)
                ex = None
                seguidas += 1
    except Detenido:
        if ex is not None:
            ex.shutdown(wait=False, cancel_futures=True)
            ex = None
        raise
    finally:
        if ex is not None:
            ex.shutdown(wait=True)


def analizar_entradas(entradas: list[Entrada], cfg: Config, cache: Cache | None = None,
                      aviso: Callable[[str], None] = print,
                      progreso: Callable[[int, int], None] | None = None,
                      detener: Callable[[], bool] | None = None,
                      al_leer: Callable[[Pagina], None] | None = None) -> list[Pagina]:
    """`progreso(hechas, total)` se llama después de cada página analizada (para la ventana).
    Si `detener()` da verdadero, se corta entre hoja y hoja con `Detenido` (lo leído queda en la caché).
    `al_leer(pagina)` recibe cada hoja apenas está (también las de la caché): la vista en vivo de la ventana."""
    pendientes, resultados = [], {}
    for e in entradas:
        for i in range(e.paginas):
            previo = cache.obtener(e.hash, i) if cache else None
            if previo:
                p = Pagina.de_dict(previo)
                p.archivo, p.carpeta = e.rel, e.carpeta  # el mismo archivo pudo cambiar de lugar
                resultados[(e.rel, i)] = p
                if al_leer:
                    al_leer(p)
            else:
                pendientes.append((str(e.ruta), i, e.rel, e.hash, e.carpeta, cfg))
    if pendientes:
        aviso(f"Analizando {len(pendientes)} páginas ({len(resultados)} ya estaban analizadas)...")
        os.environ.setdefault("OMP_THREAD_LIMIT", "1")

        def guardar(p: Pagina) -> None:
            resultados[(p.archivo, p.pagina)] = p
            if cache and not getattr(p, "fallida", False):
                cache.guardar(p)
            if al_leer:
                al_leer(p)
            if progreso:
                progreso(len(resultados) - ya_hechas, len(pendientes))

        ya_hechas = len(resultados)
        procesos = max(1, min(cfg.procesos, os.cpu_count() or 1))
        try:
            if procesos > 1 and len(pendientes) > 1:
                ex = ProcessPoolExecutor(procesos, mp_context=mp.get_context("spawn"))
                try:
                    for f in as_completed([ex.submit(_trabajo, t) for t in pendientes]):
                        guardar(f.result())
                        _revisar(detener)
                    ex.shutdown(wait=True)
                except Detenido:
                    ex.shutdown(wait=False, cancel_futures=True)  # no espera las hojas que quedaban
                    raise
                except BrokenProcessPool:
                    ex.shutdown(wait=False, cancel_futures=True)
                    # Un proceso se cayó (memoria, antivirus, una hoja que rompe el lector...). Lo que ya
                    # se leyó queda; lo que falta se hace de a una hoja para encontrar la culpable.
                    faltan = [t for t in pendientes if _clave(t) not in resultados]
                    aviso(f"Un lector se cerró de golpe; se siguen las {len(faltan)} hojas que faltan de a una.")
                    _de_a_una(faltan, guardar, aviso, detener)
            else:
                for t in pendientes:
                    _revisar(detener)
                    guardar(_trabajo(t))
        finally:
            if cache:
                cache.escribir()  # lo ya leído no se pierde aunque algo falle
    return [resultados[(e.rel, i)] for e in entradas for i in range(e.paginas)]
