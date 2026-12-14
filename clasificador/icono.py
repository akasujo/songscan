"""Cambiar el ícono del clasificador por cualquier imagen (PNG, JPG, ICO…).

    python -m clasificador.icono "C:/ruta/logo.png"      (o arrastrar la imagen sobre cambiar_icono.bat)

Guarda icono.ico en la carpeta del programa y actualiza los accesos directos del escritorio y del inicio.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PIL import Image

from .config import RAIZ

TAMANIOS = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
NOMBRE_ACCESO = "Clasificador de comprobantes.lnk"


def crear_icono(imagen: Path, destino: Path = RAIZ / "icono.ico") -> Path:
    img = Image.open(imagen).convert("RGBA")
    lado = max(img.size)  # se centra en un cuadrado transparente, sin deformar
    cuadrado = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
    cuadrado.paste(img, ((lado - img.width) // 2, (lado - img.height) // 2))
    cuadrado.resize((256, 256), Image.LANCZOS).save(destino, sizes=TAMANIOS)
    return destino


def actualizar_accesos(ico: Path) -> list[Path]:
    """Cambia el ícono de los accesos directos que existan (escritorio e inicio de Windows)."""
    lugares = [Path(os.environ.get("USERPROFILE", "")) / "Desktop",
               Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"]
    hechos = []
    for carpeta in lugares:
        acceso = carpeta / NOMBRE_ACCESO
        if acceso.exists():
            ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{acceso}');"
                  f"$s.IconLocation='{ico}';$s.Save()")
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=False)
            hechos.append(acceso)
    return hechos


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print("Arrastrá una imagen (PNG, JPG o ICO) sobre cambiar_icono.bat.")
        return 1
    imagen = Path(args[0].strip('"'))
    try:
        ico = crear_icono(imagen)
    except Exception as e:
        print(f"No se pudo usar «{imagen.name}» como ícono: {e}")
        return 1
    accesos = actualizar_accesos(ico)
    print(f"Listo: nuevo ícono en {ico}.")
    print("Se actualizaron: " + (", ".join(a.parent.name for a in accesos) if accesos else "ningún acceso directo"))
    print("Si en el escritorio sigue el ícono viejo, esperá unos segundos o tocá F5 sobre el escritorio.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
