from datetime import date
from pathlib import Path

from clasificador.tango import FacturaTango
from clasificador.vencimientos import cuando, de_la_semana, semana, vence_esta_semana

HOY = date(2026, 12, 23)  # miércoles


def _ft(numero, vto, estado="PENDIENTE", cod="100200", razon="ALMACEN EJEMPLO S.A.", importe=100.0):
    return FacturaTango(numero, "FAC", cod, razon, "2026-11-20", vto, importe, [estado])


def test_semana_de_lunes_a_domingo():
    assert semana(HOY) == (date(2026, 12, 21), date(2026, 12, 27))


def test_solo_lo_sin_cobrar_de_esta_semana():
    assert vence_esta_semana(_ft("0012-00000001", "2026-12-24"), HOY)
    assert vence_esta_semana(_ft("0012-00000001", "2026-12-21"), HOY)  # venció el lunes y sigue sin cobrar
    assert not vence_esta_semana(_ft("0012-00000001", "2026-12-28"), HOY)  # la semana que viene
    assert not vence_esta_semana(_ft("0012-00000001", "2026-12-20"), HOY)  # la semana pasada
    assert not vence_esta_semana(_ft("0012-00000001", "2026-12-24", estado="IMPUTADA"), HOY)  # ya cobrada
    assert not vence_esta_semana(_ft("0012-00000001", ""), HOY)
    assert not vence_esta_semana(None, HOY)


def test_agrupado_por_cliente_con_su_pdf(tmp_path):
    tango = {"0012-00000001": _ft("0012-00000001", "2026-12-26", importe=50.0),
             "0012-00000002": _ft("0012-00000002", "2026-12-22", importe=25.0),
             "0012-00000003": _ft("0012-00000003", "2026-12-24", cod="000700", razon="OTRO CLIENTE SRL"),
             "0012-00000004": _ft("0012-00000004", "2027-01-15")}
    filas = [("Escaneo 2026-12-01", {"numero": "0012-00000001", "estado": "OK", "cliente": "ALMACEN EJEMPLO",
                                     "ruta_salida": "../Facturas por día/2026-11-20/ALMACEN EJEMPLO/0012-00000001.pdf"})]
    clientes = de_la_semana(tango, filas, tmp_path, HOY)
    assert [c.nombre for c in clientes] == ["ALMACEN EJEMPLO", "OTRO CLIENTE SRL"]  # el que vence primero arriba
    almacen = clientes[0]
    assert [v.numero for v in almacen.facturas] == ["0012-00000002", "0012-00000001"] and almacen.total == 75.0
    assert almacen.facturas[0].vencida and almacen.facturas[0].pdf is None  # no se escaneó todavía
    assert almacen.facturas[1].pdf == Path(tmp_path) / "Escaneo 2026-12-01" / filas[0][1]["ruta_salida"]
    assert cuando(almacen.facturas[0], HOY) == "venció el martes 22/12"
    assert cuando(almacen.facturas[1], HOY) == "vence el sábado 26/12"
