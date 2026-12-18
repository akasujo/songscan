"""Vista en vivo: las facturas aparecen con su número y cliente a medida que se leen las hojas."""
from clasificador.en_vivo import Vista
from clasificador.modelos import Pagina


def _factura(numero, hoja, **kw):
    p = Pagina(archivo="a.pdf", pagina=hoja, hash="h", propio=True, tipo_cmp=1, numero=numero,
               tipo="comprobante_propio", tipo_nombre="Factura A")
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def test_facturas_documentos_y_copias():
    v = Vista({"30111111118": "Cliente Config"})
    assert v.agregar(_factura("0012-00000002", 0, cuit_receptor="30111111118", fecha="2026-12-15",
                              importe=1234.5))
    assert v.agregar(_factura("0012-00000002", 1, copia="DUPLICADO"))  # otra copia: misma fila
    assert not v.agregar(_factura("0012-00000002", 1))                  # la misma hoja dos veces
    doc = Pagina(archivo="a.pdf", pagina=2, hash="h", tipo="parte_x", tipo_nombre="Parte de recepción",
                 factura_ref="0012-00000002")
    assert v.agregar(doc)
    assert v.agregar(_factura("0012-00000001", 3, cliente="SUPER SA", fecha="2026-12-14"))
    filas = {f["numero"]: f for f in v.filas()}
    assert len(filas) == 2
    f = filas["0012-00000002"]
    assert (f["cliente"], f["fecha"], f["importe"]) == ("Cliente Config", "2026-12-15", "1.234,50")
    assert f["documentos_asociados"] == "Parte de recepción" and f["en_vivo"]
    assert filas["0012-00000001"]["cliente"] == "SUPER SA"


def test_hojas_desconocidas_u_otros_no_suman():
    v = Vista()
    assert not v.agregar(Pagina(archivo="a.pdf", pagina=0, hash="h"))
    assert not v.agregar(_factura("0012-00000003", 1, otro=True))
    assert v.filas() == []
