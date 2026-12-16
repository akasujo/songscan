"""Arranque de la ventana para el acceso directo (pythonw, sin consola).

Con pythonw, si algo falla al abrir no se ve nada: la ventana simplemente no aparece. Acá se atrapa
cualquier error, se guarda en «error_al_abrir.txt» (carpeta del programa) y se muestra en un cartel.
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

ARCHIVO_ERROR = Path(__file__).resolve().parent.parent / "error_al_abrir.txt"


def _cartel(texto: str) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, texto, "Clasificador de comprobantes", 0x10)
        return
    except Exception:
        pass
    try:
        import tkinter
        from tkinter import messagebox
        raiz = tkinter.Tk()
        raiz.withdraw()
        messagebox.showerror("Clasificador de comprobantes", texto)
        raiz.destroy()
    except Exception:
        print(texto, file=sys.__stderr__ or sys.stderr)


def main() -> int:
    try:
        from .app import main as abrir_ventana
        abrir_ventana()
        return 0
    except Exception:
        detalle = traceback.format_exc()
        try:
            ARCHIVO_ERROR.write_text(detalle, encoding="utf-8")
            donde = f"\n\nEl detalle quedó en:\n{ARCHIVO_ERROR}"
        except OSError:
            donde = ""
        _cartel("El programa no pudo abrirse.\n\nProbá volver a hacer doble clic en «Instalar songscan.bat». "
                "Si sigue igual, mandá una foto de este cartel." + donde + "\n\n" + detalle[-1200:])
        return 1


if __name__ == "__main__":
    sys.exit(main())
