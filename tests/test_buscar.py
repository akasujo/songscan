"""Búsqueda por número en la ventana (datos inventados)."""
import pytest

from clasificador.buscar import coincide

FACTURA = {"numero": "0012-00012345", "orden_compra": "987654", "remitos": "0015-00004321 | 4400",
           "documentos_asociados": "Nota de Crédito A 0012-00000777 | Remito 0015-00004321",
           "importe": "1.234,50", "cliente": "FRUTERIA EL SOL S.A", "motivo": ""}
NOTA_SOLA = {"numero": "NC 0012-00000888", "motivo": "Corrige la factura 0012-00055555, que no está en este lote."}


@pytest.mark.parametrize("consulta", ["12345", "0012-00012345", "00012345", "A0001200012345",
                                      "FAC A 0012-00012345", "fac a0001200012345", " 12345 "])
def test_factura_por_su_numero_en_cualquier_forma(consulta):
    assert coincide(FACTURA, consulta) == "factura"


def test_por_documentos_remitos_y_orden_de_compra():
    assert coincide(FACTURA, "777") == "documento"
    assert coincide(FACTURA, "NC 0012-00000777") == "documento"
    assert coincide(FACTURA, "4321") == "remito"
    assert coincide(FACTURA, "4400") == "remito"           # listado en la factura, sin escanear
    assert coincide(FACTURA, "987654") == "orden de compra"
    assert coincide(NOTA_SOLA, "55555") == "nota de la factura"


def test_lo_que_no_es():
    assert coincide(FACTURA, "12") is None                 # muy corto
    assert coincide(FACTURA, "54321") is None
    assert coincide(FACTURA, "fruteria sol") == "texto"
    assert coincide(FACTURA, "almacen") is None
