"""Nombre de cada cliente a partir de su CUIT.

El QR de ARCA trae el CUIT del cliente, pero no su nombre. El nombre se completa así, en orden:
1. `clientes` de config.yaml (lo que se cargue a mano manda);
2. la cuenta corriente de Tango (por número de factura), que además enseña el CUIT -> nombre;
3. lo aprendido antes, guardado en <carpeta de resultados>/.clientes.json (queda solo en la PC);
4. la razón social leída por OCR en la factura, solo si parece un nombre de verdad.
Si no hay nombre, se muestra el CUIT.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .agrupar import Resultado
from .config import Config
from .cuit import formatear_cuit

ARCHIVO = ".clientes.json"


def nombre_plausible(texto: str | None) -> str | None:
    """La razón social leída por OCR, solo si parece un nombre (evita basura como '5 AN')."""
    t = " ".join((texto or "").split()).strip(" .:-")
    palabras = re.findall(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{3,}", t)
    return t if palabras and sum(map(len, palabras)) >= 5 else None


class Directorio:
    """CUIT -> nombre, aprendido de Tango. Se guarda en la carpeta de resultados (no en el repositorio)."""

    def __init__(self, carpeta: Path):
        self.ruta = Path(carpeta) / ARCHIVO
        try:
            self.datos: dict[str, str] = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.datos = {}
        self.cambio = False

    def nombre(self, cuit: str | None) -> str | None:
        return self.datos.get(cuit or "")

    def aprender(self, cuit: str | None, nombre: str | None) -> None:
        nombre = " ".join((nombre or "").split())
        if cuit and nombre and self.datos.get(cuit) != nombre:
            self.datos[cuit] = nombre
            self.cambio = True

    def guardar(self) -> None:
        if self.cambio:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            self.ruta.write_text(json.dumps(self.datos, ensure_ascii=False, indent=1, sort_keys=True),
                                 encoding="utf-8")
            self.cambio = False


def completar_clientes(res: Resultado, cfg: Config, directorio: Directorio, tango: dict | None = None) -> None:
    """Pone el mismo nombre de cliente (y CUIT) en todas las copias de cada factura."""
    tango = tango or {}
    # 1. Aprender de Tango: si la factura está en Tango y tiene CUIT, ese CUIT es de ese cliente.
    for g in res.grupos:
        cuit = next((p.cuit_receptor for p in g.copias if p.cuit_receptor), None)
        t = tango.get(g.numero)
        if t and t.razon_social and cuit:
            directorio.aprender(cuit, t.razon_social)
    # 2. Nombre de cada factura.
    for g in res.grupos:
        cuit = next((p.cuit_receptor for p in g.copias if p.cuit_receptor), None)
        t = tango.get(g.numero)
        ocr = next((nombre_plausible(p.cliente) for p in g.copias if nombre_plausible(p.cliente)), None)
        nombre = ((cfg.clientes.get(cuit) if cuit else None) or (t.razon_social if t else None)
                  or directorio.nombre(cuit) or ocr or (f"CUIT {formatear_cuit(cuit)}" if cuit else None))
        for p in g.copias:
            p.cliente = nombre
            p.cuit_receptor = p.cuit_receptor or cuit
        g.tango = t
    directorio.guardar()
