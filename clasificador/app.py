"""Ventana del clasificador: elegir tandas de escaneo, procesarlas y revisar el resultado.

Se abre con  pythonw -m clasificador.app  (o con el acceso directo del escritorio).
Usa el mismo procesamiento que la línea de comandos: nunca toca los escaneos originales.
"""
from __future__ import annotations

import csv
import json
import os
import queue
import shutil
import sys
import threading
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .config import RAIZ, cargar_config
from .procesar import MANIFIESTO, procesar_lote

PREFERENCIAS = RAIZ / "preferencias.json"
LEEME = "LEEME - Problemas de cada factura.txt"
TITULO = "Clasificador de comprobantes"

COLUMNAS = (  # (columna de indice.csv, título, ancho)
    ("numero", "Factura", 120), ("cliente", "Cliente", 150), ("sucursal", "Sucursal", 150),
    ("fecha", "Fecha", 85), ("importe", "Importe", 100), ("documentos_asociados", "Documentos", 260),
    ("estado", "Estado", 75), ("motivo", "Motivo / observación", 340),
)


def _leer_json(ruta: Path) -> dict:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _abrir(ruta: Path) -> None:
    """Abre un archivo o carpeta con el programa que tenga asignado Windows."""
    if not ruta.exists():
        messagebox.showwarning(TITULO, f"No existe:\n{ruta}")
        return
    if hasattr(os, "startfile"):
        os.startfile(ruta)  # type: ignore[attr-defined]
    else:  # solo para probar fuera de Windows
        import subprocess
        subprocess.Popen(["xdg-open", str(ruta)])


def _importe_num(texto: str) -> float:
    try:
        return float(texto.replace(".", "").replace(",", "."))
    except ValueError:
        return 0.0


class App:
    def __init__(self, raiz: tk.Tk):
        self.raiz = raiz
        self.cfg = cargar_config()
        pref = _leer_json(PREFERENCIAS)
        self.madre = tk.StringVar(value=pref.get("madre") or str(self.cfg.carpeta_madre or ""))
        self.salida = tk.StringVar(value=pref.get("salida") or str(self.cfg.carpeta_salida or ""))
        self.filtro = tk.StringVar(value="Todas")
        self.buscar = tk.StringVar()
        self.estado = tk.StringVar(value="Listo.")
        self.cola: queue.Queue = queue.Queue()
        self.trabajando = False
        self.filas: list[dict] = []
        self.lote_actual: str | None = None
        self.orden = ("numero", False)

        raiz.title(TITULO)
        raiz.geometry("1280x760")
        raiz.minsize(980, 560)
        self._armar()
        self.actualizar_lotes()
        raiz.after(100, self._revisar_cola)

    # ---------- armado de la ventana ----------
    def _armar(self) -> None:
        r = self.raiz
        arriba = ttk.Frame(r, padding=(10, 8))
        arriba.pack(fill="x")
        for fila, (texto, var) in enumerate((("Carpeta de escaneos:", self.madre),
                                             ("Carpeta de resultados:", self.salida))):
            ttk.Label(arriba, text=texto).grid(row=fila, column=0, sticky="w", pady=2)
            ttk.Entry(arriba, textvariable=var, state="readonly").grid(row=fila, column=1, sticky="ew", padx=6)
            ttk.Button(arriba, text="Cambiar…", command=lambda v=var: self.elegir_carpeta(v)).grid(row=fila, column=2)
            ttk.Button(arriba, text="Abrir", command=lambda v=var: _abrir(Path(v.get()))).grid(row=fila, column=3, padx=(4, 0))
        arriba.columnconfigure(1, weight=1)

        panel = ttk.PanedWindow(r, orient="horizontal")
        panel.pack(fill="both", expand=True, padx=10)

        # Izquierda: tandas de escaneo
        izq = ttk.Labelframe(panel, text="Tandas de escaneo", padding=6)
        panel.add(izq, weight=1)
        self.lotes = ttk.Treeview(izq, columns=("pdf", "estado"), show="tree headings", selectmode="extended", height=18)
        self.lotes.heading("#0", text="Tanda")
        self.lotes.heading("pdf", text="PDF")
        self.lotes.heading("estado", text="Estado")
        self.lotes.column("#0", width=210)
        self.lotes.column("pdf", width=45, anchor="e")
        self.lotes.column("estado", width=120)
        self.lotes.tag_configure("pendiente", foreground="#9a5b00")
        self.lotes.pack(fill="both", expand=True)
        self.lotes.bind("<<TreeviewSelect>>", lambda e: self._lote_elegido())
        self.lotes.bind("<Double-1>", lambda e: self.procesar(seleccion=True))
        botones = ttk.Frame(izq)
        botones.pack(fill="x", pady=(6, 0))
        self.botones_proceso = []
        for texto, cmd in (("Procesar seleccionadas", lambda: self.procesar(seleccion=True)),
                           ("Procesar todas las pendientes", lambda: self.procesar(seleccion=False)),
                           ("Rehacer seleccionadas", lambda: self.procesar(seleccion=True, forzar=True)),
                           ("Nueva tanda desde archivos…", self.nueva_tanda),
                           ("Actualizar lista", self.actualizar_lotes)):
            b = ttk.Button(botones, text=texto, command=cmd)
            b.pack(fill="x", pady=1)
            self.botones_proceso.append(b)

        # Derecha: resultado
        der = ttk.Frame(panel)
        panel.add(der, weight=4)
        self.titulo_lote = ttk.Label(der, text="Elegí una tanda a la izquierda", font=("Segoe UI", 11, "bold"))
        self.titulo_lote.pack(anchor="w", pady=(4, 0))
        self.resumen = ttk.Label(der, text="")
        self.resumen.pack(anchor="w", pady=(0, 4))

        self.pestanas = ttk.Notebook(der)
        self.pestanas.pack(fill="both", expand=True)

        tab_f = ttk.Frame(self.pestanas, padding=4)
        self.pestanas.add(tab_f, text="Facturas")
        barra = ttk.Frame(tab_f)
        barra.pack(fill="x", pady=(0, 4))
        ttk.Label(barra, text="Mostrar:").pack(side="left")
        cb = ttk.Combobox(barra, textvariable=self.filtro, state="readonly", width=16,
                          values=("Todas", "Con problemas", "Con documentos", "Sin documentos"))
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self._llenar_facturas())
        ttk.Label(barra, text="Buscar:").pack(side="left", padx=(10, 0))
        e = ttk.Entry(barra, textvariable=self.buscar, width=28)
        e.pack(side="left", padx=4)
        self.buscar.trace_add("write", lambda *_: self._llenar_facturas())
        for texto, cmd in (("Abrir índice en Excel", self.abrir_indice),
                           ("Abrir carpeta del resultado", self.abrir_resultado),
                           ("Abrir PDF", self.abrir_pdf)):
            ttk.Button(barra, text=texto, command=cmd).pack(side="right", padx=2)

        marco = ttk.Frame(tab_f)
        marco.pack(fill="both", expand=True)
        self.tabla = ttk.Treeview(marco, columns=[c for c, _, _ in COLUMNAS], show="headings")
        for col, titulo, ancho in COLUMNAS:
            self.tabla.heading(col, text=titulo, command=lambda c=col: self._ordenar(c))
            self.tabla.column(col, width=ancho, anchor="e" if col == "importe" else "w", stretch=col == "motivo")
        self.tabla.tag_configure("problema", background="#fde2e1")
        self.tabla.tag_configure("sin", background="#fff6d6")
        sy = ttk.Scrollbar(marco, orient="vertical", command=self.tabla.yview)
        sx = ttk.Scrollbar(marco, orient="horizontal", command=self.tabla.xview)
        self.tabla.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.tabla.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        marco.rowconfigure(0, weight=1)
        marco.columnconfigure(0, weight=1)
        self.tabla.bind("<Double-1>", lambda e: self.abrir_pdf())
        self.tabla.bind("<Return>", lambda e: self.abrir_pdf())
        ttk.Label(tab_f, text="Doble clic en una factura para abrir su PDF.  Rojo: con problemas (carpeta Otros).  "
                              "Amarillo: sin documentos.", foreground="#555").pack(anchor="w", pady=(4, 0))

        self.texto_problemas = self._pestana_texto("Problemas y avisos")
        self.texto_registro = self._pestana_texto("Registro")

        abajo = ttk.Frame(r, padding=(10, 6))
        abajo.pack(fill="x")
        self.barra = ttk.Progressbar(abajo, mode="determinate", length=260)
        self.barra.pack(side="right")
        ttk.Label(abajo, textvariable=self.estado).pack(side="left")

    def _pestana_texto(self, titulo: str) -> tk.Text:
        marco = ttk.Frame(self.pestanas, padding=4)
        self.pestanas.add(marco, text=titulo)
        t = tk.Text(marco, wrap="word", font=("Consolas", 10), state="disabled")
        s = ttk.Scrollbar(marco, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=s.set)
        t.pack(side="left", fill="both", expand=True)
        s.pack(side="right", fill="y")
        return t

    @staticmethod
    def _poner_texto(t: tk.Text, contenido: str, agregar: bool = False) -> None:
        t.configure(state="normal")
        if not agregar:
            t.delete("1.0", "end")
        t.insert("end", contenido)
        t.see("end" if agregar else "1.0")
        t.configure(state="disabled")

    # ---------- carpetas y tandas ----------
    def _guardar_preferencias(self) -> None:
        PREFERENCIAS.write_text(json.dumps({"madre": self.madre.get(), "salida": self.salida.get()},
                                           ensure_ascii=False, indent=1), encoding="utf-8")

    def elegir_carpeta(self, var: tk.StringVar) -> None:
        nueva = filedialog.askdirectory(initialdir=var.get() or "C:/", title="Elegir carpeta")
        if nueva:
            var.set(str(Path(nueva)))
            self._guardar_preferencias()
            self.actualizar_lotes()

    def _destino(self, lote: str) -> Path:
        return Path(self.salida.get()) / lote

    def actualizar_lotes(self) -> None:
        sel = set(self.lotes.selection())
        self.lotes.delete(*self.lotes.get_children())
        madre = Path(self.madre.get())
        if not madre.is_dir():
            self.estado.set(f"No existe la carpeta de escaneos: {madre}")
            return
        sueltos = [p for p in madre.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"]
        for carpeta in sorted((p for p in madre.iterdir() if p.is_dir()), key=lambda p: p.name.lower()):
            n = sum(1 for p in carpeta.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
            man = _leer_json(self._destino(carpeta.name) / MANIFIESTO)
            if not man:
                estado, tag = "Sin procesar", "pendiente"
            elif len(man.get("hashes", [])) < n:
                estado, tag = "Hay archivos nuevos", "pendiente"
            else:
                estado, tag = "Procesada", ""
            self.lotes.insert("", "end", iid=carpeta.name, text=carpeta.name, values=(n, estado), tags=(tag,))
        for iid in sel:
            if self.lotes.exists(iid):
                self.lotes.selection_add(iid)
        if sueltos:
            self.estado.set(f"Atención: hay {len(sueltos)} PDF sueltos en la carpeta de escaneos. "
                            "No se procesan: ponelos en una subcarpeta (una por tanda).")
        elif not self.lotes.get_children():
            self.estado.set("No hay tandas. Creá una subcarpeta por tanda o usá «Nueva tanda desde archivos…».")

    def nueva_tanda(self) -> None:
        madre = Path(self.madre.get())
        if not madre.is_dir():
            messagebox.showwarning(TITULO, "Primero elegí una carpeta de escaneos que exista.")
            return
        archivos = filedialog.askopenfilenames(title="Elegir los PDF escaneados de la tanda",
                                               filetypes=[("PDF", "*.pdf")])
        if not archivos:
            return
        nombre = simpledialog.askstring(TITULO, "Nombre de la tanda (por ejemplo: Reclamo cencosud DIC 26):",
                                        parent=self.raiz)
        if not nombre or not nombre.strip():
            return
        nombre = "".join(c for c in nombre.strip() if c not in '<>:"/\\|?*')
        destino = madre / nombre
        destino.mkdir(exist_ok=True)
        copiados = 0
        for a in archivos:
            origen = Path(a)
            dst = destino / origen.name
            if dst.exists():  # nunca pisar un escaneo
                continue
            shutil.copy2(origen, dst)  # se copia: el archivo elegido queda como estaba
            copiados += 1
        self.actualizar_lotes()
        if self.lotes.exists(nombre):
            self.lotes.selection_set(nombre)
        self.estado.set(f"Se copiaron {copiados} PDF a la tanda «{nombre}». Ahora podés procesarla.")

    # ---------- procesamiento ----------
    def procesar(self, seleccion: bool, forzar: bool = False) -> None:
        if self.trabajando:
            return
        salida = Path(self.salida.get())
        if not self.salida.get():
            messagebox.showwarning(TITULO, "Elegí la carpeta de resultados.")
            return
        if seleccion:
            lotes = list(self.lotes.selection())
            if not lotes:
                messagebox.showinfo(TITULO, "Elegí una o más tandas de la lista.")
                return
        else:
            lotes = [i for i in self.lotes.get_children() if "pendiente" in self.lotes.item(i, "tags")]
            if not lotes:
                messagebox.showinfo(TITULO, "No hay tandas pendientes: todas están procesadas.")
                return
        if forzar and not messagebox.askyesno(
                TITULO, "Se van a rehacer los PDF de las tandas elegidas (los escaneos originales no se tocan). "
                        "¿Seguir?"):
            return
        madre = Path(self.madre.get())
        self.trabajando = True
        for b in self.botones_proceso:
            b.state(["disabled"])
        self._poner_texto(self.texto_registro, "")
        self.pestanas.select(2)
        threading.Thread(target=self._trabajo, args=([madre / l for l in lotes], salida, forzar),
                         daemon=True).start()

    def _trabajo(self, lotes: list[Path], salida: Path, forzar: bool) -> None:
        aviso = lambda m: self.cola.put(("log", m))
        ultimo = None
        for i, lote in enumerate(lotes, 1):
            self.cola.put(("estado", f"Procesando «{lote.name}» ({i} de {len(lotes)})…"))
            self.cola.put(("progreso", (0, 1)))
            aviso(f"== Tanda: {lote.name}")
            try:
                procesar_lote(lote, salida, self.cfg, forzar=forzar, aviso=aviso,
                              progreso=lambda h, t: self.cola.put(("progreso", (h, t))))
                ultimo = lote.name
            except Exception as e:  # una tanda con problemas no frena a las demás
                aviso(f"ERROR en «{lote.name}»: {e}\n{traceback.format_exc()}")
        self.cola.put(("fin", ultimo))

    def _revisar_cola(self) -> None:
        try:
            while True:
                tipo, dato = self.cola.get_nowait()
                if tipo == "log":
                    self._poner_texto(self.texto_registro, dato + "\n", agregar=True)
                elif tipo == "estado":
                    self.estado.set(dato)
                elif tipo == "progreso":
                    hechas, total = dato
                    self.barra.configure(maximum=max(total, 1), value=hechas)
                    if total > 1:
                        self.estado.set(f"Analizando páginas: {hechas} de {total}…")
                elif tipo == "fin":
                    self.trabajando = False
                    for b in self.botones_proceso:
                        b.state(["!disabled"])
                    self.barra.configure(value=0)
                    self.estado.set("Terminado.")
                    self.actualizar_lotes()
                    if dato and self.lotes.exists(dato):
                        self.lotes.selection_set(dato)
                        self.pestanas.select(0)
        except queue.Empty:
            pass
        self.raiz.after(100, self._revisar_cola)

    # ---------- resultado de una tanda ----------
    def _lote_elegido(self) -> None:
        sel = self.lotes.selection()
        if len(sel) != 1:
            return
        self.lote_actual = sel[0]
        destino = self._destino(self.lote_actual)
        self.titulo_lote.configure(text=self.lote_actual)
        self.filas = []
        indice = destino / "indice.csv"
        if indice.exists():
            with open(indice, encoding="utf-8-sig", newline="") as fh:
                self.filas = list(csv.DictReader(fh, delimiter=";"))
        if self.filas:
            con = sum(1 for f in self.filas if f["estado"] == "OK" and f["documentos_asociados"])
            sin = sum(1 for f in self.filas if f["estado"] == "OK" and not f["documentos_asociados"])
            prob = sum(1 for f in self.filas if f["estado"] != "OK")
            self.resumen.configure(text=f"{len(self.filas)} facturas:  {con} con documentos,  {sin} sin documentos,  "
                                        f"{prob} con problemas")
        else:
            self.resumen.configure(text="Todavía no se procesó. Usá «Procesar seleccionadas».")
        self._llenar_facturas()
        leeme = destino / LEEME
        self._poner_texto(self.texto_problemas,
                          leeme.read_text(encoding="utf-8-sig", errors="replace") if leeme.exists()
                          else "Sin problemas ni avisos." if self.filas else "")
        log = destino / "log.txt"
        if not self.trabajando:
            self._poner_texto(self.texto_registro,
                              log.read_text(encoding="utf-8-sig", errors="replace") if log.exists() else "")

    def _llenar_facturas(self) -> None:
        self.tabla.delete(*self.tabla.get_children())
        filtro, texto = self.filtro.get(), self.buscar.get().strip().lower()
        col, inv = self.orden
        filas = sorted(self.filas, key=(lambda f: _importe_num(f[col])) if col == "importe" else
                       (lambda f: f.get(col, "").lower()), reverse=inv)
        for i, f in enumerate(filas):
            problema = f["estado"] != "OK"
            if filtro == "Con problemas" and not problema:
                continue
            if filtro == "Con documentos" and (problema or not f["documentos_asociados"]):
                continue
            if filtro == "Sin documentos" and (problema or f["documentos_asociados"]):
                continue
            if texto and texto not in " ".join(f.values()).lower():
                continue
            tag = "problema" if problema else "" if f["documentos_asociados"] else "sin"
            valores = [f.get(c, "") if c != "estado" else ("Problema" if problema else "OK") for c, _, _ in COLUMNAS]
            self.tabla.insert("", "end", iid=str(self.filas.index(f)), values=valores, tags=(tag,))

    def _ordenar(self, col: str) -> None:
        actual, inv = self.orden
        self.orden = (col, not inv if col == actual else False)
        self._llenar_facturas()

    def abrir_pdf(self) -> None:
        sel = self.tabla.selection()
        if not sel or not self.lote_actual:
            messagebox.showinfo(TITULO, "Elegí una factura de la lista.")
            return
        for iid in sel[:5]:
            ruta = self.filas[int(iid)].get("ruta_salida", "")
            if ruta:
                _abrir(self._destino(self.lote_actual) / ruta)

    def abrir_resultado(self) -> None:
        if self.lote_actual:
            _abrir(self._destino(self.lote_actual))

    def abrir_indice(self) -> None:
        if self.lote_actual:
            _abrir(self._destino(self.lote_actual) / "indice.csv")


def main() -> None:
    if sys.stdout is None:  # con pythonw no hay consola
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    try:  # letra nítida en pantallas con escala
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    raiz = tk.Tk()
    estilo = ttk.Style(raiz)
    if "vista" in estilo.theme_names():
        estilo.theme_use("vista")
    estilo.configure("Treeview", rowheight=24)
    App(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    main()
