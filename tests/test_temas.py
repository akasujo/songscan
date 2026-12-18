import pytest

from clasificador import temas


@pytest.mark.parametrize("nombre", list(temas.TEMAS))
def test_todos_los_estilos_tienen_las_mismas_claves(nombre):
    assert set(temas.TEMAS[nombre]) == set(temas.TEMAS[temas.POR_DEFECTO])


@pytest.mark.parametrize("nombre", list(temas.TEMAS))
def test_todo_se_lee_bien(nombre):
    t = temas.TEMAS[nombre]
    malos = [(a, b, round(temas.contraste(t[a], t[b]), 2)) for a, b in temas.PARES
             if temas.contraste(t[a], t[b]) < 4.5]
    malos += [("blanco", c, round(temas.contraste("#ffffff", t[c]), 2)) for c in temas.BLANCO_SOBRE
              if temas.contraste("#ffffff", t[c]) < 4.5]
    assert not malos


def test_estilo_desconocido_usa_el_de_siempre():
    assert temas.clave("otro") == temas.POR_DEFECTO
    assert temas.tema(None) is temas.TEMAS[temas.POR_DEFECTO]
