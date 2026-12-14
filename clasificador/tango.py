"""Cuenta corriente de Tango Gestión, desde el Excel que exporta Tango. SOLO LECTURA.

Nunca se escribe en Tango: se lee el último Excel que haya en la carpeta `Tango` (dentro de la
carpeta de resultados). Columnas que se usan, si están (el orden no importa):

    COD_CLI  RAZON_SOC  FECHA  T_COMP  N_COMP  FECHA_VTO  FECHA_APL  TCOMP_APL  NCOMP_APL  IMPORTE  IMP_CTA

N_COMP viene como "A0001200042869": letra, punto de venta (5 dígitos) y número (8 dígitos).
Cada fila dice qué comprobante es (T_COMP/N_COMP) y, si corresponde, a cuál se aplica
(TCOMP_APL/NCOMP_APL): así se sabe qué notas de crédito o recibos tiene cada factura.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

CARPETA = "Tango"
_cache: dict[str, tuple[float, dict]] = {}


@dataclass
class Aplicacion:
    tipo: str
    numero: str
    fecha: str = ""
    importe: float | None = None
    estado: str = ""


@dataclass
class FacturaTango:
    numero: str
    tipo: str = ""
    cod_cli: str = ""
    razon_social: str = ""
    fecha: str = ""
    vencimiento: str = ""
    importe: float | None = None
    estados: list[str] = field(default_factory=list)
    aplicaciones: list[Aplicacion] = field(default_factory=list)

    @property
    def estado(self) -> str:
        e = " ".join(self.estados).upper()
        if "PENDIENT" in e:
            return "Pendiente de cobro"
        if "CUENTA" in e:
            return "A cuenta"
        if "IMPUTAD" in e:
            return "Imputada"
        return self.estados[0].capitalize() if self.estados else "En la cuenta corriente"

    def resumen(self) -> str:
        partes = [self.estado]
        if self.vencimiento:
            partes.append(f"vence {fecha_corta(self.vencimiento)}")
        for a in self.aplicaciones:
            imp = f" {importe_texto(a.importe)}" if a.importe is not None else ""
            partes.append(f"{a.tipo} {a.numero}{imp}".strip())
        return " · ".join(partes)


def fecha_corta(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", iso or "") else iso


def importe_texto(v: float | None) -> str:
    if v is None:
        return ""
    return "$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def numero_tango(valor) -> str | None:
    """'A0001200042869' o '0012-00042869' -> '0012-00042869'."""
    d = re.sub(r"\D", "", str(valor or ""))
    if len(d) == 13:
        pv, nro = int(d[:5]), int(d[5:])
    elif len(d) == 12:
        pv, nro = int(d[:4]), int(d[4:])
    else:
        return None
    return f"{pv:04d}-{nro:08d}"


def _fecha(v) -> str:
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    m = re.match(r"\s*(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", str(v or ""))
    if m:
        d, mth, a = m.groups()
        a = int(a) + (2000 if len(a) == 2 else 0)
        return f"{a:04d}-{int(mth):02d}-{int(d):02d}"
    return ""


def _importe(v) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).strip().replace("$", "").replace(" ", "")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def _es_factura(tipo: str) -> bool:
    t = tipo.upper().replace(" ", "").replace(".", "")
    return t.startswith("FAC") or t in ("FC", "F", "FA", "FCA", "FCB")


def _filas(ruta: Path):
    import openpyxl
    wb = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            encabezado = None
            for fila in ws.iter_rows(values_only=True):
                if encabezado is None:
                    nombres = [re.sub(r"\s+", "_", str(c or "").strip().upper()) for c in fila]
                    if "N_COMP" in nombres:
                        encabezado = nombres
                    continue
                if any(c not in (None, "") for c in fila):
                    yield {n: v for n, v in zip(encabezado, fila) if n}
            if encabezado:
                return
    finally:
        wb.close()


def leer(ruta: Path) -> dict[str, FacturaTango]:
    """Número de factura -> datos de Tango."""
    filas = list(_filas(Path(ruta)))
    hay_tipos = any(_es_factura(str(f.get("T_COMP") or "")) for f in filas)
    facturas: dict[str, FacturaTango] = {}

    def factura(numero: str) -> FacturaTango:
        return facturas.setdefault(numero, FacturaTango(numero))

    # 1. Las facturas y sus datos.
    for f in filas:
        num, tipo = numero_tango(f.get("N_COMP")), str(f.get("T_COMP") or "").strip()
        if not num or (hay_tipos and not _es_factura(tipo)):
            continue
        ft = factura(num)
        ft.tipo = ft.tipo or tipo
        ft.cod_cli = ft.cod_cli or str(f.get("COD_CLI") or "").strip()
        ft.razon_social = ft.razon_social or " ".join(str(f.get("RAZON_SOC") or "").split())
        ft.fecha = ft.fecha or _fecha(f.get("FECHA"))
        ft.vencimiento = ft.vencimiento or _fecha(f.get("FECHA_VTO"))
        if ft.importe is None:
            ft.importe = _importe(f.get("IMPORTE"))
        estado = str(f.get("IMP_CTA") or "").strip()
        if estado and estado not in ft.estados:
            ft.estados.append(estado)
    # 2. Lo que se aplica a cada factura (notas de crédito, recibos…), en las dos direcciones.
    for f in filas:
        num, apl = numero_tango(f.get("N_COMP")), numero_tango(f.get("NCOMP_APL"))
        if not num or not apl or num == apl:
            continue
        tipo, tipo_apl = str(f.get("T_COMP") or "").strip(), str(f.get("TCOMP_APL") or "").strip()
        if apl in facturas and not _es_factura(tipo):
            a = Aplicacion(tipo, num, _fecha(f.get("FECHA")), _importe(f.get("IMPORTE")),
                           str(f.get("IMP_CTA") or "").strip())
            if all(x.numero != a.numero or x.tipo != a.tipo for x in facturas[apl].aplicaciones):
                facturas[apl].aplicaciones.append(a)
        elif num in facturas and _es_factura(tipo) and not _es_factura(tipo_apl):
            a = Aplicacion(tipo_apl, apl, _fecha(f.get("FECHA_APL")))
            if all(x.numero != a.numero or x.tipo != a.tipo for x in facturas[num].aplicaciones):
                facturas[num].aplicaciones.append(a)
    return facturas


def archivo_actual(salida: Path) -> Path | None:
    """El Excel más nuevo de la carpeta Tango (dentro de la carpeta de resultados)."""
    carpeta = Path(salida) / CARPETA
    if not carpeta.is_dir():
        return None
    excels = [p for p in carpeta.iterdir() if p.suffix.lower() == ".xlsx" and not p.name.startswith("~$")]
    return max(excels, key=lambda p: p.stat().st_mtime) if excels else None


def cargar(salida: Path) -> tuple[dict[str, FacturaTango], str]:
    """(facturas, firma). La firma cambia cuando hay un Excel nuevo: sirve para rehacer las tandas."""
    ruta = archivo_actual(salida)
    if ruta is None:
        return {}, ""
    mtime = ruta.stat().st_mtime
    clave = str(ruta)
    if _cache.get(clave, (None,))[0] != mtime:
        _cache[clave] = (mtime, leer(ruta))
    return _cache[clave][1], f"{ruta.name}|{int(mtime)}"
