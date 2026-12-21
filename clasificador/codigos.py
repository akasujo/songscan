"""Código de cliente (el de Tango, p. ej. Cencosud = 100200) y la lista de clientes de la pestaña «Clientes».

La factura lo imprime entre paréntesis al lado de la razón social: «RAZON SOCIAL: (107200) CORPORACION …».
De dónde sale el código de cada factura, en orden:
1. escrito a mano en la ventana para ese CUIT (manda sobre lo demás);
2. el COD_CLI de Tango para esa factura (columna `cod_cliente_tango` del índice);
3. el que más se repite entre las facturas leídas del mismo CUIT (el OCR a veces lo lee mal o no lo ve; la
   lectura de una sola factura no se usa suelta, para no partir al cliente en dos).
Las lecturas se guardan en <carpeta de resultados>/.clientes.json, junto a los nombres (queda solo en la PC).
Las facturas procesadas antes de la versión 1.15 no tienen el código leído: se lee una factura por CUIT
(`pendientes`, `leer_de_pdf`), así no hay que volver a procesar las tandas.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

# El código va entre paréntesis justo después de «RAZON SOCIAL:». La factura lo imprime con letra de máquina
# y el OCR confunde las cifras con letras parecidas («(UUU/UU)» es 000700, «(10UZUU)» es 100200): se traducen
# las confusiones típicas y, como cada lectura puede fallar, el código del CUIT se elige por votación.
_SOCIAL = re.compile(r"S[O0U]\s?C[IT1l]\s?A[LDI]\W{0,4}[(\[{]\s*([0-9OoUuVvDQIiLl|/ZzSsBYy ]{4,10}?)\s*[)\]}]", re.I)
_CIFRAS = str.maketrans("OoUuVvDQIiLl|/ZzSsBYy", "000000001111172255899")


def leer_codigo(texto: str | None) -> str | None:
    """El código de cliente impreso en la factura, o None si no se ve claro (no se adivina)."""
    for m in _SOCIAL.finditer(texto or ""):
        crudo = m.group(1).replace(" ", "").translate(_CIFRAS)
        if crudo.isdigit() and 4 <= len(crudo) <= 8 and normal(crudo) != "0":
            return crudo  # como está impreso («000700»); se compara sin los ceros de adelante
    return None


def _franja(img):
    """El renglón de la razón social, sin las líneas del recuadro (la línea de arriba lo toca y el OCR se lo
    saltea en muchas facturas): de 17 % a 30 % del alto, la parte izquierda."""
    import cv2
    import numpy as np
    h, w = img.shape[:2]
    g = img[int(h * 0.17):int(h * 0.30), :int(w * 0.75)]
    if g.ndim == 3:
        g = cv2.cvtColor(g, cv2.COLOR_RGB2GRAY)
    b = cv2.threshold(g, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    lineas = cv2.morphologyEx(b, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(1, g.shape[1] // 4), 1)))
    b = cv2.bitwise_and(b, cv2.bitwise_not(cv2.dilate(lineas, np.ones((3, 1), np.uint8))))
    return 255 - b


def leer_codigo_imagen(img, texto: str | None = None, idioma: str = "spa") -> str | None:
    """Primero en el texto ya leído de la hoja; si no está, se lee solo el renglón de la razón social."""
    codigo = leer_codigo(texto)
    if codigo is None and img is not None:
        from . import ocr
        codigo = leer_codigo(ocr.texto(_franja(img), idioma, 6))
    return codigo


def normal(codigo: str | None) -> str:
    """Sin ceros adelante ni espacios: Tango puede exportar «000123» y la factura imprimir «123»."""
    d = re.sub(r"\D", "", codigo or "")
    return d.lstrip("0") or ("0" if d else "")


def elegir(lecturas) -> str | None:
    """La lectura que más se repite (sin contar los ceros de adelante); a igualdad, la más larga (al OCR se le
    escapa una cifra, no le suma). Se devuelve como está escrita, con sus ceros."""
    lecturas = [re.sub(r"\D", "", c or "") for c in lecturas]
    votos = Counter(normal(c) for c in lecturas if normal(c))
    if not votos:
        return None
    gana = max(votos, key=lambda c: (votos[c], len(c), c))
    # Como está escrito: con sus ceros, de 6 cifras si hay (Tango usa 6; una de más es el paréntesis mal leído).
    return max((c for c in lecturas if normal(c) == gana), key=lambda c: (len(c) == 6, -abs(len(c) - 6)))


def dudoso(lecturas) -> bool:
    """Las lecturas no se ponen de acuerdo: el más votado tiene menos del 60 % (con 3 lecturas o más), hay
    solo dos y dicen cosas distintas, o el código no tiene 6 cifras. Se muestra «para revisar» en vez de darlo por seguro."""
    lecturas = list(lecturas)
    votos = Counter(normal(c) for c in lecturas if normal(c))
    total = sum(votos.values())
    if total and len(elegir(lecturas)) != 6:  # Tango usa 6 cifras: otra cantidad es casi seguro una mala lectura
        return True
    if total < 2:
        return False
    return votos.most_common(1)[0][1] / total < (0.6 if total >= 3 else 1)


def codigo_de_fila(f: dict, directorio) -> str:
    """El código de una fila del índice (factura o nota), según el orden del encabezado."""
    cuit = (f.get("cuit_receptor") or "").replace("-", "")
    # Lo leído en cada factura no se usa suelto (partiría al cliente si una lectura falla): vale el votado del CUIT.
    return (directorio.codigos_a_mano.get(cuit) or (f.get("cod_cliente_tango") or "").strip()
            or directorio.codigo(cuit) or "")


@dataclass
class Cliente:
    codigo: str                      # "" si todavía no se sabe
    nombre: str
    dudoso: bool = False             # salió de lecturas que no se ponen de acuerdo
    cuits: list[str] = field(default_factory=list)
    filas: list[tuple[str, dict]] = field(default_factory=list)  # (tanda, fila del índice)

    @property
    def clave(self) -> str:
        return self.codigo or f"CUIT {self.cuits[0] if self.cuits else '?'}"

    def coincide(self, consulta: str) -> bool:
        """Por código (exacto), CUIT (con o sin guiones) o palabras del nombre."""
        q = consulta.strip().lower()
        if not q:
            return True
        if re.fullmatch(r"[\d\s.\-]+", q):
            d = re.sub(r"\D", "", q)
            return (bool(self.codigo) and normal(d) == normal(self.codigo)) or any(d in c for c in self.cuits) \
                or (len(d) >= 3 and normal(self.codigo).startswith(normal(d)))
        return all(p in self.nombre.lower() for p in q.split())


def armar_clientes(filas: list[tuple[str, dict]], directorio) -> list[Cliente]:
    """Agrupa todas las facturas y notas (de todas las tandas) por código de cliente; las que no tienen código
    van por CUIT. Ordenados por nombre."""
    por: dict[str, Cliente] = {}
    nombres: dict[str, Counter] = {}
    for tanda, f in filas:
        cuit = (f.get("cuit_receptor") or "").replace("-", "")
        cod = codigo_de_fila(f, directorio)
        clave = normal(cod) or f"cuit:{cuit or '?'}"
        c = por.setdefault(clave, Cliente(cod, ""))
        if len(cod) > len(c.codigo):  # con sus ceros, como en la factura
            c.codigo = cod
        if cuit and cuit not in c.cuits:
            c.cuits.append(cuit)
        c.filas.append((tanda, f))
        if f.get("cliente"):
            nombres.setdefault(clave, Counter())[f["cliente"]] += 1
    for clave, c in por.items():
        c.dudoso = any(cuit not in directorio.codigos_a_mano and cuit not in directorio.codigos_tango
                       and dudoso(directorio.codigos.get(cuit, {}).values()) for cuit in c.cuits)
        c.nombre = (nombres[clave].most_common(1)[0][0] if clave in nombres
                    else (f"CUIT {c.cuits[0]}" if c.cuits else "Sin cliente"))
        c.filas.sort(key=lambda x: (x[1].get("fecha", ""), x[1].get("numero", "")), reverse=True)
    return sorted(por.values(), key=lambda c: (c.nombre.lower(), c.codigo))


def pendientes(filas: list[tuple[str, dict]], directorio, por_cuit: int = 2) -> list[tuple[str, str, str]]:
    """(cuit, número de factura, tanda) de hasta `por_cuit` facturas de cada CUIT que todavía no tiene código
    (ni de Tango, ni leído, ni a mano), y de las que no se intentó ya. Son las de antes de la versión 1.15."""
    con_codigo = {(f.get("cuit_receptor") or "").replace("-", "") for _, f in filas if codigo_de_fila(f, directorio)}
    out, cuenta = [], Counter()
    for tanda, f in filas:
        cuit = (f.get("cuit_receptor") or "").replace("-", "")
        num = f.get("numero", "")
        if (not cuit or cuit in con_codigo or not f.get("ruta_salida") or num[:3] in ("NC ", "ND ")
                or num in directorio.intentados.get(cuit, []) or cuenta[cuit] >= por_cuit):
            continue
        cuenta[cuit] += 1
        out.append((cuit, num, tanda))
    return out


def leer_de_pdf(pdf: Path, idioma: str = "spa") -> str | None:
    """Lee el código de la primera hoja de un PDF de factura ya armado (la factura va primero)."""
    from .imagen import rasterizar
    return leer_codigo_imagen(rasterizar(Path(pdf), 0, 300), None, idioma)


# ---------------------------------------------------------------- exportar lo de un cliente (copias)
def ruta_pdf(salida: Path, tanda: str, f: dict) -> Path | None:
    """El PDF de una fila del índice (la ruta es relativa a la tanda: «../Facturas por día/…»)."""
    import os
    return Path(os.path.normpath(Path(salida) / tanda / f["ruta_salida"])) if f.get("ruta_salida") else None


def carpeta_cliente(salida: Path, c: Cliente) -> Path:
    nombre = re.sub(r'[<>:"/\\|?*]+', "", f"{c.codigo or 'sin código'} {c.nombre}").strip(" .")[:80]
    return Path(salida) / "Clientes" / nombre


def juntar_pdf(salida: Path, c: Cliente, filas: list[tuple[str, dict]], destino: Path) -> tuple[int, list[str]]:
    """Un PDF con todos los comprobantes (y sus documentos) de las filas, del más viejo al más nuevo. Son copias:
    las tandas y los escaneos no se tocan. Devuelve (cuántos entraron, números cuyo PDF no se encontró)."""
    import fitz
    salida_pdf, n, faltan, vistos = fitz.open(), 0, [], set()
    for tanda, f in sorted(filas, key=lambda x: (x[1].get("fecha", ""), x[1].get("numero", ""))):
        ruta = ruta_pdf(salida, tanda, f)
        if ruta in vistos:  # la misma factura agregada a dos tandas
            continue
        if not ruta or not ruta.is_file():
            faltan.append(f.get("numero", "?"))
            continue
        vistos.add(ruta)
        with fitz.open(ruta) as doc:
            salida_pdf.insert_pdf(doc)
        n += 1
    destino.parent.mkdir(parents=True, exist_ok=True)
    if n:
        salida_pdf.save(destino, garbage=3, deflate=True)
    salida_pdf.close()
    return n, faltan


def a_excel(c: Cliente, filas: list[tuple[str, dict]], destino: Path) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Comprobantes"
    ws.append([f"Cliente: {c.nombre}", f"Código: {c.codigo or 'sin código'}", f"CUIT: {', '.join(c.cuits)}"])
    ws.append([])
    titulos = ["Fecha", "Comprobante", "Importe", "Documentos", "Orden de compra", "Remitos", "Observación", "Tanda"]
    ws.append(titulos)
    for celda in ws[3]:
        celda.font = Font(bold=True)
    for tanda, f in filas:
        ws.append([f.get("fecha", ""), f.get("numero", ""), _importe(f.get("importe")), f.get("documentos_asociados", ""),
                   f.get("orden_compra", ""), f.get("remitos", ""), f.get("motivo", ""), tanda])
    for col, ancho in zip("ABCDEFGH", (12, 20, 14, 50, 16, 24, 50, 24)):
        ws.column_dimensions[col].width = ancho
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)


def _importe(texto: str | None):
    try:
        return float(str(texto).replace(".", "").replace(",", ".")) if texto not in (None, "") else ""
    except ValueError:
        return texto
