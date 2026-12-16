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
- **Lotes:** los PDF que el escáner deja sueltos en la carpeta madre forman **un lote por día de escaneo**
  (`Escaneo 2026-12-11`, según la fecha del nombre del archivo). Cada subcarpeta de la carpeta madre es un
  lote aparte, armado a mano.
- **Pensado para una carpeta del servidor:** saltea los archivos que el escáner todavía está guardando
  (`minutos_espera`) y los PDF dañados, y no deja que corran dos procesamientos a la vez.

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
Salida/
  Facturas por día/             todas las tandas juntas, como los pilones por día de la oficina
    2026-03-10/                 un día (fecha de la factura)
      CENCOSUD S.A/             un cliente
        0012-000NNNNN.pdf       factura (ORIGINAL antes que DUPLICADO) + sus documentos, derechos
  Resumen mensual por cliente.xlsx
  Reclamos/<fecha> <nombre>/    copias de las facturas impagas pedidas en un Excel + todas juntas + detalle
Salida/<lote>/
  Otros/            facturas con problemas, documentos sin asociar, listados
                    + "LEEME - Problemas de cada factura.txt"
  indice.csv        una fila por factura (se abre directo con Excel)
  log.txt           qué se decidió con cada página y por qué
```

## Instalación y uso

Paso a paso para la PC del trabajo, con doble clic en `instalar.bat` y `procesar.bat`:
**[COMO_USARLO.md](COMO_USARLO.md)**.

Desde una consola:

```
python -m clasificador verificar                      controla Tesseract, idioma y lectores de QR
python -m clasificador procesar                       usa carpeta_madre y carpeta_salida de config.yaml
python -m clasificador procesar --entrada "D:/Escaneos/Reclamo cencosud DIC 26" --salida D:/Salida
python -m clasificador procesar --madre D:/Escaneos --salida D:/Salida   un lote por día + uno por subcarpeta
```

`--forzar` rehace un lote aunque no haya cambiado (por ejemplo, después de mejorar el catálogo).

En Linux: `apt install tesseract-ocr tesseract-ocr-spa libzbar0` y `pip install -r requirements.txt`.

## Configuración

Todo está en `config.yaml`: CUIT y puntos de venta de la empresa, ruta de Tesseract, cantidad de procesos
en paralelo, nombres de clientes por CUIT y si se tolera el número de factura con un dígito de menos.

Para **sumar un cliente o un tipo de documento nuevo** no hace falta escribir nada a mano: se
escanean unos ejemplos (cada uno después de su factura) y se arrastra la carpeta sobre
`sumar_documento.bat`. Las muestras reales se guardan con `guardar_muestra.bat` y se controlan con
`probar_muestras.bat`. Ver [docs/agregar_cliente.md](docs/agregar_cliente.md).

```
python -m clasificador nuevo-documento <carpeta>   asistente: aprende un documento nuevo de unos ejemplos
python -m clasificador guardar-muestra <carpeta>   guarda escaneos reales con su resultado correcto
python -m clasificador probar-muestras             vuelve a procesar las muestras y cuenta qué cambió
```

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
