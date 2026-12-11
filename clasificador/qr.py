"""Lectura del QR de ARCA/AFIP y de códigos de barras."""
from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

from .imagen import rotar, variantes_qr

try:  # zxing-cpp suele leer mejor los QR gastados; si no está, se sigue con pyzbar.
    import zxingcpp
except ImportError:  # pragma: no cover
    zxingcpp = None

try:
    from pyzbar import pyzbar
    from pyzbar.pyzbar import ZBarSymbol
except Exception:  # pragma: no cover - falta la DLL de zbar
    pyzbar = None

URL_ARCA = re.compile(r"https?://(?:www\.)?(?:afip|arca)\.gob\.ar/fe/qr/?\?p=([A-Za-z0-9+/=_-]+)")


@dataclass
class DatosQR:
    fecha: str
    cuit: str
    pto_vta: int
    tipo_cmp: int
    nro_cmp: int
    importe: float
    nro_doc_rec: Optional[str]
    cod_aut: Optional[str]
    crudo: dict


def decodificar_url_arca(texto: str) -> Optional[DatosQR]:
    """Valida que sea una URL de ARCA/AFIP y decodifica el JSON en base64."""
    m = URL_ARCA.search(texto.strip())
    if not m:
        return None
    p = m.group(1)
    p += "=" * (-len(p) % 4)
    try:
        raw = base64.urlsafe_b64decode(p) if ("-" in p or "_" in p) else base64.b64decode(p)
        d = json.loads(raw.decode("utf-8"))
        return DatosQR(
            fecha=str(d["fecha"])[:10],
            cuit=str(d["cuit"]),
            pto_vta=int(d["ptoVta"]),
            tipo_cmp=int(d["tipoCmp"]),
            nro_cmp=int(d["nroCmp"]),
            importe=float(d.get("importe", 0)),
            nro_doc_rec=str(d["nroDocRec"]) if d.get("nroDocRec") is not None else None,
            cod_aut=str(d["codAut"]) if d.get("codAut") is not None else None,
            crudo=d,
        )
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return None


def _leer_textos(img: np.ndarray, solo_qr: bool = True) -> list[str]:
    textos: list[str] = []
    if zxingcpp is not None:
        try:
            formato = zxingcpp.BarcodeFormat.QRCode if solo_qr else None
            res = zxingcpp.read_barcodes(img, formats=formato) if formato else zxingcpp.read_barcodes(img)
            textos += [r.text for r in res if r.text]
        except Exception:
            pass
    if pyzbar is not None:
        simbolos = [ZBarSymbol.QRCODE] if solo_qr else [ZBarSymbol.QRCODE, ZBarSymbol.CODE128, ZBarSymbol.CODE39]
        try:
            textos += [r.data.decode("latin-1") for r in pyzbar.decode(img, symbols=simbolos)]
        except Exception:
            pass
    if solo_qr and not textos:
        try:
            t, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
            if t:
                textos.append(t)
        except cv2.error:
            pass
    return textos


def buscar_qr_arca(img: np.ndarray) -> Optional[DatosQR]:
    for t in _leer_textos(img):
        d = decodificar_url_arca(t)
        if d:
            return d
    return None


def leer_qr_arca(img: np.ndarray, img_alta: callable = None) -> tuple[Optional[DatosQR], str]:
    """Intenta leer el QR de ARCA. Devuelve (datos, método).

    1. Intento simple sobre la página.
    2. Variantes de limpieza (recortes, umbrales, mediana, escala), derecha y dada vuelta.
    3. Si se pasa `img_alta` (función que rasteriza a más dpi), se repite con esa imagen.
    """
    d = buscar_qr_arca(img)
    if d:
        return d, "QR"
    for base in (img, img_alta() if img_alta else None):
        if base is None:
            continue
        for rot in (0, 180):  # la imagen ya viene enderezada por el OCR
            r = rotar(base, rot)
            if base is not img or rot:
                d = buscar_qr_arca(r)
                if d:
                    return d, "QR con limpieza"
            for _, v in variantes_qr(r):
                d = buscar_qr_arca(v)
                if d:
                    return d, "QR con limpieza"
    return None, ""


def leer_codigos_barras(img: np.ndarray) -> list[str]:
    """Códigos de barras lineales (p. ej. el N° del Comprobante Recepción de Cencosud)."""
    return [t for t in _leer_textos(img, solo_qr=False) if not URL_ARCA.search(t)]
