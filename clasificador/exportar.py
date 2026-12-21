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


def huella(paginas: list[Pagina]) -> str:
    """Qué lleva un PDF de salida: cada hoja (escaneo por su hash, página y giro), en orden. Si la huella no
    cambió, el PDF de la corrida anterior es idéntico y no hace falta volver a escribirlo."""
    return "|".join(f"{p.hash}:{p.pagina}:{p.rotacion % 360}" for p in paginas)


class Escritor:
    """Elige el nombre de cada PDF y lo escribe, reusando los de la corrida anterior de la tanda.

    `previos` son los PDF que armó la corrida anterior ({ruta absoluta: huella}). Se tratan como libres (igual
    que si se hubieran borrado antes, así los nombres salen iguales que en una corrida desde cero), y si el
    PDF que va en ese nombre lleva las mismas hojas, no se reescribe. Así, corregir una factura rearma solo
    los PDF que cambian. Los que no se usaron quedan en `sobrantes` (para borrarlos después)."""

    def __init__(self, lote: Path, previos: dict[str, str] | None = None):
        self.lote = lote
        # En Windows las rutas no distinguen mayúsculas: se comparan en minúscula y se guarda la original.
        self.previos = {str(Path(k)).lower(): (k, v) for k, v in (previos or {}).items()}
        self.usados: set[str] = set()
        self.huellas: dict[Path, str] = {}
        self.escritos = self.reusados = 0

    def pdf(self, paginas: list[Pagina], carpeta: Path, base: str, reusar: bool = True) -> Path:
        h = huella(paginas)
        n = 1
        while True:
            ruta = carpeta / (f"{base}.pdf" if n == 1 else f"{base} ({n}).pdf")
            k = str(ruta).lower()
            if k not in self.usados and (k in self.previos or not ruta.exists()):
                break
            n += 1
        self.usados.add(k)
        viejo = self.previos.pop(k, (None, None))[1]  # siempre se saca: este nombre ya no es sobrante
        if reusar and viejo == h and ruta.is_file():
            self.reusados += 1
        else:
            combinar(paginas, self.lote, ruta)
            self.escritos += 1
        self.huellas[ruta] = h
        return ruta

    @property
    def sobrantes(self) -> list[str]:
        return [orig for orig, _ in self.previos.values()]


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


def exportar(res: Resultado, lote: Path, salida: Path, previos: dict[str, str] | None = None,
             no_reusar: set[str] = frozenset()) -> dict:
    """Escribe los PDF (`salida` es la carpeta de la tanda). Devuelve {id: ruta} para el índice y la lista de archivos creados.

    `previos`: los PDF de la corrida anterior de la tanda con su huella (ver `Escritor`); los que llevan las
    mismas hojas no se reescriben. `no_reusar`: números de factura cuyo PDF se reescribe siempre (los que
    tienen hojas agregadas desde otras tandas: el archivo no es solo lo de esta tanda)."""
    esc = Escritor(lote, previos)
    rutas_grupo: dict[int, Path] = {}
    rutas_doc: dict[int, Path] = {}
    rutas_rep: list[Path] = []
    for g in res.grupos:
        if g.agregado_a:  # ya estaba en otra tanda: sus hojas nuevas se agregaron a ese PDF
            dueña, ruta = g.agregado_a
            rutas_grupo[id(g)] = salida.parent / dueña / ruta
            # Lo escaneado ahora queda también en «Facturas repetidas» de esta tanda, para tenerlo a mano.
            rutas_rep.append(esc.pdf(paginas_de_grupo(g), salida / REPETIDAS, g.numero))
            g.observaciones.append(f"La copia de este escaneo quedó en «{REPETIDAS}».")
            continue
        separar_repetidas(g)
        if g.repetidas:
            rutas_rep.append(esc.pdf(g.repetidas, salida / REPETIDAS, g.numero))
        rel = carpeta_grupo(g)
        carpeta = (salida.parent if rel.parts[0] == POR_DIA else salida) / rel
        rutas_grupo[id(g)] = esc.pdf(paginas_de_grupo(g), carpeta, g.numero, reusar=g.numero not in no_reusar)
    for prefijo, docs in (("Documento sin asociar", res.sin_asignar), ("Otro", res.otros)):
        # Las páginas de un mismo archivo van juntas.
        por_archivo: dict[str, list[Documento]] = {}
        for d in docs:
            por_archivo.setdefault(d.principal.archivo, []).append(d)
        for archivo, ds in por_archivo.items():
            paginas = [p for d in ds for p in d.paginas]
            destino = esc.pdf(paginas, salida / OTROS, f"{prefijo} - {PurePosixPath(archivo).stem}")
            for d in ds:
                rutas_doc[id(d)] = destino
    return {"grupos": rutas_grupo, "documentos": rutas_doc, "repetidas": rutas_rep, "huellas": esc.huellas,
            "sobrantes": esc.sobrantes, "escritos": esc.escritos, "reusados": esc.reusados}
