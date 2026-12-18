"""Vista en vivo de una tanda mientras se procesa (sin tkinter, probado en tests/test_en_vivo.py).

A medida que se lee cada hoja, las facturas aparecen con el número que va a llevar su PDF, el cliente,
la fecha y el importe. Es una vista previa: los PDF se arman recién al terminar la tanda (así, si se
detiene o algo falla, no quedan archivos a medio hacer), y ahí la tabla se reemplaza por el índice real.
"""
from __future__ import annotations

from typing import Callable

from .clientes import Directorio, limpiar_nombre
from .cuit import formatear_cuit
from .modelos import Pagina
from .reportar import _importe

MOTIVO = "⏳ Leída: el PDF se arma cuando termina la tanda."


class Vista:
    def __init__(self, nombres_config: dict | None = None, directorio: Directorio | None = None):
        self.nombres_config = nombres_config or {}
        self.directorio = directorio
        self.facturas: dict[str, list[Pagina]] = {}   # número → copias leídas
        self.documentos: dict[str, list[str]] = {}    # número de factura → documentos que la nombran
        self._vistas: set[tuple[str, int]] = set()

    def agregar(self, p: Pagina) -> bool:
        """Suma una hoja. Devuelve True si cambió algo de la tabla."""
        if (p.hash, p.pagina) in self._vistas:
            return False
        self._vistas.add((p.hash, p.pagina))
        if p.es_factura and p.numero and not p.otro:
            self.facturas.setdefault(p.numero, []).append(p)
            return True
        if p.factura_ref and not p.otro and p.tipo != "desconocido":
            self.documentos.setdefault(p.factura_ref, []).append(p.tipo_nombre)
            return p.factura_ref in self.facturas
        return False

    def _cliente(self, copias: list[Pagina]) -> str:
        cuit = next((p.cuit_receptor for p in copias if p.cuit_receptor), None)
        d = self.directorio
        nombre = ((self.nombres_config.get(cuit) if cuit else None)
                  or (d.nombre(cuit) or d.nombre_leido(cuit) if d and cuit else None)
                  or next((n for n in (limpiar_nombre(p.cliente) for p in copias) if n), None))
        return nombre or (f"CUIT {formatear_cuit(cuit)}" if cuit else "")

    def filas(self) -> list[dict]:
        """Filas con las mismas columnas que indice.csv (la ventana las ordena por día y cliente)."""
        filas = []
        for numero, copias in self.facturas.items():
            dato: Callable = lambda campo: next((getattr(p, campo) for p in copias if getattr(p, campo)), None)  # noqa: E731
            docs = self.documentos.get(numero, [])
            filas.append({
                "numero": numero, "cliente": self._cliente(copias), "sucursal": dato("sucursal") or "",
                "fecha": dato("fecha") or "", "importe": _importe(dato("importe")),
                "orden_compra": dato("orden_compra") or "",
                "documentos_asociados": " | ".join(f"{t} ×{docs.count(t)}" if docs.count(t) > 1 else t
                                                   for t in dict.fromkeys(docs)),
                "estado": "OK", "motivo": MOTIVO, "en_vivo": "1",
            })
        return filas
