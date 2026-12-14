"""Pruebas rápidas: CUIT, cuenta corriente de Tango (Excel inventado) y nombre del cliente."""
from datetime import datetime

import openpyxl
import pytest

from clasificador.agrupar import Resultado
from clasificador.clientes import Directorio, completar_clientes, nombre_plausible
from clasificador.config import Config
from clasificador.cuit import buscar_cuits, cuit_valido
from clasificador.modelos import Grupo, Pagina
from clasificador.tango import cargar, leer, numero_tango

CUIT_CLIENTE = "30590360763"   # el de config.yaml de ejemplo
CUIT_EMPRESA = "30655587620"


def test_cuit_valido():
    assert cuit_valido(CUIT_CLIENTE) and cuit_valido(CUIT_EMPRESA)
    assert cuit_valido("30-59036076-3")
    assert not cuit_valido("30590360764")      # dígito verificador mal leído
    assert not cuit_valido("12345678901")


def test_buscar_cuits_en_texto_de_ocr():
    texto = "CUIT N°30-65558762-0 ... Responsable inscripto   30-59036076-3\nCONDICION 30-59036076-4"
    assert buscar_cuits(texto) == [CUIT_EMPRESA, CUIT_CLIENTE]  # el último no cumple el verificador


def test_nombre_plausible():
    assert nombre_plausible("5 AN") is None
    assert nombre_plausible(" FRUTERIA EL SOL S.A. ") == "FRUTERIA EL SOL S.A"


def test_numero_tango():
    assert numero_tango("A0001200042869") == "0012-00042869"
    assert numero_tango("0012-00042869") == "0012-00042869"
    assert numero_tango("FAC") is None


def _excel(ruta):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Cuenta corriente"])  # título antes del encabezado
    ws.append(["COD_CLI", "RAZON_SOC", "FECHA", "T_COMP", "N_COMP", "FECHA_VTO", "FECHA_APL",
               "TCOMP_APL", "NCOMP_APL", "IMPORTE", "IMP_CTA"])
    ws.append(["000123", "CLIENTE DE PRUEBA SA", datetime(2026, 7, 15), "FAC", "A0001200035190",
               datetime(2026, 9, 13), None, None, None, 112500.75, "PENDIENT"])
    ws.append(["000123", "CLIENTE DE PRUEBA SA", datetime(2026, 7, 20), "N/C", "A0001200009356",
               None, datetime(2026, 7, 20), "FAC", "A0001200035190", -12000, "IMPUTADO"])
    ws.append(["000456", "OTRO CLIENTE SRL", "02/08/2026", "FAC", "A0001200040000",
               "01/09/2026", None, None, None, "1.000,50", "PENDIENT"])
    wb.save(ruta)


def test_leer_cuenta_corriente(tmp_path):
    ruta = tmp_path / "cta_cte.xlsx"
    _excel(ruta)
    f = leer(ruta)
    assert set(f) == {"0012-00035190", "0012-00040000"}  # la N/C no es una factura
    t = f["0012-00035190"]
    assert (t.cod_cli, t.razon_social, t.fecha, t.vencimiento, t.importe) == (
        "000123", "CLIENTE DE PRUEBA SA", "2026-07-15", "2026-09-13", 112500.75)
    assert t.estado == "Pendiente de cobro"
    assert [(a.tipo, a.numero, a.importe) for a in t.aplicaciones] == [("N/C", "0012-00009356", -12000)]
    assert f["0012-00040000"].importe == 1000.5 and f["0012-00040000"].fecha == "2026-08-02"


def test_cargar_toma_el_excel_de_la_carpeta_tango(tmp_path):
    assert cargar(tmp_path) == ({}, "")
    (tmp_path / "Tango").mkdir()
    _excel(tmp_path / "Tango" / "cta_cte.xlsx")
    facturas, firma = cargar(tmp_path)
    assert "0012-00035190" in facturas and firma.startswith("cta_cte.xlsx|")


def _grupo(numero, cuit=None, cliente=None):
    p = Pagina(archivo=f"{numero}.pdf", pagina=0, hash=numero, tipo="comprobante_propio", propio=True,
               tipo_cmp=1, numero=numero, cuit_receptor=cuit, cliente=cliente)
    return Grupo(numero=numero, copias=[p])


def test_completar_clientes(tmp_path):
    _excel(tmp_path / "x.xlsx")
    tango = leer(tmp_path / "x.xlsx")
    cuit2 = "30500010912"  # CUIT válido sin nombre en ningún lado
    assert cuit_valido(cuit2)
    res = Resultado(grupos=[
        _grupo("0012-00035190", CUIT_CLIENTE, cliente="5 AN"),   # está en Tango
        _grupo("0012-00099999", CUIT_CLIENTE),                   # no está en Tango: aprende por el CUIT
        _grupo("0012-00088888", cuit2),                          # nadie lo conoce: queda el CUIT
        _grupo("0012-00077777", None, cliente="FRUTERIA EL SOL"),  # sin CUIT: lo leído por OCR
    ])
    d = Directorio(tmp_path)
    completar_clientes(res, Config(clientes={}), d, tango)
    nombres = [g.factura.cliente for g in res.grupos]
    assert nombres == ["CLIENTE DE PRUEBA SA", "CLIENTE DE PRUEBA SA", "CUIT 30-50001091-2", "FRUTERIA EL SOL"]
    assert res.grupos[0].tango.cod_cli == "000123"
    # Lo aprendido queda guardado para la próxima vez, aunque no haya Excel
    res2 = Resultado(grupos=[_grupo("0012-00011111", CUIT_CLIENTE)])
    completar_clientes(res2, Config(clientes={}), Directorio(tmp_path), {})
    assert res2.grupos[0].factura.cliente == "CLIENTE DE PRUEBA SA"
    # Lo cargado a mano en config.yaml manda
    res3 = Resultado(grupos=[_grupo("0012-00035190", CUIT_CLIENTE)])
    completar_clientes(res3, Config(clientes={CUIT_CLIENTE: "CENCOSUD S.A."}), Directorio(tmp_path), tango)
    assert res3.grupos[0].factura.cliente == "CENCOSUD S.A."


@pytest.mark.parametrize("texto", ["", "sin cuit"])
def test_buscar_cuits_vacio(texto):
    assert buscar_cuits(texto) == []
