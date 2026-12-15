"""Factura escaneada otra vez en una tanda posterior: lo nuevo va al PDF que ya existía.

Ejemplo: el 11/12 se escaneó la factura sola y el 13/12 se escanea de nuevo con el parte de recepción
que llegó después. En vez de quedar dos PDF de la misma factura, el parte se agrega al final del PDF
del 11/12 (la "tanda dueña"). Solo se agrega lo que no estaba: documentos con otro número propio y
copias que no tenía (si ya tenía el ORIGINAL, otro ORIGINAL no se agrega).

Todo queda anotado en <salida>/.agregados.json:

    {"0012-00050101": {"tanda": "Escaneo 2026-12-11", "ruta": "2026-12-10/CLIENTE/0012-00050101.pdf",
                       "base": 1, "docs_base": "...", "motivo_base": "...",
                       "aportes": {"Escaneo 2026-12-13": {"paginas": [{"archivo": "D:/Escaneos/x.pdf",
                                   "pagina": 0, "rotacion": 90}], "descripcion": ["Parte ... 15-..."]}}}}

El PDF de la tanda dueña se rearma siempre desde sus `base` hojas propias más todos los aportes, así
que rehacer cualquiera de las dos tandas da el mismo resultado. Los escaneos originales solo se leen.
"""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path

import pymupdf

ARCHIVO = ".agregados.json"


def leer(salida: Path) -> dict:
    try:
        return json.loads((Path(salida) / ARCHIVO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def guardar(salida: Path, datos: dict) -> None:
    ruta = Path(salida) / ARCHIVO
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ruta)


def es_agregada(fila: dict, tanda: str, datos: dict) -> bool:
    """Fila de una tanda cuya factura se agregó al PDF de otra tanda (no es la dueña). Las facturas de
    todas las tandas están en «Facturas por día», así que la ruta no alcanza: lo dice el registro."""
    dueña = datos.get(fila.get("numero", ""), {}).get("tanda")
    return dueña is not None and dueña != tanda


def _paginas(pdf: Path) -> int:
    with pymupdf.open(pdf) as d:
        return d.page_count


def rearmar(salida: Path, numero: str, entrada: dict, aviso=print) -> None:
    """Rearma el PDF de la tanda dueña: sus hojas propias y, al final, las de las otras tandas."""
    ruta = Path(salida) / entrada["tanda"] / entrada["ruta"]
    if not ruta.exists():
        return
    base = entrada.get("base") or 0
    nuevo = pymupdf.open()
    abiertos: dict[str, pymupdf.Document] = {}
    try:
        with pymupdf.open(ruta) as actual:
            if base > 0:
                nuevo.insert_pdf(actual, from_page=0, to_page=min(base, actual.page_count) - 1)
        for tanda in sorted(entrada.get("aportes", {})):
            for p in entrada["aportes"][tanda]["paginas"]:
                src = abiertos.get(p["archivo"])
                if src is None:
                    if not Path(p["archivo"]).exists():
                        aviso(f"  No se encuentra {p['archivo']} (aporte de la tanda «{tanda}» a {numero}).")
                        continue
                    src = abiertos[p["archivo"]] = pymupdf.open(p["archivo"])
                nuevo.insert_pdf(src, from_page=p["pagina"], to_page=p["pagina"])
                hoja = nuevo[-1]
                hoja.set_rotation((hoja.rotation + p.get("rotacion", 0)) % 360)
        tmp = ruta.with_name("~" + ruta.name)
        nuevo.save(tmp, garbage=3, deflate=True)
    finally:
        nuevo.close()
        for d in abiertos.values():
            d.close()
    tmp.replace(ruta)


def _texto_aportes(entrada: dict) -> tuple[list[str], list[str]]:
    docs, notas = [], []
    for tanda in sorted(entrada.get("aportes", {})):
        a = entrada["aportes"][tanda]
        docs += [f"{d} (tanda {tanda})" for d in a.get("descripcion", [])]
        if a.get("paginas"):
            n = len(a["paginas"])
            notas.append(f"Se le agregaron {n} hoja{'s' * (n != 1)} escaneada{'s' * (n != 1)} en la tanda «{tanda}».")
    return docs, notas


def anotar_en_indice(salida: Path, tanda: str, datos: dict) -> None:
    """Completa las filas del índice de la tanda dueña con lo que se le agregó (documentos y motivo)."""
    propias = {n: e for n, e in datos.items() if e.get("tanda") == tanda}
    indice = Path(salida) / tanda / "indice.csv"
    if not propias or not indice.exists():
        return
    with open(indice, encoding="utf-8-sig", newline="") as fh:
        lector = csv.DictReader(fh, delimiter=";")
        columnas, filas = lector.fieldnames or [], list(lector)
    for f in filas:
        e = propias.get(f.get("numero", ""))
        if e is None:
            continue
        docs, notas = _texto_aportes(e)
        f["documentos_asociados"] = " | ".join(x for x in [e.get("docs_base", "")] + docs if x)
        f["motivo"] = " / ".join(x for x in [e.get("motivo_base", "")] + notas if x)
    tmp = indice.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=columnas, delimiter=";")
        w.writeheader()
        w.writerows(filas)
    tmp.replace(indice)


def registrar_dueña(salida: Path, tanda: str, res, rutas: dict, filas: dict[str, dict], aviso=print) -> None:
    """Después de exportar una tanda: si alguna de sus facturas ya tenía hojas agregadas desde otras
    tandas, se rearma su PDF con ellas. Si la factura ya no está bien en esta tanda (ahora tiene
    problemas o desapareció), se olvida: las otras tandas se rehacen solas y arman su propio PDF."""
    datos = leer(salida)
    propias = {n for n, e in datos.items() if e.get("tanda") == tanda}
    if not propias:
        return
    destino = Path(salida) / tanda
    ok = {g.numero: g for g in res.grupos if not g.tiene_problemas and not g.es_nota and not g.agregado_a}
    for numero in propias:
        g = ok.get(numero)
        ruta = rutas["grupos"].get(id(g)) if g else None
        if ruta is None:
            datos.pop(numero)
            continue
        fila = filas.get(numero, {})
        datos[numero].update(ruta=Path(os.path.relpath(ruta, destino)).as_posix(), base=_paginas(ruta),
                             docs_base=fila.get("documentos_asociados", ""), motivo_base=fila.get("motivo", ""))
        rearmar(salida, numero, datos[numero], aviso)
    guardar(salida, datos)
    anotar_en_indice(salida, tanda, datos)


def unir_con_otras_tandas(res, salida: Path, tanda: str, entrada: Path, facturas_otras, aviso=print) -> None:
    """Antes de exportar una tanda: cada factura sin problemas que ya está (sin problemas) en otra tanda
    se marca para ir al PDF de esa tanda, con solo las hojas que le faltan. Las que tienen problemas
    siguen en Otros, con una observación que dice dónde está la otra."""
    from .reportar import _desc_doc  # evita la importación circular

    datos = leer(salida)
    otras: dict[str, tuple[str, dict]] = {}
    for t, fila in facturas_otras:
        if fila.get("estado") == "OK" and not es_agregada(fila, t, datos) and fila.get("numero"):
            otras.setdefault(fila["numero"], (t, fila))
    tocadas = set()
    for g in res.grupos:
        if g.es_nota or g.numero not in otras:
            continue
        dueña, fila = otras[g.numero]
        if g.tiene_problemas:
            g.observaciones.append(f"Esta factura ya está en la tanda «{dueña}» ({fila.get('ruta_salida', '')}).")
            continue
        e = datos.get(g.numero)
        if e is None or e.get("tanda") != dueña:
            ruta_dueña = Path(salida) / dueña / fila.get("ruta_salida", "")
            if not ruta_dueña.is_file():
                continue  # sin el PDF de la otra tanda no hay dónde agregar: queda como siempre
            e = {"tanda": dueña, "ruta": Path(fila["ruta_salida"]).as_posix(), "base": _paginas(ruta_dueña),
                 "docs_base": fila.get("documentos_asociados") or "", "motivo_base": fila.get("motivo", ""),
                 "aportes": {}}
        # Lo que ya tiene el PDF: lo propio de la tanda dueña y lo que agregaron otras tandas (no esta).
        ajenos = [d for t, a in e["aportes"].items() if t != tanda for d in a.get("descripcion", [])]
        copias_previas = set((fila.get("copias") or "").split(" + ")) | {
            d[6:] for d in ajenos if d.startswith("copia ")}
        docs_previos = " | ".join([e["docs_base"]] + ajenos)
        nuevas, descripcion = [], []
        for p in g.copias:
            if (p.copia or "sin indicar") not in copias_previas:
                nuevas.append(p)
                copias_previas.add(p.copia or "sin indicar")
                descripcion.append(f"copia {p.copia or 'sin indicar'}")
        for d in g.documentos:
            n = d.principal.numero if d.principal.propio else d.principal.numero_propio
            if n and n in docs_previos:
                continue
            nuevas.extend(d.paginas)
            descripcion.append(_desc_doc(d))
        aporte = {"paginas": [{"archivo": str(Path(entrada) / p.archivo), "pagina": p.pagina,
                               "rotacion": p.rotacion} for p in nuevas],
                  "descripcion": descripcion}
        if e["aportes"].get(tanda) != aporte or datos.get(g.numero) is not e:
            e["aportes"][tanda] = aporte
            datos[g.numero] = e
            tocadas.add(g.numero)
        g.agregado_a = (dueña, e["ruta"])
        if nuevas:
            g.observaciones.append(
                f"Ya se había escaneado en la tanda «{dueña}»: se agregó a ese PDF lo que no tenía "
                f"({', '.join(descripcion)}).")
        else:
            g.observaciones.append(f"Ya se había escaneado en la tanda «{dueña}» con todo lo que trae ahora: "
                                   "no se agregó nada.")
    # Documentos que una persona indicó que van con una factura de otra tanda: se agregan a ese PDF.
    a_mano: dict[str, list] = {}
    for d in res.sin_asignar:
        ref = d.principal.factura_ref
        if d.metodo_vinculo == "a_mano" and ref in otras:
            a_mano.setdefault(ref, []).append(d)
    for numero, docs in a_mano.items():
        dueña, fila = otras[numero]
        ruta_dueña = Path(salida) / dueña / fila.get("ruta_salida", "")
        e = datos.get(numero)
        if e is None or e.get("tanda") != dueña:
            if not ruta_dueña.is_file():
                continue
            e = {"tanda": dueña, "ruta": Path(fila["ruta_salida"]).as_posix(), "base": _paginas(ruta_dueña),
                 "docs_base": fila.get("documentos_asociados") or "", "motivo_base": fila.get("motivo", ""),
                 "aportes": {}}
        aporte = {"paginas": [{"archivo": str(Path(entrada) / q.archivo), "pagina": q.pagina, "rotacion": q.rotacion}
                              for d in docs for q in d.paginas],
                  "descripcion": [f"{_desc_doc(d)} (a mano)" for d in docs]}
        if e["aportes"].get(tanda) != aporte or datos.get(numero) is not e:
            e["aportes"][tanda] = aporte
            datos[numero] = e
            tocadas.add(numero)
        for d in docs:
            res.sin_asignar.remove(d)
            res.observaciones.append(f"{_desc_doc(d)}: se indicó a mano que va con la factura {numero}; "
                                     f"se agregó a su PDF en la tanda «{dueña}».")
        res.agregados_a_mano[numero] = dueña
    # Aportes de esta tanda que ya no corresponden (se rehízo y cambió): se sacan.
    marcadas = {g.numero for g in res.grupos if g.agregado_a} | set(res.agregados_a_mano)
    for numero, e in datos.items():
        if tanda in e.get("aportes", {}) and numero not in marcadas:
            e["aportes"].pop(tanda)
            tocadas.add(numero)
    if tocadas:
        guardar(salida, datos)
        for numero in tocadas:
            rearmar(salida, numero, datos[numero], aviso)
        for dueña in {datos[n]["tanda"] for n in tocadas}:
            anotar_en_indice(salida, dueña, datos)


def aportes_vigentes(manifiesto: dict, salida: Path, tanda: str) -> bool:
    """Lo que esta tanda agregó a otras sigue anotado (si la tanda dueña se rehízo y la factura ya no está
    bien ahí, hay que rehacer esta para que arme su propio PDF)."""
    marcadas = manifiesto.get("agregados") or {}
    if not marcadas:
        return True
    datos = leer(salida)
    return all(datos.get(n, {}).get("tanda") == d and tanda in datos[n].get("aportes", {})
               for n, d in marcadas.items())
