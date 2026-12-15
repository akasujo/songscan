"""Índice CSV, LEEME de problemas y log."""
from __future__ import annotations

import csv
import os
from datetime import datetime
from pathlib import Path, PurePosixPath

from .agrupar import Resultado
from .catalogo import numero_corto
from .modelos import TIPOS_NC, Documento, Grupo, Pagina

COLUMNAS = [
    "numero", "tipo", "fecha", "importe", "cuit_receptor", "cliente", "sucursal", "orden_compra",
    "copias", "documentos_asociados", "numero_anotado_por_cliente", "estado", "motivo",
    "metodo_lectura", "archivos_origen", "ruta_salida", "cod_cliente_tango", "tango", "diferencias",
    "notas_en_el_pdf", "remitos",
]


def _importe(v: float | None) -> str:
    if v is None:
        return ""
    # Formato argentino: 1.234.567,89
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _desc_doc(d: Documento) -> str:
    p = d.principal
    n = p.numero if p.propio else p.numero_propio
    hojas = f", {len(d.paginas)} hojas" if len(d.paginas) > 1 else ""
    return f"{p.tipo_nombre}{' ' + n if n else ''}{hojas}"


def _paginas_de(res: Resultado):
    for g in res.grupos:
        yield from g.copias
        for d in g.documentos:
            yield from d.paginas
    for d in res.sin_asignar + res.otros:
        yield from d.paginas


def _hojas(d: Documento, res: Resultado, ruta: bool = False) -> str:
    """«archivo.pdf» o, si el PDF tiene varias hojas, «archivo.pdf, hoja 3» (u «hojas 3 y 4»)."""
    archivo = d.principal.archivo
    nombre = archivo if ruta else PurePosixPath(archivo).name
    if sum(1 for p in _paginas_de(res) if p.archivo == archivo) <= 1:
        return nombre
    hojas = sorted(p.pagina + 1 for p in d.paginas)
    if len(hojas) == 1:
        return f"{nombre}, hoja {hojas[0]}"
    return f"{nombre}, hojas {', '.join(map(str, hojas[:-1]))} y {hojas[-1]}"


def _sucursal(g: Grupo) -> str:
    for d in g.documentos:
        if d.principal.sucursal:
            return d.principal.sucursal
    return g.factura.entregar_en or ""


def _anotados(g: Grupo) -> list[str]:
    out = []
    for d in g.documentos:
        for p in d.paginas:
            if d.metodo_vinculo == "numero_incompleto" and p.ref_crudo:
                if f"{p.ref_crudo} (incompleto)" not in out:
                    out.append(f"{p.ref_crudo} (incompleto)")
            elif p.factura_ref and p.factura_ref != g.numero and p.factura_ref not in out:
                out.append(p.factura_ref)
    if any(d.problema and not any(p.factura_ref for p in d.paginas) for d in g.documentos):
        out.append("ilegible")
    return out


def _notas_dentro(g: Grupo) -> str:
    """Notas de crédito o débito que van dentro del PDF de la factura: "NC 0012-00009356 1.200,00"."""
    vistas = {}
    for d in g.documentos:
        p = d.principal
        if p.es_nota and p.numero and p.numero not in vistas:
            vistas[p.numero] = f"{'NC' if p.tipo_cmp in TIPOS_NC else 'ND'} {p.numero} {_importe(p.importe)}".strip()
    return " | ".join(vistas.values())


def remitos(g: Grupo) -> list[str]:
    """Remitos de la operación: los que lista la factura (con el número completo si se escaneó) y los
    escaneados con ella, sin repetir."""
    escaneados = {numero_corto(d.principal.numero_propio): d.principal.numero_propio for d in g.documentos
                  if d.principal.tipo.startswith("remito") and d.principal.numero_propio}
    out: list[str] = []
    for p in g.copias:
        for r in p.remitos:
            n = escaneados.get(numero_corto(r), r)
            if n not in out:
                out.append(n)
    out += [n for n in escaneados.values() if n not in out]
    return out


def _orden_compra(g: Grupo) -> str:
    f = g.factura
    if f.orden_compra:
        return f.orden_compra
    return next((p.orden_compra for d in g.documentos for p in d.paginas if p.orden_compra), "")


def fila_grupo(g: Grupo, ruta: Path | None, salida: Path) -> dict:
    f = g.factura
    archivos = [p.archivo + (f" (pág. {p.pagina + 1})" if p.pagina else "")
                for p in g.copias + [q for d in g.documentos for q in d.paginas]]
    return {
        "numero": g.numero,
        "tipo": f.tipo_nombre,
        "fecha": f.fecha or "",
        "importe": _importe(f.importe),
        "cuit_receptor": f.cuit_receptor or "",
        "cliente": f.cliente or "",
        "sucursal": _sucursal(g),
        "orden_compra": _orden_compra(g),
        "copias": " + ".join(p.copia or "sin indicar" for p in g.copias),
        "documentos_asociados": " | ".join(_desc_doc(d) for d in g.documentos),
        "numero_anotado_por_cliente": ", ".join(_anotados(g)),
        "estado": "PROBLEMA" if g.tiene_problemas else "OK",
        "motivo": " / ".join(g.problemas + g.observaciones),
        "metodo_lectura": f.metodo,
        "archivos_origen": " | ".join(archivos),
        "ruta_salida": os.path.relpath(ruta, salida) if ruta else "",
        "cod_cliente_tango": g.tango.cod_cli if g.tango else "",
        "tango": g.tango.resumen() if g.tango else "",
        "diferencias": " | ".join(g.diferencias),
        "notas_en_el_pdf": _notas_dentro(g),
        "remitos": " | ".join(remitos(g)),
    }


def escribir_indice(res: Resultado, rutas: dict, salida: Path) -> Path:
    destino = salida / "indice.csv"
    # Separador ";" y BOM: así Excel en castellano lo abre directo con columnas.
    with open(destino, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNAS, delimiter=";")
        w.writeheader()
        for g in res.grupos:
            w.writerow(fila_grupo(g, rutas["grupos"].get(id(g)), salida))
    return destino


def escribir_leeme(res: Resultado, rutas: dict, salida: Path, lote: str) -> Path | None:
    problemas = [g for g in res.grupos if g.tiene_problemas]
    diferencias = [g for g in res.grupos if g.diferencias and not g.tiene_problemas]
    if not problemas and not res.sin_asignar and not res.otros and not res.observaciones and not diferencias:
        return None
    destino = salida / "Otros" / "LEEME - Problemas de cada factura.txt"
    destino.parent.mkdir(parents=True, exist_ok=True)
    L = [f"Lote: {lote}", f"Generado: {datetime.now():%d/%m/%Y %H:%M}", ""]
    if problemas:
        L += [f"FACTURAS CON PROBLEMAS ({len(problemas)})", "=" * 40, ""]
    for i, g in enumerate(problemas, 1):
        f = g.factura
        L.append(f"{i}. {g.titulo}")
        if f.fecha:
            L.append(f"   Fecha: {f.fecha[8:10]}/{f.fecha[5:7]}/{f.fecha[:4]}")
        if f.importe is not None:
            L.append(f"   Importe: $ {_importe(f.importe)}")
        if _sucursal(g):
            L.append(f"   Sucursal: {_sucursal(g)}")
        for pr in g.problemas:
            L.append(f"   Problema: {pr}")
        anot = _anotados(g)
        if anot:
            L.append(f"   Número que anotó el cliente: {', '.join(anot)}")
        contenido = [f"{'nota' if g.es_nota else 'factura'} ({' + '.join(p.copia or 'copia sin indicar' for p in g.copias)})"]
        contenido += [_desc_doc(d) for d in g.documentos]
        L.append(f"   El PDF contiene: {'; '.join(contenido)}")
        ruta = rutas["grupos"].get(id(g))
        if ruta:
            L.append(f"   Archivo: {ruta.name}")
        L.append("")
    if diferencias:
        L += [f"DIFERENCIAS PARA REVISAR ({len(diferencias)}) - la factura está en la carpeta de su cliente",
              "=" * 40, ""]
        for g in diferencias:
            ruta = rutas["grupos"].get(id(g))
            L.append(f"- {g.titulo}" + (f" ({g.factura.cliente})" if g.factura.cliente else "")
                     + (f": {os.path.relpath(ruta, salida)}" if ruta else ""))
            L += [f"   {o}" for o in g.observaciones if o.startswith(("Diferencia", "La nota de crédito", "Las notas"))]
        L.append("")
    if res.sin_asignar:
        L += ["DOCUMENTOS QUE NO SE PUDIERON ASOCIAR", "=" * 40, ""]
        for d in res.sin_asignar:
            L.append(f"- {_hojas(d, res)}: {d.problema}")
        L.append("")
    if res.otros:
        L += ["OTROS DOCUMENTOS (no forman parte de una operación)", "=" * 40, ""]
        for d in res.otros:
            if d.principal.pagina == 0:
                L.append(f"- {PurePosixPath(d.principal.archivo).name}: {d.principal.tipo_nombre}")
        L.append("")
    if res.observaciones:
        L += ["OBSERVACIONES GENERALES", "=" * 40, ""]
        L += [f"- {o}" for o in res.observaciones]
        L.append("")
    destino.write_text("\n".join(L), encoding="utf-8")
    return destino


def linea_log(p: Pagina) -> str:
    datos = [f"tipo={p.tipo_nombre}"]
    if p.numero:
        datos.append(f"numero={p.numero}")
    if p.copia:
        datos.append(f"copia={p.copia}")
    if p.factura_ref:
        datos.append(f"factura_ref={p.factura_ref} (leído: '{p.ref_crudo}')")
    if p.numero_propio:
        datos.append(f"n_propio={p.numero_propio}")
    datos += [f"rotacion={p.rotacion}", f"metodo={p.metodo}", f"confianza={p.confianza:.2f}"]
    if p.avisos:
        datos.append("avisos=" + "; ".join(p.avisos))
    pag = f" pág.{p.pagina + 1}" if p.pagina else ""
    return f"{p.archivo}{pag}: " + " | ".join(datos)


def escribir_log(paginas: list[Pagina], res: Resultado, rutas: dict, salida: Path, extra: list[str]) -> Path:
    destino = salida / "log.txt"
    L = [f"{datetime.now():%d/%m/%Y %H:%M:%S}", *extra, "", "PÁGINAS", "-" * 40]
    L += [linea_log(p) for p in paginas]
    L += ["", "DECISIONES", "-" * 40]
    for g in res.grupos:
        ruta = rutas["grupos"].get(id(g))
        L.append(f"{g.titulo}: {len(g.copias)} copia(s), {len(g.documentos)} documento(s) -> "
                 f"{os.path.relpath(ruta, salida) if ruta else '?'}")
        for d in g.documentos:
            L.append(f"    + {_desc_doc(d)} [vínculo: {d.metodo_vinculo}]" + (f" ⚠ {d.problema}" if d.problema else ""))
    for d in res.sin_asignar:
        L.append(f"Sin asociar: {_hojas(d, res, ruta=True)} ({d.problema})")
    destino.write_text("\n".join(L), encoding="utf-8")
    return destino
