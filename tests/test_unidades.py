"""Pruebas rápidas: no necesitan escaneos ni Tesseract."""
import base64
import json
from pathlib import Path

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
    # Papeles que no son de una operación (texto inventado, con la forma de los reales).
    mail = ("ventas\nDe: Juana Perez [juana@cliente.com.ar]\nEnviado el: viernes, 27 de noviembre de 2026 15:31\n"
            "Para: ventas; Pedro\nCC: Luca\nAsunto: Solicitud de Vegetales Procesados 30/11")
    assert clasificar(mail, tipos).id == "mail_impreso"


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


def test_factura_de_otro_emisor_dice_de_quien_es(tipos):
    otra = _doc("1_0002.pdf", "desconocido")
    otra.avisos = ["QR de ARCA de otro emisor (CUIT 30703250471)", "No se pudo identificar el tipo de documento"]
    res = agrupar([_fac("1_0001.pdf", "0012-00000001"), otra], tipos, PISTAS)
    assert len(res.sin_asignar) == 1
    assert "otro emisor (CUIT 30-70325047-1)" in res.sin_asignar[0].problema


def test_leeme_dice_la_hoja_de_un_pdf_con_varias(tipos, tmp_path):
    from clasificador.reportar import escribir_leeme
    hojas = [_doc("lote.pdf", "desconocido") for _ in range(3)]
    for i, h in enumerate(hojas):
        h.pagina = i
    res = agrupar([_doc("solo.pdf", "desconocido")] + hojas, tipos, PISTAS)
    texto = escribir_leeme(res, {}, tmp_path, "x").read_text(encoding="utf-8")
    assert "- solo.pdf: " in texto and "- lote.pdf, hoja 3: " in texto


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


def test_muestras_un_pdf_con_varias_facturas_se_controla_hoja_por_hoja():
    from clasificador.agrupar import Resultado
    from clasificador.modelos import Grupo
    from clasificador.muestras import comparar, filas_esperadas
    hojas = [_fac("lote.pdf", f"0012-0000000{i}") for i in (1, 2, 3)]
    for i, h in enumerate(hojas):
        h.pagina = i
    res = Resultado(grupos=[Grupo(numero=h.numero, copias=[h]) for h in hojas])
    esperado = filas_esperadas(res)
    assert [f["archivo"] for f in esperado] == ["lote.pdf", "lote.pdf#2", "lote.pdf#3"]
    hojas[2].pagina = 5  # la tercera factura ya no está en su hoja
    assert any("lote.pdf#3" in d for d in comparar(esperado, res))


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


# ------------------------------------------------------------------ diferencias y notas mayores

def test_cantidad_de_parte_y_recadv_se_lee(tipos):
    from clasificador.catalogo import extraer
    t = {x.id: x for x in tipos}
    campos = t["cencosud_parte_recepcion"].campos
    parte = "Nro. Documento: 1200016380\nTotal Parte: 9,000 30,000 39,000 |\nFecha: 8/8/2026"
    assert extraer(parte, campos, [12])["cifras_total"] == [9.0, 30.0, 39.0]
    assert extraer("Total Parte: 1.480,000 2,000", campos, [12])["cifras_total"] == [1480.0, 2.0]
    # Una cifra sin coma (el OCR la perdió) invalida la fila entera: no se compara.
    assert extraer("Total Parte: - 1,000 53000 54,000 |", campos, [12])["cifras_total"] == []
    recadv = "FACTURA N': 0012 - 00036026\n| | ¡Total o 55  166600.00\nHelp line"
    assert extraer(recadv, t["cencosud_recadv"].campos, [12])["cantidad"] == 55.0
    fac = "CANT. MERCADERIA: 1,055.00\nTOTAL 170,550.00"
    assert extraer(fac, t["comprobante_propio"].campos_extra, [12])["cantidad"] == 1055.0


def test_diferencia_de_cantidad_se_anota_sin_mandar_a_otros(tipos):
    f = _fac("1_0001.pdf", "0012-00016380", carpeta="")
    f.cantidad = 55.0
    parte = _doc("1_0002.pdf", "cencosud_parte_recepcion", "0012-00016380", n_propio="15-5201-1", carpeta="")
    parte.cifras_total = [50.0, 2.0]          # 50 unidades, 2 bultos
    recadv = _doc("1_0003.pdf", "cencosud_recadv", "0012-00016380", n_propio="15-0701-2", carpeta="")
    recadv.cantidad = 55.0
    g = agrupar([f, parte, recadv], tipos, PISTAS).grupos[0]
    assert not g.problemas
    assert g.diferencias == ["-5,00 (cencosud_parte_recepcion)"]
    assert any("la factura dice 55,00" in o and "5,00 menos" in o and "nota de crédito" in o
               for o in g.observaciones)
    # La factura puede contar unidades, kilos o bultos: si coincide con alguna columna, no hay diferencia.
    for cifras in ([480.0, 55.0], [55.0, 2.0], [40.0, 15.0, 3.0]):
        parte.cifras_total = cifras
        assert not agrupar([f, parte], tipos, PISTAS).grupos[0].diferencias, cifras
    # Dos partes (entrega en dos veces) se suman; el mismo parte escaneado dos veces cuenta una vez.
    parte.cifras_total = [50.0, 2.0]
    p2 = _doc("1_0004.pdf", "cencosud_parte_recepcion", "0012-00016380", n_propio="15-5201-9", carpeta="")
    p2.cifras_total = [5.0, 1.0]
    p3 = _doc("1_0005.pdf", "cencosud_parte_recepcion", "0012-00016380", n_propio="15-5201-9", carpeta="")
    p3.cifras_total = [5.0, 1.0]
    assert not agrupar([f, parte, p2, p3], tipos, PISTAS).grupos[0].diferencias
    # Si un parte no tiene la cantidad legible, no se compara (mejor no avisar algo falso).
    p2.cifras_total = []
    assert not agrupar([f, parte, p2], tipos, PISTAS).grupos[0].diferencias


def test_nota_de_credito_mayor_que_la_factura(tipos, tmp_path):
    from clasificador.procesar import _ubicar_facturas_de_notas
    f = _fac("1_0001.pdf", "0012-00046153", carpeta="")
    f.importe = 1000.0
    nc = _nota("1_0002.pdf", "0012-00009356", "0012-00046153")
    nc.importe = 1200.0
    g = agrupar([f, nc], tipos, PISTAS).grupos[0]
    assert g.diferencias == ["NC mayor que la factura"] and not g.problemas
    nc.importe = 300.0
    assert not agrupar([f, nc], tipos, PISTAS).grupos[0].diferencias

    # Factura en otra tanda, con otra NC ya hecha: la suma de las dos la supera.
    otra = tmp_path / "Escaneo 2026-12-10"
    otra.mkdir()
    (otra / "indice.csv").write_text(
        "numero;importe;motivo;ruta_salida\n0012-00046153;1.000,00;;2026-12-10/X/0012-00046153.pdf\n"
        "NC 0012-00009300;800,00;Corrige la factura 0012-00046153, que está en la tanda «a» (b).;x.pdf\n",
        encoding="utf-8-sig")
    nc = _nota("2_0001.pdf", "0012-00009356", "0012-00046153")
    nc.importe = 300.0
    res = agrupar([nc], tipos, PISTAS)
    _ubicar_facturas_de_notas(res, tmp_path, "Escaneo 2026-12-13")
    g = res.grupos[0]
    assert g.diferencias == ["NC mayor que la factura"]
    assert any("0012-00009300, 0012-00009356 suman $ 1.100,00" in o for o in g.observaciones)


def test_nombre_de_cliente_se_limpia_y_se_vota():
    from clasificador.clientes import elegir_nombre, limpiar_nombre
    assert limpiar_nombre("GATE GOURMET ARGENTINA o.") == "GATE GOURMET ARGENTINA"
    assert limpiar_nombre("S0UTH MANAGEMENT S A AAA") == "SOUTH MANAGEMENT S A"
    assert limpiar_nombre("CORPORACION AFILIADA DEL SUR S.A.") == "CORPORACION AFILIADA DEL SUR S.A."
    assert limpiar_nombre("0MINT SOCIEDAD ANONIMA") == "OMINT SOCIEDAD ANONIMA"
    assert limpiar_nombre("700") is None and limpiar_nombre("T") is None
    lecturas = ["GATE GOURMET ARGENTINA"] * 3 + ["70OZUFGATE GOURMET ARGENTINA", "GATE GOURMET ARGENTIN"]
    assert elegir_nombre(lecturas) == "GATE GOURMET ARGENTINA"
    # Una lectura con números o minúsculas pierde contra una limpia, aunque haya una sola de cada una.
    assert elegir_nombre(["EOU JUTN Eq", "EQUIS QUINCE S.A."]) == "EQUIS QUINCE S.A."


def test_todas_las_facturas_de_un_cuit_quedan_con_el_mismo_nombre(tmp_path):
    from types import SimpleNamespace
    from clasificador.agrupar import Resultado
    from clasificador.clientes import Directorio, completar_clientes
    from clasificador.modelos import Grupo
    cfg = SimpleNamespace(clientes={})

    def lote(lecturas):
        grupos = []
        for i, leido in enumerate(lecturas, 1):
            f = _fac(f"{i}.pdf", f"0012-0000{i:04d}", carpeta="")
            f.cuit_receptor, f.cliente = "30570955388", leido
            grupos.append(Grupo(numero=f.numero, copias=[f]))
        return Resultado(grupos=grupos)

    res = lote([None, "GATE GOURMET ARGENTINA", None, "6ATEGOURMET", "GATE GOURMET ARGENTINA y"])
    completar_clientes(res, cfg, Directorio(tmp_path))
    assert {g.copias[0].cliente for g in res.grupos} == {"GATE GOURMET ARGENTINA"}
    # Otra tanda sin ninguna lectura: usa lo votado antes. Rehacer la primera no suma votos de más.
    otra = lote([None, None])
    completar_clientes(otra, cfg, Directorio(tmp_path))
    assert {g.copias[0].cliente for g in otra.grupos} == {"GATE GOURMET ARGENTINA"}
    d = Directorio(tmp_path)
    assert len(d.lecturas["30570955388"]) == 3
    # Lo escrito en la ventana manda sobre lo leído; vacío vuelve a lo leído.
    d = Directorio(tmp_path)
    d.poner_a_mano("30570955388", "Gate Gourmet Argentina S.R.L.")
    d.guardar()
    completar_clientes(otra, cfg, Directorio(tmp_path))
    assert {g.copias[0].cliente for g in otra.grupos} == {"Gate Gourmet Argentina S.R.L."}
    d = Directorio(tmp_path)
    d.poner_a_mano("30570955388", "")
    d.guardar()
    completar_clientes(otra, cfg, Directorio(tmp_path))
    assert {g.copias[0].cliente for g in otra.grupos} == {"GATE GOURMET ARGENTINA"}
    # Lo cargado a mano en config.yaml manda.
    cfg.clientes = {"30570955388": "Gate Gourmet"}
    completar_clientes(otra, cfg, Directorio(tmp_path))
    assert {g.copias[0].cliente for g in otra.grupos} == {"Gate Gourmet"}


def test_la_tanda_se_rehace_cuando_se_aprende_el_nombre_de_un_cliente(tmp_path):
    from clasificador.clientes import Directorio
    from clasificador.procesar import hay_que_rehacer
    man = {"hashes": [], "clientes": {"30682505970": ""}}
    assert not hay_que_rehacer(man, tmp_path, "Escaneo 2026-12-02")
    d = Directorio(tmp_path)
    d.anotar_lectura("30682505970", "0012-00048326", "SERVICIOS ATLANTICO Sp")
    d.guardar()
    assert hay_que_rehacer(man, tmp_path, "Escaneo 2026-12-02")
    man["clientes"] = {"30682505970": "SERVICIOS ATLANTICO"}
    assert not hay_que_rehacer(man, tmp_path, "Escaneo 2026-12-02")


def test_resumen_mensual_por_cliente(tmp_path):
    from openpyxl import load_workbook
    from clasificador.resumen import ARCHIVO, escribir
    cab = "numero;fecha;importe;cliente;estado;documentos_asociados;diferencias;notas_en_el_pdf;ruta_salida\n"
    a, b = tmp_path / "Escaneo 2026-12-11", tmp_path / "Escaneo 2026-12-12"
    a.mkdir(), b.mkdir()
    (a / "indice.csv").write_text(cab + (
        "0012-00000001;2026-12-10;1.000,00;DELTA;OK;Parte 1;-5,00 (Parte);NC 0012-00000009 100,00;x.pdf\n"
        "0012-00000002;2026-12-10;500,00;DELTA;PROBLEMA;;;;y.pdf\n"
        "0012-00000003;2026-11-28;200,00;HOTEL SOL;OK;;;;z.pdf\n"), encoding="utf-8-sig")
    (b / "indice.csv").write_text(cab + (
        "0012-00000002;2026-12-10;500,00;DELTA;OK;Parte 2;;;w.pdf\n"           # la misma, reescaneada
        "NC 0012-00000010;2026-12-12;50,00;HOTEL SOL;OK;;;;v.pdf\n"), encoding="utf-8-sig")
    ruta = escribir(tmp_path)
    assert ruta == tmp_path / ARCHIVO
    wb = load_workbook(ruta)
    assert wb.sheetnames == ["Por mes", "Diciembre 2026", "Noviembre 2026", "Detalle"]
    dic = {r[0]: r for r in wb["Diciembre 2026"].iter_rows(min_row=4, values_only=True)}
    delta = dic["DELTA"]
    # facturas, importe, con docs, sin docs, problemas, diferencias, NC, importe NC, ND, importe ND, neto
    assert delta[1:12] == (2, 1500.0, 2, 0, 0, 1, 1, 100.0, 0, 0.0, 1400.0)
    assert "0012-00000001" in delta[12]
    assert dic["HOTEL SOL"][7:9] == (1, 50.0) and dic["TOTAL"][1] == 2
    assert wb["Detalle"].max_row == 5


def _tanda(tipos, salida, nombre, entrada, paginas):
    """Lo que hace procesar_lote, sin OCR: agrupar, unir con otras tandas, exportar e índice."""
    from clasificador import agregados
    from clasificador.exportar import exportar
    from clasificador.procesar import _facturas_de_otras_tandas
    from clasificador.reportar import escribir_indice, fila_grupo
    res = agrupar(paginas, tipos, PISTAS)
    agregados.unir_con_otras_tandas(res, salida, nombre, entrada, _facturas_de_otras_tandas(salida, nombre))
    destino = salida / nombre
    destino.mkdir(parents=True, exist_ok=True)
    rutas = exportar(res, entrada, destino)
    escribir_indice(res, rutas, destino)
    agregados.registrar_dueña(salida, nombre, res, rutas,
                              {g.numero: fila_grupo(g, rutas["grupos"].get(id(g)), destino) for g in res.grupos})
    return res


def test_factura_escaneada_dos_veces_va_al_mismo_pdf(tipos, tmp_path):
    import csv
    from clasificador.agregados import aportes_vigentes
    ea, eb, salida = tmp_path / "A", tmp_path / "B", tmp_path / "Salida"
    for e, nombres in ((ea, ["1_0001.pdf"]), (eb, ["2_0001.pdf", "2_0002.pdf", "2_0003.pdf"])):
        e.mkdir()
        for n in nombres:
            _pdf(e / n, n)
    fac = lambda a, copia: Pagina(archivo=a, pagina=0, hash=a, tipo="comprobante_propio", propio=True, tipo_cmp=1,
                                  numero="0012-00050101", copia=copia, tipo_nombre="Factura A",
                                  fecha="2026-12-10", cliente="DELTA")
    pdf_a = salida / "Facturas por día" / "2026-12-10" / "DELTA" / "0012-00050101.pdf"

    def hojas():
        with pymupdf.open(pdf_a) as d:
            return [p.get_text().strip() for p in d]

    _tanda(tipos, salida, "Escaneo 2026-12-11", ea, [fac("1_0001.pdf", "ORIGINAL")])
    assert hojas() == ["1_0001.pdf"]

    # Otro día: la misma factura (ORIGINAL otra vez y el DUPLICADO) con el parte que llegó después.
    paginas_b = [fac("2_0001.pdf", "ORIGINAL"), fac("2_0002.pdf", "DUPLICADO"),
                 _doc("2_0003.pdf", "cencosud_parte_recepcion", "0012-00050101", n_propio="15-5201-7", carpeta="")]
    res = _tanda(tipos, salida, "Escaneo 2026-12-13", eb, paginas_b)
    g = res.grupos[0]
    assert g.agregado_a == ("Escaneo 2026-12-11", "../Facturas por día/2026-12-10/DELTA/0012-00050101.pdf")
    assert hojas() == ["1_0001.pdf", "2_0002.pdf", "2_0003.pdf"]  # el ORIGINAL repetido no se agrega
    assert not (salida / "Escaneo 2026-12-13" / "2026-12-10").exists()
    with open(salida / "Escaneo 2026-12-13" / "indice.csv", encoding="utf-8-sig") as fh:
        fila_b = next(csv.DictReader(fh, delimiter=";"))
    assert Path(fila_b["ruta_salida"]).as_posix() == "../Facturas por día/2026-12-10/DELTA/0012-00050101.pdf"
    assert "Ya se había escaneado" in fila_b["motivo"]
    with open(salida / "Escaneo 2026-12-11" / "indice.csv", encoding="utf-8-sig") as fh:
        fila_a = next(csv.DictReader(fh, delimiter=";"))
    assert "15-5201-7 (tanda Escaneo 2026-12-13)" in fila_a["documentos_asociados"]
    assert "Se le agregaron 2 hojas" in fila_a["motivo"]

    # Rehacer cualquiera de las dos da lo mismo.
    _tanda(tipos, salida, "Escaneo 2026-12-13", eb, paginas_b)
    _tanda(tipos, salida, "Escaneo 2026-12-11", ea, [fac("1_0001.pdf", "ORIGINAL")])
    assert hojas() == ["1_0001.pdf", "2_0002.pdf", "2_0003.pdf"]
    man = {"agregados": {"0012-00050101": "Escaneo 2026-12-11"}}
    assert aportes_vigentes(man, salida, "Escaneo 2026-12-13")

    # Si en la tanda dueña la factura pasa a tener problemas, la otra tanda queda vieja (se rehace sola).
    sin_numero = Pagina(archivo="1_0001.pdf", pagina=0, hash="x", tipo="comprobante_propio", propio=True,
                        tipo_cmp=1, tipo_nombre="Factura A")
    _tanda(tipos, salida, "Escaneo 2026-12-11", ea, [sin_numero])
    assert not aportes_vigentes(man, salida, "Escaneo 2026-12-13")


def test_correcciones_a_mano(tipos, tmp_path):
    from clasificador import correcciones
    fac = _fac("1_0001.pdf", "0012-00050101", carpeta="")
    parte = _doc("1_0002.pdf", "cencosud_parte_recepcion", "0012-00059999", crudo="1200059999",
                 n_propio="15-1", carpeta="")
    sin_num = Pagina(archivo="1_0003.pdf", pagina=0, hash="1_0003.pdf", tipo="comprobante_propio", propio=True,
                     tipo_cmp=1, tipo_nombre="Factura A")
    recadv = _doc("1_0004.pdf", "cencosud_recadv", None, carpeta="")
    res = agrupar([fac, parte, sin_num, recadv], tipos, PISTAS)
    assert all(g.problemas for g in res.grupos)  # parte con otro número; factura sin número (+ RECADV)
    items = correcciones.para_corregir(res, {"grupos": {}, "documentos": {}}, tmp_path)["items"]
    # Se ofrece todo (cada factura y cada documento); lo que tiene problemas lo dice.
    assert [(i["tipo"], i["que"], bool(i["problema"])) for i in items] == [
        ("numero", "factura", False), ("factura", "documento", True),
        ("numero", "factura", True), ("factura", "documento", True)]
    assert items[1]["actual"] == "0012-00050101" and items[1]["leido"] == "1200059999"

    assert correcciones.numero("50107", [12]) == "0012-00050107"
    correcciones.guardar(tmp_path, {
        correcciones.clave(parte): {"factura": "0012-00050101"},      # confirmar: es de esta factura
        correcciones.clave(sin_num): {"numero": "0012-00050107"},     # el número que no se pudo leer
        correcciones.clave(recadv): {"factura": "0012-00050107"}})
    datos = correcciones.leer(tmp_path)
    f1 = correcciones.firma(datos, ["1_0002.pdf", "1_0003.pdf", "1_0004.pdf"])
    assert f1 and correcciones.firma(datos, ["otro"]) == ""
    paginas = [fac, parte, sin_num, recadv]
    assert correcciones.aplicar(paginas, datos) == 3
    res = agrupar(paginas, tipos, PISTAS)
    g = {g.numero: g for g in res.grupos}
    assert set(g) == {"0012-00050101", "0012-00050107"}
    assert not g["0012-00050101"].problemas and g["0012-00050101"].documentos[0].metodo_vinculo == "a_mano"
    assert any("asociado a mano (el cliente anotó «1200059999»)" in o for o in g["0012-00050101"].observaciones)
    assert not g["0012-00050107"].problemas and g["0012-00050107"].documentos
    # Borrar una corrección cambia la huella (la tanda se rehace sola).
    correcciones.guardar(tmp_path, {correcciones.clave(recadv): {}})
    assert correcciones.firma(correcciones.leer(tmp_path), ["1_0002.pdf", "1_0003.pdf", "1_0004.pdf"]) != f1


# ------------------------------------------------------------------ remitos y orden de compra

def test_orden_de_compra_en_las_lineas_siguientes(tipos):
    from clasificador.catalogo import extraer
    propio = next(t for t in tipos if t.id == "comprobante_propio")
    texto = ("| DOMICILIO: HIPOLITO YRIGOYEN 1816\nCIUDADELA ORDEN DE COMPRA\n| Buenos Aires\n"
             "| Responsable inscripto 33-70844441-9 4400417534 :\n| CONDICION DE VENTA: 90 DIAS Vencimiento: 05/02/2027\n")
    assert extraer(texto, propio.campos_extra, [12])["orden_compra"] == "4400417534"


FACTURA_CON_REMITOS = """| Comp Nro.: 00012-00039999 |
| Industrias Alimenticias Song S.A. 25 08 26 |
| DOMICILIO: CALLE FALSA 123
MUNRO ORDEN DE COMPRA
| Buenos Aires:
| - Responsable inscripto 30-71234567-8 12345-
| CONDICION DE VENTA: 90 DIAS "Vencimiento: 23/11/2026
| 10933 CEBOLLA DE VERDEO GRANEL X KG 5.00 3,999.00 19,995.00 |
| ' 12345
| 1111-1112-1113- |
| BA ENTREGAR EN: 47 SUCURSAL CENTRO DESCUENTO: |
CANT. MERCADERIA: 320.00
"""

REMITO = """Industrias Alimenticias Song S.A. Remito:  R0O00150000{n}
Timoteo Gonzalez 2348 Villa Celina
19 /08 /2026
EMPRESA DE PRUEBA S.A. 107200
90 DIAS OC: 12345
N2 ART. DESCRIPCION CANT.
40460 _AJO X CABEZA 2.00
Cantidad de Mercaderia:. {cant}
"""


def test_factura_lista_remitos_y_orden_de_compra(tipos):
    from clasificador.catalogo import extraer
    propio = next(t for t in tipos if t.id == "comprobante_propio")
    assert clasificar(FACTURA_CON_REMITOS, tipos).id == "comprobante_propio"
    datos = extraer(FACTURA_CON_REMITOS, propio.campos_extra, [12])
    assert datos["remitos"] == ["1111", "1112", "1113"]
    assert datos["orden_compra"] == "12345"


def test_remito_se_clasifica_y_lee(tipos):
    from clasificador.catalogo import extraer
    texto = REMITO.format(n="1111", cant="90.30")
    t = clasificar(texto, tipos)
    assert t.id == "remito_propio"
    datos = extraer(texto, t.campos, [12])
    assert (datos["numero_propio"], datos["orden_compra"], datos["cantidad"], datos["fecha_doc"]) == (
        "0015-00001111", "12345", 90.3, "2026-08-19")


def _remito(archivo, numero, cant=None, oc="12345"):
    return Pagina(archivo=archivo, pagina=0, hash=archivo, tipo="remito_propio", tipo_nombre="Remito",
                  documento_de_recepcion=True, numero_propio=numero, orden_compra=oc, cantidad=cant)


def _fac_remitos(archivo, numero, remitos, oc="12345", cant=None):
    f = _fac(archivo, numero, carpeta="")
    f.remitos, f.orden_compra, f.cantidad = remitos, oc, cant
    return f


def test_remitos_se_juntan_con_la_factura_que_los_lista(tipos):
    from clasificador.reportar import fila_grupo
    f1 = _fac_remitos("1_0001.pdf", "0012-00039999", ["1111", "1112"], cant=100.0)
    f2 = _fac_remitos("1_0002.pdf", "0012-00040000", [], oc="777")
    # Los remitos se escanearon después de otra factura: igual van con la que los nombra.
    res = agrupar([f1, f2, _remito("1_0003.pdf", "0015-00001111", 60.0),
                   _remito("1_0004.pdf", "0015-00001112", 30.0)], tipos)
    g1 = next(g for g in res.grupos if g.numero == "0012-00039999")
    assert len(g1.documentos) == 2 and not g1.problemas
    assert fila_grupo(g1, None, RAIZ)["remitos"] == "0015-00001111 | 0015-00001112"
    # Suman 90 y la factura dice 100: diferencia para revisar.
    assert g1.diferencias and "10,00" in g1.diferencias[0]


def test_remito_que_falta_y_remito_por_orden_de_compra(tipos):
    from clasificador.reportar import fila_grupo
    f1 = _fac_remitos("1_0001.pdf", "0012-00039999", ["1111", "1112"], cant=100.0)
    f2 = _fac_remitos("1_0002.pdf", "0012-00040000", [], oc="777")
    res = agrupar([f1, f2, _remito("1_0003.pdf", "0015-00001111", 60.0),
                   _remito("1_0004.pdf", "0015-00005555", 5.0, oc="12345")], tipos)
    g1 = next(g for g in res.grupos if g.numero == "0012-00039999")
    assert len(g1.documentos) == 2
    texto = " ".join(g1.observaciones)
    assert "orden de compra 12345" in texto and "el remito 1112, que no se escaneó" in texto
    assert not g1.diferencias  # falta un remito: no se compara la suma
    assert fila_grupo(g1, None, RAIZ)["remitos"] == "0015-00001111 | 1112 | 0015-00005555"
    # Sin factura que lo nombre ni orden de compra conocida: por orden de escaneo, a revisar.
    res = agrupar([f2, _remito("1_0003.pdf", "0015-00009999", 1.0, oc="555")], tipos)
    assert res.grupos[0].problemas and "0015-00009999" in res.grupos[0].problemas[0]


def test_orden_de_compra_corta():
    from clasificador.catalogo import normalizar_remito, numero_corto, orden_de_compra
    assert orden_de_compra("\n| Buenos Aires:\n| - Responsable inscripto 30-71234567-8 12345-\n") == "12345"
    assert normalizar_remito("R0O001500003373") == "0015-00003373"
    assert numero_corto("0015-00003373") == "3373"


def test_nota_con_numero_de_factura_cortado(tipos):
    def nota(archivo, numero, corto):
        return Pagina(archivo=archivo, pagina=0, hash=archivo, tipo="comprobante_propio", propio=True, tipo_cmp=3,
                      numero=numero, tipo_nombre="Nota de Crédito A", ref_crudo="A000120002045", ref_cortada=corto)
    f1, f2 = _fac("1_0001.pdf", "0012-00020451", carpeta=""), _fac("1_0003.pdf", "0012-00020452", carpeta="")
    # Una sola factura posible: se asocia, con una observación.
    res = agrupar([f1, nota("1_0002.pdf", "0012-00004180", "0012-0002045")], tipos)
    g = res.grupos[0]
    assert len(g.documentos) == 1 and not g.problemas and "sin el último dígito" in g.observaciones[0]
    # Dos posibles (20451 y 20452): va con la escaneada antes, pero a revisar.
    res = agrupar([f1, f2, nota("1_0004.pdf", "0012-00004179", "0012-0002045")], tipos)
    g2 = next(g for g in res.grupos if g.numero == "0012-00020452")
    assert len(g2.documentos) == 1 and g2.problemas
    # Ninguna en el lote: va sola, diciendo qué factura corrige (aproximada).
    res = agrupar([nota("1_0002.pdf", "0012-00004180", "0012-0002045")], tipos)
    assert res.grupos[0].numero == "NC 0012-00004180" and "0012-0002045…" in res.grupos[0].observaciones[0]


def test_orden_de_compra_de_corporacion(tipos):
    from clasificador.catalogo import extraer
    texto = ("SQUINeH _ CORPORACION AFILIADA DEL SUR Orden de compra STX 12345\n"
             "Sr.Jes: INDUSTRIAS ALIMENTICIAS SONG SA\nEntrega: STX DEPOSITO\n")
    t = clasificar(texto, tipos)
    assert t.id == "orden_compra_corporacion"
    assert extraer(texto, t.campos, [12])["orden_compra"] == "12345"
    oc = Pagina(archivo="1_0002.pdf", pagina=0, hash="o", tipo=t.id, tipo_nombre=t.nombre,
                orden_compra="12345", numero_propio="STX 12345")
    f1 = _fac_remitos("1_0001.pdf", "0012-00039999", [], oc="12345")
    f2 = _fac_remitos("1_0003.pdf", "0012-00040000", [], oc="777")
    res = agrupar([f1, f2, oc], tipos)
    g1 = next(g for g in res.grupos if g.numero == "0012-00039999")
    assert len(g1.documentos) == 1 and not g1.problemas and not g1.observaciones


def test_punto_de_venta_mipyme():
    """El 13 (facturas MiPyME) se respeta si está escrito; lo dudoso o sin punto de venta va al 12."""
    pvs = [12, 13]
    assert normalizar_comprobante("0001300000204", pvs) == "0013-00000204"
    assert normalizar_comprobante("A0001200046153", pvs) == "0012-00046153"
    assert normalizar_comprobante("0018-00045570", pvs) == "0012-00045570"
    assert normalizar_comprobante("45570", pvs) == "0012-00045570"
    assert normalizar_comprobante("12-45570", pvs) == "0012-00045570"


def test_nota_de_factura_mipyme_con_otro_punto_de_venta(tipos):
    """Una NC que indica 0012-00000204 cuando la factura escaneada es la MiPyME 0013-00000204 (o al revés)."""
    fce = _fac("1_0001.pdf", "0013-00000204", carpeta="")
    res = agrupar([fce, _nota("1_0002.pdf", "0013-00000130", "0012-00000204")], tipos)
    assert len(res.grupos) == 1 and len(res.grupos[0].documentos) == 1
    assert "otro punto de venta" in res.grupos[0].observaciones[0] and not res.grupos[0].problemas
    # Si hay dos facturas con ese número (una en cada punto de venta), no se adivina: va con la que dice.
    otra = _fac("1_0003.pdf", "0012-00000204", carpeta="")
    res = agrupar([fce, otra, _nota("1_0004.pdf", "0013-00000131", "0012-00000204")], tipos)
    assert next(g for g in res.grupos if g.numero == "0012-00000204").documentos
    assert not next(g for g in res.grupos if g.numero == "0013-00000204").documentos


def test_resolver_lo_que_escribe_la_persona():
    from clasificador.correcciones import resolver
    conocidas = {"0012-00050101": "t1", "0012-00000204": "t1", "0013-00000204": "t2"}
    assert resolver("50101", conocidas, [12, 13]).numero == "0012-00050101"
    assert resolver(" FAC A 0012-00050101 ", conocidas, [12, 13]).numero == "0012-00050101"
    assert resolver("A0001300000204", conocidas, [12, 13]).numero == "0013-00000204"
    r = resolver("204", conocidas, [12, 13])            # dos facturas terminan así: no se adivina
    assert r.numero is None and "0013-00000204" in r.error
    conocidas2 = {**conocidas, "0012-00020451": "t3", "0012-00020452": "t3"}
    r = resolver("2045", conocidas2, [12, 13])          # número cortado: se pregunta, no se adivina
    assert r.numero is None and "20451 o 20452" in r.error
    r = resolver("77777", conocidas, [12, 13])          # no está escaneada: se puede, pero se avisa
    assert r.numero == "0012-00077777" and "no está" in r.aviso
    for malo in ("", "hola", "12", "5o101", "1234567890123456"):
        assert resolver(malo, conocidas, [12, 13]).error, malo


def test_combinar_correcciones_de_una_hoja():
    from clasificador.correcciones import combinar
    previa = {"numero": "0012-00000001", "cuando": "ayer"}
    assert combinar(previa, {"factura": "0012-00000002"}) == {"numero": "0012-00000001", "factura": "0012-00000002"}
    assert combinar(previa, {"otro": True}) == {"otro": True}
    assert combinar({"otro": True}, {"factura": "0012-00000002"}) == {"factura": "0012-00000002"}
    assert combinar(previa, {}, quitar=("numero",)) == {}   # deshacer: se borra


def test_corregir_numero_mal_leido_nota_y_mandar_a_otros(tipos, tmp_path):
    from clasificador import correcciones
    mal = _fac("1_0001.pdf", "0012-00058101", carpeta="")       # se leyó 58101 y es 50101
    nota = _nota("1_0002.pdf", "0012-00000777", "0012-00099999")  # dice una factura equivocada
    basura = _fac("1_0003.pdf", "0012-00011111", carpeta="")    # no es una factura nuestra
    paginas = [mal, nota, basura]
    correcciones.guardar(tmp_path, {
        correcciones.clave(mal): {"numero": "0012-00050101"},
        correcciones.clave(nota): {"factura": "0012-00050101"},
        correcciones.clave(basura): {"otro": True}})
    assert correcciones.aplicar(paginas, correcciones.leer(tmp_path)) == 3
    res = agrupar(paginas, tipos)
    assert [g.numero for g in res.grupos] == ["0012-00050101"]
    assert res.grupos[0].documentos[0].principal.numero == "0012-00000777"
    assert len(res.otros) == 1 and res.otros[0].principal.numero == "0012-00011111"
    assert any("se corrigió a mano" in a for a in mal.avisos)
    # La factura mandada a Otros se puede volver atrás desde la ventana.
    items = correcciones.para_corregir(res, {"grupos": {}, "documentos": {}}, tmp_path)["items"]
    assert any(i.get("en_otros") and i["tipo"] == "numero" for i in items)


def test_facturas_de_varias_tandas_van_juntas_por_dia(tipos, tmp_path):
    """Las facturas de todas las tandas quedan en «Facturas por día» / Día / Cliente; rehacer una tanda
    borra solo lo suyo, nunca lo de otra tanda que comparte el mismo día."""
    import os
    from clasificador.procesar import _limpiar_salida_anterior
    salida = tmp_path / "Salida"
    fac = lambda a, n: Pagina(archivo=a, pagina=0, hash=a, tipo="comprobante_propio", propio=True, tipo_cmp=1,
                              numero=n, copia="ORIGINAL", tipo_nombre="Factura A", fecha="2026-12-10", cliente="DELTA")
    archivos = {}
    for nombre, a, n in (("Escaneo 2026-12-11", "1_0001.pdf", "0012-00050101"),
                         ("Reclamo cencosud", "2_0001.pdf", "0012-00050102")):
        e = tmp_path / nombre
        e.mkdir()
        _pdf(e / a, a)
        _tanda(tipos, salida, nombre, e, [fac(a, n)])
        archivos[nombre] = [os.path.relpath(salida / "Facturas por día" / "2026-12-10" / "DELTA" / f"{n}.pdf",
                                            salida / nombre)]
    dia = salida / "Facturas por día" / "2026-12-10" / "DELTA"
    assert sorted(p.name for p in dia.iterdir()) == ["0012-00050101.pdf", "0012-00050102.pdf"]
    assert not (salida / "Escaneo 2026-12-11" / "2026-12-10").exists()
    _limpiar_salida_anterior(salida / "Escaneo 2026-12-11", {"archivos": archivos["Escaneo 2026-12-11"]})
    assert sorted(p.name for p in dia.iterdir()) == ["0012-00050102.pdf"]
    _limpiar_salida_anterior(salida / "Reclamo cencosud", {"archivos": archivos["Reclamo cencosud"]})
    assert not (salida / "Facturas por día" / "2026-12-10").exists()


def test_orden_de_compra_southex_con_el_ocr_partido(tipos):
    """Formato con logo de Southex: el OCR parte la palabra ("com pra") o el número ("31 665")."""
    from clasificador.catalogo import extraer
    hoja1 = ("SOULNeH COR PORACION AFILIADA DEL SUR Orden de com pra STX 31665\nEmision: 03-09-2026\n"
             "Sr./es: INDUSTRIAS ALIMENTICIAS SONG SA\n346.00 | KILO BANANA A GRANEL\n")
    hoja2 = ("CORPORACION AFILIADA DEL SUR Orden de compra STX 31 665\n"
             "IMPORTANTE; Sr. Proveedor, se solicita verifiquen las presentaciones y precios detallados en las "
             "ordenes de compra enviadas.\nEsta orden de compra es única, y para una única entrega.\n")
    for texto in (hoja1, hoja2):
        t = clasificar(texto, tipos)
        assert t.id == "orden_compra_corporacion"
        datos = extraer(texto, t.campos, [12])
        assert (datos["orden_compra"], datos["numero_propio"]) == ("31665", "STX 31665")


def test_mail_que_trae_la_orden_de_compra_en_la_hoja_siguiente(tipos):
    """Tamash: mail de pedido cuya 2.ª hoja dice "ORDEN DE COMPRA STX 38801": las dos hojas son la OC."""
    from clasificador.catalogo import extraer
    t = clasificar("Les dejo el print de la OC correspondiente a esta solicitud\n"
                   "ORDEN DE COMPRA STX 38801 - INDUSTRIAS ALIMENTICIAS SONGSA\n", tipos)
    assert t.id == "orden_compra_corporacion"
    mail = Pagina(archivo="t.pdf", pagina=1, hash="t", tipo="mail_impreso", tipo_nombre="Mail impreso", otro=True)
    oc = Pagina(archivo="t.pdf", pagina=2, hash="t", tipo=t.id, tipo_nombre=t.nombre,
                orden_compra="38801", numero_propio="STX 38801")
    f = _fac_remitos("t.pdf", "0012-00049879", [], oc="38801")
    f.pagina = 0
    res = agrupar([f, mail, oc], tipos)
    g = next(g for g in res.grupos if g.numero == "0012-00049879")
    assert len(g.documentos) == 1 and len(g.documentos[0].paginas) == 2
    assert not res.otros and not g.problemas


def test_orden_de_compra_de_la_factura_se_corrige_con_la_del_recuadro():
    from clasificador.analizar import _orden_compra
    assert _orden_compra("290822", "29822") == "29822"   # una marca en el papel sumó un 0
    assert _orden_compra("2982", "29822") == "29822"
    assert _orden_compra("31665", None) == "31665"
    assert _orden_compra(None, "29822") == "29822"
    assert _orden_compra("44004175", "29822") == "44004175"  # muy distintas: vale el encabezado


def test_mail_de_una_hoja_con_la_orden_de_compra_es_la_orden(tipos):
    texto = ("Página 1 de 2\nDe: Elizabeth Aguirre\nEnviado el: jueves, 26 de noviembre de 2026 16:06\n"
             "Para: ventas\ncc: Luca Gonzalez\nAsunto: Solicitud de Vegetales Procesados 28/11\n"
             "Les dejo el print de la OC correspondiente a esta solicitud.\n"
             "ORDEN DE COMPRA STX 37702 - INDUSTRIAS ALIMENTICIAS SONG SA\n")
    assert clasificar(texto, tipos).id == "orden_compra_corporacion"
    # un mail cualquiera sigue siendo mail
    assert clasificar(texto.replace("ORDEN DE COMPRA STX 37702", "Gracias"), tipos).id == "mail_impreso"


def test_factura_escaneada_dos_veces_en_la_tanda():
    """La copia de más va a «Facturas repetidas»; una factura de 2 hojas (las dos ORIGINAL) no es repetida."""
    from clasificador.exportar import separar_repetidas
    from clasificador.modelos import Grupo

    def hoja(archivo, pagina, copia):
        return Pagina(archivo=archivo, pagina=pagina, hash=archivo, copia=copia, propio=True, tipo_cmp=1,
                      numero="0012-00042518")
    # 2 hojas del ORIGINAL seguidas: una sola copia
    g = Grupo("0012-00042518", copias=[hoja("a.pdf", 0, "ORIGINAL"), hoja("a.pdf", 1, "ORIGINAL"),
                                        hoja("a.pdf", 2, "DUPLICADO")])
    separar_repetidas(g)
    assert len(g.copias) == 3 and not g.repetidas and not g.observaciones
    # el mismo ORIGINAL de 2 hojas otra vez, en otro archivo: va a repetidas entero
    g = Grupo("0012-00042518", copias=[hoja("a.pdf", 0, "ORIGINAL"), hoja("a.pdf", 1, "ORIGINAL"),
                                        hoja("b.pdf", 0, "ORIGINAL"), hoja("b.pdf", 1, "ORIGINAL")])
    separar_repetidas(g)
    assert [(p.archivo, p.pagina) for p in g.repetidas] == [("b.pdf", 0), ("b.pdf", 1)]
    assert len(g.copias) == 2 and "Facturas repetidas" in g.observaciones[0]
    # el mismo PDF dos veces (otro nombre, mismo escaneo): factura y documentos repetidos
    from clasificador.modelos import Documento
    f1, f2 = hoja("t.pdf", 0, "ORIGINAL"), hoja("t2.pdf", 0, "ORIGINAL")
    f2.hash = f1.hash
    oc1 = Pagina(archivo="t.pdf", pagina=1, hash=f1.hash, tipo="orden_compra_corporacion", numero_propio="STX 1")
    oc2 = Pagina(archivo="t2.pdf", pagina=1, hash=f1.hash, tipo="orden_compra_corporacion", numero_propio="STX 1")
    r = Pagina(archivo="b.pdf", pagina=0, hash="otro", tipo="remito_propio", numero_propio="0015-00000001")
    g = Grupo("0012-00042518", copias=[f1, f2], documentos=[Documento([oc1]), Documento([r]), Documento([oc2])])
    separar_repetidas(g)
    assert len(g.copias) == 1 and [d.paginas[0] for d in g.documentos] == [oc1, r]
    assert g.repetidas == [f2, oc2]
    # sin leyenda no se adivina
    g = Grupo("0012-00042518", copias=[hoja("a.pdf", 0, None), hoja("b.pdf", 0, None)])
    separar_repetidas(g)
    assert len(g.copias) == 2 and not g.repetidas


def test_corregir_rearma_solo_los_pdf_que_cambian(tipos, tmp_path):
    """Al rehacer una tanda (por ejemplo, después de una corrección a mano) los PDF que llevan las mismas hojas
    no se reescriben; los nombres quedan iguales que en una corrida desde cero y lo que ya no va se borra."""
    import os
    from clasificador import correcciones
    from clasificador.exportar import exportar
    from clasificador.procesar import _borrar, _limpiar_salida_anterior, _pdf_previos
    entrada, salida = tmp_path / "Escaneos", tmp_path / "Salida"
    entrada.mkdir()
    for n in ("1_0001.pdf", "1_0002.pdf", "1_0003.pdf", "1_0004.pdf"):
        _pdf(entrada / n, n)
    destino = salida / "Escaneo 2026-12-20"
    parte = _doc("1_0004.pdf", "cencosud_parte_recepcion", "0012-00050102", n_propio="15-1", carpeta="")

    def correr(paginas, manifiesto):
        res = agrupar(paginas, tipos, PISTAS)
        previos = _pdf_previos(destino, manifiesto) if manifiesto else {}
        if manifiesto:
            _limpiar_salida_anterior(destino, manifiesto, conservar=set(previos))
        destino.mkdir(parents=True, exist_ok=True)
        rutas = exportar(res, entrada, destino, previos=previos)
        _borrar(destino, rutas["sobrantes"])
        rel = lambda r: Path(os.path.relpath(r, destino)).as_posix()  # noqa: E731
        return rutas, {"archivos": [rel(r) for r in rutas["huellas"]],
                       "huellas": {rel(r): h for r, h in rutas["huellas"].items()}}

    def hojas(numero):
        pdf = salida / "Facturas por día" / "Sin fecha" / "Sin cliente" / f"{numero}.pdf"
        with pymupdf.open(pdf) as d:
            return [p.get_text().strip() for p in d]

    paginas = [_fac("1_0001.pdf", "0012-00050101", carpeta=""), _fac("1_0002.pdf", "0012-00050102", carpeta=""),
               _fac("1_0003.pdf", "0012-00050103", carpeta=""), parte]
    rutas, man = correr(paginas, {})
    assert rutas["escritos"] == 3 and hojas("0012-00050102") == ["1_0002.pdf", "1_0004.pdf"]
    pdf_103 = salida / "Facturas por día" / "Sin fecha" / "Sin cliente" / "0012-00050103.pdf"
    antes = pdf_103.stat().st_mtime_ns

    # La persona corrige: el parte es de la 50101. Se rearman solo esa factura y la 50102; la 50103 no se toca.
    correcciones.guardar(salida, {correcciones.clave(parte): {"factura": "0012-00050101"}})
    correcciones.aplicar(paginas, correcciones.leer(salida))
    rutas, man = correr(paginas, man)
    assert (rutas["escritos"], rutas["reusados"]) == (2, 1)
    assert hojas("0012-00050101") == ["1_0001.pdf", "1_0004.pdf"] and hojas("0012-00050102") == ["1_0002.pdf"]
    assert pdf_103.stat().st_mtime_ns == antes

    # Si una factura desaparece de la tanda, su PDF viejo se borra (no queda suelto ni con «(2)»).
    rutas, man = correr(paginas[:1] + paginas[2:], man)
    assert sorted(p.name for p in (salida / "Facturas por día").rglob("*.pdf")) == [
        "0012-00050101.pdf", "0012-00050103.pdf"]
    assert rutas["escritos"] == 0
