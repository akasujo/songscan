"""Rasterizado de páginas PDF y variantes de limpieza de imagen."""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

import cv2
import numpy as np
import pymupdf


def rasterizar(pdf: Path, pagina: int = 0, dpi: int = 300) -> np.ndarray:
    """Devuelve la página como imagen en escala de grises (uint8)."""
    with pymupdf.open(pdf) as doc:
        pix = doc[pagina].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()


def rotar(img: np.ndarray, grados_horario: int) -> np.ndarray:
    g = grados_horario % 360
    if g == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if g == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if g == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


def autocontraste(img: np.ndarray) -> np.ndarray:
    return cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX)


def umbral(img: np.ndarray, t: int) -> np.ndarray:
    return np.where(img > t, 255, 0).astype(np.uint8)


def variantes_qr(img: np.ndarray) -> Iterator[tuple[str, np.ndarray]]:
    """Variantes de la imagen, de la más barata a la más cara, para leer el QR.

    El QR de las facturas propias está abajo a la izquierda, así que primero se
    prueban recortes de esa zona (más rápidos y con menos ruido).
    """
    h, w = img.shape
    recorte = img[int(h * 0.65):, : int(w * 0.45)]
    for nombre, base in (("recorte", recorte), ("pagina", img)):
        yield f"{nombre}+autocontraste", autocontraste(base)
        for t in (140, 160, 180, 120, 200):
            yield f"{nombre}+umbral{t}", umbral(base, t)
        mediana = cv2.medianBlur(base, 3)
        yield f"{nombre}+mediana", mediana
        for t in (140, 170):
            yield f"{nombre}+mediana+umbral{t}", umbral(mediana, t)
        yield f"{nombre}+otsu", cv2.threshold(base, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
        mitad = cv2.resize(base, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        yield f"{nombre}+mitad", mitad
        yield f"{nombre}+mitad+umbral160", umbral(mitad, 160)
        # Cierre morfológico: rellena módulos del QR gastados o cortados por arrugas.
        k = np.ones((3, 3), np.uint8)
        yield f"{nombre}+apertura", cv2.morphologyEx(umbral(base, 170), cv2.MORPH_OPEN, k)
        yield f"{nombre}+dilatado", cv2.erode(umbral(base, 170), k)
