"""Armar un reclamo desde el Excel de facturas impagas (datos inventados)."""
import csv
import datetime

import openpyxl
import pymupdf
import pytest

from clasificador import reclamos
from clasificador.reclamos import numero_de

COLUMNAS = ["numero", "tipo", "fecha", "importe", "cliente", "estado", "motivo", "documentos_asociados",
            "ruta_salida"]


def _pdf(ruta, texto):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), texto)
    d.save(ruta)


@pytest.fixture
def salida(tmp_path):
    """Una tanda con tres facturas (una con problemas), una NC suelta y una factura del punto de venta 13."""
    s = tmp_path / "Salida"
    tanda = s / "Escaneo 2026-12-10"
    filas = [
        ("0012-00010001", "2026-12-01", "100,00", "FRUTERIA SOL S.A.", "OK", "", "../Facturas por día/2026-12-01/FRUTERIA SOL S.A/0012-00010001.pdf"),
        ("0012-00010002", "2026-12-02", "200,00", "FRUTERIA SOL S.A.", "PROBLEMA", "Remito sin factura", "Otros/0012-00010002.pdf"),
        ("0012-00010003", "2026-12-03", "300,00", "VERDULERIA LUNA", "OK", "", "../Facturas por día/2026-12-03/VERDULERIA LUNA/0012-00010003.pdf"),
        ("NC 0012-00000500", "2026-12-05", "50,00", "VERDULERIA LUNA", "OK", "Corrige la factura 0012-00010003, que está en otra tanda.", "../Facturas por día/2026-12-05/VERDULERIA LUNA/NC 0012-00000500.pdf"),
        ("0013-00010001", "2026-12-04", "999,00", "MIPYME SA", "OK", "", "../Facturas por día/2026-12-04/MIPYME SA/0013-00010001.pdf"),
    ]
    tanda.mkdir(parents=True)
    with open(tanda / "indice.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(COLUMNAS)
        for numero, fecha, imp, cli, estado, motivo, ruta in filas:
            w.writerow([numero, "Factura A", fecha, imp, cli, estado, motivo, "", ruta])
            _pdf(tanda / ruta, numero)
    return s


def _excel(ruta, filas, titulos=("Cliente", "Fecha", "Nro. Factura", "Saldo"), arriba=("Impagas al 15/12",)):
    wb = openpyxl.Workbook()
    ws = wb.active
    if arriba:
        ws.append(list(arriba))
    if titulos:
        ws.append(list(titulos))
    for f in filas:
        ws.append(list(f))
    wb.save(ruta)
    return ruta


@pytest.mark.parametrize("valor, esperado", [
    ("A0001200010001", (12, 10001)), ("0012-00010001", (12, 10001)), ("FC A 0012-00010001", (12, 10001)),
    ("12-10001", (12, 10001)), (10001, (None, 10001)), (10001.0, (None, 10001)), ("10001", (None, 10001)),
    ("001200010001", (12, 10001)), (1234.56, None), ("hola", None), (None, None), (12, None)])
def test_numero_en_cualquier_forma(valor, esperado):
    assert numero_de(valor) == esperado


def test_lee_el_excel_del_gerente(tmp_path):
    ruta = _excel(tmp_path / "impagas.xlsx", [
        ("FRUTERIA SOL", datetime.date(2026, 12, 1), "A0001200010001", 100.0),
        ("FRUTERIA SOL", None, 10002, "200,00"),
        ("X", None, "N/C 0012-00000500", 1),          # una nota de crédito no se reclama
        ("FRUTERIA SOL", None, "A0001200010001", 100.0),  # repetida
        (None, None, None, None),
    ])
    pedidos = reclamos.leer_excel(ruta)
    assert [(p.pv, p.numero) for p in pedidos] == [(12, 10001), (None, 10002)]
    assert pedidos[0].cliente == "FRUTERIA SOL" and pedidos[0].fecha == "2026-12-01"
    assert pedidos[0].importe == 100.0 and pedidos[1].importe == 200.0 and pedidos[0].fila == 3


def test_excel_de_tango_con_tipos(tmp_path):
    ruta = _excel(tmp_path / "tango.xlsx", [("FAC", "A0001200010001"), ("N/C", "A0001200000500"),
                                            ("REC", "X0000100000001")], titulos=("T_COMP", "N_COMP"), arriba=())
    assert [(p.pv, p.numero) for p in reclamos.leer_excel(ruta)] == [(12, 10001)]


def test_excel_sin_titulos(tmp_path):
    ruta = _excel(tmp_path / "suelto.xlsx", [("Reclamar la 0012-00010003 y la A0001200010001", 5000.0)],
                  titulos=(), arriba=())
    assert [(p.pv, p.numero) for p in reclamos.leer_excel(ruta)] == [(12, 10003), (12, 10001)]


def test_xls_viejo_avisa(tmp_path):
    (tmp_path / "viejo.xls").write_bytes(b"x")
    with pytest.raises(ValueError, match="xlsx"):
        reclamos.leer_excel(tmp_path / "viejo.xls")


def test_busca_y_arma_la_carpeta(salida, tmp_path):
    pedidos = [reclamos.Pedido("10001", 10001), reclamos.Pedido("A0001200010002", 10002, 12),
               reclamos.Pedido("10003", 10003), reclamos.Pedido("99999", 99999, cliente="OTRO")]
    res = reclamos.buscar(salida, pedidos, pv_principal=12)
    # 10001 está en los puntos de venta 12 y 13: sin punto de venta, vale el principal.
    assert [(r.numero, r.estado) for r in res] == [
        ("0012-00010001", "escaneada"), ("0012-00010002", "con problemas"), ("0012-00010003", "escaneada"),
        ("99999", "falta")]
    assert [n["numero"] for n, _ in res[2].notas] == ["NC 0012-00000500"]
    assert reclamos.resumen_texto(res) == "3 de 4 facturas están escaneadas; falta 1."

    destino = reclamos.armar(salida, res, "Fruteria: diciembre")
    assert destino.parent == salida / "Reclamos" and destino.name.endswith("Fruteria diciembre")
    nombres = sorted(p.name for p in destino.iterdir())
    assert nombres == ["01 - 0012-00010001 - FRUTERIA SOL S.A.pdf", "02 - 0012-00010002 - FRUTERIA SOL S.A.pdf",
                       "03 - 0012-00010003 - VERDULERIA LUNA.pdf",
                       "03 - NC 0012-00000500 (corrige 0012-00010003).pdf",
                       reclamos.DETALLE, reclamos.JUNTAS]
    assert pymupdf.open(destino / reclamos.JUNTAS).page_count == 4
    wb = openpyxl.load_workbook(destino / reclamos.DETALLE)
    assert wb["Faltan escanear"]["A2"].value == "99999"
    # Los PDF de la tanda siguen en su lugar (se copian, no se mueven) y otro reclamo igual no pisa al primero.
    assert res[0].pdf.is_file()
    assert reclamos.armar(salida, res, "Fruteria: diciembre") != destino


def test_numero_en_dos_puntos_de_venta_no_se_adivina(salida):
    res = reclamos.buscar(salida, [reclamos.Pedido("10001", 10001)], pv_principal=14)
    assert res[0].estado == "varias" and "0013-00010001" in res[0].detalle
    res = reclamos.buscar(salida, [reclamos.Pedido("0013-00010001", 10001, 13)])
    assert res[0].numero == "0013-00010001" and res[0].estado == "escaneada"


def test_las_carpetas_de_reclamos_no_son_tandas(salida):
    res = reclamos.buscar(salida, [reclamos.Pedido("10003", 10003, 12)])
    reclamos.armar(salida, res, "x")
    from clasificador.resumen import comprobantes
    assert {f["tanda"] for f in comprobantes(salida)} == {"Escaneo 2026-12-10"}
