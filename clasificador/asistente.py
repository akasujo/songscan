"""Asistente para sumar un documento de un cliente nuevo sin escribir el YAML a mano.

Uso: escanear 3 a 10 facturas, cada una seguida de su documento del cliente (remito, parte,
conforme…), dejarlas en una carpeta y arrastrar esa carpeta sobre `sumar_documento.bat`
(o `python -m clasificador nuevo-documento <carpeta>`).

El asistente:
1. lee cada página (QR de las facturas y OCR de todo);
2. toma como ejemplos las páginas que todavía no sabe qué son, y para cada una la factura
   escaneada justo antes (si no hay, pregunta el número);
3. propone las frases que identifican al documento: las que se repiten en los ejemplos y no
   aparecen en las facturas ni en otros documentos;
4. busca en cada ejemplo dónde figura el número de esa factura y arma la regla para leerlo;
5. prueba la regla sobre los ejemplos y sobre las demás páginas, y muestra el resultado;
6. si se confirma, guarda `catalogo/<cliente>/<documento>.yaml`.

Los escaneos nunca se tocan. El texto leído queda en una carpeta de trabajo local para revisarlo,
y nunca se guarda en el catálogo (que va al repositorio): ahí solo van frases y la regla.
"""
from __future__ import annotations

import json
import math
import re
import tempfile
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from .agrupar import tanda
from .catalogo import cargar_catalogo, clasificar, extraer, tipo_desde_dict
from .config import Config
from .ocr import normalizar

# ---------------------------------------------------------------- funciones puras (con pruebas)

_PALABRA = re.compile(r"[a-zñ]{2,}")
# Nuestro nombre aparece en todo lo que recibe el cliente (y el OCR lo corta: "alimentic").
_RUIDO = ("song", "industri", "aliment", "cals")  # cals: la otra empresa (pestaña CALS)


def _es_ruido(palabra: str) -> bool:
    return any(palabra.startswith(r) or (len(palabra) >= 5 and r.startswith(palabra)) for r in _RUIDO)


def frases(texto: str, largo_min: int = 8) -> set[str]:
    """Frases de 2 y 3 palabras seguidas de cada renglón (sin números), normalizadas."""
    out = set()
    for renglon in normalizar(texto).splitlines():
        # Un número o un signo raro corta la frase: así no se mezclan datos con títulos.
        for tramo in re.split(r"[^a-zñ .:/()-]+|\s{3,}", renglon):
            palabras = _PALABRA.findall(tramo)
            for n in (2, 3):
                for i in range(len(palabras) - n + 1):
                    f = " ".join(palabras[i:i + n])
                    if len(f) >= largo_min and not any(_es_ruido(w) for w in palabras[i:i + n]):
                        out.add(f)
    return out


def proponer_frases(ejemplos: list[str], otros: list[str], ya_usadas: set[str] = frozenset(),
                    maximo: int = 8) -> tuple[list[str], int]:
    """Frases que identifican al documento y el mínimo que tiene que tener cada página.

    Se eligen las que están en casi todos los ejemplos (70 %) y en ninguna de las otras páginas.
    """
    if not ejemplos:
        return [], 1
    conteo = Counter(f for t in ejemplos for f in frases(t))
    necesarias = max(1, math.ceil(0.7 * len(ejemplos)))
    textos_otros = [normalizar(t) for t in otros]
    candidatas = [f for f, n in conteo.items()
                  if n >= necesarias and f not in ya_usadas and not any(f in t for t in textos_otros)]
    candidatas.sort(key=lambda f: (-conteo[f], -len(f), f))
    elegidas: list[str] = []
    for f in candidatas:
        palabras = set(f.split())
        # Evitar frases casi iguales ("parte de recepcion" y "de recepcion del"): que sumen pistas distintas.
        if any(f in e or e in f or len(palabras & set(e.split())) >= 2 for e in elegidas):
            continue
        elegidas.append(f)
        if len(elegidas) == maximo:
            break
    if not elegidas:
        return [], 1
    # Mínimo de frases por página: el que cumple el 90 % de los ejemplos (una hoja rara no lo baja),
    # y al menos 2 si hay varias frases, para no confundir otros documentos.
    cuantas = sorted(sum(1 for f in elegidas if f in normalizar(t)) for t in ejemplos)
    tipico = cuantas[int(0.1 * len(cuantas))]
    minimo = max(min(2, len(elegidas)), min(3, tipico))
    return elegidas, minimo


_CONFUSION = {"0": "0Oo", "1": "1Il|", "5": "5S", "8": "8B", "2": "2Z", "6": "6G"}


def _clase(d: str) -> str:
    return "[" + re.escape(_CONFUSION.get(d, d)) + "]"


def ubicar_numero(texto: str, numero: str) -> list[tuple[str, str]]:
    """Dónde figura nuestra factura `numero` (0012-000NNNNN) en el texto.

    Devuelve [(etiqueta, crudo)]: las palabras que están justo antes en el renglón y lo que se leyó.
    Acepta las formas habituales: 45570, 1200045570, 0012-00045570, A0001200045570, con los
    errores típicos del OCR (O por 0, l por 1, S por 5).
    """
    nro = str(int(numero[-8:]))
    nucleo = "".join(_clase(d) for d in nro)
    patron = re.compile(r"(?<![0-9A-Za-z])([A-Z]?[0-9OoSIl]{0,8}\s?[-–]?\s?[0Oo]{0,6}" + nucleo + r")(?![0-9])")
    out = []
    for renglon in texto.splitlines():
        for m in patron.finditer(renglon):
            crudo = m.group(1).strip()
            antes = renglon[:m.start(1)]
            palabras = [w for w in _PALABRA.findall(normalizar(antes)) if not _es_ruido(w)]
            etiqueta = " ".join(palabras[-3:])
            out.append((etiqueta, crudo))
    return out


def _regex_letras(palabra: str) -> str:
    """Cada letra acepta su versión con acento (el texto leído conserva los acentos)."""
    acentos = {"a": "aá", "e": "eé", "i": "ií", "o": "oó", "u": "uúü", "n": "nñ"}
    return "".join(f"[{acentos[c]}]" if c in acentos else re.escape(c) for c in palabra)


# El número como lo escriben los clientes: 0012-00045570, 12 00045570, 1200045570, A0001200045570, 45570.
VALOR = (r"([A-Z]?[0-9OoSIl]{1,5}\s?[-–]\s?[0-9OoSIl]{4,8}|[A-Z]?[0-9OoSIl]{1,5}\s[0-9OoSIl]{8}(?![0-9])"
         r"|[A-Z]?[0-9OoSIl]{4,14})")


def regla_numero(ubicaciones: list[list[tuple[str, str]]]) -> tuple[str | None, str, int | None]:
    """Arma la regla para leer el número de factura a partir de dónde apareció en cada ejemplo.

    Devuelve (regex, etiqueta, dígitos). Se usa la etiqueta más repetida; si las etiquetas no
    coinciden, se prueba con sus últimas palabras ("nro documento" en vez de "parte nro documento").
    """
    for largo in (2, 3, 1):  # dos palabras ("nro documento"): específico y tolerante a errores de lectura
        conteo: Counter = Counter()
        for ub in ubicaciones:
            vistas = {" ".join(e.split()[-largo:]) for e, _ in ub if len(e.split()) >= largo}
            conteo.update(vistas)
        if not conteo:
            continue
        etiqueta, n = conteo.most_common(1)[0]
        if n >= max(1, math.ceil(0.6 * len(ubicaciones))) and len(etiqueta) >= 3:
            crudos = [c for ub in ubicaciones for e, c in ub if e.endswith(etiqueta)]
            largos = {len(re.sub(r"\D", "", c.translate(str.maketrans("OoSIl", "00511")))) for c in crudos}
            digitos = largos.pop() if len(largos) == 1 else None
            # Entre la etiqueta y el número puede haber ":", "N°", "Nro." (hasta 10 signos, en el mismo renglón).
            regex = r"\W{0,3}\s*".join(_regex_letras(p) for p in etiqueta.split()) + r"[^\d\n]{0,10}?" + VALOR
            return regex, etiqueta, digitos
    return None, "", None


def slug(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_") or "documento"


def _comillas(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def armar_yaml(cliente: str, documento: str, frases_id: list[str], minimo: int, regex: str | None,
               etiqueta: str, digitos: int | None, n_ejemplos: int) -> str:
    """Texto del YAML, con comentarios para quien lo quiera retocar a mano."""
    id_ = f"{slug(cliente)}_{slug(documento)}"
    L = [f"# Creado con el asistente el {datetime.now():%d/%m/%Y}, a partir de {n_ejemplos} ejemplos.",
         "# Se puede retocar a mano: ver docs/agregar_cliente.md.",
         f"id: {id_}",
         f"nombre: {json.dumps(documento, ensure_ascii=False)}",
         f"cliente: {json.dumps(cliente, ensure_ascii=False)}",
         "documento_de_recepcion: true",
         "hojas_max: 1",
         "",
         "identificar:",
         "  # Frases que se repiten en los ejemplos y no aparecen en las facturas ni en otros documentos.",
         f"  alguna: {json.dumps(frases_id, ensure_ascii=False)}",
         f"  minimo: {minimo}",
         ""]
    if regex:
        L += ["campos:",
              f"  factura_ref:   # el número de nuestra factura figura después de \"{etiqueta}\"",
              f"    regex: {_comillas(regex)}",
              "    formato: comprobante"]
        if digitos:
            L.append(f"    digitos: {digitos}       # si se lee otra cantidad, se relee con otra imagen")
        L.append("")
    L += ["vincular:"]
    if regex:
        L.append("  - por: factura_ref")
    L += ["  - por: orden_escaneo",
          f"    motivo_ilegible: {json.dumps(f'{documento}: no se pudo leer el número de factura; se asoció por orden de escaneo, hay que confirmarlo.', ensure_ascii=False)}",
          f"    motivo_distinto: {json.dumps(f'En el documento ({documento}) figura otra factura ({{ref}}).', ensure_ascii=False)}",
          ""]
    return "\n".join(L)


# ---------------------------------------------------------------- lectura de los ejemplos

@dataclass
class PaginaLeida:
    archivo: str
    pagina: int
    texto: str
    tipo: str            # id del catálogo, "comprobante_propio" o "desconocido"
    es_factura: bool
    numero: str | None   # de la factura, si es factura
    factura_antes: str | None = None  # para los ejemplos: la factura escaneada justo antes
    ubicaciones: list[tuple[str, str]] = field(default_factory=list)


def leer_carpeta(carpeta: Path, cfg: Config, trabajo: Path,
                 aviso: Callable[[str], None] = print) -> list[PaginaLeida]:
    from .catalogo import firmas_catalogo
    from .escaneo import Cache, analizar_entradas, listar

    entradas = listar(carpeta, aviso=aviso)
    if not entradas:
        return []
    # El texto leído se guarda aparte (en la carpeta de trabajo, fuera del repositorio) para poder
    # repetir el asistente sin volver a leer todo.
    ruta_textos = trabajo / ".textos.json"
    try:
        textos = json.loads(ruta_textos.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        textos = {}
    cache = Cache(trabajo / ".cache_asistente.json", firmas_catalogo(cfg.catalogo))
    cache.datos = {k: v for k, v in cache.datos.items() if k in textos}  # sin texto guardado: leer de nuevo
    paginas = analizar_entradas(entradas, cfg, cache, aviso)
    for p in paginas:
        clave = f"{p.hash}#{p.pagina}"
        if getattr(p, "texto_leido", None) is not None:
            textos[clave] = p.texto_leido
    ruta_textos.write_text(json.dumps(textos, ensure_ascii=False), encoding="utf-8")

    # Hojas siguientes de un archivo cuya primera hoja es un documento conocido (p. ej. la hoja 2 de un
    # listado): no son ejemplos del documento nuevo.
    primera = {}
    for p in paginas:
        primera.setdefault(p.archivo, p.tipo)
    out: list[PaginaLeida] = []
    anterior = None
    for p in paginas:
        tipo = p.tipo
        if tipo == "desconocido" and p.pagina > 0 and primera[p.archivo] != "desconocido":
            tipo = primera[p.archivo]
        leida = PaginaLeida(p.archivo, p.pagina, textos.get(f"{p.hash}#{p.pagina}", ""), tipo, p.es_factura,
                            p.numero if p.es_factura else None)
        if anterior is not None and tanda(anterior) != tanda(p):
            anterior = None
        if p.es_factura and p.numero:
            anterior = p
        elif anterior is not None:
            leida.factura_antes = anterior.numero
        out.append(leida)
    return out


# ---------------------------------------------------------------- conversación

def _preguntar(texto: str, defecto: str = "", interactivo: bool = True) -> str:
    if not interactivo:
        return defecto
    sufijo = f" [{defecto}]" if defecto else ""
    try:
        r = input(f"{texto}{sufijo}: ").strip()
    except EOFError:
        return defecto
    return r or defecto


def _si(texto: str, interactivo: bool, defecto: bool = True) -> bool:
    r = _preguntar(texto + (" (S/n)" if defecto else " (s/N)"), "", interactivo).lower()
    return defecto if not r else r.startswith("s")


def carpeta_trabajo(cfg: Config) -> Path:
    """Fuera del repositorio: el texto leído tiene datos de clientes."""
    base = (cfg.carpeta_salida if cfg.carpeta_salida and cfg.carpeta_salida.exists()
            else Path(tempfile.gettempdir()) / "songscan")
    return base / "Asistente"


def asistente(carpeta: Path, cfg: Config, cliente: str = "", documento: str = "",
              interactivo: bool = True, aviso: Callable[[str], None] = print,
              confirmar: Callable[[str, bool], bool] | None = None) -> Path | None:
    """Devuelve la ruta del YAML guardado, o None si no se guardó.

    `confirmar(pregunta, defecto)` reemplaza la pregunta por consola (la ventana muestra un Sí/No)."""
    carpeta = Path(carpeta)
    if not carpeta.is_dir():
        aviso(f"No existe la carpeta {carpeta}")
        return None
    aviso("Asistente para sumar un documento de un cliente")
    aviso("=" * 48)
    cliente = cliente or _preguntar("Nombre del cliente (por ejemplo: South)", "", interactivo)
    documento = documento or _preguntar("Nombre del documento (por ejemplo: Remito conformado)", "", interactivo)
    if not cliente or not documento:
        aviso("Hace falta el nombre del cliente y el del documento.")
        return None
    trabajo = carpeta_trabajo(cfg) / slug(f"{cliente} {documento}")
    trabajo.mkdir(parents=True, exist_ok=True)

    aviso(f"\n1) Leyendo los escaneos de {carpeta} (los originales no se tocan)…")
    leidas = leer_carpeta(carpeta, cfg, trabajo, aviso)
    if not leidas:
        aviso("No hay PDF en la carpeta.")
        return None
    with open(trabajo / "texto_leido.txt", "w", encoding="utf-8") as f:
        for p in leidas:
            f.write(f"===== {p.archivo} pág. {p.pagina + 1} — {p.tipo}"
                    + (f" {p.numero}" if p.numero else "") + " =====\n" + p.texto + "\n\n")

    ejemplos = [p for p in leidas if p.tipo == "desconocido"]
    otros = [p for p in leidas if p.tipo != "desconocido"]
    facturas = [p for p in otros if p.es_factura]
    aviso(f"   {len(leidas)} páginas: {len(facturas)} facturas, {len(ejemplos)} sin identificar "
          f"(los ejemplos del documento nuevo), {len(otros) - len(facturas)} de otros documentos ya conocidos.")
    if len(ejemplos) < 2:
        aviso("Hacen falta al menos 2 páginas del documento nuevo (mejor 4 o más). "
              "Si ya figuran como un documento conocido, el catálogo ya lo reconoce.")
        return None

    # Factura de cada ejemplo: la escaneada justo antes, o la que diga quien escaneó.
    for p in ejemplos:
        if not p.factura_antes and interactivo:
            r = _preguntar(f"   ¿Qué número de factura nuestra figura en {p.archivo}? (Enter si no figura)", "")
            if r:
                from .catalogo import normalizar_comprobante
                p.factura_antes = normalizar_comprobante(r, cfg.puntos_de_venta)
        if p.factura_antes:
            p.ubicaciones = ubicar_numero(p.texto, p.factura_antes)

    aviso("\n2) Buscando las frases que identifican al documento…")
    tipos = cargar_catalogo(cfg.catalogo, cfg.frases_emisor)
    ya_usadas = {normalizar(k) for t in tipos for k in t.alguna + t.requiere}
    frases_id, minimo = proponer_frases([p.texto for p in ejemplos], [p.texto for p in otros], ya_usadas)
    if not frases_id:
        aviso("   No encontré frases que se repitan en los ejemplos y no estén en las facturas. "
              "Revisá que los ejemplos sean todos del mismo documento y que se lean bien "
              f"(el texto leído está en {trabajo / 'texto_leido.txt'}).")
        return None
    aviso(f"   Frases: {', '.join(frases_id)} (tiene que tener al menos {minimo}).")

    aviso("\n3) Buscando dónde figura el número de nuestra factura…")
    con_factura = [p for p in ejemplos if p.factura_antes]
    regex, etiqueta, digitos = regla_numero([p.ubicaciones for p in con_factura]) if con_factura else (None, "", None)
    if regex:
        aviso(f"   Figura después de \"{etiqueta}\".")
    else:
        aviso("   No lo encontré en un mismo lugar en los ejemplos. El documento se va a asociar a la factura "
              "escaneada justo antes, y quedará marcado para confirmar.")

    contenido = armar_yaml(cliente, documento, frases_id, minimo, regex, etiqueta, digitos, len(ejemplos))
    import yaml
    nuevo = tipo_desde_dict(yaml.safe_load(contenido), "(nuevo)")

    aviso("\n4) Probando la regla…")
    bien = _probar(nuevo, tipos, ejemplos, otros, cfg, aviso)

    destino = cfg.catalogo / slug(cliente) / f"{slug(documento)}.yaml"
    if any(t.id == nuevo.id for t in tipos):
        aviso(f"\nYa hay un documento con el id {nuevo.id} ({destino}); se va a reemplazar.")
    aviso("")
    pregunta = f"¿Guardar el documento en {destino}?"
    if not (confirmar(pregunta, bien) if confirmar else _si(pregunta, interactivo, defecto=bien)):
        (trabajo / f"{slug(documento)}.yaml").write_text(contenido, encoding="utf-8")
        aviso(f"No se guardó en el catálogo. El borrador quedó en {trabajo}.")
        return None
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(contenido, encoding="utf-8")
    aviso(f"Guardado: {destino}")
    aviso("Las tandas que tenían páginas sin identificar se van a rehacer solas la próxima vez que se procese.")
    aviso("Consejo: guardá esta carpeta como muestra (guardar_muestra.bat) para que el programa la vuelva "
          "a probar después de cada cambio.")
    return destino


def _probar(nuevo, tipos, ejemplos, otros, cfg: Config, aviso) -> bool:
    """Prueba la regla. Sale bien si reconoce casi todos los ejemplos (una hoja suelta que no es del
    documento puede quedar afuera) y no confunde ninguna otra página."""
    todos = tipos + [nuevo]
    reconocidos, confundidos = 0, 0
    for p in ejemplos:
        t = clasificar(p.texto, todos)
        if t is None or t.id != nuevo.id:
            aviso(f"   ✘ {p.archivo}: no lo reconoce" + (f" (lo toma como {t.nombre})" if t else "")
                  + ". Si esta hoja no es de este documento, no importa.")
            continue
        reconocidos += 1
        ref = extraer(p.texto, nuevo.campos, cfg.puntos_de_venta).get("factura_ref")
        if not nuevo.campos:
            aviso(f"   ✔ {p.archivo}: lo reconoce (se asocia por orden de escaneo)")
        elif p.factura_antes and ref == p.factura_antes:
            aviso(f"   ✔ {p.archivo}: lo reconoce y lee la factura {ref}")
        elif p.factura_antes:
            aviso(f"   ~ {p.archivo}: lo reconoce, pero lee la factura {ref or '(nada)'} "
                  f"en vez de {p.factura_antes}: quedará para revisar (puede ser que el cliente anotó otra)")
        else:
            aviso(f"   ✔ {p.archivo}: lo reconoce" + (f" y lee la factura {ref}" if ref else ""))
    for p in otros:
        t = clasificar(p.texto, todos)
        if t is not None and t.id == nuevo.id:
            confundidos += 1
            aviso(f"   ✘ {p.archivo}: es {'una factura' if p.es_factura else p.tipo}, pero el documento nuevo "
                  "también lo reconocería")
    bien = confundidos == 0 and reconocidos >= 0.8 * len(ejemplos)
    aviso(f"   Resultado: reconoce {reconocidos} de {len(ejemplos)} páginas sin identificar"
          + (f" y confundiría {confundidos} de otros documentos" if confundidos else "")
          + (". Todo bien." if bien else ". Hay que revisar lo marcado con ✘."))
    return bien
