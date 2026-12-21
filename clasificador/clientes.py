"""Nombre de cada cliente a partir de su CUIT.

El QR de ARCA trae el CUIT del cliente, pero no su nombre. El nombre se completa así, en orden:
1. `clientes` de config.yaml (lo que se cargue a mano manda);
2. la cuenta corriente de Tango (por número de factura), que además enseña el CUIT -> nombre;
3. lo aprendido antes de Tango, guardado en <carpeta de resultados>/.clientes.json (queda solo en la PC);
4. la razón social leída por OCR, elegida por votación: se juntan las lecturas de todas las facturas de
   ese CUIT (de esta tanda y de las anteriores, una por factura) y gana la que más se repite. Las
   lecturas con números o minúsculas sueltas ("700ZUFGATE…", "E0U JUTN qmm") valen menos. Así todas
   las facturas de un cliente quedan con el mismo nombre, aunque en la mayoría no se haya podido leer.
Si no hay nombre, se muestra el CUIT.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from .agrupar import Resultado
from .config import Config
from .cuit import formatear_cuit

ARCHIVO = ".clientes.json"


def nombre_plausible(texto: str | None) -> str | None:
    """La razón social leída por OCR, solo si parece un nombre (evita basura como '5 AN')."""
    t = " ".join((texto or "").split()).strip(" .:-")
    palabras = re.findall(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]{3,}", t)
    return t if palabras and sum(map(len, palabras)) >= 5 else None


def limpiar_nombre(texto: str | None) -> str | None:
    """Saca la basura típica del OCR al final del nombre ("GATE GOURMET ARGENTINA o.", "S A AAA") y
    corrige el cero dentro de una palabra ("S0UTH", "0MINT"). Devuelve None si no queda un nombre."""
    t = " ".join((texto or "").split())
    t = re.sub(r"(?<=[A-ZÁÉÍÓÚÑ])0|0(?=[A-ZÁÉÍÓÚÑ])", "O", t)
    palabras = t.split()
    while palabras and (re.search(r"[a-zñáéíóú]", palabras[-1]) or re.fullmatch(r"(\w)\1+\W*", palabras[-1])
                        or not re.search(r"\w", palabras[-1])):
        palabras.pop()
    t = nombre_plausible(" ".join(palabras).rstrip(" .,;:-"))
    if t and re.search(r"\b[A-Z]\.[A-Z]$", t):  # "S.A" -> "S.A." (el punto final es parte de la sigla)
        t += "."
    return t


def _peso(nombre: str) -> float:
    """Una lectura con números o minúsculas probablemente está mal leída: vale un cuarto."""
    return 0.25 if re.search(r"\d|[a-zñ]", nombre) else 1.0


def elegir_nombre(lecturas: list[str]) -> str | None:
    """La lectura que más se repite (pesada); a igualdad, la más completa."""
    votos: Counter = Counter()
    for n in lecturas:
        votos[n] += _peso(n)
    if not votos:
        return None
    return max(votos, key=lambda n: (votos[n], len(re.sub(r"[^A-Za-zÁÉÍÓÚÑáéíóúñ]", "", n)), n))


_LECTURAS = "_lecturas_ocr"  # en el mismo archivo: CUIT -> {número de factura: nombre leído}
_A_MANO = "_a_mano"           # CUIT -> nombre escrito por una persona en la ventana (manda sobre lo demás)
# Código de cliente (ver codigos.py): CUIT -> {factura: código leído}, CUIT -> código de Tango,
# CUIT -> código escrito a mano, y CUIT -> facturas viejas que ya se intentaron leer (para no repetir).
_CODIGOS, _COD_TANGO, _COD_A_MANO, _COD_INTENTADOS = "_codigos", "_codigos_tango", "_codigos_a_mano", "_codigos_intentados"
_EXTRAS = (("lecturas", _LECTURAS), ("a_mano", _A_MANO), ("codigos", _CODIGOS), ("codigos_tango", _COD_TANGO),
           ("codigos_a_mano", _COD_A_MANO), ("intentados", _COD_INTENTADOS))


class Directorio:
    """CUIT -> nombre, aprendido de Tango, y las razones sociales leídas por OCR de cada factura.
    Se guarda en la carpeta de resultados (no en el repositorio)."""

    def __init__(self, carpeta: Path):
        self.ruta = Path(carpeta) / ARCHIVO
        try:
            self.datos: dict[str, str] = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.datos = {}
        self.lecturas: dict[str, dict[str, str]] = self.datos.pop(_LECTURAS, None) or {}
        self.a_mano: dict[str, str] = self.datos.pop(_A_MANO, None) or {}
        self.codigos: dict[str, dict[str, str]] = self.datos.pop(_CODIGOS, None) or {}
        self.codigos_tango: dict[str, str] = self.datos.pop(_COD_TANGO, None) or {}
        self.codigos_a_mano: dict[str, str] = self.datos.pop(_COD_A_MANO, None) or {}
        self.intentados: dict[str, list[str]] = self.datos.pop(_COD_INTENTADOS, None) or {}
        self.cambio = False
        self._borrados: dict[str, set] = {}  # lo que se borró a mano (al guardar no vuelve desde el archivo)

    def nombre(self, cuit: str | None) -> str | None:
        """Lo escrito a mano o, si no, lo aprendido de Tango."""
        return self.a_mano.get(cuit or "") or self.datos.get(cuit or "")

    def poner_a_mano(self, cuit: str, nombre: str) -> None:
        """Nombre escrito en la ventana. Vacío: se borra y vuelve a usarse lo de Tango o lo leído."""
        nombre = " ".join((nombre or "").split())
        if nombre and self.a_mano.get(cuit) != nombre:
            self.a_mano[cuit] = nombre
            self.cambio = True
        elif not nombre and cuit in self.a_mano:
            del self.a_mano[cuit]
            self._borrados.setdefault("a_mano", set()).add(cuit)
            self.cambio = True

    def aprender(self, cuit: str | None, nombre: str | None) -> None:
        nombre = " ".join((nombre or "").split())
        if cuit and nombre and self.datos.get(cuit) != nombre:
            self.datos[cuit] = nombre
            self.cambio = True

    def anotar_lectura(self, cuit: str | None, factura: str, nombre: str | None) -> None:
        """Una lectura por factura: rehacer una tanda no suma votos de más."""
        nombre = limpiar_nombre(nombre)
        if cuit and factura and nombre and self.lecturas.get(cuit, {}).get(factura) != nombre:
            self.lecturas.setdefault(cuit, {})[factura] = nombre
            self.cambio = True

    def nombre_leido(self, cuit: str | None) -> str | None:
        return elegir_nombre(list(self.lecturas.get(cuit or "", {}).values()))

    # ---- código de cliente ----
    def anotar_codigo(self, cuit: str | None, factura: str, codigo: str | None) -> None:
        """Una lectura por factura (como los nombres): rehacer una tanda no suma votos de más."""
        codigo = re.sub(r"\D", "", codigo or "")
        if cuit and factura and codigo and self.codigos.get(cuit, {}).get(factura) != codigo:
            self.codigos.setdefault(cuit, {})[factura] = codigo
            self.cambio = True

    def aprender_codigo_tango(self, cuit: str | None, codigo: str | None) -> None:
        codigo = re.sub(r"\D", "", codigo or "")
        if cuit and codigo and self.codigos_tango.get(cuit) != codigo:
            self.codigos_tango[cuit] = codigo
            self.cambio = True

    def poner_codigo_a_mano(self, cuit: str, codigo: str) -> None:
        """Código escrito en la ventana. Vacío: se borra y vuelve a usarse el de Tango o el leído."""
        codigo = re.sub(r"\D", "", codigo or "")
        if codigo and self.codigos_a_mano.get(cuit) != codigo:
            self.codigos_a_mano[cuit] = codigo
            self.cambio = True
        elif not codigo and cuit in self.codigos_a_mano:
            del self.codigos_a_mano[cuit]
            self._borrados.setdefault("codigos_a_mano", set()).add(cuit)
            self.cambio = True

    def anotar_intento(self, cuit: str, factura: str) -> None:
        if factura not in self.intentados.setdefault(cuit, []):
            self.intentados[cuit].append(factura)
            self.cambio = True

    def codigo(self, cuit: str | None) -> str | None:
        """El código del CUIT: a mano > Tango > el más leído entre sus facturas."""
        from .codigos import elegir
        cuit = cuit or ""
        return (self.codigos_a_mano.get(cuit) or self.codigos_tango.get(cuit)
                or elegir(self.codigos.get(cuit, {}).values()))

    def guardar(self) -> None:
        """Junta lo nuevo con lo que hay en el archivo: la ventana «Clientes» y el procesamiento de una tanda pueden
        estar aprendiendo a la vez, y ninguno tiene que pisar lo del otro. Lo borrado a mano se respeta."""
        if self.cambio:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            disco = Directorio(self.ruta.parent)
            for attr in ("datos", "a_mano", "codigos_tango", "codigos_a_mano"):
                junto = dict(getattr(disco, attr), **getattr(self, attr))
                for cuit in self._borrados.get(attr, ()):
                    junto.pop(cuit, None)
                setattr(self, attr, junto)
            for attr in ("lecturas", "codigos"):
                junto = {c: dict(v) for c, v in getattr(disco, attr).items()}
                for cuit, v in getattr(self, attr).items():
                    junto.setdefault(cuit, {}).update(v)
                setattr(self, attr, junto)
            for cuit, v in disco.intentados.items():
                self.intentados[cuit] = list(dict.fromkeys(v + self.intentados.get(cuit, [])))
            datos = dict(self.datos, **{clave: getattr(self, attr) for attr, clave in _EXTRAS if getattr(self, attr)})
            self.ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=1, sort_keys=True),
                                 encoding="utf-8")
            self.cambio = False


def nombres_aprendidos(directorio: Directorio, cuits) -> dict[str, str]:
    """El nombre aprendido (de Tango o votado) de cada CUIT. Se guarda en el manifiesto de la tanda: si
    después se aprende otro (p. ej. se leyó bien en una tanda posterior), la tanda se rehace sola."""
    return {c: directorio.nombre(c) or directorio.nombre_leido(c) or "" for c in sorted(set(cuits) - {None, ""})}


def completar_clientes(res: Resultado, cfg: Config, directorio: Directorio, tango: dict | None = None) -> None:
    """Pone el mismo nombre de cliente (y CUIT) en todas las copias de cada factura."""
    tango = tango or {}
    # 1. Aprender de Tango: si la factura está en Tango y tiene CUIT, ese CUIT es de ese cliente.
    for g in res.grupos:
        cuit = next((p.cuit_receptor for p in g.copias if p.cuit_receptor), None)
        t = tango.get(g.numero)
        if t and t.razon_social and cuit:
            directorio.aprender(cuit, t.razon_social)
        if t and t.cod_cli and cuit:
            directorio.aprender_codigo_tango(cuit, t.cod_cli)
        if cuit:
            directorio.anotar_codigo(cuit, g.numero, next((p.cod_cliente for p in g.copias if p.cod_cliente), None))
    # 2. Juntar las razones sociales leídas por OCR (una por factura), para votar por CUIT.
    ocr_de: dict[str, str | None] = {}
    for g in res.grupos:
        cuit = next((p.cuit_receptor for p in g.copias if p.cuit_receptor), None)
        leidas = [n for n in (limpiar_nombre(p.cliente) for p in g.copias) if n]
        ocr_de[g.numero] = elegir_nombre(leidas)
        if cuit:
            directorio.anotar_lectura(cuit, g.numero, ocr_de[g.numero])
    # 3. Nombre de cada factura.
    for g in res.grupos:
        cuit = next((p.cuit_receptor for p in g.copias if p.cuit_receptor), None)
        t = tango.get(g.numero)
        ocr = directorio.nombre_leido(cuit) if cuit else ocr_de.get(g.numero)
        nombre = ((cfg.clientes.get(cuit) if cuit else None) or directorio.a_mano.get(cuit or "")
                  or (t.razon_social if t else None)
                  or directorio.nombre(cuit) or ocr or (f"CUIT {formatear_cuit(cuit)}" if cuit else None))
        for p in g.copias:
            p.cliente = nombre
            p.cuit_receptor = p.cuit_receptor or cuit
        g.tango = t
    directorio.guardar()
