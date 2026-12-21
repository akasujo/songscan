from clasificador import actualizar


def test_compara_numeros_no_texto():
    assert actualizar.hay_nueva("1.13.10", "1.13.9")
    assert actualizar.hay_nueva("1.14.0", "1.13.1")
    assert not actualizar.hay_nueva("1.13.1", "1.13.1")
    assert not actualizar.hay_nueva("1.9.0", "1.13.1")


def test_sin_internet_no_hay_nueva():
    assert not actualizar.hay_nueva(None, "1.13.1")


def test_lee_la_version_del_archivo():
    assert actualizar.leer_version('"""x"""\n__version__ = "1.14.0"\n') == "1.14.0"
    assert actualizar.leer_version("nada") is None


def test_el_bat_espera_y_usa_la_carpeta_que_le_pasan():
    texto = actualizar.BAT.read_bytes()
    assert b"\r\n" in texto  # cmd con saltos de línea de Linux falla en los goto
    assert b"%~2" in texto and b"bajar_e_instalar.ps1" in texto
