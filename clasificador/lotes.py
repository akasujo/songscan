"""Armado de lotes por día y candado contra corridas simultáneas.

El escáner guarda todo suelto en la carpeta madre del servidor, con nombres que empiezan con la
fecha y hora (20261211144216167_0001.pdf). Esos PDF sueltos se agrupan en un lote por día de
escaneo. Las subcarpetas de la carpeta madre siguen funcionando como lotes armados a mano.
"""
from __future__ import annotations

import os
import platform
import re
import time
from datetime import date, datetime
from pathlib import Path

from .escaneo import Entrada

PREFIJO_LOTE_DIA = "Escaneo "
CANDADO = ".en_proceso"
_FECHA = re.compile(r"^(\d{8})")


def dia_de_escaneo(ruta: Path) -> date:
    """Día en que se escaneó: sale del nombre del archivo; si no lo trae, de la fecha de guardado."""
    m = _FECHA.match(ruta.name)
    if m:
        try:
            return datetime.strptime(m.group(1), "%Y%m%d").date()
        except ValueError:
            pass
    return datetime.fromtimestamp(ruta.stat().st_mtime).date()


def nombre_lote_dia(d: date) -> str:
    return f"{PREFIJO_LOTE_DIA}{d.isoformat()}"


def lotes_por_dia(entradas: list[Entrada]) -> dict[str, list[Entrada]]:
    """Agrupa los PDF sueltos por día de escaneo, respetando el orden de escaneo dentro de cada día."""
    lotes: dict[str, list[Entrada]] = {}
    for e in entradas:
        lotes.setdefault(nombre_lote_dia(dia_de_escaneo(e.ruta)), []).append(e)
    return dict(sorted(lotes.items()))


class YaEnProceso(Exception):
    pass


class Candado:
    """Evita que dos corridas (la nocturna y un doble clic, por ejemplo) trabajen a la vez.

    Crea el archivo .en_proceso en la carpeta de salida y lo borra al terminar. Si quedó de una
    corrida que se cortó (corte de luz, etc.), se considera vencido pasadas `horas_vencido` horas.
    """

    def __init__(self, carpeta: Path, horas_vencido: float = 12):
        self.ruta = Path(carpeta) / CANDADO
        self.horas_vencido = horas_vencido
        self.tomado = False

    def __enter__(self) -> "Candado":
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.ruta, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    edad = time.time() - self.ruta.stat().st_mtime
                    quien = self.ruta.read_text(encoding="utf-8", errors="replace").strip()
                except OSError:
                    continue  # lo borraron justo ahora: reintentar
                if edad < self.horas_vencido * 3600:
                    raise YaEnProceso(f"Ya hay un procesamiento en marcha ({quien}). "
                                      "Esperar a que termine y volver a intentar.")
                self.ruta.unlink(missing_ok=True)  # quedó de una corrida cortada
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(f"equipo {platform.node()}, proceso {os.getpid()}, desde {datetime.now():%d/%m/%Y %H:%M}")
            self.tomado = True
            return self
        raise YaEnProceso("No se pudo tomar el candado de la carpeta de salida.")

    def __exit__(self, *exc) -> None:
        if self.tomado:
            self.ruta.unlink(missing_ok=True)
            self.tomado = False
