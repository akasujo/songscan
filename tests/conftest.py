import os
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

# Carpeta con los escaneos de muestra (NO se suben al repositorio).
# Por defecto tests/muestras/, o la que indique la variable SONGSCAN_MUESTRAS.
MUESTRAS = Path(os.environ.get("SONGSCAN_MUESTRAS", RAIZ / "tests" / "muestras"))


def pytest_configure(config):
    config.addinivalue_line("markers", "aceptacion: pruebas con los escaneos reales (lentas)")


@pytest.fixture(scope="session")
def muestras() -> Path:
    return MUESTRAS
