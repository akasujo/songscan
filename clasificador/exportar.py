"""Generación de los PDF de salida (uno por operación) y del resto de los archivos."""
from __future__ import annotations

from pathlib import Path, PurePosixPath

import pymupdf

from .agrupar import Resultado
from .modelos import Documento, Grupo, Pagina

OTROS = "Otros"
POR_DIA = "Facturas por día"  # en la carpeta de salida, para todas las tandas juntas
NOTAS_SIN_FACTURA = "NC sin factura"
REPETIDAS = "Facturas repetidas"  # dentro de la tanda: lo escaneado de más, para revisar o tirar
SIN_FECHA = "Sin fecha"
SIN_CLIENTE = "Sin cliente"
_PROHIBIDOS = '<>:"/\\|?*'


def nombre_carpeta(texto: str) -> str:
    """Nombre válido de carpeta en Windows: sin caracteres prohibidos ni punto o espacio al final
    (Windows los borra solo, y la ruta dejaría de coincidir: "CENCOSUD S.A." -> "CENCOSUD S.A")."""
    limpio = "".join(c for c in texto if c not in _PROHIBIDOS and ord(c) >= 32)
    return " ".join(limpio.split()).rstrip(". ")


def carpeta_grupo(g: Grupo) -> Path:
    """Facturas sin problemas: «Facturas por día» / Día / Cliente, una sola carpeta para todas las
    tandas (en la empresa las facturas se guardan en pilones por día). Lo que hay que revisar: Otros,
    y las notas de crédito o débito cuya factura no se escaneó todavía: NC sin factura; esas dos
    quedan dentro de la carpeta de la tanda."""
    if g.tiene_problemas:
        return Path(OTROS)
    if g.sin_factura:
        return Path(NOTAS_SIN_FACTURA)
    f = g.factura
    cliente = nombre_carpeta(f.cliente or "") or (f"CUIT {f.cuit_receptor}" if f.cuit_receptor else SIN_CLIENTE)
    return Path(POR_DIA) / (f.fecha or SIN_FECHA) / cliente


def nombre_libre(carpeta: Path, base: str, ext: str = ".pdf", usados: set[str] | None = None) -> Path:
    """Nombre que no pisa nada: si existe, agrega ' (2)', ' (3)'..."""
    usados = usados if usados is not None else set()
    n = 1
    while True:
        nombre = f"{base}{ext}" if n == 1 else f"{base} ({n}){ext}"
        ruta = carpeta / nombre
        if not ruta.exists() and str(ruta).lower() not in usados:
            usados.add(str(ruta).lower())
            return ruta
        n += 1


def combinar(paginas: list[Pagina], lote: Path, destino: Path) -> None:
    """Une las páginas en un PDF, cada una girada para que quede derecha."""
    salida = pymupdf.open()
    abiertos: dict[str, pymupdf.Document] = {}
    try:
        for p in paginas:
            src = abiertos.get(p.archivo)
            if src is None:
                src = abiertos[p.archivo] = pymupdf.open(lote / p.archivo)
            salida.insert_pdf(src, from_page=p.pagina, to_page=p.pagina)
            pag = salida[-1]
            # PDF rota en sentido horario, igual que `rotacion`.
            pag.set_rotation((pag.rotation + p.rotacion) % 360)
        destino.parent.mkdir(parents=True, exist_ok=True)
        salida.save(destino, garbage=3, deflate=True)
    finally:
        salida.close()
        for d in abiertos.values():
            d.close()


def paginas_de_grupo(g: Grupo) -> list[Pagina]:
    out = list(g.copias)
    for d in g.documentos:
        out.extend(d.paginas)
    return out


def separar_repetidas(g: Grupo) -> None:
    """La misma factura escaneada dos veces en la tanda (dos ORIGINAL, dos DUPLICADO): la copia de más sale
    del PDF de la factura y va a «Facturas repetidas». Si no se sabe qué copia es, no se adivina: queda."""
    # Una copia puede tener varias hojas (factura de 2 páginas, las dos dicen ORIGINAL): las hojas seguidas
    # del mismo PDF con la misma leyenda son una sola copia.
    tramos: list[list[Pagina]] = []
    for p in g.copias:
        q = tramos[-1][-1] if tramos else None
        if q and q.copia == p.copia and q.archivo == p.archivo and p.pagina == q.pagina + 1:
            tramos[-1].append(p)
        else:
            tramos.append([p])
    hojas_vistas: set[tuple[str, int]] = set()  # (hash, página): la misma hoja del mismo escaneo
    vistas: set[str] = set()
    quedan = []
    for tramo in tramos:
        copia = tramo[0].copia
        identica = all((p.hash, p.pagina) in hojas_vistas for p in tramo)
        if identica or (copia and copia in vistas):
            g.repetidas.extend(tramo)
        else:
            quedan.extend(tramo)
            if copia:
                vistas.add(copia)
        hojas_vistas.update((p.hash, p.pagina) for p in tramo)
    # Documentos repetidos: las mismas hojas, o el mismo documento con el mismo número (otro escaneo).
    docs_quedan, docs_vistos, docs_rep = [], set(), 0
    for d in g.documentos:
        clave = (d.paginas[0].tipo, d.paginas[0].numero_propio) if d.paginas[0].numero_propio else None
        if all((p.hash, p.pagina) in hojas_vistas for p in d.paginas) or (clave and clave in docs_vistos):
            g.repetidas.extend(d.paginas)
            docs_rep += 1
        else:
            docs_quedan.append(d)
            if clave:
                docs_vistos.add(clave)
        hojas_vistas.update((p.hash, p.pagina) for p in d.paginas)
    if g.repetidas:
        copias_rep = len(g.copias) - len(quedan)
        g.copias, g.documentos = quedan, docs_quedan
        partes = []
        if copias_rep:
            partes.append("la factura")
        if docs_rep:
            partes.append(f"{docs_rep} documento(s)")
        g.observaciones.append(f"Se escaneó más de una vez ({' y '.join(partes)}): lo repetido quedó en "
                               f"«{REPETIDAS}».")


def exportar(res: Resultado, lote: Path, salida: Path) -> dict:
    """Escribe los PDF (`salida` es la carpeta de la tanda). Devuelve {id: ruta} para el índice y la lista de archivos creados."""
    usados: set[str] = set()
    rutas_grupo: dict[int, Path] = {}
    rutas_doc: dict[int, Path] = {}
    rutas_rep: list[Path] = []
    for g in res.grupos:
        if g.agregado_a:  # ya estaba en otra tanda: sus hojas nuevas se agregaron a ese PDF
            dueña, ruta = g.agregado_a
            rutas_grupo[id(g)] = salida.parent / dueña / ruta
            # Lo escaneado ahora queda también en «Facturas repetidas» de esta tanda, para tenerlo a mano.
            destino = nombre_libre(salida / REPETIDAS, g.numero, usados=usados)
            combinar(paginas_de_grupo(g), lote, destino)
            rutas_rep.append(destino)
            g.observaciones.append(f"La copia de este escaneo quedó en «{REPETIDAS}».")
            continue
        separar_repetidas(g)
        if g.repetidas:
            destino = nombre_libre(salida / REPETIDAS, g.numero, usados=usados)
            combinar(g.repetidas, lote, destino)
            rutas_rep.append(destino)
        rel = carpeta_grupo(g)
        carpeta = (salida.parent if rel.parts[0] == POR_DIA else salida) / rel
        destino = nombre_libre(carpeta, g.numero, usados=usados)
        combinar(paginas_de_grupo(g), lote, destino)
        rutas_grupo[id(g)] = destino
    for prefijo, docs in (("Documento sin asociar", res.sin_asignar), ("Otro", res.otros)):
        # Las páginas de un mismo archivo van juntas.
        por_archivo: dict[str, list[Documento]] = {}
        for d in docs:
            por_archivo.setdefault(d.principal.archivo, []).append(d)
        for archivo, ds in por_archivo.items():
            paginas = [p for d in ds for p in d.paginas]
            destino = nombre_libre(salida / OTROS, f"{prefijo} - {PurePosixPath(archivo).stem}", usados=usados)
            combinar(paginas, lote, destino)
            for d in ds:
                rutas_doc[id(d)] = destino
    return {"grupos": rutas_grupo, "documentos": rutas_doc, "repetidas": rutas_rep}
