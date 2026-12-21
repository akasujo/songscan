"""OCR con Tesseract: detección de rotación y texto de la página."""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import numpy as np
import pytesseract

from .imagen import rotar


RUTAS_WINDOWS = (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                 r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
                 r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe",
                 r"%LOCALAPPDATA%\Tesseract-OCR\tesseract.exe")


def _rutas_windows() -> list[str]:
    """Las carpetas habituales y la que anotó el instalador en el registro de Windows."""
    import os
    rutas = [os.path.expandvars(r) for r in RUTAS_WINDOWS]
    try:
        import winreg
    except ImportError:  # fuera de Windows
        return rutas
    for raiz in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for clave in (r"SOFTWARE\Tesseract-OCR", r"SOFTWARE\WOW6432Node\Tesseract-OCR"):
            try:
                with winreg.OpenKey(raiz, clave) as k:
                    rutas.append(os.path.join(winreg.QueryValueEx(k, "InstallDir")[0], "tesseract.exe"))
            except OSError:
                pass
    return rutas


# Carpeta de idiomas propia del proyecto. Permite agregar el español sin permisos
# de administrador (la de "Program Files" no se puede escribir con un usuario común).
TESSDATA_LOCAL = Path(__file__).resolve().parent.parent / "tessdata"


def configurar(tesseract_cmd: str = "") -> None:
    """Usa la ruta de config.yaml; si está vacía, busca Tesseract en el PATH y en
    las carpetas donde lo deja el instalador de Windows. Si existe la carpeta
    `tessdata` del proyecto con el español, usa esa para los idiomas."""
    import os
    import shutil
    if not tesseract_cmd and not shutil.which("tesseract"):
        tesseract_cmd = next((r for r in _rutas_windows() if os.path.exists(r)), "")
    if tesseract_cmd:
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
    if (TESSDATA_LOCAL / "spa.traineddata").exists():
        os.environ["TESSDATA_PREFIX"] = str(TESSDATA_LOCAL)


def normalizar(texto: str) -> str:
    """Minúsculas y sin acentos, para buscar palabras clave."""
    t = unicodedata.normalize("NFKD", texto)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return t.lower()


def rotacion_osd(img: np.ndarray) -> tuple[int | None, float]:
    """Rotación (en grados, sentido horario) que sugiere Tesseract, y su confianza."""
    try:
        reducida = img[::2, ::2]
        osd = pytesseract.image_to_osd(reducida, config="--psm 0 -c min_characters_to_try=10")
        rot = int(re.search(r"Rotate:\s*(\d+)", osd).group(1))
        conf = float(re.search(r"Orientation confidence:\s*([\d.]+)", osd).group(1))
        return rot, conf
    except (pytesseract.TesseractError, AttributeError, ValueError):
        return None, 0.0


def texto(img: np.ndarray, idioma: str = "spa", psm: int = 6) -> str:
    return pytesseract.image_to_string(img, lang=idioma, config=f"--psm {psm}")


# Palabras frecuentes en los comprobantes. Un texto leído al revés casi nunca
# las contiene, así que sirven para elegir la rotación correcta.
_COMUNES = set("""
los las del con por para sin fecha factura total cantidad precio nro numero
documento empresa buenos aires responsable inscripto cuit domicilio atributo presentacion
proveedor recepcion comprobante hoja copia venta iva descripcion codigo tel kg sa s.a.
cencosud song industrias alimenticias subtotal descuento entregar orden compra razon social
condicion vencimiento original duplicado pagina parte receptor scanning referencia sucursal
datos usuario hora terminal articulo unidades pendiente imputado cuenta
""".split())
# Palabras comunes a partir de las cuales el texto seguro está derecho. Medido con escaneos reales:
# derecho da 20 a 40; de costado o al revés, 0 a 5.
DERECHA_SEGURA = 15
_TOKEN = re.compile(r"[a-z0-9.]+")


def calidad(t: str) -> int:
    """Cantidad de palabras frecuentes reconocidas: mide si el texto está derecho."""
    return sum(1 for w in _TOKEN.findall(normalizar(t)) if len(w) >= 3 and w in _COMUNES)


def ocr_pagina(img: np.ndarray, idioma: str = "spa", palabras_clave: list[str] = (),
               todas: bool = False) -> tuple[str, int]:
    """Devuelve (texto, rotación) eligiendo la orientación correcta.

    `todas`: prueba siempre las 4 rotaciones (lectura a fondo de las hojas dudosas).

    Primero usa la sugerencia de Tesseract (OSD). Si el resultado no parece texto
    legible o no aparece ninguna palabra clave del catálogo, prueba las otras
    rotaciones y se queda con la mejor.
    """
    def puntaje(t: str) -> tuple[float, int]:
        n = normalizar(t)
        claves = sum(1 for k in palabras_clave if k in n)
        return calidad(t) + 10 * claves, claves

    rot, conf = rotacion_osd(img)
    candidatos: dict[int, str] = {}
    orden = [rot] if rot is not None else []
    orden += [r for r in (0, 90, 270, 180) if r not in orden]
    mejor_rot, mejor_p = None, -1.0
    for i, r in enumerate(orden):
        t = texto(rotar(img, r), idioma)
        candidatos[r] = t
        p, claves = puntaje(t)
        if p > mejor_p:
            mejor_rot, mejor_p = r, p
        # Si aparecen varias frases del catálogo, o muchas palabras comunes (un texto de costado o al
        # revés casi no tiene ninguna), la orientación es correcta: no hace falta probar las otras.
        # Esto ahorra 3 de cada 4 lecturas en la mayoría de las hojas.
        if not todas and ((claves >= 2 and p >= 30) or calidad(t) >= DERECHA_SEGURA):
            break
    return candidatos[mejor_rot], mejor_rot
