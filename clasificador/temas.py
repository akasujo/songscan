"""Estilos de la ventana (1.13): «Grande» y «Cálido». Sin tkinter, para poder probarlos.

Cada estilo es un juego de colores y letras con los mismos nombres que usa `app.py` (VERDE es el color
de acento aunque en «Cálido» sea terracota; OK es el color de «todo bien»). El usuario elige el estilo
en la ventana y queda guardado en preferencias.json («estilo»).
"""
from __future__ import annotations

POR_DEFECTO = "grande"

TEMAS: dict[str, dict] = {
    # Fondo cálido claro, letra grande, recuadro oscuro mientras se procesa, botones grandes.
    "grande": {
        "nombre": "Grande",
        "FONDO": "#faf7f2", "BLANCO": "#ffffff", "LATERAL": "#faf7f2",
        "TEXTO": "#1c1917", "GRIS": "#57534e", "GRIS_CLARO": "#efe9df", "BORDE": "#e7e2d9",
        "VERDE": "#166534", "VERDE_OSC": "#14532d", "VERDE_CLARO": "#ecfdf3", "VERDE_BORDE": "#bbf7d0",
        "SELECCION": "#e3f4e8",
        "OK": "#166534", "OK_CLARO": "#ecfdf3",
        "AMARILLO": "#92400e", "AMARILLO_CLARO": "#fff7e6",
        "ROJO": "#b91c1c", "ROJO_CLARO": "#fef2f2", "ROJO_OSC": "#991b1b",
        "AZUL": "#1d4ed8", "AZUL_CLARO": "#eff6ff",
        "VIOLETA": "#6d28d9", "VIOLETA_CLARO": "#f5f3ff",
        "BANNER": "#1c1917", "BANNER_TEXTO": "#faf7f2", "BANNER_SUB": "#d6d3d1",
        "BANNER_BARRA": "#86efac", "BANNER_PISTA": "#44403c", "BANNER_BOTON": "#faf7f2",
        "BANNER_BOTON_TEXTO": "#1c1917",
        "PILL": "#1c1917", "PILL_TEXTO": "#faf7f2",
        "FUENTE_TITULO": "Bahnschrift SemiBold", "PESO_TITULO": "normal",
        "LETRA": 1.1,       # tamaño de letra relativo
        "RADIO": 16,        # esquinas
        "LATERAL_ARMADO": False,  # las secciones van arriba, en el encabezado
    },
    # Crema y terracota, títulos con serifa, barra lateral, el avance abajo como un recuadro flotante.
    "calido": {
        "nombre": "Cálido",
        "FONDO": "#faf9f5", "BLANCO": "#ffffff", "LATERAL": "#f3f1ea",
        "TEXTO": "#141413", "GRIS": "#5e5d59", "GRIS_CLARO": "#ebe9e1", "BORDE": "#e3e0d6",
        "VERDE": "#a34d2a", "VERDE_OSC": "#843d20", "VERDE_CLARO": "#f8ece4", "VERDE_BORDE": "#ecc9b6",
        "SELECCION": "#f1e7dd",
        "OK": "#4a5a36", "OK_CLARO": "#eef1e6",
        "AMARILLO": "#7d5200", "AMARILLO_CLARO": "#fbf3e0",
        "ROJO": "#a8261b", "ROJO_CLARO": "#fbeeec", "ROJO_OSC": "#861d14",
        "AZUL": "#2f5f9e", "AZUL_CLARO": "#edf2f8",
        "VIOLETA": "#6b4d9e", "VIOLETA_CLARO": "#f2eef8",
        "BANNER": "#ffffff", "BANNER_TEXTO": "#141413", "BANNER_SUB": "#5e5d59",
        "BANNER_BARRA": "#d97757", "BANNER_PISTA": "#e8e6dc", "BANNER_BOTON": "#141413",
        "BANNER_BOTON_TEXTO": "#faf9f5",
        "PILL": "#ffffff", "PILL_TEXTO": "#141413",
        "FUENTE_TITULO": "Georgia", "PESO_TITULO": "normal",
        "LETRA": 1.0,
        "RADIO": 12,
        "LATERAL_ARMADO": True,  # barra lateral con tandas y secciones
    },
}


def tema(nombre: str | None) -> dict:
    return TEMAS.get(nombre or "", TEMAS[POR_DEFECTO])


def clave(nombre: str | None) -> str:
    return nombre if nombre in TEMAS else POR_DEFECTO


def _luminancia(color: str) -> float:
    c = color.lstrip("#")
    canales = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in canales]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(a: str, b: str) -> float:
    """Contraste WCAG entre dos colores «#rrggbb» (4.5 o más se lee bien)."""
    la, lb = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# (color de letra, color de fondo) que tienen que leerse bien en todos los estilos.
PARES = [
    ("TEXTO", "BLANCO"), ("TEXTO", "FONDO"), ("TEXTO", "LATERAL"), ("TEXTO", "GRIS_CLARO"),
    ("TEXTO", "SELECCION"),
    ("GRIS", "BLANCO"), ("GRIS", "FONDO"), ("GRIS", "LATERAL"),
    ("VERDE", "BLANCO"), ("VERDE", "VERDE_CLARO"), ("OK", "OK_CLARO"), ("OK", "BLANCO"),
    ("AMARILLO", "AMARILLO_CLARO"), ("ROJO", "ROJO_CLARO"), ("AZUL", "AZUL_CLARO"),
    ("VIOLETA", "VIOLETA_CLARO"), ("BANNER_TEXTO", "BANNER"), ("BANNER_SUB", "BANNER"),
    ("BANNER_BOTON_TEXTO", "BANNER_BOTON"), ("PILL_TEXTO", "PILL"),
]
# Botones con letra blanca sobre el color.
BLANCO_SOBRE = ["VERDE", "VERDE_OSC", "ROJO", "AZUL", "AMARILLO"]
