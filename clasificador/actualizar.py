"""Actualizar el programa desde la ventana, sin entrar a GitHub.

Solo se consulta el número de versión publicado (un archivo de texto del repositorio público): no se manda
ningún dato de la empresa. Se puede apagar con `buscar_actualizaciones: false` en config.yaml.
La actualización la hace `actualizar.bat` (el mismo camino que «Instalar songscan.bat»): espera que se cierre
la ventana, baja lo nuevo sin tocar config.yaml ni los escaneos, instala lo que falte y vuelve a abrir.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

from . import __version__
from .config import RAIZ

URL_VERSION = "https://raw.githubusercontent.com/akasujo/songscan/main/clasificador/__init__.py"
BAT = RAIZ / "actualizar.bat"


def numero(version: str) -> tuple[int, ...]:
    """«1.13.1» → (1, 13, 1). Lo que no es número cuenta como 0."""
    return tuple(int(x) if x.isdigit() else 0 for x in version.strip().split("."))


def leer_version(texto: str) -> str | None:
    m = re.search(r"""__version__\s*=\s*["']([\d.]+)["']""", texto)
    return m.group(1) if m else None


def version_publicada(timeout: float = 6) -> str | None:
    """La versión que está en GitHub, o None si no hay internet o no se pudo leer (nunca falla)."""
    try:
        pedido = urllib.request.Request(URL_VERSION, headers={"User-Agent": "songscan"})
        with urllib.request.urlopen(pedido, timeout=timeout) as r:
            return leer_version(r.read(20000).decode("utf-8", "replace"))
    except Exception:
        return None


def hay_nueva(publicada: str | None, actual: str = __version__) -> bool:
    return bool(publicada) and numero(publicada) > numero(actual)


def se_puede() -> str | None:
    """None si se puede actualizar desde la ventana; si no, el motivo en castellano simple."""
    if os.name != "nt":
        return "La actualización desde la ventana es para Windows."
    if not BAT.exists():
        return f"Falta {BAT.name} en la carpeta del programa. Actualizar con «Instalar songscan.bat»."
    return None


def lanzar() -> None:
    """Abre la ventana negra que actualiza. Quien llama tiene que cerrar el programa enseguida."""
    import shutil
    import tempfile
    # Se corre una copia: la actualización reemplaza actualizar.bat y cmd lee el archivo mientras lo ejecuta.
    copia = Path(tempfile.gettempdir()) / "songscan_actualizar.bat"
    shutil.copyfile(BAT, copia)
    banderas = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    subprocess.Popen(["cmd", "/c", str(copia), str(os.getpid()), str(RAIZ)], cwd=tempfile.gettempdir(),
                     creationflags=banderas, close_fds=True)


if __name__ == "__main__":  # python -m clasificador.actualizar → dice si hay versión nueva
    v = version_publicada()
    print(f"Instalada: {__version__}  ·  Publicada: {v or 'no se pudo consultar'}")
    sys.exit(0 if v else 1)
