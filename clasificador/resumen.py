"""Resumen mensual por cliente, armado con los índices de todas las tandas.

Se escribe en <salida>/Resumen mensual por cliente.xlsx. Una factura escaneada en dos tandas cuenta una
sola vez. El mes es el de la fecha de la factura (no el del escaneo).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

ARCHIVO = "Resumen mensual por cliente.xlsx"
MESES = ("", "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre",
         "Octubre", "Noviembre", "Diciembre")


def _importe(texto: str) -> float:
    try:
        return float((texto or "0").replace(".", "").replace(",", "."))
    except ValueError:
        return 0.0


def nombre_mes(mes: str) -> str:
    """ "2026-12" -> "Diciembre 2026" """
    try:
        a, m = mes.split("-")
        return f"{MESES[int(m)]} {a}"
    except (ValueError, IndexError):
        return mes


def comprobantes(salida: Path) -> list[dict]:
    """Una fila por comprobante (factura o nota), sin repetir los que se escanearon en dos tandas.
    Si hay dos filas del mismo número, vale la que no tiene problemas."""
    elegidas: dict[str, dict] = {}
    for indice in sorted(Path(salida).glob("*/indice.csv")):
        try:
            with open(indice, encoding="utf-8-sig", newline="") as fh:
                filas = list(csv.DictReader(fh, delimiter=";"))
        except OSError:
            continue
        for f in filas:
            numero = f.get("numero", "")
            if not numero or "SIN NUMERO" in numero:
                numero = f"{indice.parent.name}/{numero or len(elegidas)}"
            f = dict(f, tanda=indice.parent.name)
            previa = elegidas.get(numero)
            if previa is None or (previa.get("estado") != "OK" and f.get("estado") == "OK"):
                elegidas[numero] = f
    return list(elegidas.values())


@dataclass
class Cuenta:
    facturas: int = 0
    importe: float = 0.0
    con_documentos: int = 0
    sin_documentos: int = 0
    con_problemas: int = 0
    con_diferencias: int = 0
    nc: int = 0
    importe_nc: float = 0.0
    nd: int = 0
    importe_nd: float = 0.0
    diferencias: list[str] = field(default_factory=list)

    def sumar(self, f: dict) -> None:
        n = f.get("numero", "")
        imp = _importe(f.get("importe", ""))
        if n.startswith("NC "):
            self.nc += 1
            self.importe_nc += imp
        elif n.startswith("ND "):
            self.nd += 1
            self.importe_nd += imp
        else:
            self.facturas += 1
            self.importe += imp
            if f.get("estado") != "OK":
                self.con_problemas += 1
            elif f.get("documentos_asociados"):
                self.con_documentos += 1
            else:
                self.sin_documentos += 1
        for nota in filter(None, (f.get("notas_en_el_pdf") or "").split(" | ")):
            sigla, _, resto = nota.partition(" ")
            imp = _importe(resto.partition(" ")[2])
            if sigla == "NC":
                self.nc += 1
                self.importe_nc += imp
            elif sigla == "ND":
                self.nd += 1
                self.importe_nd += imp
        if f.get("diferencias"):
            self.con_diferencias += 1
            self.diferencias.append(f"{n}: {f['diferencias']}")

    @property
    def neto(self) -> float:
        return self.importe - self.importe_nc + self.importe_nd


def por_mes_y_cliente(filas: list[dict]) -> dict[str, dict[str, Cuenta]]:
    out: dict[str, dict[str, Cuenta]] = {}
    for f in filas:
        mes = (f.get("fecha") or "")[:7] or "Sin fecha"
        cliente = f.get("cliente") or "Sin cliente"
        out.setdefault(mes, {}).setdefault(cliente, Cuenta()).sumar(f)
    return out


COLS = [("Cliente", 38), ("Facturas", 10), ("Importe facturas", 17), ("Con documentos", 15),
        ("Sin documentos", 15), ("Con problemas", 14), ("Con diferencias", 15), ("NC", 6),
        ("Importe NC", 15), ("ND", 6), ("Importe ND", 14), ("Neto", 17), ("Diferencias para revisar", 70)]


def escribir(salida: Path) -> Path | None:
    """Arma el Excel. Devuelve su ruta, o None si no hay nada procesado todavía."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    filas = comprobantes(salida)
    if not filas:
        return None
    datos = por_mes_y_cliente(filas)
    wb = Workbook()
    titulo_font, negrita = Font(bold=True, size=14), Font(bold=True)
    cab_fill = PatternFill("solid", fgColor="E8F5E9")
    dif_fill = PatternFill("solid", fgColor="F3E5F5")
    pesos = '#,##0.00'

    def cabecera(ws, fila: int, cols) -> None:
        for i, (nombre, ancho) in enumerate(cols, 1):
            c = ws.cell(fila, i, nombre)
            c.font, c.fill = negrita, cab_fill
            c.alignment = Alignment(wrap_text=True, vertical="center")
            ws.column_dimensions[get_column_letter(i)].width = ancho

    # Hoja 1: un renglón por mes.
    ws = wb.active
    ws.title = "Por mes"
    ws["A1"] = "Resumen por mes"
    ws["A1"].font = titulo_font
    cols_mes = [("Mes", 18)] + COLS[1:12]
    cabecera(ws, 3, cols_mes)
    r = 4
    for mes in sorted(datos, reverse=True):
        t = Cuenta()
        for c in datos[mes].values():
            for k in ("facturas", "importe", "con_documentos", "sin_documentos", "con_problemas",
                      "con_diferencias", "nc", "importe_nc", "nd", "importe_nd"):
                setattr(t, k, getattr(t, k) + getattr(c, k))
        _fila(ws, r, nombre_mes(mes), t, pesos, con_detalle=False)
        r += 1
    ws.freeze_panes = "B4"

    # Una hoja por mes, un renglón por cliente.
    for mes in sorted(datos, reverse=True):
        ws = wb.create_sheet(nombre_mes(mes)[:31])
        ws["A1"] = f"{nombre_mes(mes)} - por cliente"
        ws["A1"].font = titulo_font
        cabecera(ws, 3, COLS)
        r = 4
        total = Cuenta()
        for cliente in sorted(datos[mes], key=lambda c: (-datos[mes][c].importe, c.lower())):
            c = datos[mes][cliente]
            _fila(ws, r, cliente, c, pesos)
            if c.con_diferencias:
                for col in range(1, len(COLS) + 1):
                    ws.cell(r, col).fill = dif_fill
            for k in ("facturas", "importe", "con_documentos", "sin_documentos", "con_problemas",
                      "con_diferencias", "nc", "importe_nc", "nd", "importe_nd"):
                setattr(total, k, getattr(total, k) + getattr(c, k))
            r += 1
        _fila(ws, r, "TOTAL", total, pesos, con_detalle=False)
        for col in range(1, len(COLS) + 1):
            ws.cell(r, col).font = negrita
        ws.freeze_panes = "B4"

    # Detalle: todos los comprobantes, para filtrar en Excel.
    ws = wb.create_sheet("Detalle")
    cols_det = [("Mes", 16), ("Cliente", 34), ("Comprobante", 20), ("Fecha", 12), ("Importe", 15),
                ("Estado", 10), ("Orden de compra", 16), ("Remitos", 30), ("Documentos", 50), ("Diferencias", 40), ("Tanda", 26), ("Archivo", 60)]
    cabecera(ws, 1, cols_det)
    for r, f in enumerate(sorted(filas, key=lambda f: (f.get("fecha", ""), f.get("cliente", ""), f.get("numero", ""))), 2):
        valores = [nombre_mes((f.get("fecha") or "")[:7]) if f.get("fecha") else "Sin fecha",
                   f.get("cliente") or "Sin cliente", f.get("numero", ""), f.get("fecha", ""),
                   _importe(f.get("importe", "")), f.get("estado", ""), f.get("orden_compra", ""),
                   f.get("remitos", ""), f.get("documentos_asociados", ""),
                   f.get("diferencias", ""), f.get("tanda", ""), f.get("ruta_salida", "")]
        for col, v in enumerate(valores, 1):
            c = ws.cell(r, col, v)
            if col == 5:
                c.number_format = pesos
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols_det))}{len(filas) + 1}"
    ws.freeze_panes = "A2"

    destino = Path(salida) / ARCHIVO
    tmp = destino.with_name("~" + destino.name)
    wb.save(tmp)
    try:
        tmp.replace(destino)
    except PermissionError:  # abierto en Excel: se deja al lado, para no perderlo
        otro = destino.with_name(destino.stem + " (nuevo).xlsx")
        tmp.replace(otro)
        return otro
    return destino


def _fila(ws, r: int, nombre: str, c: Cuenta, pesos: str, con_detalle: bool = True) -> None:
    valores = [nombre, c.facturas, c.importe, c.con_documentos, c.sin_documentos, c.con_problemas,
               c.con_diferencias, c.nc, c.importe_nc, c.nd, c.importe_nd, c.neto]
    if con_detalle:
        valores.append(" | ".join(c.diferencias))
    for col, v in enumerate(valores, 1):
        celda = ws.cell(r, col, v)
        if col in (3, 9, 11, 12):
            celda.number_format = pesos
