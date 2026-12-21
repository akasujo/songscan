"""Procesamiento completo de un lote, sin tocar nunca los escaneos originales."""
from __future__ import annotations

import csv
import json
import os
import posixpath
import re
import time
from pathlib import Path
from typing import Callable

from .agrupar import Resultado, agrupar, aviso_notas, ordenar_grupos
from .modelos import TIPOS_NC
from . import tango
from .catalogo import cargar_catalogo, firma_de_tipo, firmas_catalogo
from .clientes import Directorio, completar_clientes, nombres_aprendidos
from .config import Config
from .escaneo import Cache, Detenido, Entrada, analizar_entradas, es_dudosa, listar
from .exportar import POR_DIA, exportar
from .reportar import escribir_indice, escribir_leeme, escribir_log, fila_grupo
from . import agregados, correcciones, empresas

MANIFIESTO = ".manifiesto.json"
# Subir cuando cambia cómo se arman las carpetas de salida: las tandas ya procesadas se rehacen solas.
# 2: facturas sin problemas en Día / Cliente (antes "Con documentos" / "Sin documentos").
# 5: facturas de todas las tandas juntas en «Facturas por día» / Día / Cliente.
VERSION_SALIDA = 6  # 6: «Facturas repetidas» en cada tanda


def _leer_json(ruta: Path) -> dict:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _escribir_json(ruta: Path, datos: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ruta)


def _nuestro(destino: Path, ruta: Path) -> bool:
    """Está en la carpeta de la tanda o en «Facturas por día» (compartida con las otras tandas)."""
    por_dia = (destino.parent / POR_DIA).resolve()
    return destino.resolve() in ruta.parents or por_dia in ruta.parents


def _pdf_previos(destino: Path, manifiesto: dict) -> dict[str, str]:
    """{ruta absoluta: huella} de los PDF que armó la corrida anterior y siguen ahí (se pueden reusar)."""
    previos = {}
    for rel, h in (manifiesto.get("huellas") or {}).items():
        ruta = (destino / rel).resolve()
        if _nuestro(destino, ruta) and ruta.is_file():
            previos[str(ruta)] = h
    return previos


def _limpiar_salida_anterior(destino: Path, manifiesto: dict, conservar: set[str] = frozenset()) -> None:
    """Borra SOLO los archivos que generó este programa en la corrida anterior: los de la carpeta de
    la tanda y sus facturas en «Facturas por día» (compartida con las otras tandas). Los de `conservar`
    (PDF que se pueden reusar) quedan: los que al final no se usen se borran con `_borrar`."""
    _borrar(destino, [destino / rel for rel in manifiesto.get("archivos", [])
                      if str((destino / rel).resolve()) not in conservar])


def _borrar(destino: Path, rutas) -> None:
    for r in rutas:
        ruta = Path(r).resolve()
        if _nuestro(destino, ruta) and ruta.is_file():
            ruta.unlink()
    for base in (destino, destino.parent / POR_DIA):
        if base.is_dir():
            for sub in sorted(base.rglob("*"), reverse=True):
                if sub.is_dir() and not any(sub.iterdir()):
                    sub.rmdir()


def otras_empresas_de(cfg: Config) -> list:
    """Las otras empresas del config.yaml con carpeta de escaneos configurada (la ventana pasa las suyas)."""
    from .config import cargar_config, nombres_empresas
    otras = []
    for clave, nombre in nombres_empresas().items():
        if clave == cfg.empresa:
            continue
        try:
            o = cargar_config(empresa=clave)
        except Exception:
            continue
        otras.append(empresas.Otra(clave, nombre, o.cuit_emisor, o.puntos_de_venta, o.carpeta_madre))
    return otras


def _pasar_a_otras_empresas(paginas, entradas, cfg: Config, lote: str, otras, aviso) -> tuple[list, list[str]]:
    """Las hojas de otra empresa (Song ↔ CALS) se copian a su carpeta de escaneos y salen de esta tanda."""
    otras = otras_empresas_de(cfg) if otras is None else otras
    sep = empresas.separar(paginas, cfg.puntos_de_venta, otras)
    if not sep.de_otras:
        return paginas, []
    origenes = {e.rel: e.ruta for e in entradas}
    quedan, avisos = list(sep.propias), []
    for o in otras:
        hojas = sep.de_otras.get(o.clave)
        if not hojas:
            continue
        destino = o.madre / empresas.nombre_tanda(lote, cfg.nombre_empresa)
        try:
            archivos = empresas.copiar_hojas(hojas, origenes, destino)
        except Exception as e:  # no se pudo copiar: esas hojas siguen acá (van a Otros con su motivo)
            msg = f"No se pudieron copiar {len(hojas)} hojas de {o.nombre} a su carpeta ({destino}): {e}"
            aviso("  " + msg)
            avisos.append(msg)
            quedan.extend(hojas)
            continue
        msg = (f"{len(hojas)} hoja{'s' if len(hojas) != 1 else ''} de {o.nombre} "
               f"({', '.join(a.name for a in archivos)}) se copiaron a la carpeta de escaneos de {o.nombre}, "
               f"tanda «{destino.name}»: se ven y se procesan en la pestaña {o.nombre}.")
        aviso("  " + msg)
        avisos.append(msg)
    orden = {id(p): i for i, p in enumerate(paginas)}
    return sorted(quedan, key=lambda p: orden[id(p)]), avisos


def hojas_dudosas(entradas: list[Entrada], cache: Cache, destino: Path, cfg: Config | None = None) -> set[str]:
    """Claves «hash#página» de las hojas de la tanda que el programa no leyó con total seguridad y todavía no
    se releyeron a fondo: las dudosas por sí solas (`escaneo.es_dudosa`) y las de las facturas o documentos
    que quedaron con un problema o en Otros (`.para_corregir.json` de la tanda)."""
    claves = {f"{e.hash}#{i}" for e in entradas for i in range(e.paginas)}
    con_ref = None
    if cfg is not None:
        con_ref = {t.id for t in cargar_catalogo(cfg.catalogo) if any(c.nombre == "factura_ref" for c in t.campos)}
    out = {k for k in claves if es_dudosa(cache.datos.get(k), con_ref)}
    for it in _leer_json(destino / correcciones.PARA_CORREGIR).get("items", []):
        if it.get("problema") or it.get("en_otros"):
            out.update(k for k in it.get("claves", []) if k in claves)
    return {k for k in out if k in cache.datos and not cache.datos[k].get("_a_fondo")}


def procesar_lote(entrada: Path, salida: Path, cfg: Config, forzar: bool = False,
                  aviso: Callable[[str], None] = print,
                  progreso: Callable[[int, int], None] | None = None,
                  entradas: list[Entrada] | None = None, nombre: str | None = None,
                  espera_min: float = 0, memo: dict | None = None,
                  detener: Callable[[], bool] | None = None,
                  al_leer: Callable | None = None,
                  otras_empresas: list | None = None,
                  releer_dudosas: bool = False) -> tuple[Resultado | None, Path]:
    """Procesa un lote.

    `releer_dudosas` (botón «Releer dudosas»): rehace la tanda volviendo a leer, a fondo y una sola vez, solo
    las hojas que no quedaron seguras (`hojas_dudosas`); el resto sale de la caché.

    `otras_empresas` (empresas.Otra, con su carpeta de escaneos): las hojas de esas empresas que vengan en
    el lote se copian a su carpeta (empresas.py). Sin indicarlo, las del config.yaml que tengan carpeta_madre.

    Normalmente el lote es la carpeta `entrada` entera. Para los lotes por día, `entradas` trae los
    archivos de ese día (sueltos en `entrada`, la carpeta madre) y `nombre` el nombre del lote.
    """
    entrada, salida = Path(entrada).resolve(), Path(salida).resolve()
    if salida == entrada or entrada in salida.parents:
        raise ValueError("La carpeta de salida no puede estar dentro de la de entrada.")
    lote = nombre or entrada.name
    destino = salida / lote
    t0 = time.time()

    if entradas is None:
        entradas = listar(entrada, espera_min=espera_min, memo=memo, aviso=aviso)
    if not entradas:
        aviso(f"No hay PDF en {entrada}")
        return None, destino

    # Registro global de archivos ya procesados (por hash). Un archivo que ya se procesó en otra tanda NO
    # se saltea (el usuario quiere que la tanda se procese igual): sus facturas se juntan con las de la
    # tanda anterior (agregados.py), que solo suma lo que no tenía, así que no se repiten hojas.
    ruta_registro = salida / ".registro.json"
    registro = _leer_json(ruta_registro)
    duplicados = [e for e in entradas if registro.get(e.hash, lote) != lote]
    for e in duplicados:
        aviso(f"  {e.rel} ya se había escaneado en la tanda \"{registro[e.hash]}\": se procesa igual y sus "
              "facturas se juntan con las de esa tanda, sin repetir hojas.")

    hashes = sorted(e.hash for e in entradas)
    manifiesto = _leer_json(destino / MANIFIESTO)
    facturas_tango, firma_tango = tango.cargar(salida)  # solo lectura del Excel exportado de Tango
    firmas = firmas_catalogo(cfg.catalogo)
    if (not forzar and not releer_dudosas and manifiesto.get("hashes") == hashes and manifiesto.get("version_salida") == VERSION_SALIDA
            and manifiesto.get("tango", "") == firma_tango and catalogo_vigente(manifiesto, firmas)
            and not hay_que_rehacer(manifiesto, salida, lote)):
        aviso(f"El lote \"{lote}\" ya está procesado y no cambió: no se hace nada (usar --forzar para rehacerlo).")
        return None, destino

    cache = Cache(salida / ".cache_analisis.json", firmas)
    releer = None
    if releer_dudosas:
        releer = hojas_dudosas(entradas, cache, destino, cfg)
        if not releer:
            aviso("No quedan hojas dudosas sin releer a fondo: se rehace la tanda con lo ya leído.")
    paginas = analizar_entradas(entradas, cfg, cache, aviso, progreso, detener, al_leer, releer)
    if detener and detener():  # antes de tocar la salida: la tanda queda como estaba
        raise Detenido("Procesamiento detenido por el usuario.")
    datos_corr = correcciones.leer(salida)
    if correcciones.aplicar(paginas, datos_corr):
        aviso("  Se aplicaron correcciones hechas a mano.")
    paginas, pasadas = _pasar_a_otras_empresas(paginas, entradas, cfg, lote, otras_empresas, aviso)
    tipos = cargar_catalogo(cfg.catalogo, cfg.frases_emisor)
    res = agrupar(paginas, tipos, cfg.pistas_carpeta, cfg.tolerar_digito_faltante)
    res.observaciones.extend(pasadas)
    if firma_tango:
        aviso(f"Cuenta corriente de Tango: {firma_tango.split('|')[0]} ({len(facturas_tango)} facturas)")
    directorio = Directorio(salida)
    completar_clientes(res, cfg, directorio, facturas_tango)
    nombres = nombres_aprendidos(directorio, (p.cuit_receptor for g in res.grupos for p in g.copias))
    _cruzar_con_tango(res)
    _ubicar_facturas_de_notas(res, salida, lote)
    agregados.unir_con_otras_tandas(res, salida, lote, entrada, _facturas_de_otras_tandas(salida, lote), aviso)
    ordenar_grupos(res)  # el nombre del cliente o la fecha pudieron completarse recién

    # Los PDF que no cambian no se reescriben (corregir una factura rearma solo lo que toca). Las facturas con
    # hojas agregadas desde otras tandas se reescriben siempre: su PDF no es solo lo de esta tanda.
    previos = _pdf_previos(destino, manifiesto) if manifiesto and not forzar else {}
    if manifiesto:
        _limpiar_salida_anterior(destino, manifiesto, conservar=set(previos))
    destino.mkdir(parents=True, exist_ok=True)
    duenas = {n for n, e in agregados.leer(salida).items() if e.get("tanda") == lote}
    rutas = exportar(res, entrada, destino, previos=previos, no_reusar=duenas)
    _borrar(destino, rutas["sobrantes"])  # PDF de la corrida anterior que ya no van
    if rutas["reusados"]:
        aviso(f"  Se rearmaron {rutas['escritos']} PDF; {rutas['reusados']} no cambiaron y quedaron como estaban.")
    # Solo lo de esta tanda (una factura escaneada otra vez apunta al PDF de la tanda anterior).
    creados = ([rutas["grupos"][id(g)] for g in res.grupos if not g.agregado_a and id(g) in rutas["grupos"]]
               + list(set(rutas["documentos"].values())) + rutas.get("repetidas", []))
    creados.append(escribir_indice(res, rutas, destino))
    agregados.registrar_dueña(salida, lote, res, rutas, {g.numero: fila_grupo(g, rutas["grupos"].get(id(g)), destino)
                                                         for g in res.grupos}, aviso)
    para = correcciones.para_corregir(res, rutas, destino)
    if para["items"]:
        _escribir_json(destino / correcciones.PARA_CORREGIR, para)
        creados.append(destino / correcciones.PARA_CORREGIR)
    leeme = escribir_leeme(res, rutas, destino, lote)
    if leeme:
        creados.append(leeme)
    resumen = resumir(res)
    extra = [f"Entrada: {entrada}" + ("" if lote == entrada.name else f" (archivos sueltos del lote {lote})"), f"Archivos: {len(entradas)} ({len(paginas)} páginas)",
             *(f"Ya escaneado en la tanda \"{registro[e.hash]}\" (se procesó igual): {e.rel}" for e in duplicados),
             *pasadas,
             *resumen, f"Tiempo: {time.time() - t0:.0f} s"]
    creados.append(escribir_log(paginas, res, rutas, destino, extra))

    _escribir_json(destino / MANIFIESTO, {
        "lote": lote, "entrada": str(entrada), "hashes": hashes, "version_salida": VERSION_SALIDA,
        "tango": firma_tango, "archivos_entrada": [e.rel for e in entradas],
        "catalogo": {t: firma_de_tipo(t, firmas) for t in sorted({p.tipo for p in paginas})},
        "archivos": sorted(Path(os.path.relpath(p, destino)).as_posix() for p in creados),
        "notas_sin_factura": sorted({_ref_nota(g) for g in res.grupos if g.sin_factura} - {None}),
        "agregados": {**{g.numero: g.agregado_a[0] for g in res.grupos if g.agregado_a}, **res.agregados_a_mano},
        "correcciones": correcciones.firma(datos_corr, hashes),
        "clientes": nombres,
        "huellas": {Path(os.path.relpath(r, destino)).as_posix(): h for r, h in rutas["huellas"].items()},
    })
    for e in entradas:
        registro.setdefault(e.hash, lote)  # queda anotada la primera tanda donde apareció
    _escribir_json(ruta_registro, registro)
    for linea in resumen:
        aviso(linea)
    aviso(f"Listo en {time.time() - t0:.0f} s. Resultado en: {destino}")
    return res, destino


def catalogo_vigente(manifiesto: dict, firmas: dict[str, str]) -> bool:
    """El lote se armó con el catálogo actual, en lo que le importa: los tipos de documento que
    aparecieron en él (y el catálogo entero si tenía páginas desconocidas). Así, al sumar un documento
    nuevo con el asistente se rehacen solas solo las tandas que tenían páginas sin identificar."""
    usados = manifiesto.get("catalogo")
    if usados is None:  # armado antes de que existiera este control
        return True
    return all(firma_de_tipo(t, firmas) == f for t, f in usados.items())


_PENDIENTE = re.compile(r"Corrige la factura (\S+), que no está en este lote\.$")


def _ref_nota(g) -> str | None:
    for o in g.observaciones:
        m = re.match(r"Corrige la factura (\S+),", o)
        if m:
            return m.group(1)
    return None


def _filas_de_otras_tandas(salida: Path, lote: str):
    """(tanda, fila del índice) de cada fila de las otras tandas ya procesadas."""
    for indice in sorted(salida.glob("*/indice.csv")):
        if indice.parent.name == lote:
            continue
        try:
            with open(indice, encoding="utf-8-sig", newline="") as f:
                filas = list(csv.DictReader(f, delimiter=";"))
        except OSError:
            continue
        for fila in filas:
            yield indice.parent.name, fila


def _facturas_de_otras_tandas(salida: Path, lote: str):
    """(tanda, fila del índice) de cada factura de las otras tandas ya procesadas."""
    for tanda, fila in _filas_de_otras_tandas(salida, lote):
        if not fila.get("numero", "").startswith(("NC ", "ND ")):
            yield tanda, fila


def importe_de_texto(texto: str) -> float | None:
    """ "1.234,56" (como lo escribe el índice) -> 1234.56"""
    try:
        return float(texto.replace(".", "").replace(",", ".")) if texto else None
    except ValueError:
        return None


def hay_que_rehacer(manifiesto: dict, salida: Path, lote: str) -> bool:
    """Algo fuera de esta tanda cambió lo que le corresponde: llegó la factura de una nota que estaba
    en «NC sin factura», la tanda a cuyo PDF se agregaron hojas se rehízo y ya no las tiene, una
    persona corrigió a mano alguna de sus páginas, o se aprendió el nombre de alguno de sus clientes."""
    usados = manifiesto.get("clientes")
    return (facturas_aparecidas(manifiesto, salida, lote)
            or not agregados.aportes_vigentes(manifiesto, salida, lote)
            or manifiesto.get("correcciones", "") != correcciones.firma(correcciones.leer(salida),
                                                                        manifiesto.get("hashes") or [])
            or (usados is not None and nombres_aprendidos(Directorio(salida), usados) != usados))


def facturas_aparecidas(manifiesto: dict, salida: Path, lote: str) -> bool:
    """Alguna nota que quedó en «NC sin factura» ya tiene su factura en otra tanda: hay que rehacer
    este lote para que la nota vaya a la carpeta del cliente con la ubicación de su factura."""
    buscadas = set(manifiesto.get("notas_sin_factura") or [])
    return bool(buscadas) and any(f.get("numero") in buscadas for _, f in _facturas_de_otras_tandas(salida, lote))


def _ubicar_facturas_de_notas(res: Resultado, salida: Path, lote: str) -> None:
    """Para cada nota de crédito o débito que va sola, busca su factura en las tandas ya procesadas
    y anota dónde está. Si no está en ninguna, la nota va a la carpeta «NC sin factura»."""
    sueltas = {}
    for g in res.grupos:
        if g.es_nota and not g.tiene_problemas:
            for o in g.observaciones:
                m = _PENDIENTE.match(o)
                if m:
                    sueltas.setdefault(m.group(1), []).append((g, o))
    if not sueltas:
        return
    # Notas de crédito de las otras tandas, para sumarlas al comparar con la factura.
    otras_nc: dict[str, dict[str, float]] = {}
    for _, fila in _filas_de_otras_tandas(salida, lote):
        m = re.search(r"Corrige la factura (\S+?),", fila.get("motivo", ""))
        imp = importe_de_texto(fila.get("importe", ""))
        if m and fila.get("numero", "").startswith("NC ") and imp is not None:
            otras_nc.setdefault(m.group(1), {})[fila["numero"][3:]] = imp
    for tanda, fila in _facturas_de_otras_tandas(salida, lote):
        notas = sueltas.pop(fila.get("numero", ""), [])
        for g, o in notas:
            donde = posixpath.normpath(f"{tanda}/{Path(fila.get('ruta_salida', '')).as_posix()}")
            g.observaciones[g.observaciones.index(o)] = (
                f"Corrige la factura {fila['numero']}, que está en la tanda «{tanda}» ({donde}).")
        importe = importe_de_texto(fila.get("importe", ""))
        if notas and importe is not None:
            nc = dict(otras_nc.get(fila["numero"], {}))
            nc.update({g.factura.numero: g.factura.importe for g, _ in notas
                       if g.factura.tipo_cmp in TIPOS_NC and g.factura.importe is not None and g.factura.numero})
            aviso = aviso_notas(nc, importe)
            for g, _ in notas:
                if aviso and g.factura.tipo_cmp in TIPOS_NC:
                    g.observaciones.append(aviso)
                    g.diferencias.append("NC mayor que la factura")
    for numero, notas in sueltas.items():
        for g, o in notas:
            g.sin_factura = True
            g.observaciones[g.observaciones.index(o)] = (
                f"Corrige la factura {numero}, que no está en este lote ni en las tandas anteriores. "
                "Cuando se escanee, la nota pasa sola a la carpeta del cliente.")


def _cruzar_con_tango(res: Resultado) -> None:
    """Completa lo que no se pudo leer (fecha, importe) y avisa si el importe no coincide.
    Nunca manda a Otros por esto: es una observación."""
    for g in res.grupos:
        t = g.tango
        if t is None:
            continue
        f = g.factura
        for p in g.copias:
            if not p.fecha and t.fecha:
                p.fecha = t.fecha
            if p.importe is None and t.importe is not None:
                p.importe = abs(t.importe)
        if t.importe is not None and f.importe is not None and abs(abs(t.importe) - f.importe) > 0.5:
            g.observaciones.append(f"En Tango figura con un importe de {tango.importe_texto(abs(t.importe))}, "
                                   f"distinto del de la factura ({tango.importe_texto(f.importe)}).")


def resumir(res: Resultado) -> list[str]:
    facturas = [g for g in res.grupos if not g.es_nota]
    notas = [g for g in res.grupos if g.es_nota]
    con = sum(1 for g in facturas if not g.tiene_problemas and g.documentos)
    sin = sum(1 for g in facturas if not g.tiene_problemas and not g.documentos)
    otros = sum(1 for g in res.grupos if g.tiene_problemas)
    lineas = [f"Facturas: {len(facturas)} (con documentos: {con}, sin documentos: {sin}, con problemas: {otros})"]
    if notas:
        lineas.append(f"Notas de crédito/débito sin su factura en esta tanda (van en su propio PDF): {len(notas)}")
        sin = sum(1 for g in notas if g.sin_factura)
        if sin:
            lineas.append(f"  De esas, {sin} sin factura escaneada todavía: van a la carpeta «NC sin factura».")
    agregadas = sum(1 for g in res.grupos if g.agregado_a)
    if agregadas:
        lineas.append(f"  De esas, {agregadas} ya estaban en otra tanda: lo nuevo se agregó a su PDF.")
    dif = sum(1 for g in res.grupos if g.diferencias)
    if dif:
        lineas.append(f"Con diferencias para revisar (cantidades o notas de crédito): {dif} (ver el LEEME en Otros)")
    lineas.append(f"Documentos sin asociar: {len(res.sin_asignar)}. Otros (listados, etc.): {len(res.otros)}")
    return lineas
