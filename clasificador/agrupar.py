"""Agrupación de cada factura con sus documentos asociados.

Trabaja solo con los datos ya extraídos (lista de Pagina en orden de escaneo),
sin volver a mirar imágenes: así se puede testear rápido y por separado.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from .catalogo import TipoDocumento, numero_corto
from .modelos import TIPOS_NC, Documento, Grupo, Pagina

ORDEN_COPIA = {"ORIGINAL": 0, "DUPLICADO": 1, "TRIPLICADO": 2}


@dataclass
class Resultado:
    grupos: list[Grupo] = field(default_factory=list)
    sin_asignar: list[Documento] = field(default_factory=list)   # documentos que no se pudieron asociar
    otros: list[Documento] = field(default_factory=list)         # p. ej. listados (no son de una operación)
    observaciones: list[str] = field(default_factory=list)
    agregados_a_mano: dict[str, str] = field(default_factory=dict)  # factura -> tanda a cuyo PDF se agregó


def tanda(p: Pagina) -> str:
    """Prefijo de fecha y hora del escáner: cada tanda de escaneo tiene el suyo."""
    return PurePosixPath(p.archivo).stem.split("_")[0]


def _heredar_por_archivo(paginas: list[Pagina]) -> None:
    """Las páginas siguientes de un mismo PDF que no se identificaron toman el tipo de la primera."""
    primera: dict[str, Pagina] = {}
    for p in paginas:
        if p.pagina == 0:
            primera[p.archivo] = p
        elif p.tipo == "desconocido" and p.archivo in primera:
            base = primera[p.archivo]
            if base.otro or base.documento_de_recepcion:
                p.tipo, p.tipo_nombre = base.tipo, base.tipo_nombre
                p.otro, p.documento_de_recepcion = base.otro, base.documento_de_recepcion
                p.avisos.append("Tipo tomado de la primera página del mismo archivo")


def _mail_con_orden_de_compra(paginas: list[Pagina]) -> None:
    """Mail impreso cuya hoja siguiente (del mismo PDF) es la orden de compra que el mail manda (Tamash:
    "Les dejo el print de la OC correspondiente", en la 2.ª hoja): la 1.ª hoja es parte de esa orden, no
    un "otro" suelto."""
    for p, q in zip(paginas, paginas[1:]):
        if (p.tipo == "mail_impreso" and q.tipo.startswith("orden_compra") and q.numero_propio
                and q.archivo == p.archivo and q.pagina == p.pagina + 1 and not p.a_mano):
            p.tipo, p.tipo_nombre, p.otro = q.tipo, q.tipo_nombre, False
            p.numero_propio, p.orden_compra = q.numero_propio, q.orden_compra
            p.avisos.append("Mail con la orden de compra en la hoja siguiente")


def _unir_hojas(docs: list[tuple[Pagina, Grupo | None]]) -> list[tuple[Documento, Grupo | None]]:
    """Une las hojas consecutivas de un mismo documento (mismo tipo y mismo N° propio)."""
    out: list[tuple[Documento, Grupo | None]] = []
    for p, ctx in docs:
        if out:
            prev_doc, prev_ctx = out[-1]
            q = prev_doc.paginas[-1]
            if (q.tipo == p.tipo and q.numero_propio and q.numero_propio == p.numero_propio
                    and not p.propio and tanda(q) == tanda(p)):
                prev_doc.paginas.append(p)
                continue
        out.append((Documento([p]), ctx))
    return out


def _referencia(doc: Documento) -> tuple[str | None, list[str]]:
    refs = [p.factura_ref for p in doc.paginas if p.factura_ref]
    distintos = sorted(set(refs))
    return (refs[0] if refs else None), distintos


def _falta_un_digito(crudo: str | None, numero: str) -> bool:
    """True si lo leído es el número de la factura con exactamente un dígito de menos.

    Ej.: el parte dice "120004301" y la factura es 0012-00044301 ("1200044301").
    Es un error de tipeo del cliente, distinto de un número cambiado (31304 por 31404).
    """
    if not crudo:
        return False
    d = re.sub(r"\D", "", crudo)
    pv, nro = (int(x) for x in numero.split("-"))
    for esperado in (f"{pv}{nro:08d}", f"{pv:04d}{nro:08d}", f"{pv:02d}{nro:08d}"):
        if len(d) == len(esperado) - 1 and any(esperado[:i] + esperado[i + 1:] == d for i in range(len(esperado))):
            return True
    return False



def _por_numero_cortado(doc: Documento, ctx: Grupo | None, grupos: dict[str, Grupo]
                        ) -> tuple[Grupo, bool] | None:
    """Factura de una nota cuyo número de factura salió impreso sin el último dígito. Si hay una sola
    factura en el lote que empieza así, esa; si hay varias y una es la escaneada justo antes, esa pero
    dudosa (a revisar); si no, ninguna."""
    corto = next((q.ref_cortada for q in doc.paginas if q.ref_cortada), None)
    if not corto:
        return None
    pv, nro = corto.split("-")
    candidatas = [g for n, g in grupos.items() if n.startswith(pv + "-") and n.split("-")[1][:-1] == nro]
    if len(candidatas) == 1:
        return candidatas[0], False
    if ctx in candidatas:
        return ctx, True
    return None


def _grupo_por_remito(doc: Documento, tipo: TipoDocumento | None, ref: str | None,
                      por_remito: dict[str, Grupo], por_oc: dict[str, list[Grupo]]
                      ) -> tuple[Grupo, str, bool] | None:
    """La factura de un remito propio, que no dice a qué factura pertenece: la que lo lista (con los
    últimos dígitos) o, si no, la única del lote con su misma orden de compra. Devuelve el grupo, una
    observación y si es dudoso (el remito indica otra factura: va a revisar)."""
    if tipo is None:
        return None
    p = doc.principal
    nombre = f"{p.tipo_nombre} {p.numero_propio or ''}".strip()
    g, como = None, ""
    if tipo.regla_vinculo("remitos_de_la_factura"):
        g = next((por_remito[numero_corto(q.numero_propio)] for q in doc.paginas
                  if q.numero_propio and numero_corto(q.numero_propio) in por_remito), None)
    if g is None and tipo.regla_vinculo("orden_compra"):
        oc = next((q.orden_compra for q in doc.paginas if q.orden_compra), None)
        candidatas = por_oc.get(oc or "", [])
        if len(candidatas) == 1:
            g = candidatas[0]
            # Solo se anota si la factura lista sus remitos y este no está (si no lista ninguno, es lo normal).
            if tipo.regla_vinculo("remitos_de_la_factura") and any(q.remitos for q in g.copias):
                como = f"{nombre}: no figura en la factura; se asoció por la orden de compra {oc}."
    if g is None:
        return None
    if ref and ref != g.numero:
        return g, f"{nombre}: corresponde a la factura {g.numero}, pero indica la factura {ref}.", True
    return g, como, False


def _nota_sola(doc: Documento, ref: str | None, notas: dict[str, Grupo], res: Resultado) -> None:
    """Una nota de crédito o débito propia sin su factura en el lote es una operación aparte.
    Sus copias (ORIGINAL y DUPLICADO) van juntas en un mismo PDF, "NC 0012-000NNNNN"."""
    p = doc.principal
    sigla = "NC" if p.tipo_cmp in TIPOS_NC else "ND"
    clave = f"{sigla} {p.numero}" if p.numero else f"{sigla} SIN NUMERO - {PurePosixPath(p.archivo).stem}"
    g = notas.get(clave)
    if g is None:
        g = notas[clave] = Grupo(numero=clave)
        res.grupos.append(g)
    g.copias.extend(doc.paginas)
    if ref:
        texto = f"Corrige la factura {ref}, que no está en este lote."
        if texto not in g.observaciones:
            g.observaciones.append(texto)
    elif any(q.ref_cortada for q in doc.paginas):
        corto = next(q.ref_cortada for q in doc.paginas if q.ref_cortada)
        texto = (f"Corrige la factura {corto}… (el número sale impreso sin el último dígito), que no está en "
                 "este lote.")
        if texto not in g.observaciones:
            g.observaciones.append(texto)
    elif not g.problemas:
        g.problemas.append(f"{p.tipo_nombre}: no se pudo leer a qué factura corresponde.")
    if not p.numero and "No se pudo leer el número de la nota." not in g.problemas:
        g.problemas.append("No se pudo leer el número de la nota.")


def agrupar(paginas: list[Pagina], tipos: list[TipoDocumento], pistas_carpeta: dict | None = None,
            tolerar_digito_faltante: bool = True) -> Resultado:
    res = Resultado()
    tipos_por_id = {t.id: t for t in tipos}
    _heredar_por_archivo(paginas)
    _mail_con_orden_de_compra(paginas)

    grupos: dict[str, Grupo] = {}
    notas: dict[str, Grupo] = {}
    pendientes: list[tuple[Pagina, Grupo | None]] = []
    actual: Grupo | None = None

    # 1. Facturas, en orden de escaneo. Cada documento recuerda qué factura venía antes (contexto).
    for p in paginas:
        if actual is not None and tanda(actual.copias[-1]) != tanda(p):
            actual = None  # el contexto no cruza de una tanda de escaneo a otra
        if p.otro:  # también una factura que una persona marcó como «no va con ninguna» (correcciones)
            res.otros.append(Documento([p]))
        elif p.es_factura:
            if p.numero:
                g = grupos.get(p.numero)
                if g is None:
                    g = grupos[p.numero] = Grupo(numero=p.numero)
                    res.grupos.append(g)
                g.copias.append(p)
            else:
                g = Grupo(numero=f"SIN NUMERO - {PurePosixPath(p.archivo).stem}")
                g.copias.append(p)
                g.problemas.append("No se pudo leer el número de la factura (ni por QR ni por OCR).")
                res.grupos.append(g)
            actual = g
        else:
            pendientes.append((p, actual))

    # Remitos que lista cada factura: un remito (o un documento que nombra un remito) se asocia por ahí.
    por_remito: dict[str, Grupo] = {}
    por_oc: dict[str, list[Grupo]] = {}
    for g in res.grupos:
        for q in g.copias:
            for r in q.remitos:
                por_remito.setdefault(numero_corto(r), g)
        oc = next((q.orden_compra for q in g.copias if q.orden_compra), None)
        if oc and not g.es_nota:
            por_oc.setdefault(oc, []).append(g)

    # 2. Documentos (incluidas notas de crédito y débito propias), con sus hojas unidas.
    for doc, ctx in _unir_hojas(pendientes):
        p = doc.principal
        tipo = tipos_por_id.get(p.tipo)
        ref, distintos = _referencia(doc)
        if len(distintos) > 1:
            doc.problema = f"El documento tiene números de factura distintos en sus hojas: {', '.join(distintos)}."

        if p.tipo == "desconocido":
            otro = next((re.search(r"\d{11}", a) for a in p.avisos if a.startswith("QR de ARCA de otro emisor")), None)
            if otro and not doc.problema:
                from .cuit import formatear_cuit
                doc.problema = (f"Es una factura de otro emisor (CUIT {formatear_cuit(otro.group())}), no de la "
                                "empresa. Si acompaña a alguna factura nuestra, asociarla a mano desde la ventana.")
            fallo = next((a for a in p.avisos if a.startswith("No se pudo leer esta hoja")), None)
            doc.problema = doc.problema or fallo or "No se pudo identificar qué documento es."
            res.sin_asignar.append(doc)
            continue

        regla = (tipo.regla_vinculo("orden_escaneo") if tipo else {}) or {}
        nombre = p.tipo_nombre
        a_mano = any(q.a_mano for q in doc.paginas)
        cambio_pv = None
        if p.es_nota and ref and ref not in grupos and not a_mano:
            # La nota dice 0012-00000204 pero la factura es la MiPyME 0013-00000204 (o al revés): mismo
            # número en otro punto de venta. Solo si hay una sola factura así; queda anotado.
            otras = [n for n, g in grupos.items() if n[-8:] == ref[-8:] and n != ref and not g.es_nota]
            if len(otras) == 1:
                cambio_pv, ref = ref, otras[0]
        if ref and ref in grupos:
            doc.metodo_vinculo = "a_mano" if a_mano else "numero"
            grupos[ref].documentos.append(doc)
            if cambio_pv:
                grupos[ref].observaciones.append(
                    f"{nombre} {p.numero or ''}: indica la factura {cambio_pv}; se asoció a {ref}, que tiene el "
                    "mismo número en otro punto de venta.")
            if a_mano:
                leido = next((q.ref_crudo for q in doc.paginas if q.ref_crudo), None)
                grupos[ref].observaciones.append(
                    f"{nombre}: asociado a mano" + (f" (el cliente anotó «{leido}»)." if leido else "."))
        elif a_mano and ref and not p.es_nota:
            doc.metodo_vinculo = "a_mano"
            doc.problema = f"{nombre}: se indicó a mano que va con la factura {ref}, que no está en este lote."
            res.sin_asignar.append(doc)
        elif not p.es_nota and (g_rem := _grupo_por_remito(doc, tipo, ref, por_remito, por_oc)) is not None:
            g_rem, como, dudoso = g_rem
            doc.metodo_vinculo = "remito"
            g_rem.documentos.append(doc)
            if dudoso:  # ante la duda, no adivinar: queda para revisar
                doc.problema = doc.problema or como
                g_rem.problemas.append(como)
            elif como:
                g_rem.observaciones.append(como)
        elif p.es_nota and not ref and (cortada := _por_numero_cortado(doc, ctx, grupos)) is not None:
            g_nc, dudoso = cortada
            doc.metodo_vinculo = "numero_incompleto"
            g_nc.documentos.append(doc)
            corto = next(q.ref_cortada for q in doc.paginas if q.ref_cortada)
            texto = (f"{p.tipo_nombre} {p.numero or ''}: indica la factura {corto}… (el número sale impreso sin el "
                     f"último dígito)")
            if dudoso:
                texto += f"; hay más de una factura posible en el lote y se asoció a {g_nc.numero} por orden de escaneo."
                doc.problema = texto
                g_nc.problemas.append(texto)
            else:
                g_nc.observaciones.append(texto + ".")
        elif p.es_nota:
            # NC o ND propia cuya factura no está en el lote (lo normal: se hacen días después).
            # Nunca se pega a la factura escaneada antes: va sola, con el número de la factura que corrige.
            _nota_sola(doc, ref, notas, res)
        elif (ctx is not None and tolerar_digito_faltante
              and any(_falta_un_digito(q.ref_crudo, ctx.numero) for q in doc.paginas)):
            doc.metodo_vinculo = "numero_incompleto"
            crudo = next(q.ref_crudo for q in doc.paginas if _falta_un_digito(q.ref_crudo, ctx.numero))
            ctx.documentos.append(doc)
            ctx.observaciones.append(
                f"{nombre}: el cliente anotó \"{crudo}\" (le falta un dígito); se asoció a {ctx.numero} "
                "por orden de escaneo.")
            res.observaciones.append(f"Factura {ctx.numero}: {ctx.observaciones[-1]}")
        elif ctx is not None:
            doc.metodo_vinculo = "orden_escaneo"
            if ref:
                motivo = regla.get("motivo_distinto") or (
                    f"El documento ({nombre}) indica la factura {{ref}}, que no es esta.")
            else:
                motivo = regla.get("motivo_ilegible") or (
                    f"No se pudo leer a qué factura corresponde el documento ({nombre}): "
                    "se asoció por orden de escaneo, hay que confirmarlo.")
            texto = motivo.format(ref=ref or "ilegible", numero_propio=p.numero_propio or "s/n")
            ctx.documentos.append(doc)
            if regla.get("es_lo_normal") and not ref and not doc.problema:
                # Documento que nunca trae el número de factura (remito de talonario, informes de INC):
                # va con la factura escaneada justo antes, como se escanea siempre. Queda anotado.
                ctx.observaciones.append(texto)
            else:
                doc.problema = doc.problema or texto
                ctx.problemas.append(texto)
        else:
            doc.problema = doc.problema or (
                f"{nombre}: no se pudo asociar a ninguna factura del lote"
                + (f" (indica la factura {ref})." if ref else "."))
            res.sin_asignar.append(doc)

    # 3. Orden dentro de cada grupo y pistas de las subcarpetas de entrada.
    pistas = pistas_carpeta or {}
    con = re.compile(pistas["con_documentos"]) if pistas.get("con_documentos") else None
    sin = re.compile(pistas["sin_documentos"]) if pistas.get("sin_documentos") else None
    for g in res.grupos:
        g.copias.sort(key=lambda p: ORDEN_COPIA.get(p.copia or "", 3))
        carpetas = sorted({p.carpeta for p in g.copias if p.carpeta})
        for c in carpetas:
            if con and con.search(c) and not g.documentos:
                g.problemas.append(f"Estaba en la carpeta \"{c}\", pero no se encontró ningún documento asociado.")
            elif sin and sin.search(c) and g.documentos and not g.problemas:
                tipos_doc = ", ".join(sorted({d.principal.tipo_nombre for d in g.documentos}))
                res.observaciones.append(
                    f"La factura {g.numero} estaba en la carpeta \"{c}\", pero tiene documentos asociados "
                    f"({tipos_doc}) con el número correcto.")
        for d in g.documentos:
            for q in d.paginas:
                if q.carpeta and q.carpeta not in carpetas and carpetas:
                    res.observaciones.append(
                        f"El documento {PurePosixPath(q.archivo).name} estaba en la carpeta \"{q.carpeta}\" "
                        f"y su factura {g.numero} en \"{carpetas[0]}\".")
    for g in res.grupos:
        controlar_remitos(g)
        comparar_cantidades(g)
        comparar_notas(g)
    ordenar_grupos(res)
    return res


def numero_ar(v: float) -> str:
    """1234.5 -> "1.234,50" (como se escribe acá)."""
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _lecturas(d: Documento) -> dict[str, float] | None:
    """Las cantidades que puede estar contando un documento. El total del parte trae unidades, kilos y
    bultos (sin las columnas vacías) y la factura, según el producto, cuenta unidades, kilos o bultos:
    se prueban todas. None si el documento no trae cantidad legible."""
    for q in d.paginas:
        c = q.cifras_total
        if c:
            return {"todas": sum(c), "sin_ultima": sum(c[:-1]) or c[0], "primera": c[0], "ultima": c[-1]}
    for q in d.paginas:
        if q.cantidad is not None:
            return dict.fromkeys(("todas", "sin_ultima", "primera", "ultima"), q.cantidad)
    return None


def _remitos_faltantes(g: Grupo) -> list[str]:
    """Remitos que nombra la factura y no se escanearon con ella."""
    listados = list(dict.fromkeys(numero_corto(r) for p in g.copias for r in p.remitos))
    hay = {numero_corto(q.numero_propio) for d in g.documentos for q in d.paginas
           if q.tipo.startswith("remito") and q.numero_propio}
    return [r for r in listados if r not in hay]


def controlar_remitos(g: Grupo) -> None:
    """Si la factura nombra remitos y se escanearon algunos pero no todos, lo avisa (observación)."""
    if g.es_nota or not any(d.principal.tipo.startswith("remito") for d in g.documentos):
        return
    faltan = _remitos_faltantes(g)
    if faltan:
        g.observaciones.append(f"La factura nombra {'los remitos' if len(faltan) > 1 else 'el remito'} "
                               f"{', '.join(faltan)}, que no se {'escanearon' if len(faltan) > 1 else 'escaneó'}.")


def comparar_cantidades(g: Grupo) -> None:
    """Compara la cantidad de mercadería de la factura con lo que dicen los documentos del cliente
    (parte de recepción, RECADV...). Si no coincide, lo anota para que una persona revise si corresponde
    una nota de crédito. Nunca manda a Otros por esto.

    Se compara con cada tipo de documento por separado (el parte y el RECADV de una misma entrega dicen
    lo mismo: sumarlos duplicaría). Si un documento de ese tipo no tiene la cantidad legible, ese tipo no
    se compara: mejor no avisar que avisar algo falso."""
    total = next((p.cantidad for p in g.copias if p.cantidad is not None), None)
    if total is None or g.es_nota:
        return
    por_tipo: dict[str, dict[str, dict | None]] = {}
    nombres: dict[str, str] = {}
    for i, d in enumerate(g.documentos):
        p = d.principal
        if p.propio or not p.documento_de_recepcion:
            continue
        clave = p.numero_propio or f"#{i}"  # el mismo parte escaneado dos veces cuenta una vez
        docs = por_tipo.setdefault(p.tipo, {})
        if docs.get(clave) is None:
            docs[clave] = _lecturas(d)
        nombres[p.tipo] = p.tipo_nombre
    for tipo, docs in por_tipo.items():
        if any(v is None for v in docs.values()):
            continue  # no trae cantidad, o alguno no se pudo leer: no se puede saber la suma
        if tipo.startswith("remito") and _remitos_faltantes(g):
            continue  # faltan remitos: la suma daría de menos
        sumas = {regla: sum(v[regla] for v in docs.values()) for regla in next(iter(docs.values()))}
        if any(abs(v - total) < 0.01 for v in sumas.values()):
            continue
        # La diferencia se calcula sin los bultos (unidades + kilos); el texto muestra lo que dice el total.
        recibido = sumas["sin_ultima"]
        cifras = [q.cifras_total for d in g.documentos if d.principal.tipo == tipo for q in d.paginas
                  if q.cifras_total]
        dice = numero_ar(recibido) + (f" (total: {' · '.join(numero_ar(c) for c in cifras[0])})"
                                      if len(cifras) == 1 and len(cifras[0]) > 1 else "")
        cuantos = f"los {len(docs)} documentos ({nombres[tipo]}) suman" if len(docs) > 1 else f"{nombres[tipo]} dice"
        falta = total - recibido
        g.observaciones.append(
            f"Diferencia de cantidad: la factura dice {numero_ar(total)} y {cuantos} {dice} "
            f"({numero_ar(abs(falta))} {'menos' if falta > 0 else 'más'}). Revisar si corresponde nota de crédito.")
        g.diferencias.append(f"{'-' if falta > 0 else '+'}{numero_ar(abs(falta))} ({nombres[tipo]})")


def comparar_notas(g: Grupo) -> None:
    """Avisa si las notas de crédito de la factura (en el mismo lote) suman más que la factura."""
    if g.es_nota or g.factura.importe is None:
        return
    notas = {}
    for d in g.documentos:
        p = d.principal
        if p.propio and p.tipo_cmp in TIPOS_NC and p.importe is not None:
            notas[p.numero or p.clave] = p.importe
    aviso = aviso_notas(notas, g.factura.importe)
    if aviso:
        g.observaciones.append(aviso)
        g.diferencias.append("NC mayor que la factura")


def aviso_notas(notas: dict[str, float], importe_factura: float) -> str | None:
    """Texto del aviso si las notas de crédito ({número: importe}) superan a la factura."""
    suma = sum(notas.values())
    if not notas or suma <= importe_factura + 0.5:
        return None
    if len(notas) == 1:
        nro = next(iter(notas))
        return (f"La nota de crédito {nro} es de $ {numero_ar(suma)}, más que la factura "
                f"($ {numero_ar(importe_factura)}). Revisar.")
    return (f"Las notas de crédito {', '.join(sorted(notas))} suman $ {numero_ar(suma)}, más que la factura "
            f"($ {numero_ar(importe_factura)}). Revisar.")


def ordenar_grupos(res: Resultado) -> None:
    """Facturas ordenadas por día y después por cliente (así salen el índice, el LEEME y las carpetas)."""
    res.grupos.sort(key=lambda g: (g.factura.fecha or "9999", (g.factura.cliente or "").lower(), g.numero))
