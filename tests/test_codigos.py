from clasificador import codigos
from clasificador.clientes import Directorio


def test_lee_el_codigo_entre_parentesis():
    assert codigos.leer_codigo("RAZON SOCIAL? (107200) CORPORACION AFILIADA") == "107200"
    assert codigos.leer_codigo("RAZÓN SOCIAL: ( 1OO2OO ) ALMACEN EJEMPLO") == "100200"
    assert codigos.leer_codigo("Razon Social: (000123] EJEMPLO SA") == "000123"


def test_traduce_las_confusiones_de_la_letra_de_maquina():
    assert codigos.leer_codigo("RAZON SOCIAL: (UUU/UU) SOUTH MANAGEMENT") == "000700"
    assert codigos.leer_codigo("“RAZON SOCIAL: (10UZUU) CENCOSUD S A |") == "100200"
    assert codigos.leer_codigo("ERZO N SOCIAL: (10/ZU0)CORPORACION") == "107200"
    assert codigos.leer_codigo("RAZON SUCIAL: (LUYDUU) EYLEM SA") == "109000"
    assert codigos.leer_codigo("RAZON SOCIAL: (XQ#77) RARO") is None  # letras que no son cifras: no se adivina


def test_sin_parentesis_no_adivina():
    assert codigos.leer_codigo("TE PREZON SOCLAD: LOTZVO EORPORACION") is None
    assert codigos.leer_codigo("RAZON SOCIAL: ALMACEN EJEMPLO (CABA)") is None


def test_vota_por_cuit_y_tango_manda(tmp_path):
    d = Directorio(tmp_path)
    d.anotar_codigo("30111111118", "0012-00000001", "100200")
    d.anotar_codigo("30111111118", "0012-00000002", "100200")
    d.anotar_codigo("30111111118", "0012-00000003", "10020")  # al OCR se le escapó una cifra
    assert d.codigo("30111111118") == "100200"
    d.aprender_codigo_tango("30111111118", "000555")
    assert d.codigo("30111111118") == "000555"
    d.poner_codigo_a_mano("30111111118", "777")
    assert d.codigo("30111111118") == "777"
    d.guardar()
    otra = Directorio(tmp_path)  # se guarda junto a los nombres y se vuelve a leer
    assert otra.codigo("30111111118") == "777" and otra.codigos["30111111118"]["0012-00000003"] == "10020"


def _fila(numero, cuit, cliente="ALMACEN EJEMPLO S.A.", **kw):
    return dict(numero=numero, cuit_receptor=cuit, cliente=cliente, fecha=kw.pop("fecha", "2026-12-01"),
                ruta_salida=kw.pop("ruta_salida", f"../Facturas por día/x/{numero}.pdf"), **kw)


def test_arma_clientes_por_codigo_y_busca(tmp_path):
    d = Directorio(tmp_path)
    d.anotar_codigo("30111111118", "0012-00000001", "100200")
    filas = [("t1", _fila("0012-00000001", "30111111118")),
             ("t2", _fila("0012-00000002", "30111111118", fecha="2026-12-05")),  # vieja: sin código leído
             ("t2", _fila("NC 0012-00000009", "30111111118")),
             ("t2", _fila("0012-00000003", "30222222229", cliente="OTRO CLIENTE SRL", cod_cliente_tango="0042"))]
    cl = codigos.armar_clientes(filas, d)
    assert [(c.codigo, c.nombre, len(c.filas)) for c in cl] == [("100200", "ALMACEN EJEMPLO S.A.", 3),
                                                                ("0042", "OTRO CLIENTE SRL", 1)]
    assert cl[0].filas[0][1]["numero"] == "0012-00000002"  # lo más nuevo primero
    assert cl[0].coincide("100200") and not cl[1].coincide("100200")
    assert cl[1].coincide("042") and cl[1].coincide("30-22222222-9") and cl[0].coincide("almacen ejemplo")


def test_pendientes_una_o_dos_facturas_por_cuit_sin_codigo(tmp_path):
    d = Directorio(tmp_path)
    filas = [("t", _fila(f"0012-0000000{i}", "30333333336")) for i in range(1, 5)]
    filas.append(("t", _fila("NC 0012-00000008", "30444444442")))
    assert [n for _, n, _ in codigos.pendientes(filas, d)] == ["0012-00000001", "0012-00000002"]
    d.anotar_intento("30333333336", "0012-00000001")
    assert [n for _, n, _ in codigos.pendientes(filas, d)] == ["0012-00000002", "0012-00000003"]
    d.anotar_codigo("30333333336", "0012-00000002", "100")
    assert codigos.pendientes(filas, d) == []


def test_prefiere_seis_cifras_y_marca_lo_dudoso():
    assert codigos.elegir(["700", "000700", "0000700"]) == "000700"
    assert not codigos.dudoso(["100200"] * 9 + ["1000200"])
    assert codigos.dudoso(["650000"] * 5 + ["950000"] * 3 + ["690000"] * 2)
    assert codigos.dudoso(["8080000", "808000"]) and not codigos.dudoso(["000260"])


def test_dos_que_guardan_a_la_vez_no_se_pisan(tmp_path):
    ventana, tanda = Directorio(tmp_path), Directorio(tmp_path)
    ventana.anotar_codigo("30111111118", "0012-00000001", "100200")
    ventana.poner_codigo_a_mano("30222222229", "555")
    ventana.guardar()
    tanda.anotar_lectura("30111111118", "0012-00000001", "ALMACEN EJEMPLO S.A.")
    tanda.guardar()  # la tanda no sabía de los códigos: no los borra
    d = Directorio(tmp_path)
    assert d.codigo("30111111118") == "100200" and d.nombre_leido("30111111118") == "ALMACEN EJEMPLO S.A."
    d.poner_codigo_a_mano("30222222229", "")  # borrar a mano sí se respeta
    d.guardar()
    assert Directorio(tmp_path).codigo("30222222229") is None
