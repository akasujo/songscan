"""Correcciones a mano hechas desde la ventana (o a mano en el JSON).

Cuando el programa no puede saber a qué factura va un documento (número ilegible, otro número, sin
factura en el lote) o no puede leer el número de una factura, una persona lo indica en la ventana
(botón «Corregir…»). Se guarda en <salida>/.correcciones.json, por página escaneada:

    {"<hash del archivo>#<página>": {"factura": "0012-00050101", "cuando": "2026-12-14 10:31"},
     "<hash>#0": {"numero": "0012-00050107", ...},   # número de una factura que no se pudo leer
     "<hash>#0": {"otro": true, ...}}                # no va con ninguna factura (queda en Otros)

La clave es el contenido del archivo (no su nombre ni su tanda): la corrección vale aunque se rehaga
la tanda o se mueva el archivo. Los escaneos originales no se tocan. Al cambiar las correcciones de
una tanda, la tanda se rehace sola (huella en el manifiesto).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

from .catalogo import normalizar_comprobante
from .modelos import Pagina

ARCHIVO = ".correcciones.json"
PARA_CORREGIR = ".para_corregir.json"


def clave(p: Pagina) -> str:
    return f"{p.hash}#{p.pagina}"


def leer(salida: Path) -> dict:
    try:
        return json.loads((Path(salida) / ARCHIVO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def guardar(salida: Path, nuevas: dict[str, dict]) -> None:
    """Suma (o reemplaza) correcciones. Un valor vacío ({}) borra la corrección de esa página."""
    datos = leer(salida)
    cuando = datetime.now().strftime("%Y-%m-%d %H:%M")
    for k, v in nuevas.items():
        if v:
            datos[k] = {**v, "cuando": cuando}
        else:
            datos.pop(k, None)
    ruta = Path(salida) / ARCHIVO
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ruta)


def firma(datos: dict, hashes: list[str]) -> str:
    """Huella de las correcciones que tocan a los archivos de una tanda (sin la fecha)."""
    propias = {k: {c: x for c, x in v.items() if c != "cuando"} for k, v in sorted(datos.items())
               if k.split("#")[0] in set(hashes)}
    if not propias:
        return ""
    return hashlib.sha1(json.dumps(propias, sort_keys=True).encode()).hexdigest()[:16]


def numero(texto: str, puntos_de_venta: list[int]) -> str | None:
    """Lo que escribe la persona ("50101", "12-50101", "0012-00050101") en formato 0012-000NNNNN."""
    t = (texto or "").strip()
    if not t or not any(c.isdigit() for c in t):
        return None
    if "-" not in t and len(t) <= 8 and len(puntos_de_venta) == 1:
        t = f"{puntos_de_venta[0]}-{t}"
    return normalizar_comprobante(t, puntos_de_venta)


def aplicar(paginas: list[Pagina], datos: dict) -> int:
    """Aplica las correcciones a las páginas ya analizadas. Devuelve cuántas páginas cambió."""
    n = 0
    for p in paginas:
        c = datos.get(clave(p))
        if not c:
            continue
        if c.get("otro"):
            p.otro, p.documento_de_recepcion = True, False
            p.tipo_nombre = f"{p.tipo_nombre} (no va con ninguna factura, indicado a mano)"
        elif c.get("numero") and p.propio:
            p.numero = c["numero"]
            p.tipo_cmp = p.tipo_cmp or 1
        elif c.get("factura") and not p.es_factura:
            p.factura_ref = c["factura"]
        else:
            continue
        p.a_mano = True
        p.avisos.append(f"Corregido a mano el {c.get('cuando', '')}")
        n += 1
    return n


def para_corregir(res, rutas: dict, destino: Path) -> dict:
    """Lo que la ventana ofrece corregir en una tanda: documentos con problema o sin asociar, y facturas
    sin número legible. Se guarda en <tanda>/.para_corregir.json."""
    import os
    from .reportar import _desc_doc

    def rel(r):
        return os.path.relpath(r, destino) if r else ""

    def doc_item(d, pdf, sugerida: str) -> dict:
        return {"tipo": "documento", "descripcion": _desc_doc(d), "problema": d.problema or "",
                "leido": d.principal.ref_crudo or "", "sugerida": sugerida, "pdf": rel(pdf),
                "claves": [clave(q) for q in d.paginas]}

    items = []
    for g in res.grupos:
        if not g.tiene_problemas:
            continue
        pdf = rutas["grupos"].get(id(g))
        if g.numero.startswith(("SIN NUMERO", "NC SIN NUMERO", "ND SIN NUMERO")):
            items.append({"tipo": "factura", "descripcion": g.factura.tipo_nombre, "problema": g.problemas[0],
                          "leido": "", "sugerida": "", "pdf": rel(pdf), "factura_de": g.numero,
                          "claves": [clave(q) for q in g.copias]})
        for d in g.documentos:
            if d.problema:
                items.append({**doc_item(d, pdf, g.numero), "factura_de": g.numero})
    for d in res.sin_asignar:
        items.append({**doc_item(d, rutas["documentos"].get(id(d)), d.principal.factura_ref or ""),
                      "factura_de": ""})
    return {"items": items}
