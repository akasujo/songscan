"""Un PDF con hojas de Song y de CALS mezcladas: cada empresa se queda con lo suyo.

Al procesar una tanda, las hojas de la otra empresa (su factura, con el QR de ARCA de su CUIT, y los
documentos que la acompañan) NO van a Otros: se copian (nunca se mueve ni se toca el escaneo original) a la
carpeta de escaneos de la otra empresa, en una tanda «<tanda> (desde Song)», y la otra pestaña las procesa
como cualquier escaneo suyo. Es la misma regla de siempre: los documentos van con la factura que indican
y, si no indican ninguna, con la factura escaneada antes que ellos.

Sin QR legible no se sabe de qué empresa es una factura con seguridad: esa hoja sigue como antes (Otros).
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .modelos import Pagina

_QR_OTRO = re.compile(r"^QR de ARCA de otro emisor \(CUIT ([\d-]+)\)")


@dataclass
class Otra:
    """Otra empresa a la que se le pueden pasar hojas."""
    clave: str
    nombre: str
    cuit: str
    puntos_de_venta: list[int]
    madre: Path | None = None   # su carpeta de escaneos (sin ella, las hojas siguen yendo a Otros)


@dataclass
class Separacion:
    propias: list[Pagina]
    de_otras: dict[str, list[Pagina]] = field(default_factory=dict)   # clave → hojas, en el orden de escaneo


def cuit_otro_emisor(p: Pagina) -> str | None:
    for a in p.avisos:
        m = _QR_OTRO.match(a)
        if m:
            return m.group(1).replace("-", "")
    return None


def _pto_vta(numero: str | None) -> int | None:
    m = re.match(r"(\d{4,5})-\d{8}$", numero or "")
    return int(m.group(1)) if m else None


def separar(paginas: list[Pagina], mis_puntos: list[int], otras: list[Otra]) -> Separacion:
    """Reparte las hojas entre esta empresa y las otras (solo las que tienen carpeta de escaneos)."""
    otras = [o for o in otras if o.madre is not None]
    por_cuit = {o.cuit: o for o in otras}
    if not otras:
        return Separacion(list(paginas))
    # Facturas de cada empresa que hay en la tanda (por número completo y por las últimas 8 cifras).
    duenio: dict[str, str | None] = {}
    for p in paginas:
        otra = por_cuit.get(cuit_otro_emisor(p) or "")
        if otra:
            duenio[p.clave] = otra.clave
        elif p.propio and not p.otro:
            duenio[p.clave] = None
    if not any(v is not None for v in duenio.values()):
        return Separacion(list(paginas))
    # Las facturas de esta empresa se conocen por número; las de la otra solo por su CUIT (el QR de otro
    # emisor no se guarda entero), así que un documento que nombra una factura se reparte por el punto de
    # venta: 7 es de CALS, 12 y 13 de Song.
    propias = {p.numero for p in paginas if p.clave in duenio and duenio[p.clave] is None and p.numero}
    propias_cortas = {n[-8:] for n in propias}

    def de_quien_por_referencia(p: Pagina) -> tuple[bool, str | None]:
        ref = p.factura_ref or p.ref_cortada or ""
        pv = _pto_vta(ref)
        if ref in propias:
            return True, None
        if pv is not None:
            for o in otras:
                if pv in o.puntos_de_venta and pv not in mis_puntos:
                    return True, o.clave
        if ref[-8:] in propias_cortas:
            return True, None
        # Un punto de venta nuestro que no coincide con ninguna factura de la tanda vale solo si estaba
        # escrito: si el número vino sin punto de venta, se le había puesto el principal (no dice nada).
        if pv in mis_puntos and re.search(rf"(?<!\d)0*{pv}\s*[-–]", p.ref_crudo or ""):
            return True, None
        return False, None

    sep = Separacion([])
    actual: str | None = None   # de quién es la última factura escaneada (None: de esta empresa)
    for p in paginas:
        if p.clave in duenio:
            actual = duenio[p.clave]
            quien = actual
        elif p.factura_ref or p.ref_cortada:
            sabe, quien = de_quien_por_referencia(p)
            if not sabe:
                quien = actual
        else:
            quien = actual
        if quien is None:
            sep.propias.append(p)
        else:
            sep.de_otras.setdefault(quien, []).append(p)
    return sep


def nombre_tanda(tanda: str, empresa: str) -> str:
    return f"{tanda} (desde {empresa})"


def copiar_hojas(hojas: list[Pagina], origenes: dict[str, Path], destino: Path) -> list[Path]:
    """Un PDF por archivo de origen, con sus hojas de la otra empresa («x - hojas 3-5.pdf»). Si ya existe
    (la tanda se rehízo), no se vuelve a escribir: así la otra empresa no lo procesa dos veces. La fecha del
    archivo nuevo es la del escaneo original (no espera los minutos de «recién escaneado»)."""
    import pymupdf

    por_archivo: dict[str, list[int]] = {}
    for p in hojas:
        por_archivo.setdefault(p.archivo, []).append(p.pagina)
    hechos = []
    for rel, nums in por_archivo.items():
        origen = origenes[rel]
        nums = sorted(set(nums))
        archivo = destino / f"{Path(rel).stem} - {_rango(nums)}.pdf"
        hechos.append(archivo)
        if archivo.exists():
            continue
        destino.mkdir(parents=True, exist_ok=True)
        with pymupdf.open(origen) as src, pymupdf.open() as nuevo:
            for n in nums:
                nuevo.insert_pdf(src, from_page=n, to_page=n)
            tmp = archivo.with_name(archivo.name + ".tmp")
            nuevo.save(tmp, garbage=3, deflate=True)
        tmp.replace(archivo)
        st = origen.stat()
        os.utime(archivo, (st.st_atime, st.st_mtime))
    return hechos


def _rango(nums: list[int]) -> str:
    """Hojas en lenguaje simple, contando desde 1: «hoja 3», «hojas 3-5», «hojas 1, 4-6»."""
    tramos, ini = [], None
    for i, n in enumerate(nums):
        if ini is None:
            ini = n
        if i + 1 == len(nums) or nums[i + 1] != n + 1:
            tramos.append(f"{ini + 1}" if ini == n else f"{ini + 1}-{n + 1}")
            ini = None
    return ("hoja " if len(nums) == 1 else "hojas ") + ", ".join(tramos)
