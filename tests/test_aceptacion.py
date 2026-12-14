"""Prueba de aceptación: reproducir el procesamiento hecho a mano sobre las muestras.

Necesita los escaneos reales en tests/muestras/<lote>/ (o en SONGSCAN_MUESTRAS).
No están en el repositorio porque tienen datos de clientes; si faltan, se saltean.
"""
import csv
import shutil
from pathlib import Path, PurePosixPath

import pytest

from clasificador.config import cargar_config
from clasificador.procesar import procesar_lote

ESPERADOS = Path(__file__).parent / "aceptacion"
LOTES = {
    "cencosud": ("Reclamo cencosud DIC 26", "cencosud_esperado.csv"),
    "grupol": ("Reclamo grupo L 28_11", "grupol_esperado.csv"),
}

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


def _por_archivo(res):
    """archivo -> (tipo, número de factura del grupo, copia)"""
    out = {}
    for g in res.grupos:
        for p in g.copias:
            out[PurePosixPath(p.archivo).name] = ("factura", g.numero, p.copia or "")
        for d in g.documentos:
            for p in d.paginas:
                tipo = "nota_credito" if p.es_nota else p.tipo
                out[PurePosixPath(p.archivo).name] = (tipo, g.numero, "")
    for d in res.otros + res.sin_asignar:
        out.setdefault(PurePosixPath(d.principal.archivo).name, (d.principal.tipo, "", ""))
    return out


def test_cada_archivo_tiene_tipo_y_factura_correctos(corrida):
    _, res, _, esperado, _, _ = corrida
    obtenido = _por_archivo(res)
    errores = []
    for fila in esperado:
        tipo, factura, copia = obtenido.get(fila["archivo"], ("(falta)", "", ""))
        if tipo != fila["tipo"] or factura != fila["factura"]:
            errores.append(f"{fila['archivo']}: esperado {fila['tipo']} {fila['factura']}, obtenido {tipo} {factura}")
        elif fila["copia"] and copia != fila["copia"]:
            errores.append(f"{fila['archivo']}: copia esperada {fila['copia']}, obtenida {copia or '(ninguna)'}")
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
    else:
        assert problemas == set()


def test_salida_y_pdf(corrida):
    _, res, destino, esperado, _, _ = corrida
    import pymupdf
    facturas = {f["factura"] for f in esperado if f["factura"]}
    pdfs = {p.stem for p in destino.rglob("0012-*.pdf")}
    assert pdfs == facturas
    # Cada PDF tiene todas las páginas de su grupo, y las facturas sin problemas van a Día / Cliente.
    for g in res.grupos:
        ruta = next(destino.rglob(f"{g.numero}.pdf"))
        n = len(g.copias) + sum(len(d.paginas) for d in g.documentos)
        assert pymupdf.open(ruta).page_count == n
        rel = ruta.relative_to(destino).parts
        if g.tiene_problemas:
            assert rel[0] == "Otros"
        else:
            assert len(rel) == 3 and rel[0] == (g.factura.fecha or "Sin fecha")
    fechas = [g.factura.fecha or "9999" for g in res.grupos]
    assert fechas == sorted(fechas)  # el índice sale ordenado por día
    assert (destino / "indice.csv").exists() and (destino / "log.txt").exists()


def test_idempotente_y_originales_intactos(corrida):
    _, _, destino, _, lote, salida = corrida
    antes = sorted(p.relative_to(destino) for p in destino.rglob("*") if p.is_file())
    res, _ = procesar_lote(lote, salida, cargar_config(), aviso=lambda *_: None)
    assert res is None  # no cambió nada: no se rehace
    despues = sorted(p.relative_to(destino) for p in destino.rglob("*") if p.is_file())
    assert antes == despues
    # Un archivo copiado a otro lote no se duplica.
    otro = salida.parent / (salida.name + "_otro_lote")
    otro.mkdir()
    primero = next(lote.rglob("*.pdf"))
    shutil.copy(primero, otro / primero.name)
    res2, _ = procesar_lote(otro, salida, cargar_config(), aviso=lambda *_: None)
    assert res2 is None
