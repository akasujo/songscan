"""«Releer dudosas»: solo las hojas que no quedaron seguras se vuelven a leer, a fondo y una sola vez."""
import json

from clasificador import escaneo, procesar
from clasificador.config import Config
from clasificador.escaneo import Entrada, es_dudosa, mejor
from clasificador.modelos import Pagina


def _cfg():
    cfg = Config.__new__(Config)
    cfg.procesos = 1
    return cfg


def test_que_es_dudosa():
    assert es_dudosa({"tipo": "desconocido", "avisos": []})
    assert not es_dudosa({"tipo": "desconocido", "avisos": ["QR de ARCA de otro emisor (CUIT 1)"]})
    assert not es_dudosa({"tipo": "comprobante_propio", "propio": True, "confianza": 1.0})
    assert not es_dudosa({"tipo": "comprobante_propio", "propio": True, "confianza": 0.95})
    assert es_dudosa({"tipo": "comprobante_propio", "propio": True, "confianza": 0.7})  # sin QR
    assert not es_dudosa({"tipo": "parte", "factura_ref": "0012-00012345", "confianza": 0.8})
    assert es_dudosa({"tipo": "parte", "factura_ref": "0012-00012345", "confianza": 0.8,
                      "avisos": ["Lectura dudosa del número de factura: '12 345'"]})
    assert es_dudosa({"tipo": "parte", "confianza": 0.3})
    # un remito que nunca trae la factura no es dudoso por no tenerla
    assert not es_dudosa({"tipo": "remito_propio", "confianza": 0.3}, con_ref={"parte"})
    assert es_dudosa({"tipo": "parte", "confianza": 0.3}, con_ref={"parte"})


def test_mejor():
    vieja = Pagina(archivo="a.pdf", pagina=0, hash="h", carpeta="", tipo="desconocido", confianza=0.0)
    nueva = Pagina(archivo="a.pdf", pagina=0, hash="h", carpeta="", tipo="parte", confianza=0.8,
                   factura_ref="0012-00000001")
    assert mejor(nueva, vieja) and not mejor(vieja, nueva) and not mejor(vieja, vieja)


def _hoja_mejor(args):
    ruta, pagina, rel, hash_, carpeta, cfg = args[:6]
    a_fondo = len(args) > 6 and args[6]
    p = Pagina(archivo=rel, pagina=pagina, hash=hash_, carpeta=carpeta)
    if a_fondo and pagina == 0:  # la hoja 0 se lee bien a fondo; la 1 sigue igual de mal
        p.tipo, p.confianza, p.factura_ref = "parte", 0.8, "0012-00000001"
    return p


def test_releer_solo_las_dudosas_una_vez(monkeypatch, tmp_path):
    entradas = [Entrada(ruta=tmp_path / "a.pdf", rel="a.pdf", carpeta="", hash="h", paginas=3)]
    cache = escaneo.Cache(tmp_path / "cache.json")
    cache.guardar(Pagina(archivo="a.pdf", pagina=0, hash="h", carpeta=""))  # desconocida
    cache.guardar(Pagina(archivo="a.pdf", pagina=1, hash="h", carpeta=""))  # desconocida
    cache.guardar(Pagina(archivo="a.pdf", pagina=2, hash="h", carpeta="", tipo="comprobante_propio",
                         propio=True, confianza=1.0, numero="0012-00000001"))
    cache.escribir()
    leidas = []

    def trabajo(args):
        leidas.append((args[1], len(args) > 6 and args[6]))
        return _hoja_mejor(args)

    monkeypatch.setattr(escaneo, "_trabajo", trabajo)
    cache = escaneo.Cache(tmp_path / "cache.json")
    releer = procesar.hojas_dudosas(entradas, cache, tmp_path)
    assert releer == {"h#0", "h#1"}
    avisos = []
    paginas = escaneo.analizar_entradas(entradas, _cfg(), cache, aviso=avisos.append, releer=releer)
    assert sorted(leidas) == [(0, True), (1, True)]  # la factura con QR no se volvió a leer
    assert paginas[0].tipo == "parte" and paginas[1].tipo == "desconocido" and paginas[2].numero
    assert any("1 de 2" in a for a in avisos)
    # quedan marcadas: la segunda vez no hay nada para releer
    cache = escaneo.Cache(tmp_path / "cache.json")
    assert procesar.hojas_dudosas(entradas, cache, tmp_path) == set()


def test_releer_las_que_tienen_problema(tmp_path):
    entradas = [Entrada(ruta=tmp_path / "a.pdf", rel="a.pdf", carpeta="", hash="h", paginas=1)]
    cache = escaneo.Cache(tmp_path / "cache.json")
    cache.guardar(Pagina(archivo="a.pdf", pagina=0, hash="h", carpeta="", tipo="parte", confianza=0.8,
                         factura_ref="0012-00000009"))
    assert procesar.hojas_dudosas(entradas, cache, tmp_path) == set()
    (tmp_path / ".para_corregir.json").write_text(json.dumps(
        {"items": [{"problema": "La factura 0012-00000009 no está en la tanda", "claves": ["h#0"]}]}))
    assert procesar.hojas_dudosas(entradas, cache, tmp_path) == {"h#0"}
