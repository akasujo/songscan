"""Prueba de aceptación: reproducir el procesamiento hecho a mano sobre las muestras.

Necesita los escaneos reales en tests/muestras/<lote>/ (o en SONGSCAN_MUESTRAS).
No están en el repositorio porque tienen datos de clientes; si faltan, se saltean.
"""
import csv
import re
import shutil
from pathlib import Path

import pytest

from clasificador.config import cargar_config
from clasificador.muestras import comparar, leer_indice
from clasificador.procesar import procesar_lote

ESPERADOS = Path(__file__).parent / "aceptacion"
# Todas las muestras de tests/aceptacion/muestras.yaml (las que suma guardar_muestra.bat también).
LOTES = {nombre: (d["carpeta"], d["esperado"]) for nombre, d in leer_indice().items()}

pytestmark = pytest.mark.aceptacion


def _esperado(nombre):
    with open(ESPERADOS / nombre, encoding="utf-8") as fh:
        return list(csv.DictReader(fh, delimiter=";"))


@pytest.fixture(scope="module", params=list(LOTES))
def corrida(request, muestras, tmp_path_factory):
    carpeta, esperado = LOTES[request.param]
    lote = muestras / carpeta
    if not lote.exists():
        pytest.skip(f"No están los escaneos de muestra en {lote}")
    salida = tmp_path_factory.mktemp("salida")
    res, destino = procesar_lote(lote, salida, cargar_config(), aviso=lambda *_: None)
    return request.param, res, destino, _esperado(esperado), lote, salida


def test_cada_archivo_tiene_tipo_y_factura_correctos(corrida):
    _, res, _, esperado, _, _ = corrida
    errores = comparar(esperado, res)
    assert not errores, "\n".join(errores)


def test_facturas_con_problemas(corrida):
    nombre, res, destino, esperado, _, _ = corrida
    con_nota = {f["factura"] for f in esperado if f["nota"] and f["tipo"] != "nota_credito"}
    problemas = {g.numero for g in res.grupos if g.tiene_problemas}
    if nombre == "cencosud":
        # Las 5 del cuadro con nota, más la 36809 (estaba en "Con parte" y no tiene documentos).
        assert con_nota == {"0012-00031404", "0012-00035190", "0012-00036023", "0012-00037685", "0012-00022245"}
        assert problemas == con_nota | {"0012-00036809"}
        assert not res.sin_asignar
        sin_docs = sorted(g.numero for g in res.grupos if not g.tiene_problemas and not g.documentos)
        assert sin_docs == ["0012-00019772", "0012-00026983", "0012-00045118"]
        assert sorted(p.stem for p in (destino / "Otros").glob("0012-*.pdf")) == sorted(problemas)
        leeme = (destino / "Otros" / "LEEME - Problemas de cada factura.txt").read_text(encoding="utf-8")
        assert "0012-00034787" in leeme  # observación: estaba en "Sin parte" pero tiene su parte
    else:  # las muestras nuevas anotan "PROBLEMA" en las facturas que van a Otros
        assert problemas == {f["factura"] for f in esperado if f["nota"] == "PROBLEMA"}


def _pdfs(destino, salida):
    """Los PDF de la tanda: los de su carpeta y sus facturas en «Facturas por día» (la corrida es la única
    tanda de esa salida)."""
    return [*destino.rglob("*.pdf"), *(salida / "Facturas por día").rglob("*.pdf")]


def test_salida_y_pdf(corrida):
    _, res, destino, esperado, _, salida = corrida
    import pymupdf
    facturas = {f["factura"] for f in esperado if f["factura"]}
    pdfs = {p.stem for p in _pdfs(destino, salida) if re.fullmatch(r"(?:N[CD] )?\d{4}-\d{8}", p.stem)}
    assert pdfs == facturas
    # Cada PDF tiene todas las páginas de su grupo, y las facturas sin problemas van a
    # «Facturas por día» / Día / Cliente, fuera de la carpeta de la tanda.
    for g in res.grupos:
        ruta = next(p for p in _pdfs(destino, salida) if p.name == f"{g.numero}.pdf")
        n = len(g.copias) + sum(len(d.paginas) for d in g.documentos)
        assert pymupdf.open(ruta).page_count == n
        rel = ruta.relative_to(destino if destino in ruta.parents else salida / "Facturas por día").parts
        if g.tiene_problemas:
            assert rel[0] == "Otros"
        elif g.sin_factura:  # nota de crédito o débito cuya factura no se escaneó todavía
            assert rel[0] == "NC sin factura"
        else:
            assert len(rel) == 3 and rel[0] == (g.factura.fecha or "Sin fecha")
    fechas = [g.factura.fecha or "9999" for g in res.grupos]
    assert fechas == sorted(fechas)  # el índice sale ordenado por día
    assert (destino / "indice.csv").exists() and (destino / "log.txt").exists()


def test_idempotente_y_originales_intactos(corrida):
    _, _, destino, _, lote, salida = corrida
    antes = sorted(p.relative_to(salida) for p in salida.rglob("*") if p.is_file())
    res, _ = procesar_lote(lote, salida, cargar_config(), aviso=lambda *_: None)
    assert res is None  # no cambió nada: no se rehace
    despues = sorted(p.relative_to(salida) for p in salida.rglob("*") if p.is_file())
    assert antes == despues
    # Un archivo copiado a otro lote no se duplica.
    otro = salida.parent / (salida.name + "_otro_lote")
    otro.mkdir()
    primero = next(lote.rglob("*.pdf"))
    shutil.copy(primero, otro / primero.name)
    res2, _ = procesar_lote(otro, salida, cargar_config(), aviso=lambda *_: None)
    assert res2 is None
