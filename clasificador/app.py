"""Ventana del clasificador.

- Se arrastran los PDF (o una carpeta) a la ventana, o se eligen con un botón: se COPIAN a una
  tanda dentro de la carpeta de escaneos. Los archivos originales nunca se tocan.
- La ventana vigila la carpeta de escaneos y procesa sola lo nuevo (también lo que guarda el
  escáner directamente ahí), cuando los archivos dejan de cambiar.
- Muestra el resultado de cada tanda: tarjetas con los totales y la lista de facturas;
  doble clic abre el PDF.

Se abre con  pythonw -m clasificador.app  (o con el acceso directo del escritorio).
"""
from __future__ import annotations

import csv
import filecmp
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk

import customtkinter as ctk

from . import __version__, actualizar, codigos, correcciones, reclamos, resumen, tango, temas, vencimientos
from .buscar import coincide
from .clientes import Directorio
from .cuit import formatear_cuit
from .en_vivo import Vista
from .empresas import Otra
from .config import RAIZ, cargar_config, nombres_empresas
from .exportar import nombre_libre
from .escaneo import Detenido, listar
from .lotes import Candado, YaEnProceso, dia_de_escaneo, nombre_lote_dia
from .catalogo import firmas_catalogo
from .procesar import MANIFIESTO, VERSION_SALIDA, catalogo_vigente, hay_que_rehacer, procesar_lote

try:  # arrastrar y soltar archivos desde el Explorador
    from tkinterdnd2 import DND_FILES, TkinterDnD
except Exception:  # sin la librería la ventana anda igual, con el botón
    TkinterDnD = None

PREFERENCIAS = RAIZ / "preferencias.json"


def icono() -> Path:
    """El ícono propio (icono.ico en la carpeta del programa) o, si no hay, el que viene incluido."""
    propio = RAIZ / "icono.ico"
    return propio if propio.exists() else Path(__file__).with_name("icono.ico")
LEEME = "LEEME - Problemas de cada factura.txt"
TITULO = "songscan"
ESPERA = 15          # segundos sin cambios antes de procesar (el escáner puede estar guardando)
INTERVALO_MS = 5000  # cada cuánto se revisa la carpeta de escaneos
FUENTE = "Segoe UI"

# Paleta: sale de clasificador/temas.py (un solo estilo desde la 1.17). Son variables del módulo; VERDE es el
# color de acento y OK el de «todo bien». (los valores reales los pone _aplicar_tema)
FONDO = BLANCO = LATERAL = TEXTO = GRIS = GRIS_CLARO = BORDE = VERDE = VERDE_OSC = VERDE_CLARO = VERDE_BORDE = SELECCION = OK = OK_CLARO = AMARILLO = AMARILLO_CLARO = ROJO = ROJO_CLARO = ROJO_OSC = AZUL = AZUL_CLARO = VIOLETA = VIOLETA_CLARO = BANNER = BANNER_TEXTO = BANNER_SUB = BANNER_BARRA = BANNER_PISTA = BANNER_BOTON = BANNER_BOTON_TEXTO = PILL = PILL_TEXTO = FUENTE_TITULO = PESO_TITULO = LETRA = RADIO = None
ESTADOS: dict[str, tuple[str, str, str]] = {}  # estado de una tanda -> (texto, color de texto, color de fondo)


def _aplicar_tema() -> None:
    global ESTADOS
    t = temas.tema(None)
    globals().update({k: v for k, v in t.items() if k.isupper()})
    ESTADOS = {
        "vacia": ("Sin PDF", GRIS, GRIS_CLARO),
        "esperando": ("Recibiendo archivos…", AZUL, AZUL_CLARO),
        "pendiente": ("Sin procesar", AMARILLO, AMARILLO_CLARO),
        "en_cola": ("En espera", AZUL, AZUL_CLARO),
        "ocupado": ("Esperando otro proceso", AZUL, AZUL_CLARO),
        "procesando": ("Procesando…", "#ffffff", AZUL),
        "lista": ("Lista", OK, OK_CLARO),
        "problemas": ("Para mirar", AMARILLO, AMARILLO_CLARO),
        "sin_nuevos": ("Archivos repetidos", GRIS, GRIS_CLARO),
        "error": ("Error", "#ffffff", ROJO),
        "detenida": ("Detenida", AMARILLO, AMARILLO_CLARO),
    }


def _t(tamano: int) -> int:
    """Tamaño de letra: el estilo agranda un poco todo (letra grande, pensada para leer cómodo)."""
    return round(tamano * LETRA)


def _titulo_f(tamano: int) -> tuple:
    return (FUENTE_TITULO, _t(tamano), PESO_TITULO) if PESO_TITULO != "normal" else (FUENTE_TITULO, _t(tamano))


_aplicar_tema()

COLUMNAS = (  # (columna de indice.csv, título, ancho)
    ("numero", "Factura", 150), ("cliente", "Cliente", 215), ("fecha", "Fecha", 90), ("importe", "Importe", 110),
    ("tango", "Tango (cobro)", 220), ("documentos_asociados", "Documentos", 300), ("sucursal", "Sucursal", 140),
    ("motivo", "Problema / observación", 380),
)
COL_TANGO = [c for c, _, _ in COLUMNAS].index("tango")
# Tamaños de la ventana (A− / A+): 1 es el normal. Se aplica a todo (letra, botones, recuadros y tabla).
TAMANOS = (0.8, 0.9, 1.0, 1.1, 1.25, 1.4)
# Paneles que se pueden ocultar con su botón: clave -> nombre para los avisos
PLEGABLES = {"escanear": "Escaneos nuevos", "vencen": "Vencen esta semana", "mirar": "Para mirar"}


def _apagar_relojes(w) -> None:
    """Antes de rearmar la ventana: los cuadros de texto de customtkinter se revisan solos cada 200 ms con
    after(). Si se destruyen con esa cuenta pendiente, su nombre en Tcl puede pasar a una función nueva y la
    llamada cae ahí (pasó: un clic fantasma en las tarjetas de números). Se corta la vuelta: la cuenta que
    queda no hace nada y se borra sola; recién después se destruye el cuadro (ver _rearmar)."""
    for c in w.winfo_children():
        _apagar_relojes(c)
    if isinstance(w, ctk.CTkTextbox):
        w._check_if_scrollbars_needed = lambda *a, **k: None


def _zoom_valido(valor) -> float:
    """El tamaño guardado, o el más cercano de TAMANOS (un preferencias.json tocado a mano no rompe nada)."""
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return 1.0
    return min(TAMANOS, key=lambda t: abs(t - v))
FILTROS = ("Todas", "Con documentos", "Sin documentos", "Con problemas", "Con diferencias")


@dataclass
class Tanda:
    nombre: str
    ruta: Path
    n_pdf: int = 0
    firma: tuple = ()
    ultimo_cambio: float = 0.0
    intentada: tuple | None = None   # firma de la última vez que se procesó desde esta ventana
    estado: str = "pendiente"
    progreso: tuple[int, int] = (0, 0)
    mensaje: str = ""
    filas: list[dict] = field(default_factory=list)
    no_antes: float = 0.0              # si otro proceso tenía el candado, cuándo reintentar
    archivos: list[str] | None = None  # tanda del día: nombres de los PDF sueltos en la carpeta de escaneos
    vivo: Vista | None = None          # mientras se procesa: las facturas ya leídas (en_vivo.py)
    rapida: bool = False               # se rehace por una corrección a mano: primera en la cola y sin vista en vivo


def _leer_json(ruta: Path) -> dict:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _leer_indice(destino: Path) -> list[dict]:
    try:
        with open(destino / "indice.csv", encoding="utf-8-sig", newline="") as fh:
            return list(csv.DictReader(fh, delimiter=";"))
    except OSError:
        return []


_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre")


def _mes_texto(aaaa_mm: str) -> str:
    """«2026-12» → «diciembre 2026»."""
    try:
        return f"{_MESES[int(aaaa_mm[5:7]) - 1]} {aaaa_mm[:4]}"
    except (ValueError, IndexError):
        return aaaa_mm


def _es_nota(f: dict) -> bool:
    """Nota de crédito o débito que va sola (su factura se escaneó en otra tanda)."""
    return f.get("numero", "")[:3] in ("NC ", "ND ")


def _cantidades(filas: list[dict]) -> str:
    """"18 facturas", "2 notas", "35 facturas y 1 nota"."""
    notas = sum(1 for f in filas if _es_nota(f))
    facturas = len(filas) - notas
    partes = [f"{facturas} factura{'s' * (facturas != 1)}"] if facturas or not notas else []
    if notas:
        partes.append(f"{notas} nota{'s' * (notas != 1)}")
    return " y ".join(partes)


def _clase(f: dict) -> str:
    if f.get("estado") != "OK":
        return "Con problemas"
    if _es_nota(f):
        return "Nota sola"  # no es una factura sin documentos: no entra en esa cuenta
    return "Con documentos" if f.get("documentos_asociados") else "Sin documentos"


def _titulo(f: dict) -> str:
    """"Factura 0012-…", o "NC 0012-…" / "ND 0012-…" para una nota que va sola."""
    n = f.get("numero", "")
    return n if n[:3] in ("NC ", "ND ") else f"Factura {n}"


def _importe_num(texto: str) -> float:
    try:
        return float(texto.replace(".", "").replace(",", "."))
    except ValueError:
        return 0.0


def _es_pdf(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() == ".pdf"


def _abrir(ruta: Path) -> None:
    """Abre un archivo o carpeta con el programa que tenga asignado Windows."""
    ruta = Path(os.path.normpath(ruta))  # el índice guarda «../Facturas por día/...»
    if not ruta.exists():
        messagebox.showwarning(TITULO, f"No existe:\n{ruta}")
        return
    if hasattr(os, "startfile"):
        os.startfile(ruta)  # type: ignore[attr-defined]
    else:  # solo para probar fuera de Windows
        subprocess.Popen(["xdg-open", str(ruta)])


def _copiar_uno(origen: Path, destino: Path) -> bool:
    """Copia sin pisar nunca: si ya está el mismo archivo no hace nada; si hay otro con
    el mismo nombre, agrega ' (2)'. Devuelve True si copió."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists():
        if filecmp.cmp(origen, destino, shallow=False):
            return False
        destino = nombre_libre(destino.parent, destino.stem, ext=destino.suffix)
    shutil.copy2(origen, destino)
    return True


def _dentro(ruta: Path, carpeta: Path) -> bool:
    try:
        ruta.resolve().relative_to(carpeta.resolve())
        return True
    except ValueError:
        return False


Base = (ctk.CTk, TkinterDnD.DnDWrapper) if TkinterDnD else (ctk.CTk,)


class Empresa:
    """Lo de cada pestaña (Song, CALS): su configuración, sus carpetas y sus tandas. Las dos se vigilan
    siempre (lo de Song se sigue procesando solo aunque se esté mirando CALS); se procesa una tanda a la vez."""

    def __init__(self, clave: str, nombre: str, cfg, madre: Path, salida: Path):
        self.clave, self.nombre, self.cfg, self.madre, self.salida = clave, nombre, cfg, madre, salida
        self.tandas: dict[str, Tanda] = {}
        self.tarjetas: dict[str, dict] = {}   # solo la empresa que se ve tiene tarjetas dibujadas
        self.cola_tandas: list[tuple[str, bool | str]] = []
        self.seleccion: str | None = None
        self.indices: dict = {}
        self.firma_tango = "sin revisar"


def _de_empresa(campo: str, atributo: str | None = None) -> property:
    """self.tandas, self.salida, etc. son los de la empresa con la que se está trabajando (self.emp).
    En un hilo aparte (copiar archivos, «Enseñar documentos»), los de la empresa con la que arrancó ese
    hilo, o los de la pestaña a la vista: nunca cambian a mitad de camino por lo que haga la ventana."""
    atributo = atributo or campo

    def _emp(self):
        if threading.current_thread() is threading.main_thread():
            return self.emp
        return getattr(self._hilo, "emp", None) or self.visible
    return property(lambda self: getattr(_emp(self), atributo),
                    lambda self, v: setattr(_emp(self), atributo, v))


class App(*Base):
    cfg = _de_empresa("cfg")
    madre = _de_empresa("madre")
    salida = _de_empresa("salida")
    tandas = _de_empresa("tandas")
    tarjetas = _de_empresa("tarjetas")
    cola_tandas = _de_empresa("cola_tandas")
    seleccion = _de_empresa("seleccion")
    _indices = _de_empresa("_indices", "indices")
    _firma_tango = _de_empresa("_firma_tango", "firma_tango")

    def __init__(self):
        _aplicar_tema()
        super().__init__(fg_color=FONDO)
        self.dnd = False
        if TkinterDnD:
            try:
                self.TkdndVersion = TkinterDnD._require(self)
                self.dnd = True
            except Exception:
                pass
        pref = _leer_json(PREFERENCIAS)
        self.empresas: dict[str, Empresa] = {}
        for clave, nombre in nombres_empresas().items():
            try:
                cfg = cargar_config(empresa=clave)
            except Exception as e:  # una empresa mal configurada no impide usar la otra
                if clave == "song":
                    raise
                print(f"No se pudo cargar la empresa {nombre}: {e}")
                continue
            p = pref if clave == "song" else (pref.get("empresas") or {}).get(clave) or {}
            base_m = Path(pref.get("madre") or "C:/Escaneos")
            base_s = Path(pref.get("salida") or "C:/Escaneos_Salida")
            madre = Path(p.get("madre") or cfg.carpeta_madre or (base_m.parent / f"{base_m.name}_{nombre}"))
            salida = Path(p.get("salida") or cfg.carpeta_salida or (base_s.parent / f"{base_s.name}_{nombre}"))
            self.empresas[clave] = Empresa(clave, nombre, cfg, madre, salida)
        self.visible = self.emp = self.empresas["song"]
        self._hilo = threading.local()
        self.emp_trabajo: Empresa | None = None  # la empresa de la tanda que se está procesando
        self.auto = ctk.BooleanVar(value=pref.get("auto", True))
        # Tamaño (A−/A+) y paneles ocultos: se recuerdan en cada PC (preferencias.json).
        self.zoom = _zoom_valido(pref.get("tamano", 1.0))
        ctk.set_widget_scaling(self.zoom)
        self.ocultos: set[str] = {str(x) for x in (pref.get("ocultos") or []) if str(x) in PLEGABLES}
        self.nombre_tanda = ctk.StringVar(value=date.today().isoformat())
        self.filtro = ctk.StringVar(value="Todas")
        self.buscar = ctk.StringVar()
        self.trabajando: str | None = None
        self._detener = threading.Event()  # «Detener»: el motor corta entre hoja y hoja
        self.mensajes: queue.Queue = queue.Queue()
        self._al_terminar: dict[tuple[str, str], list] = {}  # (empresa, tanda) -> a quién avisar cuando termine
        self.orden = ("fecha", False)  # por día y después por cliente
        self.filas_vista: list[dict] = []
        self._busqueda_pendiente = None

        for e in self.empresas.values():
            for carpeta in (e.madre, e.salida):
                if e.clave != "song" and not carpeta.exists():
                    continue  # la de CALS se crea al usarla (no llenar el disco de carpetas vacías)
                try:
                    carpeta.mkdir(parents=True, exist_ok=True)
                except OSError:
                    pass

        self.title(f"{TITULO} — versión {__version__}")
        if icono().exists():  # customtkinter pone su ícono un rato después de abrir: se reemplaza luego
            self.after(300, lambda: self.iconbitmap(str(icono())))
        self._tamano_inicial()
        self._estilo_tabla()
        self._armar()
        self.after(120, self._al_cambiar_tamano)
        # Si arrancaba con Windows con el nombre viejo, se pasa al nombre nuevo.
        if self._acceso_inicio().with_name("Clasificador de comprobantes.lnk").exists():
            self._inicio_windows(True)
        if self.dnd:
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", self._soltar)
            self.dnd_bind("<<DropEnter>>", lambda e: self._resaltar_zona(True))
            self.dnd_bind("<<DropLeave>>", lambda e: self._resaltar_zona(False))
        self.protocol("WM_DELETE_WINDOW", self._cerrar)
        self._vigilar()
        self.after(150, self._revisar_mensajes)
        if self.empresas["song"].cfg.buscar_actualizaciones and not actualizar.se_puede():
            self.after(4000, self._buscar_version)

    # ================= armado de la ventana =================
    def _escala(self) -> float:
        """Escala de Windows (para medir la pantalla y abrir ventanas del tamaño justo)."""
        try:
            return float(self._get_window_scaling()) or 1.0
        except Exception:
            return 1.0

    def _escala_total(self) -> float:
        """Escala de Windows por el tamaño elegido con A−/A+: para saber cuánto entra en la ventana."""
        return self._escala() * self.zoom

    def _tamano_inicial(self) -> None:
        """La ventana se abre del tamaño que entra en el monitor (medido como lo ve el programa, con la
        escala de Windows): si la pantalla es chica, maximizada."""
        esc = self._escala()
        ancho_pantalla = int(self.winfo_screenwidth() / esc)
        alto_pantalla = int(self.winfo_screenheight() / esc)
        ancho, alto = min(1360, ancho_pantalla - 20), min(820, alto_pantalla - 80)
        self.minsize(min(900, ancho), min(560, alto))
        self.geometry(f"{ancho}x{alto}+{max(0, (ancho_pantalla - ancho) // 2)}+{max(0, (alto_pantalla - alto - 40) // 2)}")
        if ancho_pantalla < 1400 or alto_pantalla < 860:
            self.after(50, self._maximizar)
        self.bind("<Configure>", self._al_cambiar_tamano, add="+")

    def _maximizar(self) -> None:
        try:
            self.state("zoomed")  # Windows
        except Exception:
            try:
                self.attributes("-zoomed", True)  # Linux
            except Exception:
                pass

    def _al_cambiar_tamano(self, evento=None) -> None:
        if evento is not None and evento.widget is not self:
            return
        ancho = self.winfo_width() / self._escala_total()
        nivel = 0 if ancho >= 1480 else 1 if ancho >= 1200 else 2
        if hasattr(self, "lbl_detalle"):
            self.lbl_detalle.configure(wraplength=max(400, int(ancho) - (300 if nivel == 2 else 380)))
        if nivel == self._nivel_ancho or not hasattr(self, "_botones_tanda"):
            return
        self._nivel_ancho = nivel
        self.lbl_titulo.configure(font=_titulo_f(22 if nivel == 0 else 19))
        if nivel == 2:
            self.lbl_version.pack_forget()
        elif not self.lbl_version.winfo_manager():
            self.lbl_version.pack(side="left", pady=(6, 0), after=self.lbl_titulo)
        for b, texto, medio, ancho_b in self._adaptables:
            b.configure(text=texto if nivel == 0 else medio, width=ancho_b if nivel == 0 else 80,
                        font=(FUENTE, _t(13 if nivel < 2 else 12)))
        for b, texto, corto in self._botones_tanda:
            b.configure(text=texto if nivel < 2 else corto, width=100 if nivel < 2 else 76)

    def _estilo_tabla(self) -> None:
        st = ttk.Style(self)
        st.theme_use("clam")
        z = getattr(self, "zoom", 1.0)  # la tabla no es de customtkinter: el tamaño A−/A+ se aplica acá
        f = tkfont.Font(family=FUENTE, size=round(_t(10) * z))
        alto = int(f.metrics("linespace") * 2.3)
        st.configure("F.Treeview", font=(FUENTE, round(_t(10) * z)), rowheight=alto, background=BLANCO, foreground=TEXTO,
                     fieldbackground=BLANCO, borderwidth=0, relief="flat")
        st.layout("F.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])  # sin el borde del tema
        st.configure("F.Treeview.Heading", font=(FUENTE, round(_t(9) * z), "bold"), background=BLANCO,
                     foreground=GRIS, relief="flat", borderwidth=0, padding=(8, 9))
        st.map("F.Treeview", background=[("selected", SELECCION)], foreground=[("selected", TEXTO)])
        st.map("F.Treeview.Heading", background=[("active", GRIS_CLARO)])

    def _boton(self, padre, texto: str, cmd, *, primario: bool = False, ancho: int = 100, alto: int = 34,
               chico: bool = False, **kw) -> ctk.CTkButton:
        """Botón con el aspecto del estilo: primario (color de acento) o claro con borde fino."""
        base = dict(text=texto, width=_t(ancho), height=_t(alto), corner_radius=max(8, RADIO - 6),
                    font=(FUENTE, _t(11 if chico else 12), "bold" if primario else "normal"), command=cmd)
        if primario:
            base.update(fg_color=VERDE, hover_color=VERDE_OSC, text_color="#ffffff")
        else:
            base.update(fg_color=BLANCO, hover_color=GRIS_CLARO, text_color=TEXTO, border_width=1,
                        border_color=BORDE)
        base.update(kw)
        return ctk.CTkButton(padre, **base)

    def _armar(self) -> None:
        """Un solo estilo, simple (1.17): arriba solo el buscador y «Configuración»; a la izquierda escanear, las
        tandas y lo que vence esta semana; a la derecha, el resultado. Todo lo demás está en «Configuración»."""
        esc = self._escala_total()
        self._bajo = self.winfo_screenheight() / esc < 700     # pantalla baja: todo más compacto
        self._angosto = self.winfo_screenwidth() / esc < 1200  # pantalla angosta: columnas más finas
        self._adaptables: list[tuple] = []  # (botón, texto completo, texto medio, ancho): se acortan en pantallas chicas
        self._nivel_ancho = None

        # --- encabezado: nombre, empresas, buscador y Configuración ---
        cab = self._cab = ctk.CTkFrame(self, fg_color=FONDO, corner_radius=0, height=_t(70))
        cab.pack(fill="x", padx=22, pady=(14, 4))
        cab.pack_propagate(False)
        self.lbl_titulo = ctk.CTkLabel(cab, text=TITULO, text_color=TEXTO, font=_titulo_f(22))
        self.lbl_titulo.pack(side="left", padx=(0, 8))
        self.lbl_version = ctk.CTkLabel(cab, text=f"v{__version__}", text_color=GRIS, font=(FUENTE, _t(11)))
        self.lbl_version.pack(side="left", pady=(6, 0))

        # pestañas de empresa (Song / CALS): pastillas dentro de un riel
        self.pestanas: dict[str, ctk.CTkButton] = {}
        if len(self.empresas) > 1:
            riel = ctk.CTkFrame(cab, fg_color=GRIS_CLARO, corner_radius=RADIO - 2)
            riel.pack(side="left", padx=(16, 0))
            for i, e in enumerate(self.empresas.values()):
                riel.grid_columnconfigure(i, weight=1, uniform="empresa")
                b = ctk.CTkButton(riel, text=e.nombre, width=96, height=_t(36), corner_radius=RADIO - 5,
                                  fg_color="transparent", hover_color=BORDE, font=(FUENTE, _t(13), "bold"),
                                  command=lambda x=e: self._cambiar_empresa(x))
                b.grid(row=0, column=i, sticky="nsew", padx=3, pady=3)  # misma altura y ancho las dos
                self.pestanas[e.clave] = b
            self._pintar_pestanas()

        self.btn_config = self._boton(cab, "Configuración", self._configuracion, ancho=140, alto=42)
        self.btn_config.pack(side="right", padx=(10, 0))
        self.btn_actualizar = None
        # Tamaño de todo (A− achica, A+ agranda): se recuerda en esta PC
        tam = ctk.CTkFrame(cab, fg_color=GRIS_CLARO, corner_radius=RADIO - 2)
        tam.pack(side="right", padx=(10, 0))
        self.btn_achicar = ctk.CTkButton(tam, text="A−", width=46, height=_t(36), corner_radius=RADIO - 5,
                                         fg_color="transparent", hover_color=BORDE, text_color=TEXTO,
                                         font=(FUENTE, _t(12), "bold"), command=lambda: self._cambiar_tamano(-1))
        self.btn_achicar.pack(side="left", padx=(3, 0), pady=3)
        self.btn_agrandar = ctk.CTkButton(tam, text="A+", width=46, height=_t(36), corner_radius=RADIO - 5,
                                          fg_color="transparent", hover_color=BORDE, text_color=TEXTO,
                                          font=(FUENTE, _t(15), "bold"), command=lambda: self._cambiar_tamano(1))
        self.btn_agrandar.pack(side="left", padx=(0, 3), pady=3)
        i = TAMANOS.index(self.zoom)
        if i == 0:
            self.btn_achicar.configure(state="disabled", text_color=GRIS)
        if i == len(TAMANOS) - 1:
            self.btn_agrandar.configure(state="disabled", text_color=GRIS)

        # Buscador general: en todas las tandas, por factura, remito, parte, RECADV, OC, cliente…
        self.caja_global = ctk.CTkEntry(
            cab, height=_t(42), font=(FUENTE, _t(13)), corner_radius=RADIO - 2, border_width=1, border_color=BORDE,
            fg_color=BLANCO, text_color=TEXTO,
            placeholder_text="Buscar una factura: número, cliente, remito, orden de compra…")
        self.caja_global.bind("<Return>", lambda e: self._buscar_global())
        self.caja_global.bind("<KeyRelease>", self._tecla_global)
        self.caja_global.bind("<Escape>", lambda e: self._cerrar_busqueda())
        self.caja_global.pack(side="left", fill="x", expand=True, padx=(18, 4))
        self._poner_boton_actualizar()

        cuerpo = ctk.CTkFrame(self, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True, padx=22, pady=(6, 6))
        cuerpo.grid_columnconfigure(1, weight=1)
        cuerpo.grid_rowconfigure(0, weight=1)

        # --- columna izquierda: escanear, tandas y vencimientos ---
        izq = self.izq = ctk.CTkFrame(cuerpo, fg_color="transparent", width=270 if self._angosto else 330)
        izq.grid(row=0, column=0, sticky="nsw", padx=(0, 18))
        izq.grid_propagate(False)
        izq.pack_propagate(False)

        self.zona = ctk.CTkFrame(izq, fg_color=VERDE_CLARO, border_width=1, border_color=VERDE_BORDE,
                                 corner_radius=RADIO)
        self.zona.pack(fill="x", pady=(0, 4))
        cab_z = ctk.CTkFrame(self.zona, fg_color="transparent")
        cab_z.pack(fill="x", padx=(14, 8), pady=8)
        ctk.CTkLabel(cab_z, text="Escaneos nuevos", font=_titulo_f(15), text_color=TEXTO, anchor="w").pack(side="left")
        cuerpo_z = ctk.CTkFrame(self.zona, fg_color="transparent")
        self._boton_plegar(cab_z, "escanear", cuerpo_z, dict(fill="x", padx=4, pady=(0, 6)), fondo=VERDE_CLARO).pack(side="right")
        ctk.CTkLabel(cuerpo_z, text=("Arrastrá acá los PDF escaneados" if self.dnd else "Agregá los PDF escaneados"),
                     font=(FUENTE, _t(13), "bold"), text_color=TEXTO, wraplength=230).pack(pady=(0, 8), padx=10)
        fila = ctk.CTkFrame(cuerpo_z, fg_color="transparent")
        fila.pack(fill="x", padx=10)
        ctk.CTkLabel(fila, text="Tanda:", font=(FUENTE, _t(12)), text_color=GRIS).pack(side="left")
        ctk.CTkEntry(fila, textvariable=self.nombre_tanda, font=(FUENTE, _t(12)), height=_t(32),
                     corner_radius=max(8, RADIO - 6), border_width=1, border_color=BORDE, fg_color=BLANCO,
                     text_color=TEXTO).pack(side="left", fill="x", expand=True, padx=(6, 0))
        botones = ctk.CTkFrame(cuerpo_z, fg_color="transparent")
        botones.pack(fill="x", padx=10, pady=(8, 8))
        botones.grid_columnconfigure((0, 1), weight=1, uniform="zona")
        self._boton(botones, "Elegir archivos", self._elegir_archivos, primario=True, ancho=10, alto=40).grid(
            row=0, column=0, sticky="ew", padx=(0, 4))
        self._boton(botones, "Carpeta", self._elegir_carpeta_tanda, ancho=10, alto=40,
                    text_color=VERDE, border_color=VERDE_BORDE).grid(row=0, column=1, sticky="ew", padx=(4, 0))

        ctk.CTkLabel(izq, text="Tandas", font=_titulo_f(15), text_color=TEXTO, anchor="w").pack(
            fill="x", padx=2, pady=(14, 2))

        # lo de abajo de la columna se acomoda antes que la lista, para que nunca quede tapado
        abajo = ctk.CTkFrame(izq, fg_color="transparent")
        abajo.pack(side="bottom", fill="x", pady=(6, 0))
        # Vencen esta semana (cuenta corriente de Tango, solo lectura)
        self.caja_venc = ctk.CTkFrame(abajo, fg_color=BLANCO, corner_radius=RADIO - 4, border_width=1,
                                      border_color=BORDE)
        self.caja_venc.pack(fill="x", pady=(8, 0))
        cab_v = ctk.CTkFrame(self.caja_venc, fg_color="transparent")
        cab_v.pack(fill="x", padx=(14, 8), pady=8)
        ctk.CTkLabel(cab_v, text="Vencen esta semana", font=_titulo_f(15), text_color=TEXTO,
                     anchor="w").pack(side="left")
        cuerpo_v = ctk.CTkFrame(self.caja_venc, fg_color="transparent")
        cuerpo_v.grid_columnconfigure(0, weight=1)
        self._boton_plegar(cab_v, "vencen", cuerpo_v, dict(fill="x", padx=4, pady=(0, 10))).pack(side="right")
        self.lbl_venc = ctk.CTkLabel(cuerpo_v, text="", font=(FUENTE, _t(12)), justify="left", anchor="w",
                                     wraplength=170 if self._angosto else 210, text_color=GRIS)
        self.lbl_venc.grid(row=0, column=0, sticky="w", padx=10)
        self.btn_venc = self._boton(cuerpo_v, "Ver", self._vencimientos, ancho=70, alto=38)
        self.btn_venc.grid(row=0, column=1, padx=(4, 8))
        self._mostrar_tango()

        self.lista = ctk.CTkScrollableFrame(izq, fg_color="transparent")
        self.lista.pack(fill="both", expand=True)
        self.lista_vacia = ctk.CTkLabel(self.lista, text="Todavía no hay tandas.", text_color=GRIS,
                                        font=(FUENTE, _t(12)))

        # --- columna derecha: avance + resultado ---
        col = ctk.CTkFrame(cuerpo, fg_color="transparent")
        col.grid(row=0, column=1, sticky="nsew")
        self.der = ctk.CTkFrame(col, fg_color=BLANCO, corner_radius=RADIO + 2, border_width=1, border_color=BORDE)
        self.der.pack(fill="both", expand=True)
        self._armar_banner(col)
        self._armar_vacio()
        self._armar_resultado()
        self._armar_busqueda()
        self._mostrar_tanda(None)

        # --- barra de estado ---
        pie = ctk.CTkFrame(self, fg_color=FONDO, corner_radius=0, height=34)
        pie.pack(fill="x", side="bottom", before=cuerpo)
        pie.pack_propagate(False)
        self.lbl_estado = ctk.CTkLabel(pie, text="", font=(FUENTE, _t(12)), text_color=GRIS, anchor="w")
        self.lbl_estado.pack(side="left", padx=22, fill="x", expand=True)

    def _boton_plegar(self, padre, clave: str, cuerpo, como: dict | None, *, fondo: str | None = None,
                      al_cambiar=None) -> ctk.CTkButton:
        """Botón «Ocultar» / «Mostrar» de un panel. `cuerpo` se muestra con pack(**como) o se saca; se recuerda en
        esta PC (preferencias.json, «ocultos»)."""
        def pintar():
            oculto = clave in self.ocultos
            b.configure(text="Mostrar" if oculto else "Ocultar")
            if cuerpo is not None:
                if oculto:
                    cuerpo.pack_forget()
                elif not cuerpo.winfo_manager():
                    cuerpo.pack(**como)

        def cambiar():
            self.ocultos.symmetric_difference_update({clave})
            self._guardar_preferencias()
            if al_cambiar:
                al_cambiar()  # se rearma solo (y con eso este botón)
            else:
                pintar()
            self._estado(f"«{PLEGABLES[clave]}» " + ("oculto: tocá «Mostrar» para volver a verlo."
                                                     if clave in self.ocultos else "a la vista."))

        b = ctk.CTkButton(padre, text="", width=_t(78), height=_t(30), corner_radius=max(8, RADIO - 6),
                          fg_color=fondo or BLANCO, hover_color=GRIS_CLARO, text_color=GRIS, border_width=1,
                          border_color=BORDE, font=(FUENTE, _t(11)), command=cambiar)
        pintar()
        return b

    def _cambiar_tamano(self, paso: int) -> None:
        """A− / A+: achica o agranda todo y rearma la ventana sin cortar lo que se está procesando."""
        i = TAMANOS.index(self.zoom) + paso
        if not 0 <= i < len(TAMANOS):
            return
        self.zoom = TAMANOS[i]
        self._guardar_preferencias()
        self._rearmar()
        self._estado(f"Tamaño {round(self.zoom * 100)} %. Queda guardado en esta computadora.")

    def _rearmar(self) -> None:
        """Arma la ventana de nuevo (p. ej. con otro tamaño). Lo que se está procesando sigue, la tanda elegida
        y lo escrito en el buscador quedan; los cuadros abiertos quedan como estaban."""
        for e in self.empresas.values():  # las tarjetas de las tandas se arman de nuevo
            e.tarjetas.clear()
        self._orden_tarjetas = None
        consulta = self.caja_global.get()
        elegida = {e.clave: e.seleccion for e in self.empresas.values()}  # el armado deja todo sin elegir
        viejos = [w for w in self.winfo_children() if not isinstance(w, ctk.CTkToplevel)]
        for w in viejos:  # se esconden ya y se destruyen cuando venció la cuenta de sus cuadros de texto
            _apagar_relojes(w)
            w.pack_forget()
        self.after(600, lambda: [w.destroy() for w in viejos if w.winfo_exists()])
        ctk.set_widget_scaling(self.zoom)
        self._estilo_tabla()
        self._armar()
        for e in self.empresas.values():
            e.seleccion = elegida[e.clave]
        self._dibujar_tandas()
        sel, self.seleccion = self.seleccion, None
        self._mostrar_tanda(sel if sel in self.tandas else None)
        tw = self.emp_trabajo.tandas.get(self.trabajando) if self.trabajando and self.emp_trabajo else None
        if tw is not None and not tw.rapida:  # una corrección a mano no muestra «Leyendo ahora»
            self._mostrar_banner(True)
            if self._detener.is_set():
                self.btn_detener.configure(state="disabled", text="Deteniendo…")
        if consulta:
            self.caja_global.insert(0, consulta)
        self.after(50, self._al_cambiar_tamano)

    def _armar_banner(self, col) -> None:
        """Recuadro oscuro de «Leyendo ahora», arriba del resultado."""
        b = self.banner = ctk.CTkFrame(col, fg_color=BANNER, corner_radius=RADIO + 6, border_width=0)
        izq = ctk.CTkFrame(b, fg_color="transparent")
        der = ctk.CTkFrame(b, fg_color="transparent")
        self.lbl_banner_estado = ctk.CTkLabel(izq, text="●  Leyendo ahora", font=(FUENTE, _t(12)),
                                              text_color=BANNER_SUB, anchor="w")
        self.lbl_banner_titulo = ctk.CTkLabel(izq, text="", font=_titulo_f(26), text_color=BANNER_TEXTO, anchor="w")
        self.lbl_banner_sub = ctk.CTkLabel(izq, text="", font=(FUENTE, _t(13)), text_color=BANNER_SUB, anchor="w",
                                           justify="left")
        self.barra = ctk.CTkProgressBar(der, height=12, corner_radius=6, progress_color=BANNER_BARRA,
                                        fg_color=BANNER_PISTA)
        self.barra.set(0)
        botones = ctk.CTkFrame(der, fg_color="transparent")
        mas = self._boton(botones, "Agregar más escaneos", self._elegir_archivos, ancho=10, alto=40,
                          fg_color=BANNER_BOTON, text_color=BANNER_BOTON_TEXTO, hover_color=BANNER_SUB, border_width=0)
        self.btn_detener = self._boton(botones, "Detener", self._detener_proceso, ancho=96, alto=40,
                                       fg_color="transparent", text_color=BANNER_TEXTO, border_color=GRIS,
                                       hover_color=BANNER_PISTA)
        izq.pack(side="left", fill="x", expand=True, padx=(26, 18), pady=20)
        self.lbl_banner_estado.pack(fill="x")
        self.lbl_banner_titulo.pack(fill="x")
        self.lbl_banner_sub.pack(fill="x")
        der.pack(side="right", fill="x", expand=True, padx=(0, 26), pady=20)
        self.barra.pack(fill="x", pady=(0, 12))
        botones.pack(anchor="w")
        mas.pack(side="left", padx=(0, 8))
        self.btn_detener.pack(side="left")

    def _mostrar_banner(self, si: bool) -> None:
        if not si:
            self.banner.pack_forget()
            return
        if not self.banner.winfo_manager():
            self.banner.pack(side="top", fill="x", pady=(0, 14), before=self.der)
        self._pintar_banner()

    def _pintar_banner(self) -> None:
        if not self.trabajando:
            return
        e = self.emp_trabajo
        t = e.tandas.get(self.trabajando) if e else None
        h, tot = t.progreso if t else (0, 0)
        nombre = self.trabajando if not e or e is self.visible else f"{e.nombre} · {self.trabajando}"
        self.lbl_banner_titulo.configure(text=nombre)
        partes = [f"Hoja {h} de {tot}" if tot else "Preparando las hojas…"]
        n = len(t.filas) if t else 0
        if n:
            partes.append(f"{n} factura{'s' * (n != 1)} encontrada{'s' * (n != 1)}")
        transcurrido = time.time() - getattr(self, "_inicio_proceso", time.time())
        if tot and h >= 3 and transcurrido > 5 and h < tot:
            falta = transcurrido / h * (tot - h)
            partes.append(f"faltan unos {int(falta) + 1} s" if falta < 90 else f"faltan unos {int(falta / 60) + 1} min")
        self.lbl_banner_sub.configure(text=" · ".join(partes))
        self.barra.set(h / max(tot, 1))

    def _armar_vacio(self) -> None:
        self.vacio = ctk.CTkFrame(self.der, fg_color="transparent")
        circulo = ctk.CTkFrame(self.vacio, width=84, height=84, corner_radius=42, fg_color=VERDE_CLARO)
        circulo.pack(pady=(110, 16))
        circulo.pack_propagate(False)
        ctk.CTkLabel(circulo, text="PDF", font=(FUENTE, _t(16), "bold"), text_color=VERDE).place(
            relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(self.vacio, text="Elegí una tanda", font=_titulo_f(22), text_color=TEXTO).pack()
        ctk.CTkLabel(self.vacio, font=(FUENTE, _t(13)), text_color=GRIS, justify="center",
                     text="o arrastrá a esta ventana los PDF recién escaneados.\n"
                          "Se procesan solos y el resultado aparece acá.").pack(pady=8)

    def _armar_resultado(self) -> None:
        r = self.res = ctk.CTkFrame(self.der, fg_color="transparent")
        top = ctk.CTkFrame(r, fg_color="transparent")
        top.pack(fill="x", padx=22, pady=(18, 0))
        self.lbl_tanda = ctk.CTkLabel(top, text="", font=_titulo_f(24), text_color=TEXTO, anchor="w")
        self.lbl_tanda.pack(side="left")
        self.lbl_insignia = ctk.CTkLabel(top, text="", corner_radius=13, font=(FUENTE, _t(12), "bold"), height=26)
        self.lbl_insignia.pack(side="left", padx=12)
        self.btn_corregir = self._boton(top, "Corregir", self._corregir, primario=True, ancho=100)
        self._botones_tanda = []
        for texto, corto, cmd in (("Releer dudosas", "Dudosas", self._releer_dudosas),
                                  ("Rehacer", "Rehacer", self._rehacer),
                                  ("Procesar ahora", "Procesar", self._procesar_ahora),
                                  ("Abrir carpeta", "Carpeta", self._abrir_resultado),
                                  ("Excel", "Excel", self._abrir_indice)):
            b = self._boton(top, texto, cmd)
            b.pack(side="right", padx=3)
            self._botones_tanda.append((b, texto, corto))
        self.btn_corregir.pack(side="right", padx=3)
        self.lbl_sub = ctk.CTkLabel(r, text="", font=(FUENTE, _t(12)), text_color=GRIS, anchor="w", justify="left")
        self.lbl_sub.pack(fill="x", padx=22, pady=(2, 0))

        tarjetas = ctk.CTkFrame(r, fg_color="transparent")
        tarjetas.pack(fill="x", padx=16, pady=(12, 4))
        self.num = {}
        for i, (filtro, titulo, color, fondo) in enumerate((
                ("Todas", "Facturas", TEXTO, GRIS_CLARO),
                ("Con documentos", "Con docs" if self._angosto else "Con documentos", OK, OK_CLARO),
                ("Sin documentos", "Sin docs" if self._angosto else "Sin documentos", GRIS, GRIS_CLARO),
                ("Con problemas", "Para mirar", AMARILLO, AMARILLO_CLARO),
                ("Con diferencias", "Diferencias" if self._angosto else "Diferencias (¿NC?)", VIOLETA,
                 VIOLETA_CLARO))):
            tarjetas.grid_columnconfigure(i, weight=1)
            t = ctk.CTkFrame(tarjetas, fg_color=BLANCO, corner_radius=RADIO - 2, border_width=1, border_color=BORDE)
            t.grid(row=0, column=i, sticky="ew", padx=6)
            fila_t = ctk.CTkFrame(t, fg_color="transparent")
            fila_t.pack(fill="x", padx=12 if self._angosto else 14, pady=(8, 8) if self._bajo else (10, 0))
            punto = ctk.CTkFrame(fila_t, width=9, height=9, corner_radius=4, fg_color=color)
            punto.pack(side="left", padx=(0, 7))
            c = ctk.CTkLabel(fila_t, text=titulo, font=(FUENTE, _t(12)), text_color=GRIS, anchor="w")
            c.pack(side="left")
            if self._bajo:  # en una sola línea: «● Facturas 3»
                n = ctk.CTkLabel(fila_t, text="0", font=(FUENTE, _t(15), "bold"), text_color=TEXTO, anchor="e")
                n.pack(side="right")
            else:
                n = ctk.CTkLabel(t, text="0", font=_titulo_f(22), text_color=TEXTO, anchor="w")
                n.pack(fill="x", padx=14, pady=(0, 6))
            if filtro == "Todas":
                self.lbl_total = c
            for w in (t, fila_t, punto, n, c):
                w.bind("<Button-1>", lambda e, f=filtro: self._filtrar(f))
                w.configure(cursor="hand2")
            self.num[filtro] = (t, n, fondo, color)

        # «Para mirar»: solo lo que hay que resolver, con su botón
        self.para_mirar = ctk.CTkFrame(r, fg_color="transparent")

        self.tabs = ctk.CTkTabview(r, fg_color="transparent", segmented_button_selected_color=BLANCO,
                                   segmented_button_selected_hover_color=BLANCO, anchor="w",
                                   segmented_button_fg_color=GRIS_CLARO, segmented_button_unselected_color=GRIS_CLARO,
                                   segmented_button_unselected_hover_color=BORDE, text_color=TEXTO,
                                   corner_radius=RADIO - 4)
        self.tabs.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        tf = self.tabs.add("Facturas")
        tp = self.tabs.add("Problemas y avisos")
        # El registro técnico no se muestra (es para soporte): se ve desde «Configuración».
        tr = ctk.CTkFrame(r, fg_color="transparent")

        busq = ctk.CTkFrame(tf, fg_color="transparent")
        busq.pack(fill="x", pady=(0, 6))
        # Sin textvariable: así se ve el texto de ayuda del cuadro de búsqueda.
        self.caja_buscar = ctk.CTkEntry(busq, placeholder_text="Buscar en esta tanda: factura, cliente, documento…",
                                        height=_t(36), font=(FUENTE, _t(12)), corner_radius=RADIO - 6, border_width=1,
                                        border_color=BORDE, fg_color=BLANCO, text_color=TEXTO)
        self.caja_buscar.pack(side="left", fill="x", expand=True)
        self.caja_buscar.bind("<KeyRelease>", lambda e: (self.buscar.set(self.caja_buscar.get()),
                                                         self._llenar_tabla()))
        self.lbl_filtro = ctk.CTkLabel(busq, text="", font=(FUENTE, _t(12)), text_color=GRIS)
        self.lbl_filtro.pack(side="left", padx=10)

        # El detalle va abajo y se acomoda antes que la tabla, para que nunca quede tapado.
        self.lbl_detalle = ctk.CTkLabel(tf, text="Doble clic en una factura para abrir su PDF.", anchor="w",
                                        justify="left", font=(FUENTE, _t(12)), text_color=GRIS, wraplength=900)
        self.lbl_detalle.pack(side="bottom", fill="x", pady=(6, 0))

        marco = ctk.CTkFrame(tf, fg_color=BLANCO, border_width=1, border_color=BORDE, corner_radius=RADIO - 4)
        marco.pack(fill="both", expand=True)
        self.tabla = ttk.Treeview(marco, columns=[c for c, _, _ in COLUMNAS], show="headings", style="F.Treeview")
        for col, titulo, ancho in COLUMNAS:
            self.tabla.heading(col, text=titulo, command=lambda c=col: self._ordenar(c))
            self.tabla.column(col, width=round(ancho * self.zoom), minwidth=60, anchor="e" if col == "importe" else "w",
                              stretch=col == "motivo")
        self.tabla.tag_configure("Con problemas", background=AMARILLO_CLARO)
        self.tabla.tag_configure("Sin documentos", background=BLANCO)  # es lo normal para muchos clientes
        self.tabla.tag_configure("Con documentos", background=BLANCO)
        self.tabla.tag_configure("Nota sola", background=AZUL_CLARO)
        self.tabla.tag_configure("Con diferencias", background=VIOLETA_CLARO)
        self.tabla.tag_configure("Repetida", background=FONDO, foreground=GRIS)
        sy = ctk.CTkScrollbar(marco, command=self.tabla.yview)
        sx = ctk.CTkScrollbar(marco, orientation="horizontal", command=self.tabla.xview)
        self.tabla.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.tabla.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=(6, 0))
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        marco.grid_rowconfigure(0, weight=1)
        marco.grid_columnconfigure(0, weight=1)
        self.tabla.bind("<Double-1>", lambda e: self._abrir_pdf())
        self.tabla.bind("<Return>", lambda e: self._abrir_pdf())
        self.tabla.bind("<<TreeviewSelect>>", lambda e: self._detalle())

        self.txt_problemas = ctk.CTkTextbox(tp, font=("Consolas", _t(12)), wrap="word", fg_color=BLANCO,
                                            text_color=TEXTO)
        self.txt_problemas.pack(fill="both", expand=True)
        self.txt_registro = ctk.CTkTextbox(tr, font=("Consolas", _t(12)), wrap="word", fg_color=BLANCO,
                                           text_color=TEXTO)
        self.txt_registro.pack(fill="both", expand=True)

    def _pintar_para_mirar(self, t: Tanda | None) -> None:
        """Arriba de la lista, todo lo que hay que resolver, con un contador y, en cada caso, «Corregir» y
        «Ver PDF». Si son muchos, se ven unos pocos y el resto con la rueda del mouse."""
        for w in self.para_mirar.winfo_children():
            w.destroy()
        filas = [f for f in (t.filas if t and not t.vivo else []) if _clase(f) == "Con problemas"]
        if not filas:
            self.para_mirar.pack_forget()
            return
        if not self.para_mirar.winfo_manager():
            self.para_mirar.pack(fill="x", padx=22, pady=(10, 6), before=self.tabs)
        cab = ctk.CTkFrame(self.para_mirar, fg_color="transparent")
        cab.pack(fill="x")
        ctk.CTkLabel(cab, text="Para mirar", font=_titulo_f(17), text_color=TEXTO).pack(side="left")
        ctk.CTkLabel(cab, text=f"  {len(filas)}  ", font=(FUENTE, _t(13), "bold"), text_color="#ffffff",
                     fg_color=AMARILLO, corner_radius=12, height=_t(26)).pack(side="left", padx=10)
        ctk.CTkLabel(cab, text=("Un caso para revisar" if len(filas) == 1 else f"{len(filas)} casos para revisar"),
                     font=(FUENTE, _t(12)), text_color=GRIS).pack(side="left")
        self._boton_plegar(cab, "mirar", None, None, al_cambiar=lambda: self._pintar_para_mirar(t)).pack(side="right")
        if "mirar" in self.ocultos:  # oculto: queda solo el título con el contador, para no olvidarse
            return
        alto_caso = _t(74)
        visibles = 1 if self.winfo_height() / self._escala_total() < 820 else 2
        if len(filas) > visibles:  # todos adentro de una lista con su barra
            cajas = ctk.CTkScrollableFrame(self.para_mirar, fg_color="transparent", height=int(alto_caso * visibles))
            alto = int(alto_caso * visibles)
            cajas._parent_canvas.configure(height=int(alto * self._escala_total()))  # si no, queda en 200
            cajas._scrollbar.configure(height=alto)  # la barra también pide 200 de alto
        else:
            cajas = ctk.CTkFrame(self.para_mirar, fg_color="transparent")
        cajas.pack(fill="x", pady=(6, 0))
        ancho = max(260, int(self.der.winfo_width() / self._escala_total()) - 360) if self.der.winfo_width() > 1 else 420
        for i, f in enumerate(filas):
            otros = not f.get("numero")
            color, fondo = (ROJO, ROJO_CLARO) if otros else (AMARILLO, AMARILLO_CLARO)
            origen = (f.get("archivos_origen") or "").split("|")[0].strip()
            titulo = f"Fue a Otros · {origen}" if otros else f"{f.get('cliente') or 'Sin cliente'} · {f.get('numero')}"
            motivo = (f.get("motivo") or "").strip()
            if len(motivo) > 160:
                motivo = motivo[:157] + "…"
            caja = ctk.CTkFrame(cajas, fg_color=fondo, corner_radius=RADIO - 2, border_width=1, border_color=BORDE)
            caja.pack(fill="x", pady=(0 if i == 0 else 6, 0))
            textos = ctk.CTkFrame(caja, fg_color="transparent")
            textos.pack(side="left", fill="x", expand=True, padx=(16, 8), pady=8)
            ctk.CTkLabel(textos, text=titulo, anchor="w", font=(FUENTE, _t(13), "bold"), text_color=color).pack(fill="x")
            ctk.CTkLabel(textos, text=motivo, anchor="w", justify="left", wraplength=ancho,
                         font=(FUENTE, _t(12)), text_color=TEXTO).pack(fill="x")
            acciones = ctk.CTkFrame(caja, fg_color="transparent")
            acciones.pack(side="right", padx=(0, 12))
            if f.get("ruta_salida") and self.seleccion:
                ruta = self.salida / self.seleccion / f["ruta_salida"]
                self._boton(acciones, "Ver PDF", lambda r=ruta: _abrir(r), ancho=80, alto=36,
                            fg_color=BLANCO).pack(side="right")
            self._boton(acciones, "Corregir", lambda x=f: self._corregir(x), ancho=90, alto=36, fg_color=color,
                        hover_color=TEXTO, text_color="#ffffff", border_width=0).pack(side="right", padx=(0, 6))

    # ================= tandas: vigilancia y estado =================
    # ================= empresas (pestañas) =================
    @contextmanager
    def _en(self, emp: Empresa | None):
        """Trabajar un rato con otra empresa (self.tandas, self.salida… pasan a ser los suyos)."""
        anterior = self.emp
        self.emp = emp or anterior
        try:
            yield
        finally:
            self.emp = anterior

    def _se_ve(self) -> bool:
        """Lo que se está tocando es de la pestaña que está a la vista (si no, no se dibuja nada)."""
        return self.emp is self.visible

    def _pintar_pestanas(self) -> None:
        for clave, b in self.pestanas.items():
            e = self.empresas[clave]
            activa = e is self.visible
            ocupada = self.emp_trabajo is e and self.trabajando
            b.configure(text=e.nombre + ("  ⏳" if ocupada else ""), text_color=PILL_TEXTO if activa else GRIS,
                        fg_color=PILL if activa else "transparent", hover_color=PILL if activa else BORDE)

    def _cambiar_empresa(self, e: Empresa) -> None:
        if e is self.visible:
            return
        for w in self.tarjetas.values():  # las tarjetas de la pestaña que se deja
            w["marco"].destroy()
        self.tarjetas.clear()
        self._orden_tarjetas = None
        self.visible = self.emp = e
        for carpeta in (e.madre, e.salida):
            try:
                carpeta.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        self._pintar_pestanas()
        if self.vista_busqueda.winfo_ismapped() and self.caja_global.get():
            self.caja_global.delete(0, "end")
        self.vista_busqueda.pack_forget()
        self._mostrar_tango()
        self._revisar_tandas()
        self._mostrar_tanda(self.seleccion if self.seleccion in self.tandas else None)
        if self.emp_trabajo is not e or not self.trabajando:
            self.txt_registro.delete("1.0", "end")
        self._estado(f"Pestaña {e.nombre}: escaneos en {e.madre}  ·  resultados en {e.salida}")

    def _vigilar(self) -> None:
        for e in list(self.empresas.values()):
            with self._en(e):
                try:
                    if e is self.visible or e.madre.is_dir():
                        self._revisar_tango()
                        self._revisar_tandas()
                except Exception as ex:  # la vigilancia no debe cortarse nunca
                    if e is self.visible:
                        self._registro(f"Error al revisar la carpeta de escaneos: {ex}")
        self.after(INTERVALO_MS, self._vigilar)

    def _revisar_tandas(self) -> None:
        if not self.madre.is_dir():
            if self._se_ve():
                self._estado(f"⚠  No se encuentra la carpeta de escaneos: {self.madre}. Revisá «Carpetas».")
            return
        ahora = time.time()
        vistas = set()
        sueltos: dict[str, list[Path]] = {}
        for d in sorted(self.madre.iterdir(), key=lambda p: p.name.lower()):
            if not d.is_dir():
                if _es_pdf(d):  # lo que el escáner deja suelto: una tanda por día de escaneo
                    sueltos.setdefault(nombre_lote_dia(dia_de_escaneo(d)), []).append(d)
                continue
            if d.name.startswith("."):
                continue
            vistas.add(d.name)
            self._actualizar_tanda(d.name, d, [p for p in d.rglob("*") if _es_pdf(p)], d, ahora)
        for nombre, pdfs in sueltos.items():
            if nombre in vistas:  # una subcarpeta con el mismo nombre tiene prioridad
                continue
            vistas.add(nombre)
            self._actualizar_tanda(nombre, self.madre, pdfs, self.madre, ahora, archivos=True)
        for nombre in list(self.tandas):
            if nombre not in vistas and self.tandas[nombre].estado not in ("en_cola", "procesando"):
                del self.tandas[nombre]
        self._dibujar_tandas()
        self._arrancar()

    def _actualizar_tanda(self, nombre: str, ruta: Path, pdfs: list[Path], base: Path, ahora: float,
                          archivos: bool = False) -> None:
        datos = [(p, p.stat()) for p in pdfs]
        # La fecha de creación es cuando el archivo llegó a esta carpeta (una copia conserva la
        # fecha de modificación vieja), así que se usa la más nueva de las dos.
        firma = tuple(sorted((str(p.relative_to(base)), s.st_size,
                              int(max(s.st_mtime, getattr(s, "st_birthtime", s.st_ctime))))
                             for p, s in datos))
        t = self.tandas.get(nombre)
        if t is None:
            t = self.tandas[nombre] = Tanda(nombre, ruta)
        t.n_pdf, t.firma = len(pdfs), firma
        t.archivos = sorted(p.name for p in pdfs) if archivos else None
        t.ultimo_cambio = max((x[2] for x in firma), default=0)
        if t.estado in ("en_cola", "procesando") or ahora < t.no_antes:
            return
        destino = self.salida / nombre
        if not pdfs:
            t.estado = "vacia"
        elif t.intentada is not None:
            if t.intentada != firma:  # llegaron o cambiaron archivos desde la última vez
                t.intentada = None
                self._estado_nuevo(t, ahora)
        else:
            man = destino / MANIFIESTO
            if man.exists() and man.stat().st_mtime >= t.ultimo_cambio and self._version_ok(man):
                self._marcar_lista(t)
            else:
                self._estado_nuevo(t, ahora)

    def _version_ok(self, man: Path) -> bool:
        """La tanda se armó con la forma de carpetas y el catálogo actuales (si no, se rehace sola:
        por ejemplo, después de sumar un documento de un cliente con el asistente)."""
        cache = self.__dict__.setdefault("_versiones", {})
        mtime = man.stat().st_mtime
        if cache.get(man, (None,))[0] != mtime:
            cache[man] = (mtime, _leer_json(man))
        datos = cache[man][1]
        return (datos.get("version_salida") == VERSION_SALIDA
                and catalogo_vigente(datos, firmas_catalogo(self.cfg.catalogo))
                and not hay_que_rehacer(datos, self.salida, man.parent.name))

    def _estado_nuevo(self, t: Tanda, ahora: float) -> None:
        if ahora - t.ultimo_cambio < ESPERA:
            t.estado = "esperando"
        else:
            t.estado = "pendiente"
            if self.auto.get():
                self._encolar(t.nombre)

    def _marcar_lista(self, t: Tanda) -> None:
        t.filas = _leer_indice(self.salida / t.nombre)
        t.estado = "problemas" if any(_clase(f) == "Con problemas" for f in t.filas) else "lista"

    def _encolar(self, nombre: str, forzar: bool | str = False, rapida: bool = False) -> None:
        """`forzar`: True rehace la tanda; "dudosas" la rehace releyendo a fondo las hojas dudosas.
        `rapida`: para aplicar una corrección a mano. Pasa primera en la cola (aunque la tanda se esté
        procesando: va de nuevo apenas termine) y no muestra «Leyendo ahora» ni vacía la tabla."""
        t = self.tandas.get(nombre)
        if t is None:
            return
        if rapida:
            t.rapida = True
            self.cola_tandas[:] = [x for x in self.cola_tandas if x[0] != nombre]
            self.cola_tandas.insert(0, (nombre, False))
            if t.estado != "procesando":
                t.estado = "en_cola"
            return
        if t.estado == "procesando" or any(n == nombre for n, _ in self.cola_tandas):
            return
        self.cola_tandas.append((nombre, forzar))
        t.estado = "en_cola"

    def _arrancar(self) -> None:
        if self.trabajando:
            return
        # Primero lo de la pestaña que se ve; después lo de la otra.
        e = next((x for x in [self.visible, *self.empresas.values()] if x.cola_tandas), None)
        if e is None:
            return
        with self._en(e):
            self._arrancar_en(e)

    def _arrancar_en(self, e: Empresa) -> None:
        nombre, forzar = self.cola_tandas.pop(0)
        t = self.tandas.get(nombre)
        if t is None:
            return self._arrancar()
        self.trabajando, self.emp_trabajo = nombre, e
        self._pintar_pestanas()
        t.estado, t.progreso, t.intentada, t.mensaje = "procesando", (0, 0), t.firma, ""
        otras = [Otra(o.clave, o.nombre, o.cfg.cuit_emisor, o.cfg.puntos_de_venta, o.madre)
                 for o in self.empresas.values() if o is not e]  # hojas de la otra empresa: a su carpeta
        if t.rapida:  # corrección a mano: lo leído está en la caché; la tabla queda a la vista mientras tanto
            t.vivo = None
            self._detener.clear()
            self._dibujar_tandas()
            self._actualizar_cabecera()
            self._estado(f"Aplicando la corrección en «{nombre}»…")
            threading.Thread(target=self._trabajo, args=(nombre, t.ruta, forzar, t.archivos, e.salida, e.cfg, otras,
                                                         False), daemon=True).start()
            return
        try:
            directorio = Directorio(self.salida)
        except Exception:  # sin nombres aprendidos se ve el CUIT; no frena nada
            directorio = None
        t.vivo, t.filas = Vista(self.cfg.clientes, directorio), []
        self._vivo_cambio = False
        self._dibujar_tandas()
        self._actualizar_cabecera()
        if self._se_ve():
            self.txt_registro.delete("1.0", "end")
        self._detener.clear()
        self._inicio_proceso = time.time()
        self.btn_detener.configure(state="normal", text="Detener")
        self._mostrar_banner(True)
        self._estado(f"⏳  Procesando «{nombre}»…")
        if self._se_ve() and self.seleccion in (None, nombre) and not self.vista_busqueda.winfo_ismapped():
            self._mostrar_tanda(nombre)  # así se ven aparecer las facturas a medida que se leen
        threading.Thread(target=self._trabajo, args=(nombre, t.ruta, forzar, t.archivos, e.salida, e.cfg, otras),
                         daemon=True).start()

    def _trabajo(self, nombre: str, ruta: Path, forzar: bool | str, archivos: list[str] | None,
                 salida: Path, cfg, otras: list | None = None, en_vivo: bool = True) -> None:
        m = self.mensajes
        aviso = lambda txt: m.put(("log", txt))  # noqa: E731
        try:
            with Candado(salida):  # ni la tarea nocturna ni otra PC procesan al mismo tiempo
                extra = {}
                if archivos is not None:  # tanda del día: los PDF sueltos de ese día
                    nombres = set(archivos)
                    extra = {"nombre": nombre, "entradas": [e for e in listar(ruta, recursivo=False, aviso=aviso)
                                                            if e.rel in nombres]}
                res, _ = procesar_lote(ruta, salida, cfg, forzar=bool(forzar), aviso=aviso,
                                       releer_dudosas=forzar == "dudosas",
                                       progreso=lambda h, tot: m.put(("progreso", (nombre, h, tot))),
                                       detener=self._detener.is_set,
                                       al_leer=(lambda p: m.put(("hoja", (nombre, p)))) if en_vivo else None,
                                       otras_empresas=otras,
                                       **extra)
                if res:
                    try:  # el resumen mensual queda siempre al día (nunca frena el procesamiento)
                        resumen.escribir(salida)
                    except Exception as e:
                        aviso(f"No se pudo actualizar el resumen mensual: {e}")
            m.put(("fin", (nombre, "ok" if res else "nada", "")))
        except Detenido:
            aviso("Procesamiento detenido. Lo ya leído quedó guardado: al seguir no se vuelve a leer.")
            m.put(("fin", (nombre, "detenida", "")))
        except YaEnProceso as e:
            m.put(("fin", (nombre, "ocupado", str(e))))
        except Exception as e:  # una tanda con problemas no frena a las demás
            m.put(("log", traceback.format_exc()))
            m.put(("fin", (nombre, "error", str(e))))

    def _revisar_mensajes(self) -> None:
        try:
            while True:
                tipo, dato = self.mensajes.get_nowait()
                if tipo == "version":
                    self._version_nueva = dato
                    self._poner_boton_actualizar()
                    self.after(500, self._ofrecer_actualizacion)
                    continue
                if tipo == "copiado":
                    e, *resto = dato
                    with self._en(e):
                        self._copiado(*resto)
                    continue
                with self._en(self.emp_trabajo):  # lo demás viene de la tanda que se está procesando
                    self._mensaje_proceso(tipo, dato)
        except queue.Empty:
            pass
        if getattr(self, "_vivo_cambio", False) and time.time() - getattr(self, "_vivo_dibujo", 0) > 0.6:
            self._vivo_cambio, self._vivo_dibujo = False, time.time()  # a lo sumo ~2 veces por segundo
            with self._en(self.emp_trabajo):
                t = self.tandas.get(self.trabajando or "")
                if t and t.vivo:
                    t.filas = t.vivo.filas()
                    self._pintar_banner()
                    if self._se_ve() and self.seleccion == t.nombre and not self.vista_busqueda.winfo_ismapped():
                        self._refrescar_vivo(t)
        self.after(150, self._revisar_mensajes)

    def _mensaje_proceso(self, tipo: str, dato) -> None:
        if tipo == "log":
            self._registro(dato)
        elif tipo == "progreso":
            nombre, h, tot = dato
            t = self.tandas.get(nombre)
            if t:
                t.progreso = (h, tot)
                self._dibujar_tarjeta(t)
            self._pintar_banner()
            self._estado(f"Procesando «{nombre}»: página {h} de {tot}")
        elif tipo == "hoja":
            nombre, p = dato
            t = self.tandas.get(nombre)
            if t and t.vivo and t.estado == "procesando" and t.vivo.agregar(p):
                self._vivo_cambio = True
        elif tipo == "fin":
            self._fin(*dato)
            if not self.trabajando and not self.cola_pendiente():
                self.after(1500, self._ofrecer_actualizacion)  # avisó mientras procesaba: pregunta al terminar

    def _refrescar_vivo(self, t: Tanda) -> None:
        """Actualiza los números y la tabla sin perder lo elegido ni lo escrito en el buscador."""
        cuenta = {f: 0 for f in FILTROS}
        for f in t.filas:
            cuenta["Todas"] += 1
            cuenta[_clase(f)] = cuenta.get(_clase(f), 0) + 1
        for filtro, (_, lbl, _, _) in self.num.items():
            lbl.configure(text=str(cuenta.get(filtro, 0)))
        elegida = self._fila_elegida()
        y = self.tabla.yview()[0]
        self._llenar_tabla()
        if elegida:
            for i, f in enumerate(self.filas_vista):
                if f.get("numero") == elegida.get("numero"):
                    self.tabla.selection_set(str(i))
                    break
        self.tabla.yview_moveto(y)

    def _fin(self, nombre: str, resultado: str, error: str) -> None:
        clave = (self.emp.clave, nombre)
        if resultado == "ocupado":  # se reintenta sola: los avisos quedan esperando el próximo intento
            esperan = list(self._al_terminar.get(clave, []))
        else:
            esperan = self._al_terminar.pop(clave, [])
            if nombre in self.tandas:
                self.tandas[nombre].rapida = False
        try:
            self._fin_tanda(nombre, resultado, error)
        finally:
            for avisar in esperan:  # p. ej. la ventana «Corregir», que muestra el resultado
                try:
                    avisar(resultado, error)
                except Exception:
                    traceback.print_exc()

    def _fin_tanda(self, nombre: str, resultado: str, error: str) -> None:
        self.trabajando, self.emp_trabajo = None, None
        self._pintar_pestanas()
        if nombre in self.tandas:
            t0 = self.tandas[nombre]
            if t0.vivo and resultado == "detenida":
                t0.filas = t0.vivo.filas()  # lo leído hasta ahí sigue a la vista
            elif resultado != "ok":
                t0.filas = []
            t0.vivo = None
        self._mostrar_banner(False)
        t = self.tandas.get(nombre)
        if t:
            if resultado == "ocupado":  # se reintenta sola en la próxima revisión de la carpeta
                t.estado, t.mensaje, t.intentada = "ocupado", error, None
                t.no_antes = time.time() + 60
                self._estado(f"⏳  «{nombre}» espera: {error}")
                self._dibujar_tarjeta(t)
                return self._arrancar()
            if resultado == "detenida":  # no se rehace sola hasta que cambien sus archivos (intentada = firma)
                t.estado = "detenida"
                t.mensaje = ("Se detuvo a pedido. Las páginas ya leídas quedaron guardadas: tocá «Procesar ahora» "
                             "para seguir desde ahí.")
                self._estado(f"⏹  «{nombre}» detenida. Para seguir, tocá «Procesar ahora».")
            elif resultado == "error":
                t.estado, t.mensaje = "error", error
                self._estado(f"❌  Error al procesar «{nombre}»: {error}")
            elif (self.salida / nombre / MANIFIESTO).exists():
                self._marcar_lista(t)
                prob = sum(1 for f in t.filas if _clase(f) == "Con problemas")
                self._estado(f"✅  «{nombre}» lista: {_cantidades(t.filas)}"
                             + (f", {prob} para revisar." if prob else ", sin problemas."))
            else:
                t.estado = "sin_nuevos"
                t.mensaje = "Todos sus archivos ya se habían procesado en otra tanda."
                self._estado(f"ℹ  «{nombre}»: {t.mensaje}")
            self._dibujar_tarjeta(t)
            if resultado not in ("nada", "detenida"):
                self.bell()
        if not self.vista_busqueda.winfo_ismapped() and self.seleccion in (nombre, None):
            self._mostrar_tanda(nombre)
        self._mostrar_tango()  # «Vencen esta semana»: puede haber facturas recién escaneadas
        self._arrancar()

    # ================= tarjetas de tandas =================
    def _dibujar_tandas(self) -> None:
        if not self._se_ve():  # es de la pestaña que no está a la vista
            return
        for nombre in list(self.tarjetas):
            if nombre not in self.tandas:
                self.tarjetas.pop(nombre)["marco"].destroy()
        orden = sorted(self.tandas.values(), key=lambda t: t.ultimo_cambio, reverse=True)
        for t in orden:
            if t.nombre not in self.tarjetas:
                self._crear_tarjeta(t)
            self._dibujar_tarjeta(t)
        nombres = [t.nombre for t in orden]
        if nombres != getattr(self, "_orden_tarjetas", None):  # reordenar solo si cambió (evita parpadeo)
            self._orden_tarjetas = nombres
            for n in nombres:  # más recientes arriba
                self.tarjetas[n]["marco"].pack_forget()
            for n in nombres:
                self.tarjetas[n]["marco"].pack(fill="x", pady=5, padx=(0, 4))
        if orden:
            self.lista_vacia.pack_forget()
        else:
            self.lista_vacia.pack(pady=20)
        if self.seleccion and self.seleccion not in self.tandas:
            self._mostrar_tanda(None)

    def _crear_tarjeta(self, t: Tanda) -> None:
        marco = ctk.CTkFrame(self.lista, fg_color=BLANCO, corner_radius=RADIO - 2, border_width=1, border_color=BORDE)
        arriba = ctk.CTkFrame(marco, fg_color="transparent")
        arriba.pack(fill="x", padx=16, pady=(12, 0))
        nombre = ctk.CTkLabel(arriba, text=t.nombre, font=(FUENTE, _t(13), "bold"), text_color=TEXTO, anchor="w")
        nombre.pack(side="left")
        fila = ctk.CTkFrame(marco, fg_color="transparent")
        fila.pack(fill="x", padx=16, pady=(0, 12))
        insignia = ctk.CTkLabel(arriba, text="", corner_radius=11, font=(FUENTE, _t(11), "bold"), height=22)
        insignia.pack(side="right")
        info = ctk.CTkLabel(fila, text="", font=(FUENTE, _t(11)), text_color=GRIS, anchor="w")
        info.pack(side="left")
        barra = ctk.CTkProgressBar(marco, height=5, corner_radius=3, progress_color=AZUL, fg_color=BORDE)
        for w in (marco, arriba, nombre, fila, info, insignia):
            w.bind("<Button-1>", lambda e, n=t.nombre: self._mostrar_tanda(n))
            w.configure(cursor="hand2")
        self.tarjetas[t.nombre] = {"marco": marco, "info": info, "insignia": insignia, "barra": barra}

    def _dibujar_tarjeta(self, t: Tanda) -> None:
        if not self._se_ve():  # es de la pestaña que no está a la vista
            return
        w = self.tarjetas.get(t.nombre)
        if not w:
            return
        texto, color, fondo = ESTADOS[t.estado]
        if t.rapida and t.estado in ("procesando", "en_cola"):
            texto = "Aplicando corrección…" if t.estado == "procesando" else "Corrección en espera"
        elif t.estado == "procesando" and t.progreso[1]:
            texto = f"Procesando {100 * t.progreso[0] // t.progreso[1]}%"
        elif t.estado == "problemas":
            n = sum(1 for f in t.filas if _clase(f) == "Con problemas")
            texto = f"{n} para revisar"
        w["insignia"].configure(text=f"  {texto}  ", text_color=color, fg_color=fondo)
        cuando = datetime.fromtimestamp(t.ultimo_cambio).strftime("%d/%m %H:%M") if t.ultimo_cambio else ""
        facturas = f" · {_cantidades(t.filas)}" if t.estado in ("lista", "problemas") else ""
        w["info"].configure(text=f"{t.n_pdf} PDF{facturas} · {cuando}")
        elegida = t.nombre == self.seleccion
        w["marco"].configure(border_color=TEXTO if elegida else BORDE, border_width=2 if elegida else 1,
                             fg_color=BLANCO)
        if t.estado == "procesando":
            w["barra"].set(t.progreso[0] / max(t.progreso[1], 1))
            if not w["barra"].winfo_ismapped():
                w["barra"].pack(fill="x", padx=12, pady=(0, 8))
        elif w["barra"].winfo_ismapped():
            w["barra"].pack_forget()

    # ================= resultado de una tanda =================
    def _mostrar_tanda(self, nombre: str | None) -> None:
        if not self._se_ve():  # es de la pestaña que no está a la vista
            return
        anterior, self.seleccion = self.seleccion, nombre
        for n in {anterior, nombre} - {None}:
            if n in self.tandas:
                self._dibujar_tarjeta(self.tandas[n])
        t = self.tandas.get(nombre) if nombre else None
        self.vista_busqueda.pack_forget()
        if t is None:
            self.seleccion = None
            self.res.pack_forget()
            self.vacio.pack(fill="both", expand=True)
            self._pintar_para_mirar(None)
            return
        self.vacio.pack_forget()
        self.res.pack(fill="both", expand=True)
        if t.estado in ("lista", "problemas"):
            t.filas = _leer_indice(self.salida / t.nombre)
        self._actualizar_cabecera()
        cuenta = {f: 0 for f in FILTROS}
        for f in t.filas:
            cuenta["Todas"] += 1
            cuenta[_clase(f)] = cuenta.get(_clase(f), 0) + 1
            cuenta["Con diferencias"] += bool(f.get("diferencias"))
        self.lbl_total.configure(text="Comprobantes" if any(_es_nota(f) for f in t.filas) else "Facturas")
        for filtro, (_, lbl, _, _) in self.num.items():
            lbl.configure(text=str(cuenta[filtro]))
        if anterior != nombre:
            self.buscar.set("")
            if self.caja_buscar.get():  # borrar un cuadro ya vacío esconde el texto de ayuda
                self.caja_buscar.delete(0, "end")
            self.filtro.set("Todas")
            self.lbl_detalle.configure(text="Doble clic en una factura para abrir su PDF.", text_color=GRIS)
        self._filtrar(self.filtro.get())
        destino = self.salida / t.nombre
        # El botón siempre se ve y se puede tocar (gris apagado no se distinguía); en rojo si hay algo para
        # revisar. Si la tanda todavía no se puede corregir, _corregir explica por qué y qué tocar.
        self.btn_corregir.configure(state="normal")
        self._pintar_para_mirar(t)
        # El LEEME se guarda dentro de Otros (junto a lo que hay que revisar).
        leeme = next((r for r in (destino / "Otros" / LEEME, destino / LEEME) if r.exists()), destino / LEEME)
        self._poner(self.txt_problemas, leeme.read_text(encoding="utf-8-sig", errors="replace")
                    if leeme.exists() else ("Sin problemas ni avisos. 👍" if t.filas else ""))
        log = destino / "log.txt"
        if self.trabajando != nombre or self.emp_trabajo is not self.emp:
            self._poner(self.txt_registro, log.read_text(encoding="utf-8-sig", errors="replace")
                        if log.exists() else "")

    def _actualizar_cabecera(self) -> None:
        if not self._se_ve():  # es de la pestaña que no está a la vista
            return
        t = self.tandas.get(self.seleccion) if self.seleccion else None
        if t is None:
            return
        texto, color, fondo = ESTADOS[t.estado]
        if t.rapida and t.estado in ("procesando", "en_cola"):
            texto = "Aplicando corrección…" if t.estado == "procesando" else "Corrección en espera"
        self.lbl_tanda.configure(text=t.nombre)
        self.lbl_insignia.configure(text=f"  {texto}  ", text_color=color, fg_color=fondo)
        sub = f"{t.n_pdf} PDF escaneados  ·  {t.ruta}"
        if t.estado == "pendiente" and not self.auto.get():
            sub = "Sin procesar: tocá «Procesar ahora».  ·  " + sub
        elif t.estado in ("esperando", "en_cola"):
            sub = "Se va a procesar sola en unos segundos.  ·  " + sub
        elif t.mensaje:
            sub = t.mensaje
        self.lbl_sub.configure(text=sub)

    def _filtrar(self, filtro: str) -> None:
        self.filtro.set(filtro)
        for f, (marco, _, fondo, color) in self.num.items():
            marco.configure(border_color=color if f == filtro else BORDE, border_width=2 if f == filtro else 1,
                            fg_color=fondo if f == filtro else BLANCO)  # la elegida, pintada
        self._llenar_tabla()

    def _llenar_tabla(self) -> None:
        if not self._se_ve():  # es de la pestaña que no está a la vista
            return
        t = self.tandas.get(self.seleccion) if self.seleccion else None
        self.tabla.delete(*self.tabla.get_children())
        if t is None:
            return
        filtro, texto = self.filtro.get(), self.buscar.get().strip().lower()
        col, inv = self.orden

        def clave(f):  # la columna elegida y, para desempatar, día y cliente
            principal = _importe_num(f.get(col, "")) if col == "importe" else f.get(col, "").lower()
            return principal, f.get("fecha", ""), f.get("cliente", "").lower(), f.get("numero", "")
        self.filas_vista = [f for f in sorted(t.filas, key=clave, reverse=inv)
                            if (filtro == "Todas" or _clase(f) == filtro
                                or (filtro == "Con diferencias" and f.get("diferencias")))
                            and (not texto or texto in " ".join(f.values()).lower())]
        facturas_tango = self._facturas_tango()
        for i, f in enumerate(self.filas_vista):
            valores = [f.get(c, "") for c, _, _ in COLUMNAS]
            if vencimientos.vence_esta_semana(facturas_tango.get(f.get("numero", ""))):
                valores[COL_TANGO] = "VENCE ESTA SEMANA · " + valores[COL_TANGO]
            self.tabla.insert("", "end", iid=str(i), values=valores,
                              tags=("Repetida" if "Facturas repetidas" in f.get("motivo", "")
                                    and _clase(f) != "Con problemas"
                                    else "Con diferencias" if f.get("diferencias") and _clase(f) != "Con problemas"
                                    else _clase(f),))
        self.lbl_filtro.configure(text=f"{len(self.filas_vista)} de {len(t.filas)}" if t.filas else "")
        if t.filas and t.estado != "procesando" and self.lbl_detalle.cget("text").startswith(("Procesando…",
                                                                                              "Aplicando la")):
            self.lbl_detalle.configure(text="Doble clic en una factura para abrir su PDF.", text_color=GRIS)
        elif t.estado == "procesando" and t.rapida:
            self.lbl_detalle.configure(text="Aplicando la corrección… (es un momento)", text_color=GRIS)
        elif t.estado == "procesando" and t.filas:
            self.lbl_detalle.configure(text="Procesando… las facturas van apareciendo a medida que se leen; "
                                            "los PDF se arman al terminar.", text_color=GRIS)
        if not t.filas:
            self.lbl_detalle.configure(text={"procesando": "Procesando… las facturas van apareciendo acá a medida "
                                                           "que se leen.",
                                             "error": f"Error: {t.mensaje}"}.get(t.estado, ""))

    def _ordenar(self, col: str) -> None:
        actual, inv = self.orden
        self.orden = (col, not inv if col == actual else False)
        self._llenar_tabla()

    def _fila_elegida(self) -> dict | None:
        sel = self.tabla.selection()
        return self.filas_vista[int(sel[0])] if sel else None

    def _detalle(self) -> None:
        f = self._fila_elegida()
        if not f:
            return
        partes = [_titulo(f), f.get("cliente", ""), f.get("sucursal", ""),
                  f"$ {f['importe']}" if f.get("importe") else ""]
        texto = "  ·  ".join(p for p in partes if p)
        texto += f"\nDocumentos: {f.get('documentos_asociados') or 'ninguno'}"
        extra = [f"Orden de compra: {f['orden_compra']}" if f.get("orden_compra") else "",
                 f"Remitos: {f['remitos']}" if f.get("remitos") else ""]
        if any(extra):
            texto += "\n" + "  ·  ".join(x for x in extra if x)
        if f.get("tango"):
            vence = vencimientos.vence_esta_semana(self._facturas_tango().get(f.get("numero", "")))
            texto += f"\nTango: {'VENCE ESTA SEMANA · ' if vence else ''}{f['tango']}"
        if f.get("diferencias"):
            texto += f"\nDiferencias para revisar: {f['diferencias']}"
        if f.get("motivo"):
            texto += f"\n{'⚠ Problema' if _clase(f) == 'Con problemas' else 'Observación'}: {f['motivo']}"
        if _clase(f) == "Con problemas":
            texto += "\nPara indicar a qué factura va cada documento, tocá «✏ Corregir…» arriba."
        self.lbl_detalle.configure(text=texto, text_color=ROJO if _clase(f) == "Con problemas" else TEXTO)

    def _abrir_pdf(self) -> None:
        f = self._fila_elegida()
        if f and f.get("en_vivo"):
            self.lbl_detalle.configure(text="Esta factura ya se leyó, pero su PDF se arma cuando termina la tanda.",
                                       text_color=AMARILLO)
            return
        if f and f.get("ruta_salida") and self.seleccion:
            _abrir(self.salida / self.seleccion / f["ruta_salida"])

    def _abrir_resultado(self) -> None:
        if self.seleccion:
            _abrir(self.salida / self.seleccion)

    def _abrir_indice(self) -> None:
        if self.seleccion:
            _abrir(self.salida / self.seleccion / "indice.csv")

    def _procesar_ahora(self) -> None:
        if self.seleccion:
            self._encolar(self.seleccion)
            self._dibujar_tandas()
            self._actualizar_cabecera()
            self._arrancar()

    def _rehacer(self) -> None:
        if self.seleccion and messagebox.askyesno(
                TITULO, f"¿Rehacer los PDF de «{self.seleccion}»?\nLos escaneos originales no se tocan."):
            t = self.tandas[self.seleccion]
            if t.estado != "procesando":
                t.estado = "pendiente"
            self._encolar(self.seleccion, forzar=True)
            self._dibujar_tandas()
            self._arrancar()

    def _releer_dudosas(self) -> None:
        """Rehace la tanda volviendo a leer, más despacio y una sola vez, solo las hojas que no quedaron
        seguras (sin QR, sin identificar, con el número dudoso o en Otros). Lo demás no se vuelve a leer."""
        if self.seleccion and messagebox.askyesno(
                TITULO, f"¿Volver a leer con más cuidado las hojas dudosas de «{self.seleccion}»?\n\n"
                "Se leen solo las hojas que no quedaron seguras (sin QR, sin identificar, con el número "
                "dudoso o en Otros), más despacio. Las demás no se vuelven a leer.\n"
                "Cada hoja se relee una sola vez. Los escaneos originales no se tocan."):
            t = self.tandas[self.seleccion]
            if t.estado != "procesando":
                t.estado = "pendiente"
            self._encolar(self.seleccion, forzar="dudosas")
            self._dibujar_tandas()
            self._arrancar()

    def _resumen_mensual(self) -> None:
        """Rearma el Excel del resumen por mes y cliente y lo abre."""
        try:
            ruta = resumen.escribir(self.salida)
        except Exception as e:
            messagebox.showerror(TITULO, f"No se pudo armar el resumen mensual:\n{e}")
            return
        if ruta is None:
            messagebox.showinfo(TITULO, "Todavía no hay tandas procesadas.")
            return
        self._estado(f"📊  Resumen mensual por cliente: {ruta}")
        _abrir(ruta)

    # ================= reclamos =================
    def _reclamos(self) -> None:
        """Armar un reclamo: se carga el Excel de facturas impagas (el del gerente) y se arma una carpeta con
        las facturas que ya están escaneadas, un PDF con todas juntas y el detalle de las que faltan.
        Los PDF se copian: las tandas y los escaneos originales no se tocan."""
        if getattr(self, "_v_reclamos", None) is not None and self._v_reclamos.winfo_exists():
            self._v_reclamos.lift()
            return
        v = self._v_reclamos = ctk.CTkToplevel(self, fg_color=FONDO)
        v.title("Armar un reclamo")
        v.geometry("1150x680")
        v.transient(self)
        v.after(150, lambda: (v.lift(), v.focus_force()))
        if icono().exists():
            v.after(300, lambda: v.iconbitmap(str(icono())))
        estado = {"resultados": [], "excel": None}

        caja = ctk.CTkFrame(v, fg_color=BLANCO, corner_radius=12)
        caja.pack(fill="x", padx=14, pady=(14, 8))
        ctk.CTkLabel(caja, text="1. Cargá el Excel con las facturas impagas", font=(FUENTE, 14, "bold"),
                     anchor="w").pack(fill="x", padx=14, pady=(12, 0))
        ctk.CTkLabel(caja, text=("Sirve cualquier Excel que tenga los números de factura (como en Tango "
                                 "«A0001200048386», «0012-00048386» o solo «48386»). También se puede arrastrar "
                                 "acá." if self.dnd else "Sirve cualquier Excel que tenga los números de factura "
                                 "(como en Tango «A0001200048386», «0012-00048386» o solo «48386»)."),
                     font=(FUENTE, 12), text_color=GRIS, anchor="w", justify="left", wraplength=900).pack(
            fill="x", padx=14)
        fila = ctk.CTkFrame(caja, fg_color="transparent")
        fila.pack(fill="x", padx=14, pady=(8, 12))
        lbl_excel = ctk.CTkLabel(fila, text="Todavía no se cargó ningún Excel.", font=(FUENTE, 12), anchor="w")
        ctk.CTkButton(fila, text="Elegir Excel…", fg_color=VERDE, hover_color=VERDE_OSC, height=34,
                      font=(FUENTE, 12, "bold"), command=lambda: elegir()).pack(side="left")
        lbl_excel.pack(side="left", padx=12, fill="x", expand=True)

        lbl_res = ctk.CTkLabel(v, text="", font=(FUENTE, 14, "bold"), anchor="w")
        lbl_res.pack(fill="x", padx=18)
        marco = ctk.CTkFrame(v, fg_color=BLANCO, border_width=1, border_color=BORDE, corner_radius=8)
        cols = (("n", "N°", 40), ("factura", "Factura", 130), ("fecha", "Fecha", 90), ("cliente", "Cliente", 230),
                ("importe", "Importe", 110), ("estado", "Estado", 170), ("detalle", "Observaciones", 300))
        tabla = ttk.Treeview(marco, columns=[c for c, _, _ in cols], show="headings", style="F.Treeview")
        for c, t, w in cols:
            tabla.heading(c, text=t)
            tabla.column(c, width=w, minwidth=40, anchor="e" if c in ("importe", "n") else "w",
                         stretch=c == "detalle")
        tabla.tag_configure("falta", background=ROJO_CLARO)
        tabla.tag_configure("varias", background=ROJO_CLARO)
        tabla.tag_configure("con problemas", background=AMARILLO_CLARO)
        sy = ctk.CTkScrollbar(marco, command=tabla.yview)
        tabla.configure(yscrollcommand=sy.set)
        tabla.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=4)
        sy.grid(row=0, column=1, sticky="ns")
        marco.grid_rowconfigure(0, weight=1)
        marco.grid_columnconfigure(0, weight=1)

        pie = ctk.CTkFrame(v, fg_color=BLANCO, corner_radius=12)
        pie.pack(fill="x", side="bottom", padx=14, pady=(8, 14))
        ctk.CTkLabel(pie, text="2. Nombre del reclamo:", font=(FUENTE, 13, "bold")).pack(side="left", padx=(14, 6),
                                                                                      pady=12)
        nombre = ctk.CTkEntry(pie, width=280, font=(FUENTE, 12), placeholder_text="ej.: Cencosud diciembre")
        nombre.pack(side="left")
        b_armar = ctk.CTkButton(pie, text="📁  Armar la carpeta del reclamo", fg_color=VERDE, hover_color=VERDE_OSC,
                                height=36, font=(FUENTE, 13, "bold"), state="disabled", command=lambda: armar())
        b_armar.pack(side="right", padx=14)
        ctk.CTkButton(pie, text="📂  Reclamos anteriores", fg_color=BLANCO, text_color=VERDE, border_width=1,
                      border_color=VERDE, hover_color=VERDE_CLARO, height=36,
                      command=lambda: abrir_anteriores()).pack(side="right")
        marco.pack(fill="both", expand=True, padx=14, pady=(4, 0))
        tabla.bind("<Double-1>", lambda e: abrir_fila())

        def cargar(ruta: Path) -> None:
            try:
                pedidos = reclamos.leer_excel(ruta)
            except Exception as e:
                messagebox.showerror(TITULO, f"No se pudo leer «{ruta.name}»:\n{e}", parent=v)
                return
            if not pedidos:
                messagebox.showwarning(TITULO, f"En «{ruta.name}» no se encontró ningún número de factura.\n"
                                               "Fijate que tenga una columna con los números (por ejemplo "
                                               "«N_COMP», «Factura» o «Nro»).", parent=v)
                return
            res = reclamos.buscar(self.salida, pedidos, (self.cfg.puntos_de_venta or [12])[0])
            estado["resultados"], estado["excel"] = res, ruta
            lbl_excel.configure(text=f"📄  {ruta.name}  ({len(pedidos)} facturas)")
            if not nombre.get().strip():
                nombre.insert(0, ruta.stem)
            tabla.delete(*tabla.get_children())
            for i, r in enumerate(res, start=1):
                f = r.fila or {}
                imp = f.get("importe") or tango.importe_texto(r.pedido.importe).replace("$ ", "")
                tabla.insert("", "end", iid=str(i - 1), tags=(r.estado,), values=(
                    i, r.numero, tango.fecha_corta(f.get("fecha") or r.pedido.fecha),
                    f.get("cliente") or r.pedido.cliente, f"$ {imp}" if imp else "", reclamos.ESTADOS[r.estado],
                    r.detalle or f.get("documentos_asociados", "")))
            faltan = sum(not r.encontrada for r in res)
            lbl_res.configure(text=("✅  " if not faltan else "⚠️  ") + reclamos.resumen_texto(res)
                              + ("  Las que faltan quedan marcadas en rojo." if faltan else ""),
                              text_color=VERDE_OSC if not faltan else AMARILLO)
            b_armar.configure(state="normal" if any(r.encontrada for r in res) else "disabled")

        def elegir() -> None:
            ruta = filedialog.askopenfilename(parent=v, title="Excel con las facturas impagas",
                                              filetypes=[("Excel", "*.xlsx *.xlsm *.csv"), ("Todos", "*.*")])
            if ruta:
                cargar(Path(ruta))

        def abrir_fila() -> None:
            sel = tabla.selection()
            if sel and estado["resultados"][int(sel[0])].pdf:
                _abrir(estado["resultados"][int(sel[0])].pdf)

        def abrir_anteriores() -> None:
            carpeta = self.salida / reclamos.CARPETA
            carpeta.mkdir(parents=True, exist_ok=True)
            _abrir(carpeta)

        def armar() -> None:
            res = estado["resultados"]
            faltan = [r for r in res if not r.encontrada]
            if faltan and not messagebox.askyesno(
                    TITULO, f"Faltan escanear {len(faltan)} de {len(res)} facturas. ¿Armar la carpeta igual con las "
                            "que están? En el detalle quedan anotadas las que faltan.", parent=v):
                return
            try:
                v.configure(cursor="watch")
                v.update_idletasks()
                destino = reclamos.armar(self.salida, res, nombre.get().strip() or estado["excel"].stem)
            except Exception as e:
                messagebox.showerror(TITULO, f"No se pudo armar la carpeta del reclamo:\n{e}", parent=v)
                return
            finally:
                v.configure(cursor="")
            self._estado(f"📨  Reclamo armado: {destino}")
            _abrir(destino)

        def soltar(evento) -> None:
            rutas = [Path(p) for p in v.tk.splitlist(evento.data)]
            excel = [p for p in rutas if p.suffix.lower() in (".xlsx", ".xlsm", ".csv", ".xls")]
            if excel:
                cargar(excel[0])
            return "break"

        if self.dnd:
            try:
                v.drop_target_register(DND_FILES)
                v.dnd_bind("<<Drop>>", soltar)
            except Exception:
                pass

    # ================= corrección a mano =================
    def _corregir(self, fila: dict | None = None) -> None:
        """Ventana para corregir a mano lo que el programa leyó o juntó mal: el número de una factura o nota,
        con qué factura va un documento, qué factura corrige una nota, mandar algo a Otros o deshacer una
        corrección. Valida todo antes de guardar y muestra un resumen. Se guarda en .correcciones.json y se aplica
        enseguida sin cerrar la ventana (pasa primera en la cola y solo se reescriben los PDF que cambian); al
        terminar dice qué quedó y ofrece «Deshacer». Los escaneos originales no se tocan."""
        if not self.seleccion:
            return
        nombre = self.seleccion
        destino = self.salida / nombre
        if not (destino / correcciones.PARA_CORREGIR).exists():
            estado = getattr(self.tandas.get(nombre), "estado", "")
            if estado == "error":
                texto = ("Esta tanda terminó con un error, así que todavía no hay nada para corregir.\n\n"
                         "Tocá «Rehacer» y, cuando termine, «Corregir…» otra vez.")
            elif estado in ("procesando", "en_cola"):
                texto = "Esta tanda se está procesando. Cuando termine, tocá «Corregir…» otra vez."
            else:
                texto = "Esta tanda todavía no se procesó. Tocá «Procesar ahora» y después «Corregir…»."
            messagebox.showinfo(TITULO, texto)
            return
        items = _leer_json(destino / correcciones.PARA_CORREGIR).get("items", [])
        if not items:
            messagebox.showinfo(TITULO, "Esta tanda no tiene nada para corregir. Si recién se actualizó el "
                                        "programa, tocá «Rehacer» y probá de nuevo.")
            return
        if any("que" not in it for it in items):
            messagebox.showinfo(TITULO, "Esta tanda se procesó con una versión anterior del programa. Tocá "
                                        "«Rehacer» (tarda unos segundos) y después «Corregir…» otra vez.")
            return
        emp, salida = self.emp, self.salida  # la ventana sigue siendo de esta empresa aunque se cambie de pestaña
        pvs = self.cfg.puntos_de_venta
        fila = fila or self._fila_elegida()
        numero_fila = fila.get("numero") if fila else None
        previas: dict = {}
        conocidas: dict = {}
        de_la_fila: list = []

        def cargar() -> None:
            """Lee lo que hay para corregir (después de aplicar una corrección, cambia)."""
            nonlocal items, previas, conocidas, de_la_fila
            nuevos = _leer_json(destino / correcciones.PARA_CORREGIR).get("items", [])
            if nuevos and all("que" in it for it in nuevos):
                items = nuevos
            for i, it in enumerate(items):
                it["_id"] = i
            previas = correcciones.leer(salida)
            with self._en(emp):
                conocidas = {f.get("numero", ""): t for t, f in self._todas_las_facturas()
                             if f.get("numero") and not f["numero"].startswith(("NC", "ND", "SIN NUMERO"))}
            de_la_fila = [it for it in items if numero_fila and it.get("factura_de") == numero_fila]
        cargar()

        SIN_CAMBIOS = "(sin cambios)"
        A_OTROS = "Mandar a Otros (no va con ninguna factura)"
        DESHACER = "↩ Deshacer mi corrección"
        MODOS = ("Para revisar", "Factura elegida", "Todo")
        MAXIMO = 40
        elecciones: dict[int, str] = {}
        dibujados: list[tuple[dict, ctk.CTkComboBox]] = []

        def hecha(it) -> dict | None:
            return next((previas[k] for k in it["claves"] if k in previas), None)

        v = ctk.CTkToplevel(self, fg_color=FONDO)
        v.title(f"Corregir - {nombre}")
        v.geometry("1040x720")
        v.transient(self)
        v.after(150, lambda: (v.lift(), v.focus_force(), v.grab_set()))
        ctk.CTkLabel(v, font=(FUENTE, 13), justify="left", anchor="w", wraplength=940, text=(
            "1. Buscá lo que querés corregir (o elegí «Para revisar»).   2. Tocá «Ver» para mirar el papel.   "
            "3. Elegí o escribí el número correcto (alcanza con los últimos números, por ejemplo 50101).\n"
            "Lo que quede en «(sin cambios)» no se toca. Antes de guardar se muestra un resumen; la corrección se "
            "aplica enseguida y se puede deshacer. Los escaneos originales nunca se modifican.")).pack(
            fill="x", padx=18, pady=(14, 6))
        barra = ctk.CTkFrame(v, fg_color="transparent")
        barra.pack(fill="x", padx=18, pady=(0, 6))
        modo = ctk.StringVar(value=("Factura elegida" if de_la_fila else "Para revisar"
                                    if any(it["problema"] or it.get("a_mano") or it.get("en_otros") for it in items)
                                    else "Todo"))
        ctk.CTkSegmentedButton(barra, values=list(MODOS), variable=modo, fg_color=GRIS_CLARO,
                               selected_color=BLANCO, selected_hover_color=BLANCO, unselected_color=GRIS_CLARO,
                               unselected_hover_color=BORDE, text_color=TEXTO,
                               command=lambda _: (caja.delete(0, "end"), dibujar())).pack(side="left")
        caja = ctk.CTkEntry(barra, width=330, placeholder_text="Buscar: número de factura, NC, remito u OC")
        caja.pack(side="left", padx=10)
        lbl_cuantos = ctk.CTkLabel(barra, text="", font=(FUENTE, 12), text_color=GRIS)
        lbl_cuantos.pack(side="left")
        lista = ctk.CTkScrollableFrame(v, fg_color="transparent")
        lista.pack(fill="both", expand=True, padx=12)

        # Franja de aviso: «Aplicando…», «Listo, ya quedó corregido» (con Ver la factura y Deshacer) o el error.
        franja = ctk.CTkFrame(v, fg_color="transparent", corner_radius=12)
        lbl_franja = ctk.CTkLabel(franja, text="", font=(FUENTE, _t(15)), justify="left", anchor="w",
                                  text_color=TEXTO, wraplength=620)
        lbl_franja.pack(side="left", fill="x", expand=True, padx=16, pady=12)
        acciones_f = ctk.CTkFrame(franja, fg_color="transparent")
        acciones_f.pack(side="right", padx=12, pady=10)

        def avisar(tipo: str, texto: str, botones=()) -> None:
            color, fondo = {"trabajando": (AZUL, AZUL_CLARO), "espera": (AMARILLO, AMARILLO_CLARO),
                            "ok": (OK, OK_CLARO), "error": (ROJO, ROJO_CLARO)}[tipo]
            franja.configure(fg_color=fondo, border_width=2, border_color=color)
            lbl_franja.configure(text=texto)
            for w in acciones_f.winfo_children():
                w.destroy()
            for texto_b, cmd, primario in botones:
                self._boton(acciones_f, texto_b, cmd, primario=primario, ancho=150, alto=_t(42)).pack(
                    side="left", padx=4)
            if not franja.winfo_manager():
                franja.pack(fill="x", padx=18, pady=(0, 8), before=lista._parent_frame)

        def visibles() -> list[dict]:
            q = re.sub(r"\D", "", caja.get()).lstrip("0")
            if q:
                return [it for it in items if any(n.lstrip("0").endswith(q) or (len(q) >= 5 and q in n)
                                                  for n in it.get("buscar", "").split())]
            if modo.get() == "Factura elegida":
                return de_la_fila
            if modo.get() == "Todo":
                return items
            return [it for it in items if it["problema"] or it.get("a_mano") or it.get("en_otros")]

        def cosechar() -> None:
            for it, combo in dibujados:
                elecciones[it["_id"]] = combo.get().strip()

        def dibujar(*_) -> None:
            cosechar()
            dibujados.clear()
            for w in lista.winfo_children():
                w.destroy()
            vis = visibles()
            if not vis:
                texto = ("No hay nada con ese número en esta tanda." if caja.get().strip() else
                         "Elegí una factura en la lista de la tanda antes de tocar «Corregir…»."
                         if modo.get() == "Factura elegida" else "No hay nada para revisar en esta tanda. "
                         "Si algo quedó mal igual, buscalo por número o elegí «Todo».")
                ctk.CTkLabel(lista, text=texto, font=(FUENTE, 13), text_color=GRIS).pack(pady=30)
            for it in vis[:MAXIMO]:
                tarjeta(it)
            lbl_cuantos.configure(text=(f"{len(vis)} para mirar" if len(vis) <= MAXIMO else
                                        f"se muestran {MAXIMO} de {len(vis)}: buscá por número"))
            lista._parent_canvas.yview_moveto(0)

        def tarjeta(it: dict) -> None:
            caja_t = ctk.CTkFrame(lista, fg_color=BLANCO, corner_radius=10,
                                  border_width=2 if it["problema"] else 0, border_color=ROJO_CLARO)
            caja_t.pack(fill="x", pady=5, padx=4)
            caja_t.grid_columnconfigure(0, weight=1, minsize=490)
            es_numero = it["tipo"] == "numero"
            icono = {"factura": "🧾 ", "nota": "📝 "}.get(it["que"], "📄 ")
            ctk.CTkLabel(caja_t, text=icono + it["descripcion"], font=(FUENTE, 14, "bold"), anchor="w",
                         justify="left", wraplength=470).grid(row=0, column=0, sticky="w", padx=12, pady=(8, 0))
            if it.get("en_otros"):
                estado = "Ahora está en Otros (no va con ninguna factura)."
            elif es_numero:
                estado = (f"Número leído: {it['actual']}" if it["actual"] else "No se pudo leer el número.")
                if it.get("qr"):
                    estado += "  (salió del código QR: casi seguro está bien)"
            elif it["que"] == "nota":
                estado = (f"Corrige la factura {it['actual']}" if it["actual"]
                          else "No se sabe qué factura corrige.")
            else:
                estado = (f"Ahora está con la factura {it['actual']}" if it["actual"]
                          else "Ahora no está con ninguna factura.")
            if it.get("leido") and not es_numero:
                estado += f"   ·   en el papel se leyó «{it['leido']}»"
            if it.get("hoja"):
                estado += f"\nHoja escaneada: {it['hoja']}"
            ctk.CTkLabel(caja_t, text=estado, font=(FUENTE, 12), anchor="w", justify="left",
                         wraplength=470).grid(row=1, column=0, sticky="w", padx=12)
            fila_t = 2
            if it["problema"]:
                ctk.CTkLabel(caja_t, text="⚠ " + it["problema"], font=(FUENTE, 12), text_color=ROJO, anchor="w",
                             justify="left", wraplength=470).grid(row=fila_t, column=0, sticky="w", padx=12)
                fila_t += 1
            h = hecha(it)
            if h:
                ya = ("mandado a Otros" if h.get("otro") else
                      f"número {h['numero']}" if es_numero and h.get("numero") else
                      f"factura {h['factura']}" if h.get("factura") else "")
                if ya:
                    ctk.CTkLabel(caja_t, text=f"✔ Ya corregido a mano: {ya} ({h.get('cuando', '')})",
                                 font=(FUENTE, 11), text_color=VERDE, anchor="w").grid(
                        row=fila_t, column=0, sticky="w", padx=12)
            pregunta = ("Número correcto:" if es_numero else
                        "Corrige la factura:" if it["que"] == "nota" else "Va con la factura:")
            ctk.CTkLabel(caja_t, text=pregunta, font=(FUENTE, 12), anchor="w").grid(
                row=0, column=1, sticky="w", padx=6, pady=(8, 0))
            opciones = [SIN_CAMBIOS]
            if not es_numero:
                opciones += [n for n in dict.fromkeys([it.get("sugerida") or "", *it.get("sugeridas", [])])
                             if n and n != it["actual"]]
            if not it.get("en_otros"):
                opciones.append(A_OTROS)
            if h:
                opciones.append(DESHACER)
            combo = ctk.CTkComboBox(caja_t, values=opciones, width=300, fg_color=BLANCO, border_color=BORDE,
                                    button_color=GRIS_CLARO, button_hover_color=BORDE, text_color=TEXTO,
                                    dropdown_fg_color=BLANCO, dropdown_text_color=TEXTO,
                                    dropdown_hover_color=GRIS_CLARO)
            combo.set(elecciones.get(it["_id"]) or SIN_CAMBIOS)
            combo.grid(row=1, column=1, padx=6, sticky="w")
            ctk.CTkLabel(caja_t, text="(elegí de la lista o escribí el número)", font=(FUENTE, 10),
                         text_color=GRIS).grid(row=2, column=1, sticky="w", padx=8)
            ctk.CTkButton(caja_t, text="Ver", width=60, fg_color=BLANCO, text_color=TEXTO, border_width=1,
                          border_color=BORDE, hover_color=GRIS_CLARO,
                          command=lambda r=it.get("pdf"): _abrir(destino / r) if r else messagebox.showinfo(
                              TITULO, "Esta hoja no tiene PDF propio todavía.", parent=v)).grid(
                row=1, column=2, padx=(4, 12), pady=(0, 10))
            dibujados.append((it, combo))

        def entender(it: dict, valor: str):
            """(cambio, quitar, texto para el resumen, aviso, error) de lo que eligió o escribió la persona."""
            d = it["descripcion"]
            if valor == A_OTROS:
                return {"otro": True}, (), f"{d}: va a Otros (no va con ninguna factura).", "", ""
            if valor == DESHACER:
                quitar = ("otro", "numero") if it["tipo"] == "numero" else ("otro", "factura")
                return {}, quitar, f"{d}: se deshace la corrección (vuelve a lo que leyó el programa).", "", ""
            if it["tipo"] == "numero":
                r = correcciones.resolver(valor, {}, pvs)
                if r.error:
                    return None, (), "", "", r.error
                n = r.numero
                if n == it["actual"]:
                    return None, (), "", "", ""
                aviso = ""
                if n in conocidas:
                    aviso = (f"Ya hay una factura {n} (tanda «{conocidas[n]}»). Si es la misma, se junta como "
                             "una factura escaneada dos veces; si no, revisá el número.")
                if it.get("qr"):
                    aviso = (aviso + " " if aviso else "") + (
                        f"El número {it['actual']} salió del código QR: cambialo solo si en el papel dice otro.")
                return {"numero": n}, (), f"{d}: el número correcto es {n}.", aviso, ""
            r = correcciones.resolver(valor, conocidas, pvs)
            if r.error:
                return None, (), "", "", r.error
            if r.numero == it["actual"] and not it.get("en_otros"):
                return None, (), "", "", ""
            aviso = r.aviso
            if (not aviso and it["que"] == "documento" and conocidas.get(r.numero)
                    and conocidas[r.numero] != nombre):
                aviso = (f"La factura {r.numero} está en otra tanda («{conocidas[r.numero]}»): el documento se "
                         "agrega al final del PDF de esa factura.")
            que = "corrige la factura" if it["que"] == "nota" else "va con la factura"
            return {"factura": r.numero}, (), f"{d}: {que} {r.numero}.", aviso, ""

        def guardar():
            cosechar()
            cambios, textos, avisos, errores = [], [], [], []
            for it in items:
                valor = (elecciones.get(it["_id"]) or "").strip()
                if valor in ("", SIN_CAMBIOS):
                    continue
                cambio, quitar, texto, aviso, error = entender(it, valor)
                if error:
                    errores.append(f"• {it['descripcion']}: {error}")
                elif cambio is not None:
                    cambios.append((it, cambio, quitar))
                    textos.append("• " + texto)
                    if aviso:
                        avisos.append(f"• {it['descripcion']}: {aviso}")
            if errores:
                messagebox.showwarning(TITULO, "No se guardó nada. Corregí esto primero:\n\n" + "\n".join(errores),
                                       parent=v)
                return
            if not cambios:
                messagebox.showinfo(TITULO, "No cambiaste nada (todo quedó en «sin cambios» o con el mismo número).",
                                    parent=v)
                return
            resumen = "Se van a hacer estos cambios:\n\n" + "\n".join(textos)
            if avisos:
                resumen += "\n\nPrestá atención:\n" + "\n".join(avisos)
            resumen += "\n\n¿Guardar?"
            if not messagebox.askyesno(TITULO, resumen, parent=v):
                return
            nuevas: dict[str, dict] = {}
            for it, cambio, quitar in cambios:
                for k in it["claves"]:
                    nuevas[k] = correcciones.combinar(nuevas.get(k, previas.get(k)), cambio, quitar)
            antes = {k: previas.get(k) for k in nuevas}  # para «Deshacer»
            correcciones.guardar(salida, nuevas)
            with self._en(emp):
                self._registro(f"Corrección a mano en «{nombre}»: " + "; ".join(t.lstrip("• ") for t in textos))
            objetivo = next((c.get("factura") or c.get("numero") for _, c, _ in cambios
                             if c.get("factura") or c.get("numero")), None)
            aplicar(textos, antes, objetivo)

        def pdf_de(numero: str | None) -> Path | None:
            if not numero:
                return None
            f = next((f for f in _leer_indice(destino) if f.get("numero") == numero and f.get("ruta_salida")), None)
            return destino / f["ruta_salida"] if f else None

        def aplicar(textos: list[str], antes: dict | None, objetivo: str | None, deshecho: bool = False) -> None:
            """Aplica lo guardado sin rehacer la tanda entera y, al terminar, muestra qué quedó."""
            if nombre not in emp.tandas:
                avisar("error", "La corrección quedó guardada, pero la tanda ya no está en la carpeta de escaneos, "
                                "así que no se pudo aplicar.")
                return
            b_guardar.configure(state="disabled")
            if self.trabajando and not (self.trabajando == nombre and self.emp_trabajo is emp):
                avisar("espera", f"Guardado. Se aplica apenas termine de leer «{self.trabajando}».\n"
                                 "Podés cerrar esta ventana: se aplica igual.")
            else:
                avisar("trabajando", "Guardado. Aplicando la corrección… (es un momento)")

            def listo(resultado: str, error: str) -> None:
                if not v.winfo_exists():
                    return
                if resultado == "ocupado":
                    avisar("espera", "Guardado. Otra computadora (o la tarea de la noche) está procesando: la "
                                     "corrección se aplica sola apenas termine. Podés cerrar esta ventana.")
                    return
                b_guardar.configure(state="normal")
                if resultado not in ("ok", "nada"):
                    avisar("error", f"La corrección quedó guardada, pero no se pudo aplicar: {error}\n"
                                    "Cerrá esta ventana y tocá «Rehacer» en la tanda.")
                    return
                dibujados.clear()
                elecciones.clear()
                cargar()
                caja.delete(0, "end")
                dibujar()
                botones = []
                pdf = pdf_de(objetivo)
                if pdf and pdf.exists():
                    botones.append(("Ver la factura", lambda: _abrir(pdf), False))
                if antes is not None:
                    botones.append(("Deshacer", lambda: deshacer(antes), True))
                titulo = ("Se deshizo. Todo quedó como estaba antes." if deshecho
                          else "Listo, ya quedó corregido:\n" + "\n".join(textos))
                avisar("ok", titulo, botones)

            with self._en(emp):
                self._al_terminar.setdefault((emp.clave, nombre), []).append(listo)
                self._encolar(nombre, rapida=True)
                self._dibujar_tandas()
                self._actualizar_cabecera()
            self._arrancar()

        def deshacer(antes: dict) -> None:
            """Vuelve las correcciones a como estaban antes del último «Guardar»."""
            correcciones.guardar(salida, {k: ({c: x for c, x in viejo.items() if c != "cuando"} if viejo else {})
                                          for k, viejo in antes.items()})
            with self._en(emp):
                self._registro(f"Corrección a mano en «{nombre}»: se deshizo la última.")
            aplicar([], None, None, deshecho=True)

        ultimo = [None]

        def vigilar() -> None:  # tipeado, pegado con el mouse o borrado: la lista sigue a lo escrito
            if not v.winfo_exists():
                return
            if caja.get() != ultimo[0]:
                ultimo[0] = caja.get()
                dibujar()
            v.after(300, vigilar)

        pie = ctk.CTkFrame(v, fg_color="transparent")
        pie.pack(fill="x", padx=18, pady=12)
        b_guardar = self._boton(pie, "Guardar corrección", guardar, primario=True, ancho=200, alto=_t(44))
        b_guardar.pack(side="right")
        self._boton(pie, "Cerrar", v.destroy, ancho=120, alto=_t(44)).pack(side="right", padx=8)
        vigilar()

    # ================= buscador general =================
    def _armar_busqueda(self) -> None:
        v = self.vista_busqueda = ctk.CTkFrame(self.der, fg_color="transparent")
        top = ctk.CTkFrame(v, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 4))
        self.lbl_busqueda = ctk.CTkLabel(top, text="", font=(FUENTE, 18, "bold"), anchor="w")
        self.lbl_busqueda.pack(side="left")
        ctk.CTkButton(top, text="✕  Cerrar búsqueda", width=140, height=30, fg_color=BLANCO, text_color=TEXTO,
                      border_width=1, border_color=BORDE, hover_color=GRIS_CLARO,
                      command=self._cerrar_busqueda).pack(side="right")
        self.lbl_busqueda_sub = ctk.CTkLabel(v, text="", font=(FUENTE, 12), text_color=GRIS, anchor="w")
        self.lbl_busqueda_sub.pack(fill="x", padx=18)
        self.resultados = ctk.CTkScrollableFrame(v, fg_color="transparent")
        self.resultados.pack(fill="both", expand=True, padx=10, pady=(6, 10))

    def _tecla_global(self, evento) -> None:
        if evento.keysym in ("Return", "Escape"):
            return
        if self._busqueda_pendiente:  # busca al dejar de escribir, sin tener que apretar Enter
            self.after_cancel(self._busqueda_pendiente)
        self._busqueda_pendiente = self.after(450, self._buscar_global)

    def _todas_las_facturas(self) -> list[tuple[str, dict]]:
        """(tanda, fila del índice) de todas las tandas de la carpeta de resultados."""
        out = []
        if not self.salida.is_dir():
            return out
        for d in sorted(self.salida.iterdir(), key=lambda p: p.name.lower()):
            indice = d / "indice.csv"
            if not indice.is_file():
                continue
            mtime = indice.stat().st_mtime
            if self._indices.get(d.name, (None,))[0] != mtime:
                self._indices[d.name] = (mtime, _leer_indice(d))
            out += [(d.name, f) for f in self._indices[d.name][1]]
        return out

    _coincide = staticmethod(coincide)

    def _buscar_global(self) -> None:
        self._busqueda_pendiente = None
        consulta = self.caja_global.get().strip()
        if not consulta:
            self._cerrar_busqueda()
            return
        encontradas = []
        # Un número también puede ser el código de cliente (como en Tango: Cencosud = 100200).
        cod_q = codigos.normal(consulta) if re.fullmatch(r"\s*\d{2,10}\s*", consulta) else ""
        d = Directorio(self.salida) if cod_q else None
        for tanda, f in self._todas_las_facturas():
            como = "código de cliente" if cod_q and codigos.normal(codigos.codigo_de_fila(f, d)) == cod_q else self._coincide(f, consulta)
            if como:
                encontradas.append((tanda, f, como))
        del_cliente = [f for _, f, como in encontradas if como == "código de cliente"]
        encontradas.sort(key=lambda x: (x[2] not in ("factura", "código de cliente"),
                                        x[2] == "código de cliente" and -int(re.sub(r"\D", "", x[1].get("fecha", "")) or 0),
                                        x[1].get("fecha", ""), x[1].get("cliente", "").lower()))
        self.vacio.pack_forget()
        self.res.pack_forget()
        self.vista_busqueda.pack(fill="both", expand=True)
        self.lbl_busqueda.configure(text=f"🔎  «{consulta}»")
        maximo = 40
        palabra = "comprobante" if any(_es_nota(f) for _, f, _ in encontradas) else "factura"
        sub = (f"{len(encontradas)} {palabra}s encontrad{'o' if palabra == 'comprobante' else 'a'}s"
               if len(encontradas) != 1 else f"1 {palabra} encontrad{'o' if palabra == 'comprobante' else 'a'}")
        if len(encontradas) > maximo:
            sub += f" (se muestran las primeras {maximo}: escribí algo más preciso)"
        if not encontradas:
            sub = ("No se encontró nada. Probá con el número sin ceros adelante (por ejemplo 45570), "
                   "el número del parte, RECADV o remito, la orden de compra o el nombre de la sucursal.")
        self.lbl_busqueda_sub.configure(text=sub)
        for w in self.resultados.winfo_children():
            w.destroy()
        if del_cliente:
            nombre = Counter(f.get("cliente", "") for f in del_cliente).most_common(1)[0][0] or "este cliente"
            aviso = ctk.CTkFrame(self.resultados, fg_color=VERDE_CLARO, corner_radius=12)
            aviso.pack(fill="x", padx=6, pady=5)
            ctk.CTkLabel(aviso, text=f"{cod_q} es el código de cliente de {nombre}: {len(del_cliente)} comprobantes.",
                         font=(FUENTE, _t(13), "bold"), text_color=TEXTO, anchor="w").pack(
                side="left", fill="x", expand=True, padx=14, pady=10)
            self._boton(aviso, "Ver todo en Clientes", lambda: self._clientes(cod_q), primario=True,
                        ancho=170).pack(side="right", padx=10, pady=8)
        for tanda, f, como in encontradas[:maximo]:
            self._tarjeta_resultado(tanda, f, como, consulta)
        self.resultados._parent_canvas.yview_moveto(0)

    def _tarjeta_resultado(self, tanda: str, f: dict, como: str, consulta: str) -> None:
        clase = _clase(f)
        color, fondo, texto = {"Con problemas": (ROJO, ROJO_CLARO, "Revisar"),
                               "Sin documentos": (AMARILLO, AMARILLO_CLARO, "Sin documentos"),
                               "Con documentos": (VERDE, VERDE_CLARO, "Completa"),
                               "Nota sola": (AZUL, AZUL_CLARO, "Nota (factura en otra tanda)"
                                             if "está en la tanda" in f.get("motivo", "")
                                             else "NC sin factura (todavía no se escaneó)")}[clase]
        borde = ctk.CTkFrame(self.resultados, fg_color=BLANCO, corner_radius=12, border_width=1,
                             border_color=BORDE)
        borde.pack(fill="x", padx=6, pady=5)
        c = ctk.CTkFrame(borde, fg_color="transparent")  # contenido separado del borde (no lo tapa)
        c.pack(fill="x", padx=3, pady=(2, 10))
        fila = ctk.CTkFrame(c, fg_color="transparent")
        fila.pack(fill="x", padx=14, pady=(10, 0))
        ctk.CTkLabel(fila, text=f"🧾  {_titulo(f)}", font=(FUENTE, 16, "bold")).pack(side="left")
        ctk.CTkLabel(fila, text=f"  {texto}  ", text_color=color, fg_color=fondo, corner_radius=9,
                     font=(FUENTE, 11, "bold"), height=22).pack(side="left", padx=10)
        if como not in ("factura", "texto"):
            aclaracion = "corrige esa factura" if como == "nota de la factura" else f"encontrada por {como}"
            ctk.CTkLabel(fila, text=aclaracion, font=(FUENTE, 11), text_color=AZUL).pack(side="left")
        ruta = self.salida / tanda / f["ruta_salida"] if f.get("ruta_salida") else None
        ctk.CTkButton(fila, text="Ver en la tanda", width=120, height=30, fg_color=BLANCO, text_color=TEXTO,
                      border_width=1, border_color=BORDE, hover_color=GRIS_CLARO,
                      command=lambda: self._ir_a_factura(tanda, f.get("numero", ""))).pack(side="right", padx=(6, 0))
        ctk.CTkButton(fila, text="📄  Abrir PDF", width=120, height=30, fg_color=VERDE, hover_color=VERDE_OSC,
                      state="normal" if ruta else "disabled",
                      command=lambda: ruta and _abrir(ruta)).pack(side="right")

        fecha = f.get("fecha", "")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha):
            fecha = f"{fecha[8:]}/{fecha[5:7]}/{fecha[:4]}"
        datos = [fecha, f.get("cliente", ""), f.get("sucursal", ""),
                 f"$ {f['importe']}" if f.get("importe") else "",
                 f"OC {f['orden_compra']}" if f.get("orden_compra") else "",
                 f"Remitos {f['remitos']}" if f.get("remitos") else "", f"Tanda: {tanda}"]
        ctk.CTkLabel(c, text="  ·  ".join(x for x in datos if x), font=(FUENTE, 12), text_color=GRIS,
                     anchor="w").pack(fill="x", padx=16)

        docs = [d.strip() for d in f.get("documentos_asociados", "").split("|") if d.strip()]
        q = re.sub(r"\D", "", consulta).lstrip("0")
        caja = ctk.CTkFrame(c, fg_color=GRIS_CLARO, corner_radius=8)
        caja.pack(fill="x", padx=14, pady=(6, 4))
        if not docs:
            ctk.CTkLabel(caja, text="Sin remito, parte ni otros documentos asociados.", font=(FUENTE, 12),
                         text_color=GRIS, anchor="w").pack(fill="x", padx=10, pady=6)
        for d in docs:
            dl = d.lower()
            icono = ("💳" if "nota de cr" in dl or "nota de d" in dl else "📦" if "parte" in dl
                     else "📋" if "recadv" in dl or "aviso" in dl else "🚚" if "remito" in dl or "comprobante" in dl
                     else "📎")
            resaltar = bool(q) and len(q) >= 3 and q in re.sub(r"\D", "", d)
            ctk.CTkLabel(caja, text=f"{icono}  {d}", anchor="w", font=(FUENTE, 12, "bold" if resaltar else "normal"),
                         text_color=AZUL if resaltar else TEXTO).pack(fill="x", padx=10, pady=1)
        if f.get("tango"):
            cod = f" (cliente {f['cod_cliente_tango']})" if f.get("cod_cliente_tango") else ""
            ctk.CTkLabel(c, text=f"📊  Tango{cod}: {f['tango']}", font=(FUENTE, 12), text_color=AZUL,
                         anchor="w", justify="left", wraplength=850).pack(fill="x", padx=16, pady=(2, 0))
        if f.get("numero_anotado_por_cliente"):
            ctk.CTkLabel(c, text=f"El cliente anotó: {f['numero_anotado_por_cliente']}", font=(FUENTE, 11),
                         text_color=GRIS, anchor="w").pack(fill="x", padx=16)
        if f.get("motivo"):
            ctk.CTkLabel(c, text=("⚠  " if clase == "Con problemas" else "ℹ  ") + f["motivo"], anchor="w",
                         justify="left", wraplength=850, font=(FUENTE, 12),
                         text_color=ROJO if clase == "Con problemas" else GRIS).pack(fill="x", padx=16)

    def _ir_a_factura(self, tanda: str, numero: str) -> None:
        if tanda not in self.tandas:
            messagebox.showinfo(TITULO, f"La tanda «{tanda}» ya no está en la carpeta de escaneos.\n"
                                        "Abrí la carpeta de resultados para ver sus PDF.")
            return
        self._mostrar_tanda(tanda)
        self._filtrar("Todas")
        for i, f in enumerate(self.filas_vista):
            if f.get("numero") == numero:
                self.tabla.selection_set(str(i))
                self.tabla.see(str(i))
                break

    def _cerrar_busqueda(self) -> None:
        if self.caja_global.get():
            self.caja_global.delete(0, "end")
        self.focus_set()
        self._mostrar_tanda(self.seleccion)

    # ================= cuenta corriente de Tango =================
    def _facturas_tango(self) -> dict:
        try:
            return tango.cargar(self.salida)[0]
        except Exception:  # un Excel roto no frena la ventana (al procesar se avisa)
            return {}

    def _que_vence(self) -> list:
        return vencimientos.de_la_semana(self._facturas_tango(), self._todas_las_facturas(), self.salida)

    def _mostrar_tango(self) -> None:
        """Recuadro «Vencen esta semana» (sale de la cuenta corriente de Tango que ya se carga)."""
        if not self._se_ve() or not hasattr(self, "caja_venc"):  # es de la pestaña que no está a la vista
            return
        ruta = tango.archivo_actual(self.salida)
        if ruta is None:
            self.lbl_venc.configure(text="Para verlo, cargá la cuenta corriente de Tango (el Excel exportado).")
            self.btn_venc.configure(text="Cargar", command=self._elegir_tango, width=_t(80))
            return
        clientes = self._que_vence()
        n = sum(len(c.facturas) for c in clientes)
        cuando = datetime.fromtimestamp(ruta.stat().st_mtime).strftime("%d/%m")
        if n:
            texto = (f"{n} factura{'s' * (n != 1)} de {len(clientes)} cliente{'s' * (len(clientes) != 1)}"
                     f"\nSegún Tango del {cuando}")
        else:
            texto = f"Ninguna factura sin cobrar.\nSegún Tango del {cuando}"
        self.lbl_venc.configure(text=texto, text_color=TEXTO if n else GRIS)
        self.btn_venc.configure(text="Ver", command=self._vencimientos, width=_t(70))

    def _vencimientos(self) -> None:
        """Ventana con las facturas sin cobrar que vencen esta semana, por cliente, con su PDF si ya se escaneó."""
        clientes = self._que_vence()
        if getattr(self, "_v_venc", None) is not None and self._v_venc.winfo_exists():
            self._v_venc.destroy()
        v = self._v_venc = ctk.CTkToplevel(self, fg_color=FONDO)
        v.title("Vencen esta semana")
        v.geometry("900x640")
        v.transient(self)
        v.after(150, lambda: (v.lift(), v.focus_force()))
        lunes, domingo = vencimientos.semana(date.today())
        n = sum(len(c.facturas) for c in clientes)
        ctk.CTkLabel(v, text="Vencen esta semana", font=_titulo_f(24), text_color=TEXTO, anchor="w").pack(
            fill="x", padx=22, pady=(18, 0))
        ctk.CTkLabel(v, font=(FUENTE, _t(13)), text_color=GRIS, anchor="w", justify="left", text=(
            f"Del lunes {lunes:%d/%m} al domingo {domingo:%d/%m}: {n} factura{'s' * (n != 1)} sin cobrar, según la "
            "cuenta corriente de Tango. Las ya cobradas no aparecen.")).pack(fill="x", padx=22, pady=(2, 8))
        lista = ctk.CTkScrollableFrame(v, fg_color="transparent")
        lista.pack(fill="both", expand=True, padx=14)
        if not clientes:
            ctk.CTkLabel(lista, text="Esta semana no vence ninguna factura sin cobrar.", font=(FUENTE, _t(14)),
                         text_color=GRIS).pack(pady=40)
        for c in clientes:
            caja = ctk.CTkFrame(lista, fg_color=BLANCO, corner_radius=RADIO - 2, border_width=1, border_color=BORDE)
            caja.pack(fill="x", pady=6, padx=4)
            cab = ctk.CTkFrame(caja, fg_color="transparent")
            cab.pack(fill="x", padx=16, pady=(12, 4))
            ctk.CTkLabel(cab, text=c.nombre, font=(FUENTE, _t(15), "bold"), text_color=TEXTO).pack(side="left")
            resumen_c = f"{len(c.facturas)} factura{'s' * (len(c.facturas) != 1)}"
            if c.total:
                resumen_c += f" · {tango.importe_texto(c.total)}"
            ctk.CTkLabel(cab, text=resumen_c, font=(FUENTE, _t(13)), text_color=GRIS).pack(side="right")
            for x in c.facturas:
                fila = ctk.CTkFrame(caja, fg_color="transparent")
                fila.pack(fill="x", padx=16, pady=(0, 8))
                texto = f"{x.numero}   ·   {vencimientos.cuando(x)}"
                if x.importe is not None:
                    texto += f"   ·   {tango.importe_texto(x.importe)}"
                ctk.CTkLabel(fila, text=texto, font=(FUENTE, _t(13)), anchor="w",
                             text_color=ROJO if x.vencida else TEXTO).pack(side="left")
                if x.pdf and x.pdf.exists():
                    self._boton(fila, "Ver PDF", lambda r=x.pdf: _abrir(r), ancho=90, alto=34).pack(side="right")
                else:
                    ctk.CTkLabel(fila, text="Todavía no se escaneó", font=(FUENTE, _t(12)),
                                 text_color=GRIS).pack(side="right")
        pie = ctk.CTkFrame(v, fg_color="transparent")
        pie.pack(fill="x", padx=22, pady=12)
        self._boton(pie, "Cerrar", v.destroy, ancho=120, alto=44).pack(side="right")

    # ================= configuración (todo lo que no es escanear ni buscar) =================
    def _configuracion(self) -> None:
        """Un lugar para todo lo que no es escanear ni buscar: un botón grande por cosa, con una línea que dice
        para qué sirve. Al elegir una, esta ventana se cierra y se abre esa (un paso por pantalla)."""
        if getattr(self, "_v_config", None) is not None and self._v_config.winfo_exists():
            self._v_config.lift()
            return
        v = self._v_config = ctk.CTkToplevel(self, fg_color=FONDO)
        v.title("Configuración" + (f" de {self.emp.nombre}" if len(self.empresas) > 1 else ""))
        v.geometry("760x700")
        v.transient(self)
        v.after(150, lambda: (v.lift(), v.focus_force()))
        ctk.CTkLabel(v, text="Configuración", font=_titulo_f(24), text_color=TEXTO, anchor="w").pack(
            fill="x", padx=22, pady=(18, 8))
        lista = ctk.CTkScrollableFrame(v, fg_color="transparent")
        lista.pack(fill="both", expand=True, padx=14)

        def ir(cmd):
            v.destroy()
            self.after(50, cmd)

        ruta_tango = tango.archivo_actual(self.salida)
        estado_tango = (f"Cargada: {ruta_tango.name}, del "
                        f"{datetime.fromtimestamp(ruta_tango.stat().st_mtime):%d/%m %H:%M}." if ruta_tango
                        else "Todavía no se cargó.")
        opciones = (
            ("Clientes", "Todo lo de un cliente (facturas, notas, documentos), por su código de Tango.",
             "Abrir", lambda: self._clientes()),
            ("Reclamos", "Armar la carpeta de un reclamo con el Excel de facturas impagas.", "Abrir", self._reclamos),
            ("Resumen mensual", "Un Excel con las facturas de cada cliente, mes por mes.", "Abrir",
             self._resumen_mensual),
            ("Cuenta corriente de Tango", "Para los vencimientos y para controlar los importes. " + estado_tango,
             "Cargar Excel", self._elegir_tango),
            ("Enseñar documentos", "Que el programa aprenda un documento nuevo de un cliente, o el nombre de un "
             "cliente.", "Abrir", self._ensenar),
            ("Carpetas", "Dónde guarda el escáner y dónde quedan los resultados.", "Cambiar", self._configurar),
            ("Carpeta de escaneos", f"Abrir la carpeta donde guarda el escáner ({self.madre}).", "Abrir",
             lambda: _abrir(self.madre)),
            ("Registro técnico", "Lo que hizo el programa paso a paso. Sirve si hay que pedir ayuda.", "Ver",
             self._ver_registro),
        )
        for titulo, texto, boton, cmd in opciones:
            caja = ctk.CTkFrame(lista, fg_color=BLANCO, corner_radius=RADIO - 2, border_width=1, border_color=BORDE)
            caja.pack(fill="x", pady=5, padx=4)
            textos = ctk.CTkFrame(caja, fg_color="transparent")
            textos.pack(side="left", fill="x", expand=True, padx=16, pady=10)
            ctk.CTkLabel(textos, text=titulo, font=(FUENTE, _t(15), "bold"), text_color=TEXTO, anchor="w").pack(fill="x")
            ctk.CTkLabel(textos, text=texto, font=(FUENTE, _t(12)), text_color=GRIS, anchor="w", justify="left",
                         wraplength=480).pack(fill="x")
            self._boton(caja, boton, lambda c=cmd: ir(c), ancho=130, alto=42).pack(side="right", padx=14)

        caja = ctk.CTkFrame(lista, fg_color=BLANCO, corner_radius=RADIO - 2, border_width=1, border_color=BORDE)
        caja.pack(fill="x", pady=5, padx=4)
        textos = ctk.CTkFrame(caja, fg_color="transparent")
        textos.pack(side="left", fill="x", expand=True, padx=16, pady=10)
        ctk.CTkLabel(textos, text="Procesar automáticamente", font=(FUENTE, _t(15), "bold"), text_color=TEXTO,
                     anchor="w").pack(fill="x")
        ctk.CTkLabel(textos, text="Lo que se escanea se procesa solo. Si se apaga, hay que tocar «Procesar ahora» "
                                  "en cada tanda.", font=(FUENTE, _t(12)), text_color=GRIS, anchor="w",
                     justify="left", wraplength=480).pack(fill="x")
        ctk.CTkSwitch(caja, text="", variable=self.auto, progress_color=VERDE, command=self._cambio_auto,
                      switch_width=_t(54), switch_height=_t(28)).pack(side="right", padx=14)

        pie = ctk.CTkFrame(v, fg_color="transparent")
        pie.pack(fill="x", padx=22, pady=12)
        self._boton(pie, "Cerrar", v.destroy, ancho=120, alto=44).pack(side="right")

    def _ver_registro(self) -> None:
        """El registro técnico de la tanda elegida (o de lo que se está procesando), en una ventana aparte."""
        v = ctk.CTkToplevel(self, fg_color=FONDO)
        v.title("Registro técnico" + (f" - {self.seleccion}" if self.seleccion else ""))
        v.geometry("900x600")
        v.transient(self)
        v.after(150, lambda: (v.lift(), v.focus_force()))
        caja = ctk.CTkTextbox(v, font=("Consolas", _t(12)), wrap="word", fg_color=BLANCO, text_color=TEXTO)
        caja.pack(fill="both", expand=True, padx=14, pady=(14, 6))
        texto = self.txt_registro.get("1.0", "end").strip()
        caja.insert("1.0", texto or "Todavía no hay nada en el registro. Elegí una tanda y volvé a abrirlo.")
        caja.configure(state="disabled")
        pie = ctk.CTkFrame(v, fg_color="transparent")
        pie.pack(fill="x", padx=14, pady=(0, 12))
        if self.seleccion and (self.salida / self.seleccion / "log.txt").exists():
            self._boton(pie, "Abrir el archivo", lambda: _abrir(self.salida / self.seleccion / "log.txt"),
                        ancho=150, alto=40).pack(side="left")
        self._boton(pie, "Cerrar", v.destroy, ancho=120, alto=40).pack(side="right")

    def _revisar_tango(self) -> None:
        """Si hay un Excel de Tango nuevo, las tandas se rehacen para tomar los datos actualizados."""
        ruta = tango.archivo_actual(self.salida)
        firma = (str(ruta), ruta.stat().st_mtime) if ruta else None
        if firma == self._firma_tango:
            return
        primera_vez, self._firma_tango = self._firma_tango == "sin revisar", firma
        self._mostrar_tango()
        if primera_vez:
            return  # al abrir el programa: cada tanda ya sabe con qué Excel se armó (se revisa sola)
        self._estado("📊  Cuenta corriente de Tango actualizada."
                     + (" Se actualizan las tandas…" if self.auto.get() else " Tocá «Procesar ahora» en cada tanda."))
        if self.auto.get():
            for t in self.tandas.values():
                if t.estado in ("lista", "problemas", "sin_nuevos"):
                    t.intentada, t.estado = None, "pendiente"
                    self._encolar(t.nombre)
            self._dibujar_tandas()
            self._arrancar()

    def _elegir_tango(self) -> None:
        archivo = filedialog.askopenfilename(title="Elegir el Excel de cuenta corriente exportado de Tango",
                                             filetypes=[("Excel", "*.xlsx")])
        if archivo:
            self._importar([Path(archivo)])

    # ================= agregar archivos =================
    def _resaltar_zona(self, si: bool) -> None:
        self.zona.configure(border_color=VERDE if si else VERDE_BORDE, border_width=2 if si else 1,
                            fg_color=SELECCION if si else VERDE_CLARO)

    def _soltar(self, evento) -> None:
        self._resaltar_zona(False)
        self._importar([Path(p) for p in self.tk.splitlist(evento.data)])

    def _elegir_archivos(self) -> None:
        archivos = filedialog.askopenfilenames(title="Elegir los PDF escaneados", filetypes=[("PDF", "*.pdf")])
        if archivos:
            self._importar([Path(a) for a in archivos])

    def _elegir_carpeta_tanda(self) -> None:
        carpeta = filedialog.askdirectory(title="Elegir la carpeta con los PDF escaneados")
        if carpeta:
            self._importar([Path(carpeta)])

    def _importar(self, rutas: list[Path]) -> None:
        nombre = "".join(c for c in self.nombre_tanda.get().strip() if c not in '<>:"/\\|?*') \
            or date.today().isoformat()
        self._estado("📥  Copiando archivos…")
        threading.Thread(target=self._copiar_de, args=(self.visible, rutas, nombre), daemon=True).start()

    def _copiar_de(self, e: Empresa, rutas: list[Path], nombre: str) -> None:
        self._hilo.emp = e  # lo copiado va a la carpeta de la pestaña donde se soltó, aunque se cambie de pestaña
        self._copiar(rutas, nombre)

    def _copiar(self, rutas: list[Path], nombre: str) -> None:
        """Copia (nunca mueve) los PDF a la carpeta de escaneos. Una carpeta soltada pasa a
        ser una tanda con su mismo nombre; los PDF sueltos van a la tanda del cuadro «Tanda»."""
        destinos, copiados, ignorados, excel = [], 0, 0, ""
        try:
            for r in rutas:
                if r.is_file() and r.suffix.lower() == ".xlsx":
                    # Cuenta corriente de Tango: se guarda una copia en la carpeta Tango de los resultados.
                    if not tango.leer(r):
                        raise ValueError(f"«{r.name}» no parece la cuenta corriente de Tango: no se encontró la "
                                         "columna N_COMP con números de factura.")
                    dst = self.salida / tango.CARPETA / r.name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(r, dst)  # copia con fecha nueva: pasa a ser la más reciente
                    excel = r.name
                    continue
                if r.is_file() and r.suffix.lower() == ".xls":
                    raise ValueError(f"«{r.name}» está en formato Excel viejo (.xls). Abrilo con Excel y "
                                     "guardalo como .xlsx (Libro de Excel).")
                if _dentro(r, self.madre):  # ya está en la carpeta de escaneos: no hace falta copiar
                    rel = r.resolve().relative_to(self.madre.resolve()).parts
                    if rel:
                        destinos.append(rel[0])
                    continue
                if r.is_dir():
                    pdfs = [p for p in r.rglob("*") if _es_pdf(p)]
                    for p in pdfs:
                        copiados += _copiar_uno(p, self.madre / r.name / p.relative_to(r))
                    if pdfs:
                        destinos.append(r.name)
                elif _es_pdf(r):
                    copiados += _copiar_uno(r, self.madre / nombre / r.name)
                    destinos.append(nombre)
                else:
                    ignorados += 1
            self.mensajes.put(("copiado", (self._hilo.emp, list(dict.fromkeys(destinos)), copiados, ignorados, "",
                                           excel)))
        except Exception as e:
            self.mensajes.put(("copiado", (self._hilo.emp, list(dict.fromkeys(destinos)), copiados, ignorados,
                                           str(e), excel)))

    def _copiado(self, destinos: list[str], copiados: int, ignorados: int, error: str, excel: str = "") -> None:
        self._revisar_tandas()
        if excel:
            self._revisar_tango()
        if error:
            self._estado(f"❌  {error}" if "xls" in error else f"❌  No se pudieron copiar todos los archivos: {error}")
            if "xls" in error or "N_COMP" in error:
                messagebox.showwarning(TITULO, error)
        elif excel and not destinos:
            self._estado(f"📊  Se cargó la cuenta corriente de Tango «{excel}»."
                         + (" Se actualizan las tandas…" if self.auto.get() else ""))
        else:
            extra = f" ({ignorados} archivos no eran PDF y se ignoraron)" if ignorados else ""
            self._estado(f"📥  Se copiaron {copiados} PDF{extra}."
                         + (" Se procesan ahora." if self.auto.get() and destinos else ""))
        for d in destinos:
            t = self.tandas.get(d)
            # Recién copiados: no hace falta esperar a que «se asienten», se procesan ya.
            if t and self.auto.get() and t.estado != "procesando" and \
                    (copiados or t.estado not in ("lista", "problemas")):
                t.intentada, t.estado = None, "pendiente"
                self._encolar(d)
        if destinos:
            self._mostrar_tanda(destinos[-1])
        self._dibujar_tandas()
        self._arrancar()

    # ================= configuración =================
    def _guardar_preferencias(self) -> None:
        song = self.empresas["song"]
        datos = {"madre": str(song.madre), "salida": str(song.salida), "auto": self.auto.get(),
                 "tamano": self.zoom, "ocultos": sorted(self.ocultos),
                 "empresas": {e.clave: {"madre": str(e.madre), "salida": str(e.salida)}
                              for e in self.empresas.values() if e is not song}}
        PREFERENCIAS.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")

    def _cambio_auto(self) -> None:
        self._guardar_preferencias()
        if self.auto.get():
            self._estado("Procesamiento automático activado: lo nuevo se procesa solo.")
            for t in self.tandas.values():
                if t.estado == "pendiente":
                    self._encolar(t.nombre)
            self._dibujar_tandas()
            self._arrancar()
        else:
            self._estado("Procesamiento automático desactivado: usá «Procesar ahora» en cada tanda.")

    def _configurar(self) -> None:
        v = ctk.CTkToplevel(self, fg_color=FONDO)
        v.title(f"Carpetas de {self.emp.nombre}" if len(self.empresas) > 1 else "Carpetas")
        v.geometry("640x300")
        v.transient(self)
        v.after(150, lambda: (v.lift(), v.focus_force(), v.grab_set()))
        variables = {}
        for i, (clave, titulo, valor) in enumerate((
                ("madre", "Carpeta de escaneos (donde guarda el escáner)", self.madre),
                ("salida", "Carpeta de resultados", self.salida))):
            ctk.CTkLabel(v, text=titulo, font=(FUENTE, 13, "bold"), anchor="w").grid(
                row=2 * i, column=0, columnspan=2, sticky="w", padx=18, pady=(16 if i == 0 else 10, 2))
            var = variables[clave] = ctk.StringVar(value=str(valor))
            ctk.CTkEntry(v, textvariable=var, width=470).grid(row=2 * i + 1, column=0, padx=(18, 6), sticky="ew")
            ctk.CTkButton(v, text="Cambiar…", width=100, fg_color=VERDE, hover_color=VERDE_OSC,
                          command=lambda x=var: x.set(filedialog.askdirectory(parent=v, initialdir=x.get())
                                                      or x.get())).grid(row=2 * i + 1, column=1, padx=(0, 18))
        inicio = ctk.BooleanVar(value=self._acceso_inicio().exists())
        ctk.CTkCheckBox(v, text="Abrir el clasificador al iniciar Windows (para que procese solo)",
                        variable=inicio, fg_color=VERDE, hover_color=VERDE_OSC).grid(
            row=4, column=0, columnspan=2, sticky="w", padx=18, pady=(18, 0))

        def guardar():
            madre, salida = Path(variables["madre"].get()), Path(variables["salida"].get())
            if _dentro(salida, madre):
                messagebox.showwarning(TITULO, "La carpeta de resultados no puede estar dentro de la de escaneos.",
                                       parent=v)
                return
            for otra in self.empresas.values():  # cada empresa con sus carpetas: nunca se mezclan
                if otra is not self.emp and any(_dentro(a, b) or _dentro(b, a) for a in (madre, salida)
                                                for b in (otra.madre, otra.salida)):
                    messagebox.showwarning(TITULO, f"Esa carpeta es (o está dentro de) una de {otra.nombre}. "
                                           f"Cada empresa tiene que tener sus propias carpetas.", parent=v)
                    return
            self.madre, self.salida = madre, salida
            for c in (madre, salida):
                try:
                    c.mkdir(parents=True, exist_ok=True)
                except OSError:
                    pass
            self._guardar_preferencias()
            self._inicio_windows(inicio.get())
            self.tandas.clear()
            v.destroy()
            self._revisar_tandas()

        ctk.CTkButton(v, text="Guardar", fg_color=VERDE, hover_color=VERDE_OSC, command=guardar).grid(
            row=5, column=1, padx=18, pady=20, sticky="e")
        v.grid_columnconfigure(0, weight=1)

    # ================= enseñar documentos y muestras (sin consola) =================
    def _ensenar(self) -> None:
        """Sumar un documento de un cliente (asistente) y guardar/probar muestras, desde la ventana.
        Todo corre en esta PC: lee los escaneos con el mismo OCR del programa, sin IA."""
        if getattr(self, "_v_ensenar", None) is not None and self._v_ensenar.winfo_exists():
            self._v_ensenar.lift()
            return
        v = self._v_ensenar = ctk.CTkToplevel(self, fg_color=FONDO)
        v.title("Enseñar documentos")
        v.geometry("860x680")
        v.transient(self)
        v.after(150, lambda: (v.lift(), v.focus_force()))
        if icono().exists():
            v.after(300, lambda: v.iconbitmap(str(icono())))
        q: queue.Queue = queue.Queue()
        ocupado = {"si": False}
        botones: list[ctk.CTkButton] = []

        tabs = ctk.CTkTabview(v, fg_color=BLANCO, segmented_button_selected_color=VERDE,
                              segmented_button_selected_hover_color=VERDE_OSC, height=300)
        tabs.pack(fill="x", padx=14, pady=(8, 6))
        t1, t2 = tabs.add("Sumar un documento de un cliente"), tabs.add("Muestras")
        self._armar_nombres_clientes(tabs.add("Nombres de clientes"), v)

        def fila_carpeta(padre, titulo: str) -> ctk.StringVar:
            ctk.CTkLabel(padre, text=titulo, font=(FUENTE, 12, "bold"), anchor="w").pack(fill="x", padx=12,
                                                                                        pady=(8, 2))
            f = ctk.CTkFrame(padre, fg_color="transparent")
            f.pack(fill="x", padx=12)
            var = ctk.StringVar()
            ctk.CTkEntry(f, textvariable=var).pack(side="left", fill="x", expand=True, padx=(0, 6))
            ctk.CTkButton(f, text="Elegir…", width=90, fg_color=VERDE, hover_color=VERDE_OSC,
                          command=lambda: var.set(filedialog.askdirectory(parent=v, initialdir=var.get() or None)
                                                  or var.get())).pack(side="left")
            return var

        def campo(padre, titulo: str, ejemplo: str) -> ctk.CTkEntry:
            f = ctk.CTkFrame(padre, fg_color="transparent")
            f.pack(fill="x", padx=12, pady=(8, 0))
            ctk.CTkLabel(f, text=titulo, font=(FUENTE, 12, "bold"), width=190, anchor="w").pack(side="left")
            e = ctk.CTkEntry(f, placeholder_text=ejemplo)  # sin variable: así se ve el ejemplo en gris
            e.pack(side="left", fill="x", expand=True)
            return e

        # --- pestaña 1: asistente ---
        ctk.CTkLabel(t1, justify="left", anchor="w", wraplength=780, font=(FUENTE, 12), text_color=TEXTO, text=(
            "Para que el programa reconozca un documento nuevo (remito conformado, parte, nota de recepción…): "
            "escaneá de 4 a 10 facturas, cada una seguida de su documento, y dejalas en una carpeta. "
            "El programa busca las frases que se repiten y dónde figura el número de factura, lo prueba "
            "y te pregunta si lo guarda. Los escaneos no se tocan.")).pack(fill="x", padx=12, pady=(4, 0))
        cliente = campo(t1, "Cliente", "por ejemplo: South")
        documento = campo(t1, "Nombre del documento", "por ejemplo: Remito conformado")
        carpeta1 = fila_carpeta(t1, "Carpeta con los ejemplos escaneados")

        # --- pestaña 2: muestras ---
        ctk.CTkLabel(t2, justify="left", anchor="w", wraplength=780, font=(FUENTE, 12), text_color=TEXTO, text=(
            "Una muestra es una carpeta de escaneos reales con su resultado correcto. Después de cada cambio "
            "(un documento nuevo, una versión nueva) «Probar todas» controla que lo que ya andaba siga igual. "
            "Las muestras quedan solo en esta PC.")).pack(fill="x", padx=12, pady=(4, 0))
        carpeta2 = fila_carpeta(t2, "Carpeta con los escaneos")
        nombre_m = campo(t2, "Nombre de la muestra", "por ejemplo: corporacion_diciembre (si queda vacío, el de la carpeta)")

        ctk.CTkLabel(v, text="Qué va haciendo", font=(FUENTE, 13, "bold"), anchor="w").pack(fill="x", padx=16)
        caja = ctk.CTkTextbox(v, font=("Consolas", 11), fg_color=BLANCO, wrap="word")
        caja.pack(fill="both", expand=True, padx=14, pady=(2, 14))

        def escribir(texto: str) -> None:
            caja.insert("end", texto.rstrip() + "\n")
            caja.see("end")

        def confirmar(pregunta: str, defecto: bool) -> bool:
            """Desde el hilo de trabajo: pide el Sí/No a la ventana y espera la respuesta."""
            listo, resp = threading.Event(), {}
            q.put(("pregunta", (pregunta, defecto, listo, resp)))
            listo.wait()
            return resp.get("si", False)

        def correr(titulo: str, trabajo, al_terminar=None) -> None:
            if ocupado["si"]:
                return
            ocupado["si"] = True
            for b in botones:
                b.configure(state="disabled")
            caja.delete("1.0", "end")
            escribir(f"⏳  {titulo}…")
            aviso = lambda t: q.put(("log", t))  # noqa: E731

            def hilo():
                try:
                    r = trabajo(aviso)
                except Exception:
                    q.put(("log", traceback.format_exc()))
                    r = None
                q.put(("fin", (r, al_terminar)))
            threading.Thread(target=hilo, daemon=True).start()

        def revisar() -> None:
            if not v.winfo_exists():
                return
            try:
                while True:
                    tipo, dato = q.get_nowait()
                    if tipo == "log":
                        escribir(dato)
                    elif tipo == "pregunta":
                        pregunta, defecto, listo, resp = dato
                        resp["si"] = messagebox.askyesno(TITULO, pregunta, parent=v,
                                                         default="yes" if defecto else "no")
                        listo.set()
                    elif tipo == "fin":
                        r, al_terminar = dato
                        ocupado["si"] = False
                        for b in botones:
                            b.configure(state="normal")
                        if al_terminar:
                            al_terminar(r)
            except queue.Empty:
                pass
            v.after(150, revisar)

        def sumar() -> None:
            c, d, carp = cliente.get().strip(), documento.get().strip(), carpeta1.get().strip()
            if not c or not d or not carp or not Path(carp).is_dir():
                messagebox.showwarning(TITULO, "Completá el cliente, el nombre del documento y una carpeta que exista.",
                                       parent=v)
                return
            from .asistente import asistente

            def listo(r):
                if r:
                    escribir("\n✅  Documento guardado. Las tandas con hojas sin identificar se vuelven a revisar solas.")
                    self._revisar_tandas()
                else:
                    escribir("\nNo se guardó nada en el catálogo.")
            correr("Leyendo los ejemplos (puede tardar unos minutos)",
                   lambda aviso: asistente(Path(carp), self.cfg, c, d, interactivo=False, aviso=aviso,
                                           confirmar=confirmar), listo)

        def guardar_m() -> None:
            carp = carpeta2.get().strip()
            if not carp or not Path(carp).is_dir():
                messagebox.showwarning(TITULO, "Elegí una carpeta que exista.", parent=v)
                return
            from .muestras import guardar_muestra
            correr("Guardando la muestra",
                   lambda aviso: guardar_muestra(Path(carp), nombre_m.get().strip(), self.cfg, interactivo=False,
                                                 aviso=aviso, confirmar=confirmar))

        def probar() -> None:
            from .muestras import probar_muestras

            def listo(r):
                escribir("\n✅  Todas dan lo esperado." if r else "\n⚠  Hay diferencias: mirá la lista de arriba.")
            correr("Probando todas las muestras (puede tardar varios minutos)",
                   lambda aviso: probar_muestras(self.cfg, aviso=aviso), listo)

        estilo = dict(fg_color=VERDE, hover_color=VERDE_OSC, font=(FUENTE, 12, "bold"), height=34)
        b1 = ctk.CTkButton(t1, text="Empezar", width=160, command=sumar, **estilo)
        b1.pack(anchor="e", padx=12, pady=(12, 4))
        fb = ctk.CTkFrame(t2, fg_color="transparent")
        fb.pack(fill="x", padx=12, pady=(12, 4))
        b3 = ctk.CTkButton(fb, text="▶  Probar todas las muestras", width=220, command=probar,
                           fg_color=BLANCO, text_color=VERDE, border_width=1, border_color=VERDE,
                           hover_color=VERDE_CLARO, font=(FUENTE, 12), height=34)
        b3.pack(side="left")
        b2 = ctk.CTkButton(fb, text="Guardar como muestra", width=200, command=guardar_m, **estilo)
        b2.pack(side="right")
        botones += [b1, b2, b3]

        def cerrar() -> None:
            if ocupado["si"] and not messagebox.askyesno(
                    TITULO, "Todavía está trabajando. Si cerrás, se corta y no se guarda nada.\n\n¿Cerrar igual?",
                    parent=v):
                return
            v.destroy()
        v.protocol("WM_DELETE_WINDOW", cerrar)
        revisar()

    def _clientes_de_las_tandas(self) -> dict[str, tuple[str, int]]:
        """CUIT -> (nombre que figura en la mayoría de sus facturas, cuántas facturas), de todas las tandas."""
        nombres: dict[str, Counter] = {}
        for indice in self.salida.glob("*/indice.csv"):
            for f in _leer_indice(indice.parent):
                cuit = f.get("cuit_receptor", "")
                if cuit:
                    nombres.setdefault(cuit, Counter())[f.get("cliente", "")] += 1
        return {c: (n.most_common(1)[0][0], sum(n.values())) for c, n in nombres.items()}

    def _armar_nombres_clientes(self, t, v) -> None:
        """Pestaña para escribir a mano el nombre de un cliente (sobre todo los que en la factura no se
        leen y figuran como «CUIT …»). Se guarda en la carpeta de resultados (no en el programa)."""
        from .clientes import Directorio
        from .cuit import formatear_cuit
        ctk.CTkLabel(t, justify="left", anchor="w", wraplength=780, font=(FUENTE, 12), text_color=TEXTO, text=(
            "El nombre del cliente sale de Tango o de lo que se lee en sus facturas. Si figura como «CUIT …» "
            "o está mal, escribilo acá: lo escrito a mano manda, y las tandas de ese cliente se rehacen solas. "
            "Para volver a lo leído, dejá el casillero vacío.")).pack(fill="x", padx=12, pady=(4, 4))
        lista = ctk.CTkScrollableFrame(t, fg_color=BLANCO, height=150)
        lista.pack(fill="both", expand=True, padx=12)
        lista.grid_columnconfigure(2, weight=1)
        a_mano = Directorio(self.salida).a_mano
        casilleros: dict[str, tuple[ctk.CTkEntry, str]] = {}
        datos = sorted(self._clientes_de_las_tandas().items(), key=lambda x: (not x[1][0].startswith("CUIT"), -x[1][1]))
        if not datos:
            ctk.CTkLabel(lista, text="Todavía no hay facturas procesadas.", text_color=GRIS).grid(row=0, column=0)
        for i, (cuit, (actual, cuantas)) in enumerate(datos):
            ctk.CTkLabel(lista, text=formatear_cuit(cuit), font=("Consolas", 12), width=120, anchor="w").grid(
                row=i, column=0, sticky="w", padx=(4, 8), pady=2)
            ctk.CTkLabel(lista, text=f"{cuantas} fact.", text_color=GRIS, width=60, anchor="e").grid(
                row=i, column=1, padx=(0, 8))
            inicial = a_mano.get(cuit) or ("" if actual.startswith("CUIT") else actual)
            e = ctk.CTkEntry(lista, placeholder_text="escribí el nombre del cliente")
            if inicial:
                e.insert(0, inicial)
            e.grid(row=i, column=2, sticky="ew", padx=(0, 4), pady=2)
            casilleros[cuit] = (e, inicial)

        def guardar() -> None:
            d = Directorio(self.salida)
            cambios = 0
            for cuit, (e, inicial) in casilleros.items():
                nuevo = e.get().strip()
                if nuevo != inicial:
                    d.poner_a_mano(cuit, nuevo)
                    casilleros[cuit] = (e, nuevo)
                    cambios += 1
            d.guardar()
            if cambios:
                self._revisar_tandas()
                messagebox.showinfo(TITULO, f"Se guardaron {cambios} nombre(s). Las tandas de esos clientes se "
                                            "rehacen solas (o con «Procesar ahora», si el procesamiento automático "
                                            "está apagado).", parent=v)
            else:
                messagebox.showinfo(TITULO, "No cambiaste ningún nombre.", parent=v)

        ctk.CTkButton(t, text="Guardar nombres", width=160, fg_color=VERDE, hover_color=VERDE_OSC,
                      font=(FUENTE, 12, "bold"), height=32, command=guardar).pack(anchor="e", padx=12, pady=(6, 4))

    @staticmethod
    def _acceso_inicio() -> Path:
        return Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup" / f"{TITULO}.lnk"

    def _inicio_windows(self, activar: bool) -> None:
        acceso = self._acceso_inicio()
        viejo = acceso.with_name("Clasificador de comprobantes.lnk")  # nombre anterior a «songscan»
        if viejo.exists():
            try:
                viejo.unlink()
            except OSError:
                pass
        if not activar:
            if acceso.exists():
                acceso.unlink()
            return
        if acceso.exists() or sys.platform != "win32":
            return
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{acceso}');"
              f"$s.TargetPath='{pythonw}';$s.Arguments='-m clasificador.abrir';"
              f"$s.WorkingDirectory='{RAIZ}';$s.IconLocation='{icono()}';$s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000, check=False)

    # ================= utilidades =================
    def _estado(self, texto: str) -> None:
        if not self._se_ve() and len(self.empresas) > 1:
            texto = f"{self.emp.nombre} · {texto}"  # algo de la otra pestaña (que sigue procesando sola)
        self.lbl_estado.configure(text=texto)

    def _registro(self, texto: str) -> None:
        if not self._se_ve():  # es de la pestaña que no está a la vista
            return
        self.txt_registro.insert("end", texto.rstrip() + "\n")
        self.txt_registro.see("end")

    @staticmethod
    def _poner(caja: ctk.CTkTextbox, texto: str) -> None:
        caja.delete("1.0", "end")
        caja.insert("1.0", texto)

    def _detener_proceso(self) -> None:
        """Detiene la tanda que se está procesando y deja en pausa las que esperaban su turno.
        Lo leído queda en la caché; la salida de la tanda no se toca. Ninguna arranca sola de nuevo
        hasta que lleguen o cambien sus archivos, o se toque «Procesar ahora» / «Rehacer»."""
        if not self.trabajando:
            return
        self._detener.set()
        self.btn_detener.configure(state="disabled", text="Deteniendo…")
        with self._en(self.emp_trabajo):
            self._estado(f"⏹  Deteniendo «{self.trabajando}» (termina la hoja que está leyendo)…")
        for e in self.empresas.values():
            quedan = []
            for nombre, forzar in e.cola_tandas:
                t = e.tandas.get(nombre)
                if t and t.rapida:  # una corrección a mano no se pierde: se aplica igual (es un momento)
                    quedan.append((nombre, forzar))
                elif t:
                    t.estado, t.intentada = "detenida", t.firma
                    t.mensaje = "Quedó en pausa al detener. Tocá «Procesar ahora» para procesarla."
            e.cola_tandas[:] = quedan
        self._dibujar_tandas()
        self._actualizar_cabecera()

    # ================= clientes: todo lo de un cliente, por su código =================
    def _clientes(self, consulta: str = "") -> None:
        """Pestaña «Clientes»: la lista de clientes (código, nombre, CUIT) y, al elegir uno, todas sus facturas y
        notas de todas las tandas, con sus documentos. Se busca por el código (p. ej. 100200), el nombre o el CUIT.
        Los códigos de las facturas procesadas antes de la 1.15 se leen de a una factura por CUIT, en segundo plano."""
        if getattr(self, "_v_clientes", None) is not None and self._v_clientes.winfo_exists():
            self._v_clientes.lift()
            if consulta:
                self._v_clientes.buscar(consulta)
            return
        emp = self.emp
        v = self._v_clientes = ctk.CTkToplevel(self, fg_color=FONDO)
        v.title(f"Clientes de {emp.nombre}" if len(self.empresas) > 1 else "Clientes")
        esc = self._escala()
        ancho = min(1400, int(self.winfo_screenwidth() / esc) - 40)
        alto = min(820, int(self.winfo_screenheight() / esc) - 90)
        v.geometry(f"{ancho}x{alto}+10+10")
        v.transient(self)
        v.after(150, lambda: (v.lift(), v.focus_force()))
        if icono().exists():
            v.after(300, lambda: v.iconbitmap(str(icono())))
        estado = {"clientes": [], "elegido": None, "filas": [], "leyendo": False, "vueltas": 0}
        q: queue.Queue = queue.Queue()

        arriba = ctk.CTkFrame(v, fg_color="transparent")
        arriba.pack(fill="x", padx=16, pady=(14, 6))
        ctk.CTkLabel(arriba, text="Buscar cliente", font=_titulo_f(20), text_color=TEXTO).pack(side="left")
        caja = ctk.CTkEntry(arriba, height=_t(44), font=(FUENTE, _t(15)), corner_radius=RADIO - 2, border_width=1,
                            border_color=BORDE, fg_color=BLANCO, text_color=TEXTO,
                            placeholder_text="Código de cliente (por ejemplo 100200), nombre o CUIT")
        caja.pack(side="left", fill="x", expand=True, padx=(14, 0))
        lbl_leyendo = ctk.CTkLabel(v, text="", font=(FUENTE, _t(11)), text_color=GRIS, anchor="w")
        lbl_leyendo.pack(fill="x", padx=18)

        cuerpo = ctk.CTkFrame(v, fg_color="transparent")
        cuerpo.pack(fill="both", expand=True, padx=16, pady=(4, 14))
        cuerpo.grid_columnconfigure(1, weight=1)
        cuerpo.grid_rowconfigure(0, weight=1)

        # --- lista de clientes ---
        izq = ctk.CTkFrame(cuerpo, fg_color=BLANCO, corner_radius=RADIO, border_width=1, border_color=BORDE,
                           width=_t(400))
        izq.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        izq.grid_propagate(False)
        izq.pack_propagate(False)
        lbl_cuantos = ctk.CTkLabel(izq, text="", font=(FUENTE, _t(11)), text_color=GRIS, anchor="w")
        lbl_cuantos.pack(fill="x", padx=14, pady=(10, 2))
        marco_l = tk.Frame(izq, bg=BLANCO)
        marco_l.pack(fill="both", expand=True, padx=6, pady=(0, 8))
        lista = ttk.Treeview(marco_l, columns=("codigo", "nombre", "n"), show="headings", style="F.Treeview",
                             selectmode="browse")
        for col, titulo, ancho, donde in (("codigo", "Código", 90, "w"), ("nombre", "Cliente", 210, "w"),
                                          ("n", "Cant.", 52, "e")):
            lista.heading(col, text=titulo, anchor=donde)
            lista.column(col, width=_t(ancho), anchor=donde, stretch=col == "nombre")
        barra_l = ctk.CTkScrollbar(marco_l, orientation="vertical", command=lista.yview)
        lista.configure(yscrollcommand=barra_l.set)
        barra_l.pack(side="right", fill="y")
        lista.pack(fill="both", expand=True)

        # --- comprobantes del cliente elegido ---
        der = ctk.CTkFrame(cuerpo, fg_color=BLANCO, corner_radius=RADIO, border_width=1, border_color=BORDE)
        der.grid(row=0, column=1, sticky="nsew")
        cab = ctk.CTkFrame(der, fg_color="transparent")
        cab.pack(fill="x", padx=16, pady=(12, 0))
        lbl_nombre = ctk.CTkLabel(cab, text="Elegí un cliente de la lista", font=_titulo_f(20), anchor="w",
                                  text_color=TEXTO)
        lbl_nombre.pack(side="left")
        lbl_datos = ctk.CTkLabel(der, text="", font=(FUENTE, _t(12)), text_color=GRIS, anchor="w", justify="left")
        lbl_datos.pack(fill="x", padx=16)
        botones = ctk.CTkFrame(der, fg_color="transparent")
        botones.pack(fill="x", padx=16, pady=(8, 6))
        periodo = ctk.StringVar(value="Todo")
        sel_periodo = ctk.CTkComboBox(botones, values=["Todo"], variable=periodo, width=_t(150), height=_t(34),
                                      font=(FUENTE, _t(12)), state="readonly", fg_color=BLANCO, border_color=BORDE,
                                      button_color=BORDE, text_color=TEXTO, dropdown_fg_color=BLANCO,
                                      dropdown_text_color=TEXTO, command=lambda _v: pintar_comprobantes())
        ctk.CTkLabel(botones, text="Mes:", font=(FUENTE, _t(12)), text_color=TEXTO).pack(side="left", padx=(0, 6))
        sel_periodo.pack(side="left")
        b_abrir = self._boton(botones, "Abrir PDF", lambda: abrir(), primario=True, ancho=110)
        b_juntar = self._boton(botones, "Juntar en un PDF", lambda: exportar("pdf"), ancho=140)
        b_excel = self._boton(botones, "Pasar a Excel", lambda: exportar("excel"), ancho=120)
        b_codigo = self._boton(botones, "Cambiar código", lambda: cambiar_codigo(), ancho=130)
        for b in (b_codigo, b_excel, b_juntar, b_abrir):
            b.pack(side="right", padx=(6, 0))
        marco_c = tk.Frame(der, bg=BLANCO)
        marco_c.pack(fill="both", expand=True, padx=8, pady=(0, 10))
        cols = (("fecha", "Fecha", 90, "w"), ("numero", "Comprobante", 160, "w"), ("importe", "Importe", 110, "e"),
                ("documentos_asociados", "Documentos", 300, "w"), ("motivo", "Observación", 260, "w"),
                ("tanda", "Tanda", 140, "w"))
        tabla = ttk.Treeview(marco_c, columns=[c for c, *_ in cols], show="headings", style="F.Treeview")
        for col, titulo, ancho, donde in cols:
            tabla.heading(col, text=titulo, anchor=donde)
            tabla.column(col, width=_t(ancho), anchor=donde, stretch=col in ("documentos_asociados", "motivo"))
        barra_c = ctk.CTkScrollbar(marco_c, orientation="vertical", command=tabla.yview)
        tabla.configure(yscrollcommand=barra_c.set)
        barra_c.pack(side="right", fill="y")
        tabla.pack(fill="both", expand=True)
        tabla.bind("<Double-1>", lambda e: abrir())
        lbl_pie = ctk.CTkLabel(der, text="Doble clic en un comprobante (o «Abrir PDF») para verlo con sus documentos.",
                               font=(FUENTE, _t(11)), text_color=GRIS, anchor="w")
        lbl_pie.pack(fill="x", padx=16, pady=(0, 10))

        def cargar() -> None:
            with self._en(emp):
                filas = self._todas_las_facturas()
                d = Directorio(self.salida)
            estado["filas"], estado["dir"] = filas, d
            estado["clientes"] = codigos.armar_clientes(filas, d)
            pintar_lista()

        def pintar_lista() -> None:
            texto = caja.get()
            elegidos = [c for c in estado["clientes"] if c.coincide(texto)]
            # Buscado por código: primero el que coincide exacto.
            elegidos.sort(key=lambda c: (codigos.normal(texto) != codigos.normal(c.codigo)
                                         if texto.strip().isdigit() else 0))
            lista.delete(*lista.get_children())
            for i, c in enumerate(elegidos):
                lista.insert("", "end", iid=str(i), values=((c.codigo + " ?" if c.dudoso else c.codigo) or "—",
                                                            c.nombre, len(c.filas)))
            estado["visibles"] = elegidos
            total = len(estado["clientes"])
            lbl_cuantos.configure(text=(f"{len(elegidos)} de {total} clientes" if texto.strip() else
                                        f"{total} clientes") if total else "Todavía no hay facturas procesadas.")
            actual = estado["elegido"]
            if actual in elegidos:
                lista.selection_set(str(elegidos.index(actual)))
            elif elegidos and (len(elegidos) == 1 or texto.strip().isdigit()):
                lista.selection_set("0")
            elif not elegidos:
                elegir(None)

        def elegir(c) -> None:
            estado["elegido"] = c
            for b in (b_abrir, b_juntar, b_excel, b_codigo):
                b.configure(state="normal" if c else "disabled")
            b_abrir.configure(fg_color=VERDE if c else GRIS_CLARO)  # apagado no tiene que parecer prendido
            if not c:
                lbl_nombre.configure(text="Elegí un cliente de la lista")
                lbl_datos.configure(text="")
                tabla.delete(*tabla.get_children())
                return
            lbl_nombre.configure(text=c.nombre)
            meses = sorted({f.get("fecha", "")[:7] for _, f in c.filas if f.get("fecha")}, reverse=True)
            sel_periodo.configure(values=["Todo"] + [_mes_texto(m) for m in meses])
            if periodo.get() not in sel_periodo.cget("values"):
                periodo.set("Todo")
            pintar_comprobantes()

        def filas_a_la_vista() -> list[tuple[str, dict]]:
            c = estado["elegido"]
            if not c:
                return []
            p = periodo.get()
            return [(t, f) for t, f in c.filas if p == "Todo" or _mes_texto(f.get("fecha", "")[:7]) == p]

        def pintar_comprobantes() -> None:
            c = estado["elegido"]
            filas = filas_a_la_vista()
            tabla.delete(*tabla.get_children())
            for i, (tanda, f) in enumerate(filas):
                fecha = f.get("fecha", "")
                fecha = f"{fecha[8:10]}/{fecha[5:7]}/{fecha[:4]}" if len(fecha) == 10 else fecha
                tabla.insert("", "end", iid=str(i), values=(fecha, f.get("numero", ""), f.get("importe", ""),
                                                            f.get("documentos_asociados", "") or "—",
                                                            f.get("motivo", ""), tanda))
            notas = sum(1 for _, f in filas if _es_nota(f))
            cuits = ", ".join(formatear_cuit(x) for x in c.cuits) or "sin CUIT"
            origen = ("escrito a mano" if any(x in estado["dir"].codigos_a_mano for x in c.cuits) else
                      "para revisar: las facturas no se leyeron igual; si no es, tocá «Cambiar código»"
                      if c.dudoso else "")
            lbl_datos.configure(text=f"Código {c.codigo or 'todavía sin leer'}{f' ({origen})' if origen else ''}"
                                     f"  ·  CUIT {cuits}  ·  {len(filas) - notas} facturas"
                                     + (f" y {notas} notas" if notas else ""))
            if filas:
                tabla.selection_set("0")

        def fila_elegida():
            sel = tabla.selection()
            filas = filas_a_la_vista()
            return filas[int(sel[0])] if sel and int(sel[0]) < len(filas) else None

        def abrir() -> None:
            x = fila_elegida()
            if not x:
                return
            ruta = codigos.ruta_pdf(self.salida, *x)
            if ruta:
                _abrir(ruta)

        def exportar(como: str) -> None:
            c, filas = estado["elegido"], filas_a_la_vista()
            if not c or not filas:
                return
            p = periodo.get()
            nombre = f"{'Todo' if p == 'Todo' else p} ({date.today():%Y-%m-%d})"
            carpeta = codigos.carpeta_cliente(self.salida, c)
            try:
                if como == "excel":
                    destino = carpeta / f"{nombre}.xlsx"
                    codigos.a_excel(c, filas, destino)
                else:
                    destino = carpeta / f"{nombre}.pdf"
                    n, faltan = codigos.juntar_pdf(self.salida, c, filas, destino)
                    if not n:
                        messagebox.showwarning(TITULO, "No se encontró ningún PDF de esos comprobantes.", parent=v)
                        return
                    if faltan:
                        messagebox.showinfo(TITULO, f"Se juntaron {n} comprobantes. No se encontró el PDF de: "
                                                    f"{', '.join(faltan[:10])}{'…' if len(faltan) > 10 else ''}.",
                                            parent=v)
            except OSError as e:
                messagebox.showerror(TITULO, f"No se pudo guardar (¿está abierto en otro programa?):\n{e}", parent=v)
                return
            _abrir(destino)

        def cambiar_codigo() -> None:
            c = estado["elegido"]
            if not c or not c.cuits:
                return
            dlg = ctk.CTkInputDialog(title="Cambiar código",
                                     text=f"Código de cliente de {c.nombre} (como en Tango).\n"
                                          "Dejalo vacío para volver al leído de las facturas.")
            nuevo = dlg.get_input()
            if nuevo is None:
                return
            if nuevo.strip() and not re.fullmatch(r"\s*\d{1,10}\s*", nuevo):
                messagebox.showwarning(TITULO, "El código tiene que ser solo números (por ejemplo 100200).", parent=v)
                return
            d = Directorio(self.salida)
            for cuit in c.cuits:
                d.poner_codigo_a_mano(cuit, nuevo)
            d.guardar()
            estado["elegido"] = None
            cargar()
            caja.delete(0, "end")
            if nuevo.strip():
                caja.insert(0, codigos.normal(nuevo))
            pintar_lista()

        def leer_viejas() -> None:
            """Lee el código de una o dos facturas por CUIT de las tandas de antes (en segundo plano)."""
            faltan = codigos.pendientes(estado["filas"], estado["dir"], por_cuit=3)
            if not faltan or estado["leyendo"] or estado["vueltas"] >= 3:
                return
            estado["leyendo"], estado["vueltas"] = True, estado["vueltas"] + 1
            salida, filas = self.salida, {(t, f.get("numero")): f for t, f in estado["filas"]}
            idioma = emp.cfg.idioma_ocr

            def hilo():
                d = Directorio(salida)
                for i, (cuit, num, tanda) in enumerate(faltan, 1):
                    if not v.winfo_exists():
                        break
                    q.put(("avance", (i, len(faltan))))
                    ruta = codigos.ruta_pdf(salida, tanda, filas[(tanda, num)])
                    try:
                        cod = codigos.leer_de_pdf(ruta, idioma) if ruta and ruta.is_file() else None
                    except Exception:
                        cod = None
                    d.anotar_intento(cuit, num)
                    d.anotar_codigo(cuit, num, cod)
                    if i % 5 == 0 or i == len(faltan):
                        d.guardar()
                        q.put(("listo", None))
                d.guardar()
                q.put(("fin", None))
            threading.Thread(target=hilo, daemon=True).start()

        def revisar_cola() -> None:
            if not v.winfo_exists():
                return
            try:
                while True:
                    tipo, dato = q.get_nowait()
                    if tipo == "avance":
                        lbl_leyendo.configure(text=f"Leyendo el código de cliente de las facturas de antes: "
                                                   f"{dato[0]} de {dato[1]} (se puede usar igual mientras tanto)")
                    elif tipo in ("listo", "fin"):
                        elegido = estado["elegido"]
                        cargar()
                        if elegido:  # sigue elegido el mismo cliente (ahora quizá con código)
                            estado["elegido"] = next((c for c in estado["clientes"]
                                                      if set(c.cuits) & set(elegido.cuits)), None)
                            pintar_lista()
                        if tipo == "fin":
                            estado["leyendo"] = False
                            lbl_leyendo.configure(text="")
                            leer_viejas()  # los que siguen sin código: con otras facturas suyas
            except queue.Empty:
                pass
            v.after(300, revisar_cola)

        def al_escribir(_e=None) -> None:
            if estado.get("pendiente"):
                v.after_cancel(estado["pendiente"])
            estado["pendiente"] = v.after(250, pintar_lista)

        caja.bind("<KeyRelease>", al_escribir)
        caja.bind("<Return>", lambda e: pintar_lista())
        lista.bind("<<TreeviewSelect>>", lambda e: elegir(estado["visibles"][int(lista.selection()[0])])
                   if lista.selection() else None)

        def buscar(texto: str) -> None:
            caja.delete(0, "end")
            caja.insert(0, texto)
            pintar_lista()
        v.buscar = buscar
        cargar()
        elegir(None)
        if consulta:
            buscar(consulta)
        caja.focus_set()
        revisar_cola()
        v.after(800, leer_viejas)

    # ================= actualizar el programa sin entrar a GitHub =================
    def _buscar_version(self) -> None:
        """Consulta en segundo plano qué versión está publicada (solo el número; no se manda nada)."""
        def hilo():
            v = actualizar.version_publicada()
            if actualizar.hay_nueva(v):
                self.mensajes.put(("version", v))
        threading.Thread(target=hilo, daemon=True).start()
        self.after(6 * 3600 * 1000, self._buscar_version)  # si la ventana queda abierta días, vuelve a mirar

    def _poner_boton_actualizar(self) -> None:
        v = getattr(self, "_version_nueva", None)
        if not v or getattr(self, "_cab", None) is None or not self._cab.winfo_exists():
            return
        if self.btn_actualizar is not None and self.btn_actualizar.winfo_exists():
            self.btn_actualizar.configure(text=f"Actualizar a {v}")
            return
        self.btn_actualizar = self._boton(self._cab, f"Actualizar a {v}", self._actualizar, primario=True,
                                     ancho=150, alto=32, chico=True)
        self.btn_actualizar.pack(side="right", padx=(10, 0), before=self.btn_config)

    def cola_pendiente(self) -> bool:
        return any(e.cola_tandas for e in self.empresas.values())

    def _ofrecer_actualizacion(self) -> None:
        """Si hay una versión nueva, pregunta una vez (por versión y por vez que se abre el programa) si se
        actualiza ahora, para no depender de que alguien vea el botón. Mientras se procesa no molesta:
        pregunta al terminar. Si dice que no, el botón «Actualizar a X» queda arriba."""
        v = getattr(self, "_version_nueva", None)
        if not v or v == getattr(self, "_ofrecida", None) or actualizar.se_puede():
            return
        if self.trabajando or self.cola_pendiente():
            return
        self._ofrecida = v
        if messagebox.askyesno(
                TITULO, f"Hay una versión nueva del programa: la {v} (ahora tenés la {__version__}).\n\n"
                        "Si tocás «Sí», el programa se cierra, se abre una ventana negra que baja lo nuevo "
                        "(necesita internet) y al terminar se vuelve a abrir solo. Los escaneos, los resultados "
                        "y la configuración no se tocan.\n\n¿Actualizar ahora?\n"
                        f"(Si tocás «No», podés hacerlo después con el botón «Actualizar a {v}» de arriba.)"):
            self._actualizar(preguntar=False)

    def _actualizar(self, preguntar: bool = True) -> None:
        motivo = actualizar.se_puede()
        if motivo:
            messagebox.showinfo(TITULO, motivo)
            return
        if self.trabajando:
            messagebox.showinfo(TITULO, f"Se está procesando «{self.trabajando}». Actualizá cuando termine "
                                        "(o tocá Detener).")
            return
        v = getattr(self, "_version_nueva", None) or "nueva"
        if preguntar and not messagebox.askyesno(
                TITULO, f"Hay una versión nueva del programa ({v}; ahora tenés la {__version__}).\n\n"
                        "El programa se cierra, se abre una ventana negra que baja lo nuevo (necesita internet) "
                        "y al terminar se vuelve a abrir solo. Los escaneos, los resultados y la configuración "
                        "no se tocan.\n\n¿Actualizar ahora?"):
            return
        try:
            actualizar.lanzar()
        except OSError as e:
            messagebox.showerror(TITULO, f"No se pudo empezar la actualización: {e}")
            return
        self._guardar_preferencias()
        self.destroy()

    def _cerrar(self) -> None:
        if self.trabajando and not messagebox.askyesno(
                TITULO, f"Se está procesando «{self.trabajando}». Si cerrás ahora, se va a procesar de nuevo "
                        "la próxima vez que abras el programa.\n\n¿Cerrar igual?"):
            return
        self.destroy()


def main() -> None:
    if sys.stdout is None:  # con pythonw no hay consola
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    try:  # que la barra de tareas muestre el ícono del clasificador y no el de Python
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Song.ClasificadorComprobantes")
    except Exception:
        pass
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("green")
    App().mainloop()


if __name__ == "__main__":
    main()
