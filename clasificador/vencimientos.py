"""Facturas que vencen esta semana, agrupadas por cliente (1.17). Sin tkinter, para poder probarlo.

Sale de la cuenta corriente de Tango que ya se carga (`tango.py`, solo lectura): fecha de vencimiento
(FECHA_VTO) y estado (IMP_CTA). Una factura ya imputada (cobrada) no se muestra. La semana va de lunes a
domingo; lo que venció a principio de semana y sigue sin cobrar aparece como «venció». El nombre del cliente
y el PDF salen de las tandas procesadas, si la factura ya se escaneó.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from .tango import FacturaTango

DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


@dataclass
class Vence:
    numero: str
    vencimiento: date
    importe: float | None = None
    estado: str = ""
    pdf: Path | None = None   # el PDF de la factura, si ya se escaneó
    vencida: bool = False     # venció antes de hoy (en esta misma semana) y no figura cobrada


@dataclass
class Cliente:
    nombre: str
    facturas: list[Vence] = field(default_factory=list)

    @property
    def total(self) -> float:
        return sum(v.importe or 0 for v in self.facturas)


def semana(hoy: date) -> tuple[date, date]:
    lunes = hoy - timedelta(days=hoy.weekday())
    return lunes, lunes + timedelta(days=6)


def _fecha(iso: str) -> date | None:
    try:
        return date.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


def vence_esta_semana(ft: FacturaTango | None, hoy: date | None = None) -> bool:
    """La factura está sin cobrar y vence (o venció) en la semana de hoy."""
    if ft is None or ft.estado == "Imputada":
        return False
    v = _fecha(ft.vencimiento)
    lunes, domingo = semana(hoy or date.today())
    return v is not None and lunes <= v <= domingo


def cuando(v: Vence, hoy: date | None = None) -> str:
    """«vence hoy», «vence el jueves 24/12», «venció el lunes 21/12»."""
    hoy = hoy or date.today()
    dia = f"{DIAS[v.vencimiento.weekday()]} {v.vencimiento:%d/%m}"
    if v.vencimiento == hoy:
        return "vence hoy"
    return f"venció el {dia}" if v.vencida else f"vence el {dia}"


def de_la_semana(facturas_tango: dict[str, FacturaTango], filas, salida: Path,
                 hoy: date | None = None) -> list[Cliente]:
    """Clientes con facturas que vencen esta semana, el que vence primero arriba.

    `filas`: (tanda, fila de indice.csv) de todas las tandas, para el nombre del cliente y el PDF."""
    hoy = hoy or date.today()
    escaneadas: dict[str, tuple[str, dict]] = {}
    for tanda, f in filas:
        if f.get("numero") and f.get("estado") == "OK":
            escaneadas.setdefault(f["numero"], (tanda, f))
    clientes: dict[str, Cliente] = {}
    for numero, ft in facturas_tango.items():
        if not vence_esta_semana(ft, hoy):
            continue
        tanda, fila = escaneadas.get(numero, ("", {}))
        nombre = (fila.get("cliente") or ft.razon_social or (f"Cliente {ft.cod_cli}" if ft.cod_cli else "Sin nombre"))
        pdf = Path(salida) / tanda / fila["ruta_salida"] if fila.get("ruta_salida") else None
        venc = _fecha(ft.vencimiento)
        clave = ft.cod_cli or nombre.upper()  # un mismo cliente, aunque una factura no esté escaneada
        c = clientes.setdefault(clave, Cliente(nombre))
        if fila.get("cliente") and c.nombre != fila["cliente"]:
            c.nombre = fila["cliente"]  # el nombre de las tandas manda (es el de las carpetas)
        c.facturas.append(Vence(numero, venc, ft.importe, ft.estado, pdf, venc < hoy))
    for c in clientes.values():
        c.facturas.sort(key=lambda v: (v.vencimiento, v.numero))
    return sorted(clientes.values(), key=lambda c: (c.facturas[0].vencimiento, c.nombre.lower()))
