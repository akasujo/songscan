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
import re
from dataclasses import dataclass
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
    """Lo que escribe la persona ("50101", "12-50101", "0012-00050101", "A0001200050101") en formato
    0012-000NNNNN. Sin punto de venta se usa el principal (el primero de config.yaml)."""
    t = _sin_prefijo(texto)
    digitos = re.sub(r"\D", "", t)
    if not digitos or re.search(r"[^\d\s.\-/]", t):
        return None
    if "-" not in t and len(digitos) <= 8 and puntos_de_venta:
        t = f"{puntos_de_venta[0]}-{digitos}"
    return normalizar_comprobante(t, puntos_de_venta)


def _sin_prefijo(texto: str | None) -> str:
    """Saca lo que se suele copiar delante del número: "FAC A", "NC", "A", espacios."""
    t = (texto or "").strip()
    return re.sub(r"^(?:(?:fac\w*|nc|nd|n\.?\s?c\.?|n\.?\s?d\.?)\s*)?[abcem]?\s*(?=\d)", "", t,
                  flags=re.IGNORECASE)


@dataclass
class Resolucion:
    numero: str | None = None   # el número completo que se va a guardar
    error: str = ""             # no se puede guardar así (se explica qué escribir)
    aviso: str = ""             # se puede guardar, pero conviene confirmarlo


def _ultimos8(n: str) -> int | None:
    d = re.sub(r"\D", "", n)[-8:]
    return int(d) if d else None


def resolver(texto: str, conocidas: dict[str, str], puntos_de_venta: list[int]) -> Resolucion:
    """Interpreta el número de factura que escribió una persona, a prueba de errores.

    `conocidas`: número de factura -> tanda donde está (todas las tandas procesadas). Con los últimos
    números alcanza si hay una sola factura que termina así; si hay varias, se pide el número completo.
    """
    crudo = (texto or "").strip()
    t = _sin_prefijo(crudo)
    digitos = re.sub(r"\D", "", t)
    if not digitos:
        return Resolucion(error=f"«{crudo}» no es un número de factura. Escribí solo los números, por ejemplo 50101.")
    if re.search(r"[^\d\s.\-/]", t):
        return Resolucion(error=f"«{crudo}» tiene letras en el medio. Escribí solo los números, por ejemplo 50101.")
    if len(digitos.lstrip("0")) < 3:
        return Resolucion(error=f"«{crudo}» es muy corto. Escribí por lo menos los últimos 3 números de la factura.")
    if len(digitos) > 13:
        return Resolucion(error=f"«{crudo}» tiene demasiados números. Un número de factura es como 0012-00050101.")
    if "-" not in t and len(digitos) <= 8:
        corto = int(digitos)
        iguales = sorted(n for n in conocidas if _ultimos8(n) == corto)
        if len(iguales) == 1:
            return Resolucion(numero=iguales[0])
        if len(iguales) > 1:
            return Resolucion(error=(f"Hay {len(iguales)} facturas que terminan en {corto}: {', '.join(iguales)}. "
                                     "Escribí el número completo (por ejemplo 0013-00000204)."))
        if not iguales:
            # "2045" cuando la factura es 20451: el número quedó cortado (como lo imprime Tango en las NC).
            empiezan = sorted(n for n in conocidas if str(_ultimos8(n) or "").startswith(str(corto))
                              and len(str(_ultimos8(n))) == len(str(corto)) + 1)
            if empiezan:
                return Resolucion(error=(f"No hay ninguna factura {corto}. ¿Quisiste decir "
                                         f"{' o '.join(str(_ultimos8(n)) for n in empiezan)}? Escribí el número completo."))
    n = numero(t, puntos_de_venta)
    if n is None:
        return Resolucion(error=f"«{crudo}» no parece un número de factura (por ejemplo 0012-00050101).")
    if n not in conocidas:
        return Resolucion(numero=n, aviso=(f"La factura {n} no está en ninguna tanda procesada (puede que todavía "
                                            "no se haya escaneado)."))
    return Resolucion(numero=n)


def combinar(previa: dict | None, cambio: dict, quitar: tuple = ()) -> dict:
    """Suma un cambio a lo ya corregido de esa hoja (una hoja puede tener número y factura).
    "otro" reemplaza todo; `quitar` deshace solo esas correcciones. Vacío = se borra la corrección."""
    base = {k: v for k, v in (previa or {}).items() if k != "cuando"}
    for k in quitar:
        base.pop(k, None)
    if cambio.get("otro"):
        return {"otro": True}
    if cambio:
        base.pop("otro", None)
    base.update(cambio)
    return base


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
        else:
            cambio = False
            if c.get("numero") and p.propio:
                if p.numero and p.numero != c["numero"]:
                    p.avisos.append(f"El número se leyó «{p.numero}» y se corrigió a mano a {c['numero']}.")
                p.numero = c["numero"]
                p.tipo_cmp = p.tipo_cmp or 1
                cambio = True
            if c.get("factura") and not p.es_factura:
                p.factura_ref, p.ref_cortada = c["factura"], None
                cambio = True
            if not cambio:
                continue
        p.a_mano = True
        p.avisos.append(f"Corregido a mano el {c.get('cuando', '')}")
        n += 1
    return n


def para_corregir(res, rutas: dict, destino: Path) -> dict:
    """Todo lo que la ventana permite corregir en una tanda (se guarda en <tanda>/.para_corregir.json):

    - "numero": el número de una factura o nota (ilegible o mal leído). También se puede mandar a Otros.
    - "factura": con qué factura va un documento (remito, parte, OC…) o qué factura corrige una nota.

    Lo que tiene problemas va con `problema` y la ventana lo muestra primero; el resto también está, para
    corregir lo que el programa juntó mal sin avisar.
    """
    import os
    from .reportar import _desc_doc

    def rel(r):
        return os.path.relpath(r, destino) if r else ""

    def claves(paginas):
        return [clave(q) for q in paginas]

    def hoja(paginas) -> str:
        """En qué archivo y hoja está, para encontrar el papel ("x.pdf, hoja 3")."""
        q = paginas[0]
        nombre = Path(q.archivo).name
        return f"{nombre}, hoja {q.pagina + 1}" + (f" (y {len(paginas) - 1} más)" if len(paginas) > 1 else "")

    def a_mano(paginas):
        return any(q.a_mano for q in paginas)

    def numeros(*textos) -> str:
        return " ".join(re.sub(r"\D", "", n) for x in textos for n in re.findall(r"\d[\d\-]*", x or ""))

    facturas = [g.numero for g in res.grupos if not g.es_nota and g.factura.numero]

    def posibles(d) -> list[str]:
        """Las facturas que pueden ser, para elegir sin escribir: la que indica el papel y, si el número
        salió cortado ("0012-0002045…"), todas las que empiezan así."""
        out = [q.factura_ref for q in d.paginas if q.factura_ref]
        for q in d.paginas:
            if q.ref_cortada:
                pre = re.sub(r"\D", "", q.ref_cortada)
                out += [n for n in facturas if re.sub(r"\D", "", n).startswith(pre)]
        return list(dict.fromkeys(out))

    def doc_item(d, pdf, actual: str, factura_de: str, sugerida: str = "") -> dict:
        p = d.principal
        desc = "Hoja sin identificar" if p.tipo == "desconocido" else _desc_doc(d)
        return {"tipo": "factura", "que": "nota" if p.es_nota else "documento", "descripcion": desc,
                "problema": d.problema or "", "sugeridas": [n for n in posibles(d) if n != actual],
                "leido": p.ref_crudo or "", "actual": actual, "sugerida": sugerida, "pdf": rel(pdf),
                "factura_de": factura_de, "claves": claves(d.paginas), "a_mano": a_mano(d.paginas),
                "hoja": hoja(d.paginas),
                "buscar": numeros(_desc_doc(d), actual, p.ref_crudo, p.numero_propio, factura_de)}

    items = []
    for g in res.grupos:
        pdf = rutas["grupos"].get(id(g))
        f = g.factura
        sin_numero = not f.numero
        nombre = f.tipo_nombre or "Comprobante"
        if g.es_nota:
            ref = next((q.factura_ref for q in g.copias if q.factura_ref), None)
            corto = next((q.ref_cortada for q in g.copias if q.ref_cortada), None)
            actual = ref or (f"{corto}…" if corto else "")
            problema = next((x for x in g.problemas if "factura" in x), "")
            items.append({"tipo": "factura", "que": "nota", "descripcion": f"{nombre} {f.numero or '(sin número)'}",
                          "problema": problema, "leido": f.ref_crudo or "", "actual": actual, "sugerida": "",
                          "pdf": rel(pdf), "factura_de": g.numero, "claves": claves(g.copias),
                          "a_mano": a_mano(g.copias), "hoja": hoja(g.copias), "buscar": numeros(g.numero, actual, f.ref_crudo)})
        items.append({"tipo": "numero", "que": "nota" if g.es_nota else "factura",
                      "descripcion": f"{nombre} {f.numero or '(no se pudo leer el número)'}",
                      "problema": next((x for x in g.problemas if "número" in x), "") if sin_numero else "",
                      "leido": "", "actual": f.numero or "", "sugerida": "", "pdf": rel(pdf),
                      "factura_de": g.numero, "claves": claves(g.copias), "a_mano": a_mano(g.copias),
                      "hoja": hoja(g.copias), "qr": any((q.metodo or "").startswith("QR") for q in g.copias),
                      "buscar": numeros(g.numero, *(q.orden_compra for q in g.copias))})
        for d in g.documentos:
            items.append(doc_item(d, pdf, g.numero, g.numero))
    for d in res.sin_asignar:
        items.append(doc_item(d, rutas["documentos"].get(id(d)), "", "", d.principal.factura_ref or ""))
    for d in res.otros:
        it = doc_item(d, rutas["documentos"].get(id(d)), "", "")
        it["en_otros"] = True
        if d.principal.es_factura:  # una factura que se mandó a Otros a mano: se puede volver atrás
            it.update(tipo="numero", que="factura", actual=d.principal.numero or "")
        items.append(it)
    return {"items": items}
