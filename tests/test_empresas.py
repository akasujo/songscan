"""Dos empresas con el mismo programa: Song (la principal) y CALS (otro CUIT, punto de venta 7)."""
from clasificador.catalogo import cargar_catalogo, clasificar
from clasificador.config import RAIZ, cargar_config, nombres_empresas
from clasificador.ocr import normalizar

TEXTO_CALS = """ORIGINAL
C-A-L-S FACTURA
Comp Nro: 00007-00008340
Servicio y Distribución de Productos Alimenticios Fecha de emisión: 19 11 26
CUIT: 30-70325047-1
RAZON SOCIAL: (103100) CENTRAL DE RESTAURANTES SRL
"""
TEXTO_SONG = TEXTO_CALS.replace("C-A-L-S", "Industrias Alimenticias Song S.A.").replace(
    "Servicio y Distribución de Productos Alimenticios", "").replace("30-70325047-1", "30-65558762-0")


def test_config_de_cals():
    assert list(nombres_empresas()) == ["song", "cals"]
    song, cals = cargar_config(), cargar_config(empresa="cals")
    assert (cals.cuit_emisor, cals.puntos_de_venta, cals.nombre_empresa) == ("30703250471", [7], "CALS")
    assert song.cuit_emisor != cals.cuit_emisor
    assert cals.clientes == song.clientes  # mismos clientes
    assert cals.catalogo == song.catalogo


def test_sin_qr_cada_empresa_reconoce_solo_sus_facturas():
    cat = RAIZ / "catalogo"
    song = cargar_catalogo(cat, cargar_config().frases_emisor)
    cals = cargar_catalogo(cat, cargar_config(empresa="cals").frases_emisor)
    t = clasificar(TEXTO_CALS, cals)
    assert t is not None and t.propio
    t = clasificar(TEXTO_CALS, song)
    assert t is None or not t.propio
    assert clasificar(TEXTO_SONG, song).propio
    t = clasificar(TEXTO_SONG, cals)
    assert t is None or not t.propio


def test_el_catalogo_de_song_queda_igual():
    cat = RAIZ / "catalogo"
    a = {t.id: (t.requiere, t.alguna) for t in cargar_catalogo(cat)}
    b = {t.id: (t.requiere, t.alguna) for t in cargar_catalogo(cat, cargar_config().frases_emisor)}
    assert a == b
    remito = next(t for t in cargar_catalogo(cat, cargar_config(empresa="cals").frases_emisor)
                  if t.id == "remito_propio")
    assert "song" not in [normalizar(k) for k in remito.requiere] and "c-a-l-s" in remito.requiere_emisor


# ---------------------------------------------------------------- PDF con hojas de Song y de CALS
from pathlib import Path  # noqa: E402

from clasificador.empresas import Otra, separar  # noqa: E402
from clasificador.modelos import Pagina  # noqa: E402

CALS = Otra("cals", "CALS", "30703250471", [7], Path("C:/Escaneos_CALS"))


def _hoja(n, **kw):
    p = Pagina(archivo="mezcla.pdf", pagina=n, hash="h")
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def _song(n, numero):
    return _hoja(n, propio=True, tipo_cmp=1, numero=numero, tipo="comprobante_propio")


def _cals(n):
    return _hoja(n, avisos=["QR de ARCA de otro emisor (CUIT 30703250471)"])


def test_cada_empresa_se_queda_con_lo_suyo():
    hojas = [_song(0, "0012-00000001"), _hoja(1, tipo="parte", factura_ref="0012-00000001"),
             _cals(2), _hoja(3, tipo="parte"),                                    # sin número: va con la anterior
             _hoja(4, tipo="parte", factura_ref="0012-00000001", ref_crudo="0012-00000001"),  # dice Song
             _hoja(5, tipo="remito", factura_ref="0012-00008340", ref_crudo="8340"),  # sin punto de venta
             _hoja(6, tipo="parte", factura_ref="0007-00008340"),                 # dice CALS
             _song(7, "0012-00000002"), _hoja(8, tipo="parte")]
    sep = separar(hojas, [12, 13], [CALS])
    assert [p.pagina for p in sep.propias] == [0, 1, 4, 7, 8]
    assert [p.pagina for p in sep.de_otras["cals"]] == [2, 3, 5, 6]


def test_sin_carpeta_de_la_otra_empresa_no_se_mueve_nada():
    hojas = [_song(0, "0012-00000001"), _cals(1)]
    sep = separar(hojas, [12, 13], [Otra("cals", "CALS", "30703250471", [7], None)])
    assert sep.propias == hojas and not sep.de_otras


def test_factura_de_otro_emisor_que_no_es_cals_sigue_en_otros():
    hojas = [_song(0, "0012-00000001"), _hoja(1, avisos=["QR de ARCA de otro emisor (CUIT 30590360763)"])]
    sep = separar(hojas, [12, 13], [CALS])
    assert sep.propias == hojas and not sep.de_otras
