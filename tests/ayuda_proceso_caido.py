"""Para test_escaneo_resiliente: un «análisis» falso que mata su proceso con ciertas hojas."""
import os

from clasificador.modelos import Pagina


def trabajo(args):
    ruta, pagina, rel, hash_, carpeta, cfg = args
    if pagina == 1 or os.environ.get("CAER_SIEMPRE") == "1" and pagina >= 0 and not _en_principal():
        os._exit(3)  # como un lector que se rompe: el proceso muere sin avisar
    p = Pagina(archivo=rel, pagina=pagina, hash=hash_, carpeta=carpeta)
    p.tipo = "parte"
    return p


def _en_principal() -> bool:
    import multiprocessing as mp
    return mp.current_process().name == "MainProcess"


def trabajo_bien(args):
    """Para probar «Detener»: un análisis falso que no se cae."""
    ruta, pagina, rel, hash_, carpeta, cfg = args
    p = Pagina(archivo=rel, pagina=pagina, hash=hash_, carpeta=carpeta)
    p.tipo = "parte"
    return p
