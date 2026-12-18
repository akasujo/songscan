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
