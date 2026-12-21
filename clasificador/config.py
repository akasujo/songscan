"""Carga de la configuración general (config.yaml)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parent.parent

# Frases con las que el catálogo reconoce, sin QR, los comprobantes de la empresa (tal como están escritas en
# catalogo/propios/*.yaml, para Song). Para otra empresa se cambian al cargar el catálogo por las suyas.
FRASES_SONG = ["song", "30-65558762-0", "30655587620"]

# Otras empresas que se manejan con el mismo programa (misma oficina, mismo Tango, mismos clientes).
# Están acá y no en config.yaml porque la instalación nunca pisa el config.yaml de la PC: así la pestaña
# aparece sola al actualizar. En config.yaml se puede agregar «empresas: cals: …» para cambiar algo.
EMPRESAS = {
    "song": {"nombre": "Song"},
    "cals": {
        "nombre": "CALS",
        "razon_social": "C.A.L.S.",
        "cuit": "30703250471",
        "puntos_de_venta": [7],
        # Encabezado de la factura: «C-A-L-S» y «Servicio y Distribución de Productos Alimenticios».
        "frases": ["c-a-l-s", "c.a.l.s", "c a l s", "30-70325047-1", "30703250471",
                   "servicio y distribucion de productos"],
    },
}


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
    buscar_actualizaciones: bool = True
    empresa: str = "song"
    nombre_empresa: str = "Song"
    frases_emisor: list[str] = field(default_factory=lambda: list(FRASES_SONG))


def nombres_empresas(ruta: Path | None = None) -> dict[str, str]:
    """clave → nombre de cada empresa (la primera es Song, la principal)."""
    ruta = Path(ruta) if ruta else RAIZ / "config.yaml"
    datos = (yaml.safe_load(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}) or {}
    extra = datos.get("empresas") or {}
    claves = list(EMPRESAS) + [k for k in extra if k not in EMPRESAS]
    return {k: str((extra.get(k) or {}).get("nombre") or EMPRESAS.get(k, {}).get("nombre") or k.upper())
            for k in claves}


def cargar_config(ruta: Path | None = None, empresa: str = "song") -> Config:
    """La configuración de config.yaml. Con `empresa` distinta de "song", la misma configuración pero con
    el CUIT, los puntos de venta, las frases y las carpetas de esa empresa (EMPRESAS + «empresas:» del
    config.yaml). Los nombres de clientes se comparten (son los mismos clientes)."""
    ruta = Path(ruta) if ruta else RAIZ / "config.yaml"
    datos = (yaml.safe_load(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}) or {}
    base = ruta.parent
    emisor = datos.get("emisor", {})
    otra = None
    if empresa != "song":
        otra = {**EMPRESAS.get(empresa, {}), **((datos.get("empresas") or {}).get(empresa) or {})}
        if not otra.get("cuit"):
            raise ValueError(f"Falta el CUIT de la empresa «{empresa}».")
        emisor = otra
        datos = {**datos, "carpeta_madre": otra.get("carpeta_madre"), "carpeta_salida": otra.get("carpeta_salida")}
        datos["clientes"] = {**(datos.get("clientes") or {}), **(otra.get("clientes") or {})}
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
        buscar_actualizaciones=bool(datos.get("buscar_actualizaciones", True)),
        clientes={str(k).replace("-", ""): v for k, v in (datos.get("clientes") or {}).items()},
        empresa=empresa,
        nombre_empresa=str((otra or {}).get("nombre") or EMPRESAS.get(empresa, {}).get("nombre") or empresa),
        frases_emisor=[str(f) for f in (otra or emisor).get("frases") or FRASES_SONG],
    )
