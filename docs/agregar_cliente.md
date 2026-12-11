# Cómo agregar un cliente o un tipo de documento nuevo

Cada tipo de documento es un archivo YAML en `catalogo/<cliente>/`. Para sumar uno no hace falta
tocar el código: alcanza con el YAML, algunos ejemplos y, si se quiere, una prueba.

## 1. Mirar qué lee el OCR

Con 2 o 3 escaneos del documento nuevo en una carpeta:

```
python -m clasificador procesar --entrada ejemplos_nuevos --salida prueba
```

En `prueba/ejemplos_nuevos/log.txt` van a figurar como "Desconocido". Para ver el texto que lee
el OCR de una página:

```
python -c "from clasificador.imagen import rasterizar; from clasificador.ocr import ocr_pagina; print(ocr_pagina(rasterizar('ejemplos_nuevos/archivo.pdf'))[0])"
```

## 2. Escribir el YAML

Ejemplo, `catalogo/grupo_x/remito.yaml`:

```yaml
id: grupo_x_remito                 # único
nombre: Remito Grupo X             # como aparece en el índice y el LEEME
cliente: Grupo X
documento_de_recepcion: true       # se asocia a una factura
hojas_max: 1

identificar:
  # Frases que aparecen en el documento (sin importar mayúsculas ni acentos).
  # Hacen falta al menos "minimo" de "alguna", y todas las de "requiere".
  alguna: ["remito", "grupo x", "conforme de entrega"]
  minimo: 2

campos:
  factura_ref:                     # número de NUESTRA factura que figura en el documento
    regex: 'Factura\s*N\W{0,3}\s*([0-9OoSIl]{4,5}\s*-\s*[0-9OoSIl]{8})'
    formato: comprobante           # se normaliza a 0012-000NNNNN
    digitos: 12                    # opcional: si no coincide, se relee con otra imagen
  numero_propio:                   # N° del documento mismo (opcional)
    regex: 'Remito\s*N\W{0,3}\s*(\d{4}-\d{8})'
  fecha_doc:
    regex: 'Fecha\s*:?\s*(\d{2}/\d{2}/\d{4})'
    formato: fecha

vincular:
  - por: factura_ref
  - por: orden_escaneo
    motivo_ilegible: "El remito está ilegible: se asoció por orden de escaneo, hay que confirmarlo."
    motivo_distinto: "El cliente anotó otro número de factura en el remito ({ref})."
```

Consejos:

- Las regex tienen que buscar el número **en su campo** (después de su etiqueta), nunca números sueltos.
- Usar `[0-9OoSIl]` en lugar de `\d` para los números: el OCR a veces confunde 0 con O, 5 con S, 1 con l.
- Para un documento que **no** es parte de una operación (un listado, por ejemplo), poner `otro: true`
  en lugar de `documento_de_recepcion: true`.

## 3. Probar

1. Correr de nuevo con `--forzar` y revisar `log.txt` e `indice.csv`.
2. Agregar los escaneos de ejemplo a `tests/muestras/<lote>/` (no se suben al repositorio) y un CSV
   esperado en `tests/aceptacion/`, con el mismo formato que `cencosud_esperado.csv`. Después, sumar
   el lote a `LOTES` en `tests/test_aceptacion.py`.
3. `python -m pytest`.
