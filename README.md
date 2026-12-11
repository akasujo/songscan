# songscan: clasificador de comprobantes escaneados

Toma los escaneos de un lote (un PDF por página, tal como los genera el escáner), identifica
qué es cada página, agrupa cada factura con sus documentos asociados (partes de recepción,
RECADV, comprobantes de recepción, notas de crédito…) y genera **un PDF por operación**
con el número de factura como nombre. Las facturas con problemas van a `Otros`, con un
archivo de texto que explica cada caso.

- **Nunca modifica los escaneos originales.** Solo lee la carpeta de entrada y escribe en la de salida.
- **No escribe en Tango.** No se conecta a Tango.
- **Todo corre local.** No manda nada a internet. La IA en la nube está desactivada y no está implementada.
- **Se puede correr varias veces** sobre el mismo lote: si no cambió, no hace nada; si se agregaron
  escaneos, rehace el lote. Un archivo que ya se procesó en otro lote no se duplica.

## Cómo funciona

1. **QR de ARCA/AFIP** de las facturas y notas propias: número, fecha, importe, CUIT del cliente.
   Si no se lee de una, se prueba con limpieza de imagen. Si tampoco, se lee el "Comp Nro." por OCR.
2. **OCR (Tesseract)** de cada página, eligiendo la rotación correcta (los partes vienen girados).
3. **Catálogo** (`catalogo/*.yaml`): palabras clave para saber qué documento es y expresiones
   para leer el número de factura que figura en él.
4. **Agrupación:** por número de factura. Si el número no coincide o es ilegible, se asocia con
   la factura escaneada justo antes (misma tanda) y **se marca como problema**.
5. **Salida:**

```
Salida/<lote>/
  Con documentos/   0012-000NNNNN.pdf   factura (ORIGINAL antes que DUPLICADO) + documentos, derechos
  Sin documentos/   0012-000NNNNN.pdf   solo la factura
  Otros/            facturas con problemas, documentos sin asociar, listados
                    + "LEEME - Problemas de cada factura.txt"
  indice.csv        una fila por factura (se abre directo con Excel)
  log.txt           qué se decidió con cada página y por qué
```

## Instalación en Windows

1. **Python 3.11 o superior** desde <https://www.python.org/downloads/> (marcar *Add python.exe to PATH*).
2. **Tesseract OCR**: instalador de UB Mannheim, <https://github.com/UB-Mannheim/tesseract/wiki>.
   En el instalador, en *Additional language data*, marcar **Spanish**.
   Anotar la ruta (normalmente `C:\Program Files\Tesseract-OCR\tesseract.exe`) y ponerla en
   `config.yaml`, en `tesseract_cmd`.
3. **Las librerías de Python**, en una consola dentro de la carpeta del programa:

   ```
   py -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

   `pyzbar` en Windows ya trae la DLL de zbar. Si da un error de `libiconv` o `libzbar`, instalar el
   *Visual C++ Redistributable 2013* de Microsoft. Aunque falle pyzbar, el programa sigue leyendo QR
   con `zxing-cpp` y OpenCV.

En Linux: `apt install tesseract-ocr tesseract-ocr-spa libzbar0` y `pip install -r requirements.txt`.

## Uso

```
python -m clasificador procesar --entrada "D:\Escaneos\Reclamo cencosud DIC 26" --salida D:\Salida
python -m clasificador procesar --madre D:\Escaneos --salida D:\Salida     (cada subcarpeta es un lote)
```

`--forzar` rehace un lote aunque no haya cambiado (por ejemplo, después de mejorar el catálogo).

Para programarlo, por ejemplo todas las noches: Programador de tareas de Windows → Crear tarea básica →
programa `C:\ruta\songscan\.venv\Scripts\python.exe`, argumentos
`-m clasificador procesar --madre D:\Escaneos --salida D:\Salida`, iniciar en `C:\ruta\songscan`.

## Configuración

Todo está en `config.yaml`: CUIT y puntos de venta de la empresa, ruta de Tesseract, cantidad de procesos
en paralelo, nombres de clientes por CUIT y si se tolera el número de factura con un dígito de menos.

Para **sumar un cliente o un tipo de documento nuevo**, ver [docs/agregar_cliente.md](docs/agregar_cliente.md).

## Pruebas

```
python -m pytest -m "not aceptacion"     rápidas, no necesitan escaneos
python -m pytest                         todas (≈3 minutos)
```

Las pruebas de aceptación reproducen el procesamiento hecho a mano sobre las muestras de Cencosud y
de Grupo L (`tests/aceptacion/*.csv`). Necesitan los escaneos en `tests/muestras/<lote>/`, o en la carpeta
que indique la variable `SONGSCAN_MUESTRAS`. **Los escaneos no se suben al repositorio** (tienen datos
de clientes): el `.gitignore` excluye todos los PDF, Excel y CSV.

## Pendiente (etapas siguientes)

- Validación contra un listado exportado de Tango (solo lectura).
- IA de visión para los casos que no se pueden leer (local con Ollama o por API, solo con recortes).
- Carpetas Año/Mes/Quincena/Día, igual que las cajas.
- Otros clientes y tipos de documento (remitos, órdenes de compra, notas de débito de clientes).
