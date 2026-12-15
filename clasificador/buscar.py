"""Búsqueda de la ventana: si una fila del índice corresponde a lo que se escribió (sin tkinter, se puede probar)."""
from __future__ import annotations

import re


def coincide(f: dict, consulta: str) -> str | None:
    """Devuelve qué coincidió ("factura", "documento", "texto"…) o None."""
    q = consulta.strip().lower()
    # El número también se acepta como sale en Tango o en la factura: "A0001200048594", "FAC A 0012-00048594".
    q_num = re.sub(r"^(?:(?:fac\w*|nc|nd|n\.?\s?c\.?|n\.?\s?d\.?)\s*)?[abcem]?\s*(?=\d)", "", q)
    digitos = re.sub(r"\D", "", q_num)
    if digitos and re.fullmatch(r"[\d\s.\-/]+", q_num):  # se buscó un número
        d = digitos.lstrip("0") or "0"
        if len(d) < 3:
            return None
        if re.sub(r"\D", "", f.get("numero", "")).endswith(d):
            return "factura"
        m = re.search(r"Corrige la factura (\S+)", f.get("motivo", ""))
        if m and re.sub(r"\D", "", m.group(1)).endswith(d):  # una NC/ND suelta de esa factura
            return "nota de la factura"
        for campo, que in (("remitos", "remito"), ("documentos_asociados", "documento"),
                           ("numero_anotado_por_cliente", "documento"), ("orden_compra", "orden de compra")):
            for num in re.findall(r"\d[\d\-./]*\d|\d", f.get(campo, "")):
                n = re.sub(r"\D", "", num)
                if n.endswith(d) or (len(d) >= 6 and d in n):
                    return que
        if re.sub(r"\D", "", f.get("importe", "")) == digitos:
            return "importe"
        return None
    texto = " ".join(f.values()).lower()
    return "texto" if all(p in texto for p in q.split()) else None
