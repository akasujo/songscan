"""Armar un reclamo: a partir de un Excel con facturas impagas (el que pasa el gerente), junta en una
carpeta las facturas que ya están escaneadas y avisa cuáles faltan. Sin tkinter, se puede probar.

El Excel puede venir de cualquier forma: se busca la columna del número de factura por su título
(N_COMP, Comprobante, Factura, Nro…) y, si no hay títulos, cualquier celda con forma de número de
factura ("A0001200048386", "0012-00048386"). Un número corto ("48386") se busca en todos los puntos de
venta; si aparece en más de uno, no se adivina: se avisa.

Se escribe en <salida>/Reclamos/<fecha> <nombre>/. Los PDF se COPIAN: nada de las tandas se mueve ni se
borra, y los escaneos originales no se tocan.
"""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .resumen import comprobantes
from .tango import _fecha, _importe, fecha_corta, importe_texto

CARPETA = "Reclamos"
DETALLE = "Detalle del reclamo.xlsx"
JUNTAS = "Todas las facturas juntas.pdf"

_T_NUMERO = re.compile(r"N_?COMP|COMPROBANTE|FACTURA|^N[RU]?O\.?$|NRO|N[UÚ]MERO|^N[°º]|^COMP\.?$", re.I)
_T_CLIENTE = re.compile(r"CLIENTE|RAZ[OÓ]N|RAZON_SOC|NOMBRE", re.I)
_T_IMPORTE = re.compile(r"SALDO|IMPORTE|MONTO|TOTAL|DEUDA", re.I)
_T_FECHA = re.compile(r"FECHA|EMISI[OÓ]N", re.I)
_T_TIPO = re.compile(r"^T_?COMP|^TIPO", re.I)
# Número de factura completo dentro de un texto: "A0001200048386", "FC A 0012-00048386", "0012-00048386".
_COMPLETO = re.compile(r"(?<!\d)(?:[ABCEM]\s?)?(\d{4,5})\s?-?\s?(\d{8})(?!\d)", re.I)
_NO_FACTURA = re.compile(r"\b(N\.?\s?C|N\.?\s?D|N/C|N/D|CR[EÉ]D|D[EÉ]B|REC(IBO)?|PAGO|ANTICIPO)\b", re.I)


@dataclass
class Pedido:
    """Una factura que pide el Excel."""
    texto: str                 # como estaba escrita en el Excel
    numero: int
    pv: int | None = None      # None si el Excel trae solo el número
    fila: int = 0              # fila del Excel (para que el usuario la encuentre)
    cliente: str = ""
    importe: float | None = None
    fecha: str = ""

    @property
    def nombre(self) -> str:
        return f"{self.pv:04d}-{self.numero:08d}" if self.pv is not None else str(self.numero)


@dataclass
class Resultado:
    pedido: Pedido
    estado: str                # "escaneada", "con problemas", "falta", "varias"
    fila: dict | None = None   # fila del índice de la factura encontrada
    pdf: Path | None = None
    notas: list[tuple[dict, Path]] = field(default_factory=list)  # NC/ND sueltas que corrigen la factura
    detalle: str = ""

    @property
    def numero(self) -> str:
        return self.fila["numero"] if self.fila else self.pedido.nombre

    @property
    def encontrada(self) -> bool:
        return self.pdf is not None


# ---------------------------------------------------------------- lectura del Excel
def _texto(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return " ".join(str(v if v is not None else "").split())


def numero_de(valor, solo_completo: bool = False) -> tuple[int | None, int] | None:
    """(punto de venta o None, número) de lo que haya en una celda; None si no parece una factura."""
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, float):
        if not valor.is_integer():
            return None  # un importe
        valor = int(valor)
    t = _texto(valor)
    m = _COMPLETO.search(t)
    if m:
        return int(m.group(1)), int(m.group(2))
    if solo_completo:
        return None
    m = re.fullmatch(r"(?:[ABCEM]\s?)?(\d{1,5})\s?-\s?(\d{1,8})", t, re.I)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.fullmatch(r"(?:(?:FAC\w*|FC|F)\.?\s*)?(?:[ABCEM]\s?)?(\d{3,13})", t, re.I)
    if not m:
        return None
    d = m.group(1)
    if len(d) > 8:
        return int(d[:-8]), int(d[-8:])
    return (None, int(d)) if int(d) >= 100 else None


def _columna(titulos: list[str], patron: re.Pattern, evitar: re.Pattern | None = None) -> int | None:
    for i, t in enumerate(titulos):
        if t and patron.search(t) and not (evitar and evitar.search(t)):
            return i
    return None


def leer_excel(ruta: Path) -> list[Pedido]:
    """Las facturas que pide el Excel, en su orden y sin repetir."""
    ruta = Path(ruta)
    if ruta.suffix.lower() == ".xls":
        raise ValueError(f"«{ruta.name}» está en formato Excel viejo (.xls). Abrilo con Excel y guardalo como "
                         ".xlsx (Libro de Excel).")
    if ruta.suffix.lower() == ".csv":
        import csv
        texto = ruta.read_text(encoding="utf-8-sig", errors="replace")
        sep = ";" if texto.count(";") >= texto.count(",") else ","
        hojas = [list(csv.reader(texto.splitlines(), delimiter=sep))]
    else:
        import openpyxl
        wb = openpyxl.load_workbook(ruta, read_only=True, data_only=True)
        try:
            hojas = [[list(f) for f in ws.iter_rows(values_only=True)] for ws in wb.worksheets]
        finally:
            wb.close()

    pedidos: list[Pedido] = []
    vistos: set[tuple] = set()
    for filas in hojas:
        # Fila de títulos: la primera (de las 20 primeras) que tenga la columna del número.
        cab, col = None, None
        for i, f in enumerate(filas[:20]):
            titulos = [_texto(c).upper() for c in f]
            if sum(1 for t in titulos if t) < 2:
                continue  # un título suelto ("Facturas impagas al 15/12"), no la fila de títulos
            c = _columna(titulos, re.compile(r"^N_?COMP$", re.I))
            if c is None:
                c = _columna(titulos, _T_NUMERO, evitar=re.compile(r"FECHA|T_COMP|TIPO|CUIT|COD|CLIENTE|APL|IMPORTE|SALDO|REMITO|ORDEN", re.I))
            if c is not None:
                cab, col = i, c
                break
        if cab is not None:
            titulos = [_texto(c).upper() for c in filas[cab]]
            c_cli = _columna(titulos, _T_CLIENTE, evitar=re.compile(r"COD", re.I))
            c_imp = _columna(titulos, re.compile(r"SALDO", re.I))
            if c_imp is None:
                c_imp = _columna(titulos, _T_IMPORTE)
            c_fec = _columna(titulos, _T_FECHA, evitar=re.compile(r"VTO|VENC|APL", re.I))
            c_tip = _columna(titulos, _T_TIPO)
            for i, f in enumerate(filas[cab + 1:], start=cab + 2):
                if col >= len(f):
                    continue
                if c_tip is not None and c_tip < len(f) and _NO_FACTURA.search(_texto(f[c_tip])):
                    continue  # una nota de crédito, recibo… no se reclama
                if _NO_FACTURA.search(_texto(f[col])):
                    continue
                n = numero_de(f[col])
                if not n:
                    continue
                _sumar(pedidos, vistos, Pedido(
                    _texto(f[col]), n[1], n[0], i,
                    cliente=_texto(f[c_cli]) if c_cli is not None and c_cli < len(f) else "",
                    importe=_importe(f[c_imp]) if c_imp is not None and c_imp < len(f) else None,
                    fecha=_fecha(f[c_fec]) if c_fec is not None and c_fec < len(f) else ""))
        else:  # sin títulos: cualquier celda con un número de factura completo
            for i, f in enumerate(filas, start=1):
                for c in f:
                    if _NO_FACTURA.search(_texto(c)):
                        continue
                    if isinstance(c, float):
                        continue  # un importe
                    for m in _COMPLETO.finditer(_texto(c)):
                        _sumar(pedidos, vistos, Pedido(m.group(0), int(m.group(2)), int(m.group(1)), i))
    return pedidos


def _sumar(pedidos: list[Pedido], vistos: set, p: Pedido) -> None:
    clave = (p.pv, p.numero)
    if clave not in vistos:
        vistos.add(clave)
        pedidos.append(p)


# ---------------------------------------------------------------- búsqueda en las tandas
def _clave(numero: str) -> tuple[int, int] | None:
    m = re.fullmatch(r"(\d{4,5})-(\d{8})", numero or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def _pdf(salida: Path, f: dict) -> Path | None:
    ruta = f.get("ruta_salida", "")
    if not ruta:
        return None
    p = Path(os.path.normpath(Path(salida) / f.get("tanda", "") / Path(ruta)))
    return p if p.is_file() else None


def buscar(salida: Path, pedidos: list[Pedido], pv_principal: int = 12) -> list[Resultado]:
    """Para cada factura pedida, si está escaneada y dónde está su PDF."""
    salida = Path(salida)
    facturas: dict[tuple[int, int], dict] = {}
    notas: dict[tuple[int, int], list[dict]] = {}
    for f in comprobantes(salida):
        n = f.get("numero", "")
        if n[:3] in ("NC ", "ND "):
            m = re.search(r"Corrige la factura (\d{4,5}-\d{8})", f.get("motivo", ""))
            if m:
                notas.setdefault(_clave(m.group(1)), []).append(f)
            continue
        k = _clave(n)
        if k:
            facturas[k] = f

    out = []
    for p in pedidos:
        if p.pv is not None:
            candidatas = [k for k in facturas if k == (p.pv, p.numero)]
        else:
            candidatas = [k for k in facturas if k[1] == p.numero]
            if len(candidatas) > 1 and (pv_principal, p.numero) in candidatas:
                candidatas = [(pv_principal, p.numero)]
        if not candidatas:
            out.append(Resultado(p, "falta", detalle="No está en ninguna tanda escaneada."))
            continue
        if len(candidatas) > 1:
            nums = ", ".join(facturas[k]["numero"] for k in candidatas)
            out.append(Resultado(p, "varias", detalle=f"Hay más de una factura con ese número ({nums}). "
                                                      "Escribí el número completo en el Excel."))
            continue
        k = candidatas[0]
        f = facturas[k]
        pdf = _pdf(salida, f)
        ns = [(n, q) for n in notas.get(k, []) if (q := _pdf(salida, n))]
        if pdf is None:
            out.append(Resultado(p, "falta", f, detalle=f"Figura en la tanda «{f['tanda']}» pero no se encontró "
                                                        "su PDF. Tocá «Rehacer» en esa tanda."))
        elif f.get("estado") != "OK":
            out.append(Resultado(p, "con problemas", f, pdf, ns, f.get("motivo", "")))
        else:
            out.append(Resultado(p, "escaneada", f, pdf, ns))
    return out


def resumen_texto(resultados: list[Resultado]) -> str:
    total = len(resultados)
    if not total:
        return "No se encontró ningún número de factura en el Excel."
    ok = sum(r.encontrada for r in resultados)
    faltan = total - ok
    t = f"{ok} de {total} facturas están escaneadas"
    return t + (f"; falta{'n' * (faltan > 1)} {faltan}." if faltan else ". ¡Están todas!")


# ---------------------------------------------------------------- armado de la carpeta
def carpeta_libre(salida: Path, nombre: str) -> Path:
    limpio = "".join(c for c in nombre if c not in '<>:"/\\|?*').strip() or "Reclamo"
    base = Path(salida) / CARPETA / f"{date.today().isoformat()} {limpio}"
    destino, i = base, 2
    while destino.exists():
        destino = base.with_name(f"{base.name} ({i})")
        i += 1
    return destino


def armar(salida: Path, resultados: list[Resultado], nombre: str) -> Path:
    """Crea la carpeta del reclamo con copias de los PDF, un PDF con todas juntas y el detalle en Excel."""
    destino = carpeta_libre(salida, nombre)
    destino.mkdir(parents=True)
    copiados: list[Path] = []
    for i, r in enumerate(resultados, start=1):
        if not r.encontrada:
            continue
        cliente = _nombre_archivo(r.fila.get("cliente", ""))
        dst = destino / f"{i:02d} - {r.fila['numero']}{' - ' + cliente if cliente else ''}.pdf"
        shutil.copy2(r.pdf, dst)
        copiados.append(dst)
        for n, q in r.notas:
            dn = destino / f"{i:02d} - {n['numero']} (corrige {r.fila['numero']}).pdf"
            shutil.copy2(q, dn)
            copiados.append(dn)
    if copiados:
        _juntar(copiados, destino / JUNTAS)
    _detalle(destino / DETALLE, resultados, nombre)
    return destino


def _nombre_archivo(texto: str) -> str:
    return " ".join("".join(c for c in texto if c not in '<>:"/\\|?*').split())[:60].rstrip(". ")


def _juntar(pdfs: list[Path], destino: Path) -> None:
    import pymupdf
    salida = pymupdf.open()
    try:
        for p in pdfs:
            with pymupdf.open(p) as d:
                salida.insert_pdf(d)
        salida.save(destino, garbage=3, deflate=True)
    finally:
        salida.close()


ESTADOS = {"escaneada": "Escaneada", "con problemas": "Escaneada, con un aviso",
           "falta": "FALTA ESCANEAR", "varias": "Revisar el número"}


def _detalle(ruta: Path, resultados: list[Resultado], nombre: str) -> None:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Reclamo"
    ws["A1"] = f"Reclamo: {nombre}"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = f"Armado el {date.today().strftime('%d/%m/%Y')}. {resumen_texto(resultados)}"
    cols = ("N°", "Factura", "Fecha", "Cliente", "Importe", "Estado", "Documentos en el PDF",
            "Notas de crédito/débito", "Observaciones", "Fila del Excel")
    ws.append([])
    ws.append(cols)
    for c in ws[4]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2E7D32")
    rojo = PatternFill("solid", fgColor="FFCDD2")
    amarillo = PatternFill("solid", fgColor="FFF3CD")
    for i, r in enumerate(resultados, start=1):
        f = r.fila or {}
        fecha = f.get("fecha") or r.pedido.fecha
        importe = f.get("importe") or importe_texto(r.pedido.importe).replace("$ ", "")
        ws.append([i, r.numero, fecha_corta(fecha), f.get("cliente") or r.pedido.cliente,
                   f"$ {importe}" if importe else "", ESTADOS[r.estado], f.get("documentos_asociados", ""),
                   " | ".join(n["numero"] for n, _ in r.notas), r.detalle, r.pedido.fila or ""])
        if r.estado in ("falta", "varias"):
            for c in ws[ws.max_row]:
                c.fill = rojo
        elif r.estado == "con problemas":
            for c in ws[ws.max_row]:
                c.fill = amarillo
    for letra, ancho in zip("ABCDEFGHIJ", (5, 16, 11, 34, 16, 22, 50, 26, 60, 9)):
        ws.column_dimensions[letra].width = ancho
    for fila in ws.iter_rows(min_row=5):
        for c in fila:
            c.alignment = Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = "A5"
    faltan = [r for r in resultados if not r.encontrada]
    if faltan:
        w2 = wb.create_sheet("Faltan escanear")
        w2.append(["Factura", "Cliente", "Fecha", "Importe", "Motivo"])
        for c in w2[1]:
            c.font = Font(bold=True)
        for r in faltan:
            w2.append([r.numero, r.pedido.cliente, fecha_corta(r.pedido.fecha), importe_texto(r.pedido.importe),
                       r.detalle])
        for letra, ancho in zip("ABCDE", (16, 34, 11, 16, 70)):
            w2.column_dimensions[letra].width = ancho
    wb.save(ruta)
