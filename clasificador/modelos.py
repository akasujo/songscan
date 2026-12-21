"""Estructuras de datos compartidas por todo el programa."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

# Tipos de comprobante de ARCA (tabla oficial, los más comunes).
TIPOS_ARCA = {
    1: "Factura A", 2: "Nota de Débito A", 3: "Nota de Crédito A",
    6: "Factura B", 7: "Nota de Débito B", 8: "Nota de Crédito B",
    11: "Factura C", 12: "Nota de Débito C", 13: "Nota de Crédito C",
    51: "Factura M", 52: "Nota de Débito M", 53: "Nota de Crédito M",
    201: "Factura de Crédito Electrónica MiPyME A", 202: "Nota de Débito Electrónica MiPyME A",
    203: "Nota de Crédito Electrónica MiPyME A",
    206: "Factura de Crédito Electrónica MiPyME B", 207: "Nota de Débito Electrónica MiPyME B",
    208: "Nota de Crédito Electrónica MiPyME B",
    211: "Factura de Crédito Electrónica MiPyME C", 212: "Nota de Débito Electrónica MiPyME C",
    213: "Nota de Crédito Electrónica MiPyME C",
}
TIPOS_FACTURA = {1, 6, 11, 51, 201, 206, 211}
TIPOS_NC = {3, 8, 13, 53, 203, 208, 213}
TIPOS_ND = {2, 7, 12, 52, 202, 207, 212}


def formatear_numero(pv: int, nro: int) -> str:
    """0012-00016380"""
    return f"{pv:04d}-{nro:08d}"


@dataclass
class Pagina:
    """Resultado del análisis de una página escaneada."""

    archivo: str                 # ruta relativa a la carpeta del lote
    pagina: int                  # índice de página dentro del PDF (0 = primera)
    hash: str                    # sha256 del archivo
    carpeta: str = ""            # subcarpeta de entrada (solo como pista)

    tipo: str = "desconocido"    # id del catálogo, "comprobante_propio" o "desconocido"
    tipo_nombre: str = "Desconocido"
    propio: bool = False         # comprobante emitido por la empresa
    tipo_cmp: Optional[int] = None
    numero: Optional[str] = None         # 0012-000NNNNN (comprobantes propios)
    copia: Optional[str] = None          # ORIGINAL / DUPLICADO
    fecha: Optional[str] = None          # AAAA-MM-DD
    importe: Optional[float] = None
    cuit_receptor: Optional[str] = None
    cliente: Optional[str] = None
    cod_cliente: Optional[str] = None    # código de cliente impreso junto a la razón social (ver codigos.py)
    orden_compra: Optional[str] = None
    remitos: list[str] = field(default_factory=list)  # remitos propios que figuran en la factura
    entregar_en: Optional[str] = None

    documento_de_recepcion: bool = False
    otro: bool = False                   # no forma parte de una operación (p. ej. listado)
    factura_ref: Optional[str] = None    # número de factura que figura en el documento
    ref_crudo: Optional[str] = None      # texto tal como se leyó
    ref_cortada: Optional[str] = None    # factura de una NC/ND impresa sin el último dígito: "0012-0002045"
    numero_propio: Optional[str] = None  # N° del propio documento (parte, RECADV, etc.)
    sucursal: Optional[str] = None
    hoja: Optional[str] = None
    fecha_doc: Optional[str] = None
    cantidad: Optional[float] = None     # total de mercadería (factura: "CANT. MERCADERIA"; RECADV: "Total")
    cifras_total: list[float] = field(default_factory=list)  # parte: "Total Parte" unidades / kilos / bultos
    a_mano: bool = False                 # una persona corrigió o confirmó a qué factura va (ver correcciones.py)

    rotacion: int = 0                    # grados en sentido horario para dejarla derecha
    metodo: str = ""                     # QR / QR con limpieza / OCR
    confianza: float = 0.0
    avisos: list[str] = field(default_factory=list)

    @property
    def clave(self) -> str:
        return f"{self.archivo}#{self.pagina}"

    @property
    def es_factura(self) -> bool:
        return self.propio and self.tipo_cmp in TIPOS_FACTURA

    @property
    def es_nota(self) -> bool:
        return self.propio and self.tipo_cmp in (TIPOS_NC | TIPOS_ND)

    def a_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def de_dict(cls, d: dict) -> "Pagina":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Documento:
    """Un documento asociado a una factura (puede ocupar varias páginas)."""

    paginas: list[Pagina]
    problema: Optional[str] = None
    metodo_vinculo: str = ""        # numero / hermana / orden_escaneo

    @property
    def principal(self) -> Pagina:
        return self.paginas[0]


@dataclass
class Grupo:
    """Una operación: la factura (todas sus copias) y sus documentos asociados."""

    numero: str
    copias: list[Pagina] = field(default_factory=list)
    documentos: list[Documento] = field(default_factory=list)
    problemas: list[str] = field(default_factory=list)
    observaciones: list[str] = field(default_factory=list)
    tango: Optional[object] = None  # FacturaTango, si figura en la cuenta corriente de Tango
    sin_factura: bool = False       # nota cuya factura no está en este lote ni en las tandas anteriores
    diferencias: list[str] = field(default_factory=list)  # para la columna "diferencias" del índice
    agregado_a: Optional[tuple] = None  # (tanda, ruta): ya estaba en otra tanda y lo nuevo se agregó a ese PDF
    repetidas: list[Pagina] = field(default_factory=list)  # copias escaneadas de más (van a «Facturas repetidas»)

    @property
    def factura(self) -> Pagina:
        return self.copias[0]

    @property
    def es_nota(self) -> bool:
        """Nota de crédito o débito propia que va sola (su factura no estaba en el lote)."""
        return self.factura.es_nota

    @property
    def titulo(self) -> str:
        return self.numero if self.es_nota else f"Factura {self.numero}"

    @property
    def tiene_problemas(self) -> bool:
        return bool(self.problemas)
