"""Carga de la configuración general (config.yaml)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    cuit_emisor: str = "30655587620"
    razon_social_emisor: str = ""
    puntos_de_venta: list[int] = field(default_factory=lambda: [12, 13])
    catalogo: Path = RAIZ / "catalogo"
    dpi: int = 300
    dpi_reintento: int = 400
    procesos: int = 4
    tesseract_cmd: str = ""
    idioma_ocr: str = "spa"
    pistas_carpeta: dict = field(default_factory=dict)
    ia_habilitada: bool = False
    tolerar_digito_faltante: bool = True
    clientes: dict = field(default_factory=dict)
    carpeta_madre: Path | None = None
    carpeta_salida: Path | None = None
    minutos_espera: float = 2


def cargar_config(ruta: Path | None = None) -> Config:
    ruta = Path(ruta) if ruta else RAIZ / "config.yaml"
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    base = ruta.parent
    emisor = datos.get("emisor", {})
    catalogo = Path(datos.get("catalogo", "catalogo"))
    if not catalogo.is_absolute():
        catalogo = base / catalogo
    return Config(
        cuit_emisor=str(emisor.get("cuit", "30655587620")).replace("-", ""),
        razon_social_emisor=emisor.get("razon_social", ""),
        puntos_de_venta=[int(x) for x in emisor.get("puntos_de_venta", [12, 13])],
        catalogo=catalogo,
        dpi=int(datos.get("dpi", 300)),
        dpi_reintento=int(datos.get("dpi_reintento", 400)),
        procesos=int(datos.get("procesos", 4)),
        tesseract_cmd=datos.get("tesseract_cmd") or "",
        idioma_ocr=datos.get("idioma_ocr", "spa"),
        pistas_carpeta=datos.get("pistas_carpeta") or {},
        ia_habilitada=bool((datos.get("ia") or {}).get("habilitada", False)),
        tolerar_digito_faltante=bool(datos.get("tolerar_digito_faltante", True)),
        carpeta_madre=Path(datos["carpeta_madre"]) if datos.get("carpeta_madre") else None,
        carpeta_salida=Path(datos["carpeta_salida"]) if datos.get("carpeta_salida") else None,
        minutos_espera=float(datos.get("minutos_espera", 2)),
        clientes={str(k).replace("-", ""): v for k, v in (datos.get("clientes") or {}).items()},
    )
