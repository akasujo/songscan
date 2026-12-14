"""Pruebas rápidas: no necesitan escaneos ni Tesseract."""
import base64
import json

import pymupdf
import pytest

from clasificador.agrupar import _falta_un_digito, agrupar
from clasificador.catalogo import cargar_catalogo, clasificar, normalizar_comprobante
from clasificador.config import RAIZ
from clasificador.exportar import nombre_libre
from clasificador.modelos import Pagina
from clasificador.qr import decodificar_url_arca

PISTAS = {"con_documentos": r"(?i)\bcon\b.*parte", "sin_documentos": r"(?i)\bsin\b.*parte"}


@pytest.fixture(scope="module")
def tipos():
    return cargar_catalogo(RAIZ / "catalogo")


# ------------------------------------------------------------------ QR

def _url(d: dict, dominio="afip") -> str:
    return f"https://www.{dominio}.gob.ar/fe/qr/?p=" + base64.b64encode(json.dumps(d).encode()).decode()


def test_qr_arca_decodifica():
    d = {"ver": 1, "fecha": "2026-01-15", "cuit": 30655587620, "ptoVta": 12, "tipoCmp": 1,
         "nroCmp": 16380, "importe": 1234.5, "moneda": "PES", "ctz": 1, "tipoDocRec": 80,
         "nroDocRec": 30590360763, "tipoCodAut": "E", "codAut": 76123456789012}
    for dominio in ("afip", "arca"):
        q = decodificar_url_arca(_url(d, dominio))
        assert (q.pto_vta, q.nro_cmp, q.tipo_cmp, q.fecha) == (12, 16380, 1, "2026-01-15")
        assert q.nro_doc_rec == "30590360763"


def test_qr_que_no_es_de_arca():
    assert decodificar_url_arca("https://example.com/fe/qr/?p=eyJ9") is None
    assert decodificar_url_arca("0217-001834381") is None
    assert decodificar_url_arca("https://www.afip.gob.ar/fe/qr/?p=no-es-base64!!") is None


# ------------------------------------------------------------------ números

@pytest.mark.parametrize("crudo,esperado", [
    ("1200016380", "0012-00016380"),          # parte de recepción
    ("12300036899", "0012-00036899"),         # OCR agregó un dígito al punto de venta
    ("1800039029", "0012-00039029"),          # OCR cambió el punto de venta
    ("001200031304", "0012-00031304"),        # comprobante de recepción
    ("0012 - 00036026", "0012-00036026"),     # RECADV
    ("0120 - 00038638", "0012-00038638"),
    ("0001200046153", "0012-00046153"),       # "FAC A0001200046153" de una nota de crédito
    ("09012-00035190", "0012-00035190"),      # Comp Nro. leído por OCR
    ("0O12-0OO45118", "0012-00045118"),       # letras O en lugar de ceros
])
def test_normalizar_comprobante(crudo, esperado):
    assert normalizar_comprobante(crudo, [12]) == esperado


def test_falta_un_digito():
    assert _falta_un_digito("120004301", "0012-00044301")
    assert not _falta_un_digito("1200031304", "0012-00031404")  # número cambiado: no es lo mismo
    assert not _falta_un_digito("1200044301", "0012-00044301")
    assert not _falta_un_digito(None, "0012-00044301")


# ------------------------------------------------------------------ clasificación

def test_clasificar_documentos_cencosud(tipos):
    parte = ("Empresa: Cencosud S.A. Parte de Recepción del Proveedor Scanning Parte: 15-5231-00119627\n"
             "CC Receptor: 5231 - Jumbo Almagro Proveedor: 4578 - Industrias alimenticias song S.a.\n"
             "Nro. Documento: 1200016380\nFecha Documento: 15/1/2026")
    assert clasificar(parte, tipos).id == "cencosud_parte_recepcion"
    recadv = "Aviso Recepción de Mercadería (RECADV)\nDOCUMENTOS DE REFERENCIA\nFACTURA N*: 0012 - 00021438"
    assert clasificar(recadv, tipos).id == "cencosud_recadv"
    comp = "DOCUMENTO NO VALIDO COMO FACTURA\nCOMPROBANTE RECEPCION\nTipo y Nro Comp: Factura A:001200031304"
    assert clasificar(comp, tipos).id == "cencosud_comprobante_recepcion"
    factura = "FACTURA\nComp Nro.: 00012-00035190\nIndustrias Alimenticias Song S.A."
    assert clasificar(factura, tipos).id == "comprobante_propio"
    assert clasificar("texto cualquiera sin nada conocido", tipos) is None


# ------------------------------------------------------------------ agrupación

def _fac(archivo, numero, copia="DUPLICADO", carpeta="Con parte de recepcion"):
    return Pagina(archivo=archivo, pagina=0, hash=archivo, carpeta=carpeta, tipo="comprobante_propio",
                  propio=True, tipo_cmp=1, numero=numero, copia=copia, tipo_nombre="Factura A")


def _doc(archivo, tipo, ref=None, crudo=None, n_propio=None, carpeta="Con parte de recepcion"):
    return Pagina(archivo=archivo, pagina=0, hash=archivo, carpeta=carpeta, tipo=tipo, tipo_nombre=tipo,
                  documento_de_recepcion=True, factura_ref=ref, ref_crudo=crudo or ref, numero_propio=n_propio)


def test_agrupar_casos_de_la_muestra(tipos):
    P, C, R = "cencosud_parte_recepcion", "cencosud_comprobante_recepcion", "cencosud_recadv"
    paginas = [
        _fac("1_0001.pdf", "0012-00016380"),
        _doc("1_0002.pdf", P, "0012-00016380"),
        # ORIGINAL y DUPLICADO + comprobante de 2 hojas con otro número
        _fac("1_0003.pdf", "0012-00031404", "DUPLICADO"),
        _fac("1_0004.pdf", "0012-00031404", "ORIGINAL"),
        _doc("1_0005.pdf", C, "0012-00031304", n_propio="0217-001852733"),
        _doc("1_0006.pdf", C, "0012-00031304", n_propio="0217-001852733"),
        # Dos copias separadas por un documento
        _fac("1_0007.pdf", "0012-00035190"),
        _doc("1_0008.pdf", P, "0012-00031519"),
        _fac("1_0009.pdf", "0012-00035190"),
        _doc("1_0010.pdf", R, "0012-00031519"),
        # Factura en "Con parte" sin documentos
        _fac("1_0011.pdf", "0012-00036809"),
        # Dígito faltante
        _fac("1_0012.pdf", "0012-00044301"),
        _doc("1_0013.pdf", P, "0012-20004301", crudo="120004301"),
        # Otra tanda, carpeta "Sin parte": parte ilegible, y una factura con su parte correcto
        _fac("2_0001.pdf", "0012-00022245", carpeta="Sin parte de recepcion"),
        _doc("2_0002.pdf", P, None, carpeta="Sin parte de recepcion"),
        _fac("2_0003.pdf", "0012-00034787", carpeta="Sin parte de recepcion"),
        _doc("2_0004.pdf", P, "0012-00034787", carpeta="Sin parte de recepcion"),
    ]
    res = agrupar(paginas, tipos, PISTAS)
    g = {x.numero: x for x in res.grupos}
    # Sin fecha ni cliente, quedan ordenadas por número (el orden es día, cliente, número).
    assert list(g) == ["0012-00016380", "0012-00022245", "0012-00031404", "0012-00034787",
                       "0012-00035190", "0012-00036809", "0012-00044301"]
    assert not g["0012-00016380"].problemas and len(g["0012-00016380"].documentos) == 1
    # Con fecha, manda el día y después el cliente
    a = _fac("3_0001.pdf", "0012-00000002"); a.fecha, a.cliente = "2026-01-02", "ZETA"
    b = _fac("3_0002.pdf", "0012-00000003"); b.fecha, b.cliente = "2026-01-01", "ZETA"
    c = _fac("3_0003.pdf", "0012-00000001"); c.fecha, c.cliente = "2026-01-02", "ALFA"
    assert [x.numero for x in agrupar([a, b, c], tipos, PISTAS).grupos] == [
        "0012-00000003", "0012-00000001", "0012-00000002"]
    # ORIGINAL primero; las dos hojas del comprobante forman un solo documento
    assert [p.copia for p in g["0012-00031404"].copias] == ["ORIGINAL", "DUPLICADO"]
    assert len(g["0012-00031404"].documentos) == 1 and len(g["0012-00031404"].documentos[0].paginas) == 2
    assert g["0012-00031404"].tiene_problemas
    assert len(g["0012-00035190"].copias) == 2 and len(g["0012-00035190"].documentos) == 2
    assert g["0012-00035190"].tiene_problemas
    assert g["0012-00036809"].tiene_problemas and "carpeta" in g["0012-00036809"].problemas[0]
    assert not g["0012-00044301"].tiene_problemas and g["0012-00044301"].observaciones
    assert g["0012-00022245"].tiene_problemas and "ilegible" in g["0012-00022245"].problemas[0]
    assert not g["0012-00034787"].tiene_problemas
    assert any("0012-00034787" in o for o in res.observaciones)
    assert not res.sin_asignar


def test_documento_sin_factura_previa_queda_sin_asignar(tipos):
    res = agrupar([_doc("1_0001.pdf", "cencosud_recadv", "0012-00099999")], tipos, PISTAS)
    assert not res.grupos and len(res.sin_asignar) == 1


def test_el_contexto_no_cruza_tandas(tipos):
    paginas = [_fac("1_0001.pdf", "0012-00000001"), _doc("2_0001.pdf", "cencosud_recadv", "0012-00099999")]
    res = agrupar(paginas, tipos, PISTAS)
    assert len(res.sin_asignar) == 1 and not res.grupos[0].documentos


def test_nota_de_credito_va_con_su_factura(tipos):
    nc = Pagina(archivo="1_0002.pdf", pagina=0, hash="x", tipo="comprobante_propio", propio=True, tipo_cmp=3,
                numero="0012-00009356", factura_ref="0012-00046153", tipo_nombre="Nota de Crédito A")
    res = agrupar([_fac("1_0001.pdf", "0012-00046153", carpeta=""), nc], tipos, PISTAS)
    assert res.grupos[0].documentos[0].principal is nc and not res.grupos[0].problemas



def _nota(archivo, numero, ref, tipo_cmp=3, copia="ORIGINAL"):
    return Pagina(archivo=archivo, pagina=0, hash=archivo, tipo="comprobante_propio", propio=True,
                  tipo_cmp=tipo_cmp, numero=numero, factura_ref=ref, copia=copia, fecha="2026-12-11",
                  tipo_nombre="Nota de Crédito A" if tipo_cmp == 3 else "Nota de Débito A")


def test_nota_de_otro_lote_no_se_pega_a_la_factura_anterior(tipos):
    """Clientes como South: facturas solas y, otro día, una NC o ND de una factura vieja."""
    paginas = [_fac("1_0001.pdf", "0012-00050001", carpeta=""),
               _nota("1_0002.pdf", "0012-00009400", "0012-00041000"),               # NC de factura vieja
               _nota("1_0003.pdf", "0012-00009400", "0012-00041000", copia="DUPLICADO"),
               _nota("1_0004.pdf", "0012-00001200", "0012-00042000", tipo_cmp=2),   # ND
               _fac("1_0005.pdf", "0012-00050002", carpeta="")]
    res = agrupar(paginas, tipos, PISTAS)
    por_numero = {g.numero: g for g in res.grupos}
    assert set(por_numero) == {"0012-00050001", "0012-00050002", "NC 0012-00009400", "ND 0012-00001200"}
    assert not por_numero["0012-00050001"].documentos and not por_numero["0012-00050001"].problemas
    nc = por_numero["NC 0012-00009400"]
    assert len(nc.copias) == 2 and not nc.problemas
    assert any("0012-00041000" in o for o in nc.observaciones)
    assert not res.sin_asignar


def test_nota_sin_factura_va_a_su_carpeta_y_vuelve_cuando_aparece(tipos, tmp_path):
    """Una NC cuya factura no está en ninguna tanda va a «NC sin factura»; cuando se procesa la tanda
    con su factura, la tanda de la nota queda vieja y al rehacerla la nota pasa a Día/Cliente."""
    from clasificador.exportar import NOTAS_SIN_FACTURA, carpeta_grupo
    from clasificador.procesar import _ref_nota, _ubicar_facturas_de_notas, facturas_aparecidas

    def nota_sola():
        res = agrupar([_nota("1_0001.pdf", "0012-00009400", "0012-00041000")], tipos, PISTAS)
        _ubicar_facturas_de_notas(res, tmp_path, "Escaneo 2026-12-13")
        return res.grupos[0]

    g = nota_sola()
    assert g.sin_factura and carpeta_grupo(g).name == NOTAS_SIN_FACTURA and not g.problemas
    man = {"notas_sin_factura": [_ref_nota(g)]}
    assert not facturas_aparecidas(man, tmp_path, "Escaneo 2026-12-13")

    otra = tmp_path / "Escaneo 2026-12-15"
    otra.mkdir()
    (otra / "indice.csv").write_text("numero;ruta_salida\n0012-00041000;2026-12-10/SOUTH/0012-00041000.pdf\n",
                                     encoding="utf-8-sig")
    assert facturas_aparecidas(man, tmp_path, "Escaneo 2026-12-13")
    g = nota_sola()
    assert not g.sin_factura and carpeta_grupo(g).name != NOTAS_SIN_FACTURA
    assert any("Escaneo 2026-12-15" in o for o in g.observaciones)


def test_nota_sin_factura_legible_va_a_revisar(tipos):
    res = agrupar([_fac("1_0001.pdf", "0012-00050001", carpeta=""),
                   _nota("1_0002.pdf", "0012-00009401", None)], tipos, PISTAS)
    g = {g.numero: g for g in res.grupos}
    assert not g["0012-00050001"].documentos and not g["0012-00050001"].problemas
    assert g["NC 0012-00009401"].problemas

def test_listado_de_varias_paginas_es_otro(tipos):
    p0 = Pagina(archivo="L.pdf", pagina=0, hash="l", tipo="listado_comprobantes", otro=True)
    p1 = Pagina(archivo="L.pdf", pagina=1, hash="l")
    res = agrupar([p0, p1], tipos, PISTAS)
    assert len(res.otros) == 2 and not res.sin_asignar


# ------------------------------------------------------------------ salida

def test_nombre_libre_no_pisa(tmp_path):
    (tmp_path / "0012-00000001.pdf").write_bytes(b"x")
    assert nombre_libre(tmp_path, "0012-00000001").name == "0012-00000001 (2).pdf"


def test_combinar_endereza_paginas(tmp_path):
    from clasificador.exportar import combinar
    doc = pymupdf.open()
    doc.new_page()
    doc.save(tmp_path / "a.pdf")
    p = Pagina(archivo="a.pdf", pagina=0, hash="a", rotacion=90)
    combinar([p], tmp_path, tmp_path / "out.pdf")
    assert pymupdf.open(tmp_path / "out.pdf")[0].rotation == 90


# ------------------------------------------------------------------ lotes por día y candado

def _pdf(ruta, texto="x"):
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), texto)
    d.save(ruta)
    d.close()
    return ruta


def _viejo(ruta, horas=1):
    import os
    import time
    t = time.time() - horas * 3600
    os.utime(ruta, (t, t))


def test_lotes_por_dia_segun_nombre_del_escaner(tmp_path):
    from clasificador.escaneo import listar
    from clasificador.lotes import lotes_por_dia
    for i, nombre in enumerate(["20261211144216167_0002.pdf", "20261211144216167_0001.pdf",
                                "20261212090000000_0001.pdf", "escaneo raro.pdf"]):
        _viejo(_pdf(tmp_path / nombre, str(i)))
    (tmp_path / "Reclamo armado a mano").mkdir()
    _viejo(_pdf(tmp_path / "Reclamo armado a mano" / "20261211150000000_0001.pdf", "sub"))
    lotes = lotes_por_dia(listar(tmp_path, recursivo=False))
    from datetime import datetime
    guardado = datetime.fromtimestamp((tmp_path / "escaneo raro.pdf").stat().st_mtime).date()
    raro = f"Escaneo {guardado.isoformat()}"  # sin fecha en el nombre: se usa la de guardado
    assert set(lotes) == {"Escaneo 2026-12-11", "Escaneo 2026-12-12", raro}
    assert [e.rel for e in lotes["Escaneo 2026-12-11"]] == ["20261211144216167_0001.pdf", "20261211144216167_0002.pdf"]


def test_listar_saltea_recientes_y_danados_y_recuerda_hashes(tmp_path):
    from clasificador.escaneo import listar
    _viejo(_pdf(tmp_path / "20261211000000000_0001.pdf"))
    _pdf(tmp_path / "20261211000000000_0002.pdf")          # recién guardado
    roto = tmp_path / "20261211000000000_0003.pdf"
    roto.write_bytes(b"%PDF-1.7 a medio")
    _viejo(roto)
    avisos, memo = [], {}
    out = listar(tmp_path, espera_min=2, memo=memo, aviso=avisos.append)
    assert [e.rel for e in out] == ["20261211000000000_0001.pdf"]
    assert any("próxima corrida" in a for a in avisos) and any("no se puede abrir" in a for a in avisos)
    assert len(memo) == 1
    clave = next(iter(memo))
    memo[clave][2] = "hash-recordado"
    assert listar(tmp_path, espera_min=2, memo=memo, aviso=lambda _: None)[0].hash == "hash-recordado"


def test_candado_impide_dos_corridas(tmp_path):
    from clasificador.lotes import CANDADO, Candado, YaEnProceso
    with Candado(tmp_path):
        assert (tmp_path / CANDADO).exists()
        with pytest.raises(YaEnProceso):
            with Candado(tmp_path):
                pass
    assert not (tmp_path / CANDADO).exists()
    (tmp_path / CANDADO).write_text("corrida cortada", encoding="utf-8")
    _viejo(tmp_path / CANDADO, horas=13)
    with Candado(tmp_path):  # vencido: se toma igual
        pass


# ------------------------------------------------------------------ asistente y muestras

PARTE = """CENCOSUD S.A. Parte de Recepción del Proveedor
Proveedor: INDUSTRIAS ALIMENTIC Nro. Documento: {nro}
Fecha Documento: 10/03/2026  Fecha Contable: 11/03/2026
UxB Descripción Packaging  Cantidad
Total Parte: 12"""
FACTURA = """INDUSTRIAS ALIMENTICIAS SONG S.A. FACTURA A Comp Nro: 0012-{nro}
Fecha de emisión 10/03/2026 Total 1,234.50 Orden de compra"""


def test_asistente_propone_frases_y_regla():
    from clasificador.asistente import armar_yaml, proponer_frases, regla_numero, ubicar_numero
    import yaml
    from clasificador.catalogo import extraer, tipo_desde_dict, clasificar
    numeros = ["00022245", "00034787", "00016380", "00045570"]
    crudos = ["1200022245", "0012-00034787", "12 00016380", "120004557O"]  # con un error de OCR
    ejemplos = [PARTE.format(nro=c) for c in crudos]
    facturas = [FACTURA.format(nro=n) for n in numeros]
    frases_id, minimo = proponer_frases(ejemplos, facturas)
    assert "parte de recepcion" in " | ".join(frases_id) or "total parte" in frases_id
    assert not any("aliment" in f or "song" in f for f in frases_id)
    assert minimo >= 2
    ubic = [ubicar_numero(t, f"0012-{n}") for t, n in zip(ejemplos, numeros)]
    assert all(u for u in ubic)
    regex, etiqueta, _ = regla_numero(ubic)
    assert etiqueta == "nro documento"
    tipo = tipo_desde_dict(yaml.safe_load(armar_yaml("Cencosud", "Parte", frases_id, minimo, regex, etiqueta,
                                                     None, len(ejemplos))))
    for t, n in zip(ejemplos, numeros):
        assert clasificar(t, [tipo]) is tipo
        assert extraer(t, tipo.campos, [12])["factura_ref"] == f"0012-{n}"
    assert all(clasificar(f, [tipo]) is None for f in facturas)


def test_muestras_comparar_explica_diferencias():
    from clasificador.agrupar import Resultado
    from clasificador.modelos import Documento, Grupo
    from clasificador.muestras import comparar, filas_esperadas
    g = Grupo(numero="0012-00000001", copias=[_fac("a.pdf", "0012-00000001")])
    g.documentos.append(Documento([_doc("b.pdf", "cencosud_parte_recepcion", "0012-00000001")]))
    res = Resultado(grupos=[g])
    esperado = filas_esperadas(res)
    assert comparar(esperado, res) == []
    g.documentos.clear()
    g.problemas.append("algo")
    res.sin_asignar.append(Documento([_doc("b.pdf", "cencosud_parte_recepcion", None)]))
    difs = comparar(esperado, res)
    assert any("b.pdf" in d and "tenía que ser" in d for d in difs)
    assert any("ahora va a Otros" in d for d in difs)


def test_cambio_de_catalogo_solo_reanaliza_lo_afectado(tmp_path):
    from clasificador.catalogo import firmas_catalogo
    from clasificador.escaneo import Cache
    from clasificador.procesar import catalogo_vigente
    cat = tmp_path / "catalogo"
    (cat / "x").mkdir(parents=True)
    (cat / "x" / "a.yaml").write_text("id: tipo_a\nidentificar: {alguna: [hola]}\n", encoding="utf-8")
    f1 = firmas_catalogo(cat)
    cache = Cache(tmp_path / "c.json", f1)
    for n, tipo in ((0, "tipo_a"), (1, "desconocido")):
        cache.guardar(Pagina(archivo="f.pdf", pagina=n, hash="h", tipo=tipo))
    cache.escribir()
    man = {"catalogo": {"tipo_a": f1["tipo_a"], "desconocido": f1["*"]}}
    assert catalogo_vigente(man, f1) and catalogo_vigente({"catalogo": {"tipo_a": f1["tipo_a"]}}, f1)
    # Se suma un documento nuevo: lo desconocido se vuelve a mirar; lo de tipo_a no.
    (cat / "x" / "b.yaml").write_text("id: tipo_b\nidentificar: {alguna: [chau]}\n", encoding="utf-8")
    f2 = firmas_catalogo(cat)
    c2 = Cache(tmp_path / "c.json", f2)
    assert c2.obtener("h", 0) is not None and c2.obtener("h", 1) is None
    assert not catalogo_vigente(man, f2)
    assert catalogo_vigente({"catalogo": {"tipo_a": f1["tipo_a"]}}, f2)  # sin desconocidas: no se rehace
    assert catalogo_vigente({}, f2)  # manifiestos viejos: no se rehacen solos
