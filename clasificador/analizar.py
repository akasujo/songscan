"""Análisis de una página: QR, OCR, clasificación y extracción de datos."""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import ocr as ocr_mod
from .catalogo import (TipoDocumento, cargar_catalogo, clasificar, digitos_ok, extraer, firmas_catalogo,
                       normalizar_comprobante, palabras_clave)
from .codigos import leer_codigo_imagen
from .config import Config
from .cuit import buscar_cuits, cuit_valido
from .imagen import rasterizar, rotar
from .modelos import TIPOS_ARCA, Pagina, formatear_numero
from .qr import buscar_qr_arca, leer_codigos_barras, leer_qr_arca

# Tolerante a errores de OCR en el rótulo: "BÚPLICADO", "C.IGINAL", etc.
_COPIAS = (("TRIPLICADO", re.compile(r"triplic|riplicad")),
           ("DUPLICADO", re.compile(r"duplic|uplicad")),
           ("ORIGINAL", re.compile(r"origin|iginal|rigina")))


def _buscar_copia(texto: str) -> str | None:
    n = ocr_mod.normalizar(texto)
    for nombre, rx in _COPIAS:
        if rx.search(n):
            return nombre
    return None

# Estado por proceso (cada proceso del pool carga el catálogo una sola vez).
_estado: dict = {}


def _iniciar(cfg: Config) -> None:
    firma = firmas_catalogo(cfg.catalogo)["*"]
    if _estado.get("cfg") is cfg and _estado.get("firma") == firma:
        return  # el catálogo se vuelve a leer si se sumó o corrigió un documento
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")  # Tesseract con varios hilos por proceso es más lento
    ocr_mod.configurar(cfg.tesseract_cmd)
    tipos = cargar_catalogo(cfg.catalogo, cfg.frases_emisor)
    _estado.update(cfg=cfg, firma=firma, tipos=tipos, claves=palabras_clave(tipos),
                   propio=next((t for t in tipos if t.propio), None))


def _detectar_copia(texto: str, img=None, idioma: str = "spa") -> str | None:
    """ORIGINAL / DUPLICADO está arriba al centro: primero se mira el comienzo del texto
    y, si no aparece, se hace OCR solo de la franja superior (más limpio)."""
    copia = _buscar_copia("\n".join(texto.splitlines()[:8]))
    if not copia and img is not None:
        h, w = img.shape
        franja = img[: int(h * 0.07), int(w * 0.2): int(w * 0.8)]
        for psm in (6, 7):
            copia = _buscar_copia(ocr_mod.texto(franja, idioma, psm))
            if copia:
                break
    return copia


def _orden_compra(encabezado: str | None, observaciones: str | None) -> str | None:
    """La orden de compra del encabezado, salvo que la del recuadro de observaciones muestre que el OCR le
    agregó o le comió una cifra (una sola de diferencia). Si dicen cosas muy distintas, vale el encabezado."""
    if not observaciones or encabezado == observaciones:
        return encabezado
    if not encabezado:
        return observaciones
    largo, corto = sorted((encabezado, observaciones), key=len, reverse=True)
    if len(largo) == len(corto) + 1 and any(largo[:i] + largo[i + 1:] == corto for i in range(len(largo))):
        return observaciones
    return encabezado


def _aplicar_extra(p: Pagina, texto: str, tipo: TipoDocumento | None, cfg: Config) -> None:
    if tipo is None:
        return
    datos = extraer(texto, tipo.campos_extra, cfg.puntos_de_venta)
    p.orden_compra = _orden_compra(datos.get("orden_compra"), datos.get("orden_compra_obs"))
    p.remitos = datos.get("remitos") or []
    p.entregar_en = (datos.get("entregar_en") or "").strip() or None
    p.cantidad = datos.get("cantidad")
    if not p.cliente and datos.get("razon_social"):
        p.cliente = datos["razon_social"].strip()
    if p.es_nota and datos.get("factura_ref"):
        p.factura_ref = datos["factura_ref"]
        p.ref_crudo = datos.get("factura_ref_crudo")
        d = re.sub(r"\D", "", p.ref_crudo or "")
        if len(d) == 12 and d.startswith("000") and int(d[:5]) in cfg.puntos_de_venta:
            # "FAC A000120002045": el sistema imprime el número cortado (falta el último dígito de 20451).
            p.factura_ref, p.ref_cortada = None, f"{int(d[:5]):04d}-{d[5:]}"


def _cuit_cliente(texto: str, cfg: Config) -> str | None:
    """El primer CUIT válido del texto que no sea el de la empresa."""
    return next((c for c in buscar_cuits(texto) if c != cfg.cuit_emisor), None)


def _releer_campo(pdf: Path, pagina: int, rot: int, campo, cfg: Config) -> list[str]:
    """OCR del campo con otras versiones de la imagen; devuelve las lecturas con los dígitos esperados."""
    import cv2
    lecturas = []
    alta = rotar(rasterizar(pdf, pagina, cfg.dpi_reintento), rot)
    base = rotar(rasterizar(pdf, pagina, cfg.dpi), rot)
    otsu = cv2.threshold(base, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    for img, psm in ((alta, 6), (otsu, 6), (base, 4), (alta, 4)):
        m = campo.regex.search(ocr_mod.texto(img, cfg.idioma_ocr, psm))
        if m and digitos_ok(campo, m.group(1)):
            lecturas.append(re.sub(r"\s+", " ", m.group(1)))
    return lecturas


def analizar_pagina(pdf: Path, pagina: int, archivo_rel: str, hash_: str, carpeta: str, cfg: Config,
                    a_fondo: bool = False) -> Pagina:
    """`a_fondo`: lectura más lenta y cuidadosa para las hojas dudosas (botón «Releer dudosas»): imagen con
    más resolución, las 4 rotaciones, el QR buscado aunque la hoja no parezca factura, y el número de
    factura de los documentos releído con otras imágenes también cuando no apareció."""
    _iniciar(cfg)
    tipos: list[TipoDocumento] = _estado["tipos"]
    propio: TipoDocumento | None = _estado["propio"]
    p = Pagina(archivo=archivo_rel, pagina=pagina, hash=hash_, carpeta=carpeta)

    dpi = cfg.dpi_reintento if a_fondo else cfg.dpi
    dpi_alto = int(cfg.dpi_reintento * 1.25) if a_fondo else cfg.dpi_reintento
    img = rasterizar(pdf, pagina, dpi)

    # 1. Intento rápido de QR (la mayoría de las facturas se resuelve acá).
    qr = buscar_qr_arca(img)
    metodo_qr = "QR" if qr else ""

    # 2. OCR con la rotación correcta.
    texto, rot = ocr_mod.ocr_pagina(img, cfg.idioma_ocr, _estado["claves"], todas=a_fondo)
    p.rotacion = rot
    p.texto_leido = texto  # no es un campo: no va a la caché; lo usa el asistente para no leer dos veces
    tipo = clasificar(texto, tipos)

    # 3. Si parece un comprobante propio (o no se sabe qué es), insistir con el QR.
    if not qr and (a_fondo or tipo is None or tipo.propio):
        recta = rotar(img, rot)
        qr, metodo_qr = leer_qr_arca(recta, lambda: rotar(rasterizar(pdf, pagina, dpi_alto), rot))

    if qr and qr.cuit.replace("-", "") == cfg.cuit_emisor:
        p.propio = True
        p.tipo = "comprobante_propio"
        p.tipo_cmp = qr.tipo_cmp
        p.tipo_nombre = TIPOS_ARCA.get(qr.tipo_cmp, f"Comprobante tipo {qr.tipo_cmp}")
        p.numero = formatear_numero(qr.pto_vta, qr.nro_cmp)
        p.fecha = qr.fecha
        p.importe = qr.importe
        p.cuit_receptor = qr.nro_doc_rec if cuit_valido(qr.nro_doc_rec) else _cuit_cliente(texto, cfg)
        p.cliente = cfg.clientes.get(p.cuit_receptor or "")
        p.metodo = metodo_qr
        p.confianza = 1.0 if metodo_qr == "QR" else 0.95
        p.copia = _detectar_copia(texto, rotar(img, rot), cfg.idioma_ocr)
        _aplicar_extra(p, texto, propio, cfg)
        p.cod_cliente = leer_codigo_imagen(rotar(img, rot), texto, cfg.idioma_ocr)
        return p

    if qr:  # QR de ARCA de otro emisor: no es nuestro.
        p.avisos.append(f"QR de ARCA de otro emisor (CUIT {qr.cuit})")

    if tipo is None:
        p.metodo = "OCR"
        p.confianza = 0.0
        p.avisos.append("No se pudo identificar el tipo de documento")
        return p

    p.tipo = tipo.id
    p.tipo_nombre = tipo.nombre
    p.metodo = "OCR"
    datos = extraer(texto, tipo.campos, cfg.puntos_de_venta)

    if tipo.propio:
        # Comprobante propio sin QR legible: número por OCR del campo "Comp Nro.".
        p.propio = True
        p.tipo_cmp = next((r["tipo_cmp"] for r in tipo.tipo_por_titulo
                           if ocr_mod.normalizar(r["contiene"]) in ocr_mod.normalizar(texto)), 1)
        p.tipo_nombre = TIPOS_ARCA.get(p.tipo_cmp, tipo.nombre)
        p.numero = datos.get("numero")
        p.fecha = datos.get("fecha")
        p.importe = datos.get("importe")
        p.copia = _detectar_copia(texto, rotar(img, rot), cfg.idioma_ocr)
        p.confianza = 0.7 if p.numero else 0.0
        if not p.numero:
            p.avisos.append("No se pudo leer el número del comprobante (ni QR ni OCR)")
        # Sin QR no hay CUIT del cliente: se busca en el texto (solo si cumple el dígito verificador).
        p.cuit_receptor = _cuit_cliente(texto, cfg)
        p.cliente = cfg.clientes.get(p.cuit_receptor or "")
        _aplicar_extra(p, texto, tipo, cfg)
        p.cod_cliente = leer_codigo_imagen(rotar(img, rot), texto, cfg.idioma_ocr)
        return p

    # Si el número de factura no tiene la cantidad de dígitos esperada, el OCR
    # probablemente se equivocó: se relee con otras versiones de la imagen.
    campo_ref = next((c for c in tipo.campos if c.nombre == "factura_ref"), None)
    if campo_ref and (not digitos_ok(campo_ref, datos.get("factura_ref_crudo"))
                      or (a_fondo and not datos.get("factura_ref"))):
        lecturas = _releer_campo(pdf, pagina, rot, campo_ref, cfg)
        if lecturas:
            elegido = max(set(lecturas), key=lecturas.count)
            datos["factura_ref"] = normalizar_comprobante(elegido, cfg.puntos_de_venta)
            datos["factura_ref_crudo"] = elegido
            p.avisos.append(f"Número releído con otra imagen ({len(lecturas)} lecturas)")
        elif datos.get("factura_ref"):
            p.avisos.append(f"Lectura dudosa del número de factura: '{datos.get('factura_ref_crudo')}'")

    p.otro = tipo.otro
    p.documento_de_recepcion = tipo.documento_de_recepcion
    p.factura_ref = datos.get("factura_ref")
    p.ref_crudo = datos.get("factura_ref_crudo")
    p.numero_propio = datos.get("numero_propio") or datos.get("numero_pie")
    p.sucursal = datos.get("sucursal")
    p.fecha_doc = datos.get("fecha_doc")
    p.cantidad = datos.get("cantidad")
    p.cifras_total = datos.get("cifras_total") or []
    p.orden_compra = datos.get("orden_compra")
    if p.factura_ref and p.factura_ref == p.numero_propio:
        p.factura_ref = p.ref_crudo = None  # se leyó el número del propio documento, no el de su factura
    if datos.get("hoja"):
        p.hoja = datos["hoja"].replace(" - ", "/")
    if tipo.codigo_barras:
        for cod in leer_codigos_barras(rotar(img, rot)):
            if re.fullmatch(r"\d{4}-\d{9}", cod):
                p.numero_propio = cod
                break
    p.confianza = 0.8 if p.factura_ref else 0.3
    if tipo.documento_de_recepcion and not p.factura_ref and campo_ref is not None:
        p.avisos.append("No se pudo leer el número de factura del documento")
    return p
