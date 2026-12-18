"""Si un proceso lector se cae (memoria, antivirus, una hoja rara), la tanda sigue y la hoja va a Otros."""
from pathlib import Path

import pytest

from clasificador import escaneo
from clasificador.config import Config
from clasificador.escaneo import Entrada

import ayuda_proceso_caido


@pytest.fixture
def entradas(tmp_path):
    return [Entrada(ruta=tmp_path / "a.pdf", rel="a.pdf", carpeta="", hash="h1", paginas=4)]


def _cfg(procesos=2):
    cfg = Config.__new__(Config)
    cfg.procesos = procesos
    return cfg


def test_una_hoja_que_tira_el_proceso_va_a_otros(monkeypatch, entradas):
    monkeypatch.setattr(escaneo, "_trabajo", ayuda_proceso_caido.trabajo)
    avisos = []
    paginas = escaneo.analizar_entradas(entradas, _cfg(), aviso=avisos.append)
    assert [p.pagina for p in paginas] == [0, 1, 2, 3]
    assert [p.tipo for p in paginas] == ["parte", "desconocido", "parte", "parte"]
    assert "No se pudo leer esta hoja" in paginas[1].avisos[0]
    assert any("hoja 2" in a for a in avisos)


def test_si_se_caen_todos_sigue_sin_procesos_aparte(monkeypatch, entradas):
    monkeypatch.setenv("CAER_SIEMPRE", "1")
    monkeypatch.setattr(escaneo, "_trabajo", ayuda_proceso_caido.trabajo)
    entradas[0].paginas = 6
    avisos = []
    paginas = escaneo.analizar_entradas(entradas, _cfg(), aviso=avisos.append)
    assert len(paginas) == 6
    assert any("sin ellos" in a for a in avisos)
    # las últimas se hicieron dentro del programa, sin caerse
    assert paginas[-1].tipo == "parte"


def test_un_error_comun_no_frena_la_tanda(tmp_path):
    t = (str(tmp_path / "no_existe.pdf"), 0, "no_existe.pdf", "h", "", _cfg(1))
    p = escaneo._trabajo(t)
    assert p.tipo == "desconocido" and getattr(p, "fallida", False)


@pytest.mark.parametrize("procesos", [1, 2])
def test_detener_corta_y_lo_leido_queda_en_la_cache(monkeypatch, entradas, tmp_path, procesos):
    monkeypatch.setattr(escaneo, "_trabajo", ayuda_proceso_caido.trabajo_bien)
    entradas[0].paginas = 8
    hechas = []
    cache = escaneo.Cache(tmp_path / "cache.json")
    with pytest.raises(escaneo.Detenido):
        escaneo.analizar_entradas(entradas, _cfg(procesos), cache, aviso=lambda _: None,
                                  progreso=lambda h, tot: hechas.append(h), detener=lambda: len(hechas) >= 2)
    guardadas = escaneo.Cache(tmp_path / "cache.json").datos
    assert 2 <= len(guardadas) < 8
    # al seguir, las ya leídas no se vuelven a leer
    hechas.clear()
    paginas = escaneo.analizar_entradas(entradas, _cfg(procesos), escaneo.Cache(tmp_path / "cache.json"),
                                        aviso=lambda _: None, progreso=lambda h, tot: hechas.append(tot))
    assert len(paginas) == 8 and hechas[0] == 8 - len(guardadas)
