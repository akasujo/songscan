"""CUIT: control del dígito verificador y búsqueda en texto leído por OCR."""
from __future__ import annotations

import re

_PESOS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
_CUIT = re.compile(r"(?<!\d)(\d{2})\s*[-–.]?\s*(\d{8})\s*[-–.]?\s*(\d)(?!\d)")


def cuit_valido(cuit: str | None) -> bool:
    """Controla el dígito verificador: un CUIT mal leído por OCR casi nunca lo cumple."""
    d = re.sub(r"\D", "", cuit or "")
    if len(d) != 11 or d[:2] not in ("20", "23", "24", "25", "26", "27", "30", "33", "34"):
        return False
    resto = sum(int(a) * b for a, b in zip(d, _PESOS)) % 11
    verificador = 0 if resto == 0 else 9 if resto == 1 else 11 - resto
    return verificador == int(d[10])


def buscar_cuits(texto: str) -> list[str]:
    """CUIT válidos que aparecen en el texto, en orden y sin repetir."""
    out = []
    for m in _CUIT.finditer(texto or ""):
        c = "".join(m.groups())
        if cuit_valido(c) and c not in out:
            out.append(c)
    return out


def formatear_cuit(cuit: str) -> str:
    d = re.sub(r"\D", "", cuit)
    return f"{d[:2]}-{d[2:10]}-{d[10:]}" if len(d) == 11 else cuit
