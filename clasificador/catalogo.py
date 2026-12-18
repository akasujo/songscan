"""Catálogo de tipos de documento: se carga desde archivos YAML (uno por tipo)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Optional

import yaml

from .modelos import formatear_numero
from .ocr import normalizar

_CORRECCION_DIGITOS = str.maketrans({"O": "0", "o": "0", "S": "5", "I": "1", "l": "1"})


@dataclass
class Campo:
    nombre: str
    regex: re.Pattern
    formato: Optional[str] = None
    digitos: Optional[int] = None   # cantidad de dígitos esperada en lo leído (para detectar errores de OCR)


@dataclass
class TipoDocumento:
    id: str
    nombre: str
    cliente: str = ""
    propio: bool = False
    otro: bool = False
    documento_de_recepcion: bool = False
    requiere: list[str] = field(default_factory=list)
    alguna: list[str] = field(default_factory=list)
    minimo: int = 1
    ninguna: list[str] = field(default_factory=list)  # frases que descartan este tipo
    campos: list[Campo] = field(default_factory=list)
    campos_extra: list[Campo] = field(default_factory=list)
    tipo_por_titulo: list[dict] = field(default_factory=list)
    codigo_barras: Optional[str] = None
    vincular: list[dict] = field(default_factory=list)
    hojas_max: int = 1
    origen: str = ""
    # Solo para otra empresa (ver _cambiar_emisor): una de estas frases tiene que estar (requiere) o cuenta
    # como una sola de «alguna» (la marca "\0emisor").
    requiere_emisor: list[str] = field(default_factory=list)
    emisor_en_alguna: list[str] = field(default_factory=list)

    def _esta(self, k: str, texto_normalizado: str) -> bool:
        if k == "\0emisor":
            return any(normalizar(f) in texto_normalizado for f in self.emisor_en_alguna)
        return normalizar(k) in texto_normalizado

    def coincide(self, texto_normalizado: str) -> bool:
        if any(normalizar(k) in texto_normalizado for k in self.ninguna):
            return False
        if not all(normalizar(k) in texto_normalizado for k in self.requiere):
            return False
        if self.requiere_emisor and not any(normalizar(f) in texto_normalizado for f in self.requiere_emisor):
            return False
        if self.alguna and sum(1 for k in self.alguna if self._esta(k, texto_normalizado)) < self.minimo:
            return False
        return bool(self.requiere or self.alguna or self.requiere_emisor)

    def puntaje(self, texto_normalizado: str) -> int:
        return (sum(1 for k in self.requiere + self.alguna if self._esta(k, texto_normalizado))
                + any(normalizar(f) in texto_normalizado for f in self.requiere_emisor))

    def regla_vinculo(self, por: str) -> dict:
        for r in self.vincular:
            if r.get("por") == por:
                return r
        return {}


def _campos(d: dict) -> list[Campo]:
    out = []
    for nombre, spec in (d or {}).items():
        if isinstance(spec, str):
            spec = {"regex": spec}
        out.append(Campo(nombre, re.compile(spec["regex"], re.IGNORECASE | re.MULTILINE), spec.get("formato"),
                         spec.get("digitos")))
    return out


def tipo_desde_dict(d: dict, origen: str = "") -> TipoDocumento:
    ident = d.get("identificar") or {}
    return TipoDocumento(
        id=d["id"],
        nombre=d.get("nombre", d["id"]),
        cliente=d.get("cliente", ""),
        propio=bool(d.get("propio")),
        otro=bool(d.get("otro")),
        documento_de_recepcion=bool(d.get("documento_de_recepcion")),
        requiere=list(ident.get("requiere") or []),
        alguna=list(ident.get("alguna") or []),
        minimo=int(ident.get("minimo", 1)),
        ninguna=list(ident.get("ninguna") or []),
        campos=_campos(d.get("campos")),
        campos_extra=_campos(d.get("campos_extra")),
        tipo_por_titulo=list(d.get("tipo_por_titulo") or []),
        codigo_barras=d.get("codigo_barras"),
        vincular=list(d.get("vincular") or []),
        hojas_max=int(d.get("hojas_max", 1)),
        origen=origen,
    )


def _cambiar_emisor(t: TipoDocumento, frases: list[str]) -> None:
    """Los YAML reconocen los comprobantes propios por «song» o su CUIT. Para otra empresa (CALS), esas
    frases se cambian por las suyas: en «alguna», todas las de la empresa; en «requiere» (tiene que estar
    sí o sí) basta con una de ellas, igual que antes bastaba «song»."""
    from .config import FRASES_SONG
    song = {normalizar(f) for f in FRASES_SONG}
    if not any(normalizar(k) in song for k in t.requiere + t.alguna):
        return
    if any(normalizar(k) in song for k in t.requiere):
        t.requiere = [k for k in t.requiere if normalizar(k) not in song]
        t.requiere_emisor = list(frases)
    if any(normalizar(k) in song for k in t.alguna):
        t.alguna = [k for k in t.alguna if normalizar(k) not in song] + ["\0emisor"]
        t.requiere_emisor = t.requiere_emisor or []
        t.emisor_en_alguna = list(frases)


def cargar_catalogo(carpeta: Path, frases_emisor: list[str] | None = None) -> list[TipoDocumento]:
    """`frases_emisor`: las de la empresa (Config.frases_emisor). Sin ellas, o con las de Song, el catálogo
    queda tal cual está escrito."""
    from .config import FRASES_SONG
    tipos = []
    for ruta in sorted(Path(carpeta).rglob("*.yaml")):
        d = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
        t = tipo_desde_dict(d, str(ruta))
        if frases_emisor and [normalizar(f) for f in frases_emisor] != [normalizar(f) for f in FRASES_SONG]:
            _cambiar_emisor(t, frases_emisor)
        tipos.append(t)
    return tipos


_firmas_cache: dict = {}


def firmas_catalogo(carpeta: Path) -> dict[str, str]:
    """Huella de cada tipo de documento (id -> hash de su YAML) y "*" para el catálogo entero.

    Sirve para saber qué páginas analizadas hay que volver a mirar cuando se suma o se corrige un
    documento: las de ese tipo y las que habían quedado como desconocidas.
    """
    import hashlib
    rutas = sorted(Path(carpeta).rglob("*.yaml"))
    clave = (str(carpeta), tuple((str(r), r.stat().st_mtime_ns, r.stat().st_size) for r in rutas))
    if _firmas_cache.get("clave") == clave:
        return _firmas_cache["firmas"]
    firmas, total = {}, hashlib.sha1()
    for r in rutas:
        contenido = r.read_bytes()
        d = yaml.safe_load(contenido.decode("utf-8")) or {}
        h = hashlib.sha1(contenido).hexdigest()[:16]
        if "id" in d:
            firmas[str(d["id"])] = h
        total.update(r.relative_to(carpeta).as_posix().encode() + b"\0" + contenido)
    firmas["*"] = total.hexdigest()[:16]
    _firmas_cache.update(clave=clave, firmas=firmas)
    return firmas


def firma_de_tipo(tipo: str, firmas: dict[str, str]) -> str | None:
    """La huella que decide si el análisis de una página sigue valiendo: la de su tipo, o la del
    catálogo entero si la página no se pudo identificar."""
    return firmas.get(tipo) if tipo in firmas else firmas.get("*")


def palabras_clave(tipos: list[TipoDocumento]) -> list[str]:
    ks = set()
    for t in tipos:
        ks.update(normalizar(k) for k in t.requiere + t.alguna + t.requiere_emisor + t.emisor_en_alguna
                  if k != "\\0emisor")
    return sorted(k for k in ks if len(k) >= 5)


def clasificar(texto: str, tipos: list[TipoDocumento]) -> Optional[TipoDocumento]:
    """Tipo de documento que mejor coincide con el texto (o None)."""
    n = normalizar(texto)
    # Los comprobantes propios se evalúan al final: un parte de recepción también
    # menciona "Song" y "Factura A", pero no tiene "Comp Nro.".
    candidatos = [t for t in tipos if t.coincide(n)]
    if not candidatos:
        return None
    candidatos.sort(key=lambda t: (t.propio, -t.puntaje(n)))
    return candidatos[0]


# ---------------------------------------------------------------- formatos

def normalizar_comprobante(crudo: str, puntos_de_venta: list[int]) -> Optional[str]:
    """Convierte lo leído ('1200016380', '0012 - 00036026', 'A0001200046153') en 0012-000NNNNN.

    El número son siempre los últimos 8 dígitos. El punto de venta es lo que queda
    antes; como el OCR suele equivocarse en esos dígitos, si no es un punto de venta
    conocido se usa el conocido que aparezca dentro de él o, si no, el principal (el
    primero de la lista: 12). El 13 (facturas MiPyME) solo se usa si está escrito.
    """
    t = crudo.translate(_CORRECCION_DIGITOS)
    partes = [re.sub(r"\D", "", p) for p in re.split(r"[-–]", t)]
    partes = [p for p in partes if p]
    if not partes:
        return None
    if len(partes) >= 2 and len(partes[-1]) <= 8:
        pv_txt, nro_txt = "".join(partes[:-1]), partes[-1]
    else:
        d = "".join(partes)
        pv_txt, nro_txt = d[:-8], d[-8:]
    if not nro_txt:
        return None
    nro = int(nro_txt)
    if nro == 0:
        return None
    pv = int(pv_txt) if pv_txt else None
    if pv not in puntos_de_venta:
        dentro = [p for p in puntos_de_venta if str(p) in (pv_txt or "")]
        if dentro:
            pv = dentro[0]
        elif puntos_de_venta:
            pv = puntos_de_venta[0]
        elif pv is None:
            return None
    return formatear_numero(pv, nro)


def normalizar_fecha(m: re.Match, formato: str) -> Optional[str]:
    try:
        if formato == "fecha_ddmmaa":
            d, mth, a = (int(x) for x in m.groups()[:3])
            return date(2000 + a, mth, d).isoformat()
        d, mth, a = (int(x) for x in m.group(1).split("/"))
        return date(a, mth, d).isoformat()
    except (ValueError, TypeError):
        return None


def normalizar_importe(txt: str) -> Optional[float]:
    t = txt.strip().rstrip(".,")
    if not t:
        return None
    # Formato de las facturas: 1,234,567.89
    try:
        return float(t.replace(",", ""))
    except ValueError:
        return None


def normalizar_cantidad_coma(txt: str) -> Optional[float]:
    """Cantidades con coma decimal, como las del parte de recepción de Cencosud: "35,000" -> 35.0,
    "1.234,500" -> 1234.5. Sin coma no se sabe dónde van los decimales (el OCR la pierde a veces)."""
    t = txt.strip().strip(".")
    if "," not in t:
        return None
    try:
        return float(t.replace(".", "").replace(",", "."))
    except ValueError:
        return None


def cifras(txt: str) -> list[float]:
    """Todas las cantidades de una fila de totales ("480,000  2,000" -> [480.0, 2.0]). Si alguna no tiene
    la forma esperada (el OCR perdió la coma o pegó dos cifras), no se devuelve nada."""
    tokens = re.findall(r"\d[\d.,]*", txt)
    if not tokens or not all(re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{3}", t) for t in tokens):
        return []
    return [normalizar_cantidad_coma(t) for t in tokens]


def normalizar_remito(crudo: str) -> Optional[str]:
    """Número de remito propio: "R0001500003292" o "R 0015-00003292" -> "0015-00003292". El punto de venta
    de los remitos no es el de las facturas, así que no se corrige con la lista de puntos de venta."""
    d = re.sub(r"\D", "", crudo.translate(_CORRECCION_DIGITOS))
    if len(d) < 9 or not int(d[-8:]):
        return None
    return f"{int(d[:-8]):04d}-{d[-8:]}"


def numero_corto(numero: str) -> str:
    """"0015-00003292" -> "3292": así figuran los remitos en la factura."""
    return str(int(re.sub(r"\D", "", numero)[-8:] or 0))


def orden_de_compra(bloque: str) -> Optional[str]:
    """Número de la orden de compra en las líneas que siguen al rótulo "ORDEN DE COMPRA" de la factura.
    El número va a la derecha y el OCR lo pone en una de las 2 o 3 líneas siguientes, junto al CUIT del
    cliente: se sacan CUIT y fechas y se toma el número de 5 a 12 cifras que más se repite."""
    t = re.sub(r"\b\d{2}-\d{8}-\d\b|\d{1,2}/\d{1,2}/\d{2,4}", " ", bloque)
    nums = re.findall(r"(?<![\d\-/.,])(\d{5,12})(?![\d/.,]|-\d)", t)
    if not nums:
        return None
    return max(dict.fromkeys(nums), key=nums.count)


def digitos_ok(campo: Campo, crudo: Optional[str]) -> bool:
    if not crudo:
        return False
    if not campo.digitos:
        return True
    return len(re.sub(r"\D", "", crudo.translate(_CORRECCION_DIGITOS))) == campo.digitos


def extraer(texto: str, campos: list[Campo], puntos_de_venta: list[int]) -> dict:
    """Aplica las expresiones de cada campo. Solo se aceptan números en su campo."""
    out: dict = {}
    for c in campos:
        m = c.regex.search(texto)
        if not m:
            continue
        crudo = m.group(1)
        if c.formato == "comprobante":
            out[c.nombre] = normalizar_comprobante(crudo, puntos_de_venta)
            out[c.nombre + "_crudo"] = crudo
        elif c.formato in ("fecha", "fecha_ddmmaa"):
            out[c.nombre] = normalizar_fecha(m, c.formato)
        elif c.formato == "importe":
            out[c.nombre] = normalizar_importe(crudo)
        elif c.formato == "cantidad_coma":
            out[c.nombre] = normalizar_cantidad_coma(crudo)
        elif c.formato == "cifras":
            out[c.nombre] = cifras(crudo)
        elif c.formato == "remito":
            out[c.nombre] = normalizar_remito(crudo)
        elif c.formato == "numeros":
            # Números cortos separados por guiones: "3292-3312-3373-3346-" (los remitos que lista la factura).
            out[c.nombre] = [str(int(n)) for n in re.findall(r"\d+", crudo.translate(_CORRECCION_DIGITOS))
                             if int(n)]
        elif c.formato == "junto":
            # El OCR a veces parte un número con un espacio ("STX 31 665"): se juntan las cifras.
            out[c.nombre] = re.sub(r"(?<=\d)\s+(?=\d)", "", crudo).strip()
        elif c.formato == "orden_compra":
            out[c.nombre] = orden_de_compra(crudo)
        elif c.formato == "comprobantes":
            # Todas las coincidencias (p. ej. los remitos que lista una factura), sin repetir.
            vistos = []
            for mm in c.regex.finditer(texto):
                for pedazo in re.findall(r"[0-9OoSIl]{4,5}\s*[-–]\s*[0-9OoSIl]{8}|\d{12,13}", mm.group(1)):
                    n = normalizar_comprobante(pedazo, puntos_de_venta)
                    if n and n not in vistos:
                        vistos.append(n)
            out[c.nombre] = vistos
        elif m.lastindex and m.lastindex > 1:
            out[c.nombre] = " - ".join(g.strip() for g in m.groups() if g)
        else:
            out[c.nombre] = crudo.strip()
    return out
