# Prompt para Claude Code: clasificador automático de comprobantes escaneados

> **Cómo usar este archivo:** guardalo en la carpeta del proyecto (si lo llamás `CLAUDE.md`, Claude Code lo lee solo cada vez que abrís el proyecto) y escribile: *"Leé este documento completo, hacé las preguntas que necesites y proponé un plan antes de escribir código."* Copiá también en el proyecto la carpeta de ejemplo `Reclamo cencosud DIC 26` (los escaneos originales), que se usa como caso de prueba.

---

## 1. Rol y objetivo

Sos el desarrollador de un programa en **Python** para una empresa argentina que revende frutas y verduras y factura con **Tango Gestión (Axoft)**. Manejan miles de comprobantes en papel por semana. Hoy se archivan en cajas, y encontrar uno lleva muchísimo tiempo.

El programa tiene que:
1. Tomar los escaneos de una **carpeta madre** (`Escaneos/`), donde el escáner guarda todo.
2. **Identificar** qué es cada página: factura, parte de recepción, nota de crédito, remito, etc.
3. **Leer los datos clave** de cada documento: número de factura, fecha, importe, cliente y número de factura referenciado.
4. **Agrupar** cada factura con sus documentos asociados, como partes de recepción, avisos o notas de crédito.
5. **Generar un PDF por operación**, nombrado con el número de factura.
6. **Separar las facturas con problemas** en una carpeta `Otros`, con un archivo de texto que explique el problema de cada una.
7. Ser **extensible**: hoy funciona con los documentos de Cencosud (Jumbo, Disco, Vea), pero después tiene que aprender a clasificar comprobantes de **otros clientes**, que usan otros formatos (notas de crédito y débito, otros partes de recepción, remitos, órdenes de compra, etc.).

**Prioridad de la primera versión:** reproducir automáticamente el procesamiento que ya se hizo a mano sobre la carpeta de ejemplo (sección 6). Ese resultado esperado es la prueba de aceptación.

---

## 2. Reglas que no se negocian

- **Nunca modificar ni borrar los escaneos originales.** Trabajar sobre copias y escribir los resultados en una carpeta de salida aparte.
- **El programa tiene que poder correrse varias veces sobre la misma entrada sin duplicar resultados.** Llevar un registro de los archivos ya procesados (por hash).
- **Nunca escribir en Tango.** Si en el futuro se lee Tango, es solo lectura, desde un Excel exportado o con un usuario SQL de solo lectura.
- **Los datos son sensibles** (clientes, CUIT, importes). Todo corre en forma local. Si más adelante se usa una IA en la nube para los casos difíciles, se envía solo un recorte de la zona necesaria, con una cuenta empresarial o API, y debe poder desactivarse por configuración.
- **Ante la duda, no adivinar:** mandar el caso a `Otros` con el motivo. Es mejor que una persona revise 5 casos a que se archive uno mal.
- **Registrar todo:** cada decisión (tipo detectado, número leído, método usado y confianza) va a un log y a un índice CSV.

---

## 3. Cómo llegan los escaneos (observado en la muestra real)

- El escáner genera **un PDF por página**, sin capa de texto (son imágenes). El nombre es la fecha y hora más un número de secuencia: `20261211163902806_0001.pdf`, `..._0002.pdf`, etc. Cada tanda de escaneo tiene su propio prefijo de fecha y hora.
- **Orden de escaneo:** primero la factura (una o dos copias: ORIGINAL y/o DUPLICADO) y **a continuación** sus documentos asociados. El orden de los archivos es una pista muy fuerte para agrupar.
- Los **Partes de Recepción** vienen **girados 90° o 270°** (formato apaisado).
- El papel llega **arrugado, sucio, con sellos ("MERCADERÍA RECIBIDA") y anotaciones a mano**. La copia digital tiene que conservar todo eso: se escanea después del sello y del control.
- Una factura puede tener **2 hojas**. Un Comprobante de Recepción de Cencosud puede tener **2 hojas** ("Hoja 1/2", "Hoja 2/2", con el mismo N°).
- En la muestra, el operador había separado a mano en carpetas "Con parte de recepcion" y "Sin parte de recepcion", y esa separación **tenía errores**. El programa no debe confiar en las subcarpetas de entrada: tiene que clasificar por contenido.

---

## 4. Catálogo de tipos de documento (clientes Cencosud)

Las pistas de abajo se obtuvieron con OCR (Tesseract, `--psm 6`) y lectura de códigos sobre la muestra real.

### 4.1 Factura A de la empresa emisora (Industrias Alimenticias Song S.A., CUIT 30-65558762-0)
- Encabezado: logo "Song", recuadro "A", "FACTURA", "Comp Nro.: 00012-000NNNNN", "Fecha de emisión", y arriba al centro "ORIGINAL" o "DUPLICADO".
- Cliente: "RAZON SOCIAL: (100200) CENCOSUD S A", CUIT 30-59036076-3. También figuran "ORDEN DE COMPRA" y "ENTREGAR EN: <sucursal>" (por ejemplo, JUMBO TRONADOR o DISCO 701).
- **Código QR de ARCA abajo a la izquierda: es la fuente principal de datos.** Es una URL del tipo `https://www.arca.gob.ar/fe/qr/?p=<base64>` (o la versión anterior, `afip.gob.ar`). Decodificando `p` en base64 se obtiene un JSON con `fecha, cuit, ptoVta, tipoCmp, nroCmp, importe, moneda, ctz, tipoDocRec, nroDocRec, tipoCodAut, codAut`.
  - Número de factura = `f"{ptoVta:04d}-{nroCmp:08d}"`, por ejemplo `0012-00045118`.
  - `tipoCmp` 1 = Factura A; 3 = Nota de Crédito A; 2 = Nota de Débito A. Ver la tabla de tipos de comprobante de ARCA para el resto.
- **Detectar ORIGINAL o DUPLICADO** con OCR de la franja superior (aproximadamente el 6 % superior de la página).

### 4.2 Parte de Recepción del Proveedor (Cencosud / Jumbo)
- Página apaisada, escaneada girada. Título "Parte de Recepción del Proveedor". "Empresa: Cencosud S.A."
- Campos clave (OCR en la rotación correcta):
  - `Nro. Documento: 1200016380` → punto de venta 12 + número 16380 → factura `0012-00016380`.
  - `Tipo Documento: Factura A`, `Fecha Documento: 15/1/2026`
  - `CC Receptor: 5231 - Jumbo Almagro` (código y nombre de la sucursal)
  - `Scanning Parte: 15-5231-00119627` (número de parte; el segundo bloque es el código de sucursal). Abajo hay un código de barras con un número grande impreso (`*15523100119`).
- El número de parte suele coincidir con la **Orden de Compra** de la factura. Por ejemplo, la factura 16380 tiene la OC `15-5231-00119627`.

### 4.3 Comprobante Recepción de Cencosud
- Vertical. Logo "cencosud", "DOCUMENTO NO VÁLIDO COMO FACTURA", "COMPROBANTE RECEPCION", "N°: 0217-001852733", "Hoja: 1 / 2".
- Campo clave: `Tipo y Nro Comp: Factura A:001200031304` → factura `0012-00031304`.
- Tiene un código de barras CODE128 con el N° (pyzbar lo lee, por ejemplo `0217-001834381`).

### 4.4 Aviso de Recepción de Mercadería (RECADV), de Jumbo, Disco y Vea
- Vertical. Título "Aviso Recepción de Mercadería (RECADV)", logos de Jumbo, Disco y Vea.
- Campos: `N°: 15-0701-10105503` (el segundo bloque es la sucursal), `Fecha del RECADV`, `Fecha de la entrega`, nombre de la sucursal (por ejemplo, "Directorio." o "Lomas de Zamora.").
- Campo clave: bloque "DOCUMENTOS DE REFERENCIA" → `FACTURA N°: 0012 - 00036026`.

### 4.5 Otros
- **Listado de comprobantes** (impreso, escaneado al revés): tabla con COD_CLI, RAZÓN SOCIAL, FECHA, T_COMP, N_COMP (`A0001200016380`), FECHA_VTO, IMPORTE y estado (PENDIENTE o IMPUTADO). No es parte de una operación: va a `Otros` o a una carpeta de listados. A futuro sirve para cruzar estados.

### 4.6 A futuro: otros clientes y tipos
Diseñar el catálogo como **configuración** (YAML o JSON por cliente y tipo de documento), con:
- palabras clave para identificar el tipo (títulos, logos traducidos a texto, CUIT del emisor o receptor),
- expresiones regulares para extraer cada campo (número referenciado, fecha, sucursal, N° propio),
- rotación esperada y número de hojas posibles,
- cómo se vincula con la factura (por número referenciado, por OC, por sucursal y fecha).

Tipos previstos: **Nota de Crédito, Nota de Débito, Remito, Orden de Compra** y partes de recepción de otras cadenas. Las notas de crédito y débito propias también tienen QR de ARCA, y en general indican qué factura corrigen. Para agregar un cliente nuevo tiene que alcanzar con sumar un archivo de configuración y algunos ejemplos, sin tocar el código central.

---

## 5. Algoritmo (lo que funcionó a mano)

### 5.1 Lectura del QR (lo más importante)
Resultado sobre la muestra: **27 de 38 facturas con un intento simple (71 %) y 37 de 38 (97 %) con limpieza de imagen.**
1. Rasterizar el PDF en escala de grises a **300 dpi** (`pdftoppm -r 300 -gray` o PyMuPDF). Si falla, probar con **400 dpi**.
2. Intentar `pyzbar.decode(img, symbols=[ZBarSymbol.QRCODE])`. Si no lee, probar con `cv2.QRCodeDetector().detectAndDecode()`.
3. Si falla, probar variantes: autocontraste, umbral binario en 140, 160 y 180, filtro de mediana 3×3 + umbral, la imagen reducida a la mitad, y **recortar el cuadrante inferior izquierdo** (aproximadamente x < 40 %, y > 70 %). Probar las 4 rotaciones.
4. Validar que la URL sea de ARCA o AFIP y que el JSON decodifique bien.
5. Si nada funciona: OCR del campo "Comp Nro." y, en una etapa posterior, IA de visión con el recorte. En la muestra, el único caso que falló era una copia muy gastada cuyo número impreso se leía perfecto.

### 5.2 Clasificación de páginas que no son factura
1. Rasterizar y aplicar OCR en las 4 rotaciones (0/90/180/270). Elegir la rotación con más texto válido o donde aparezcan las palabras clave del tipo.
2. Identificar el tipo con las palabras clave del catálogo (sección 4).
3. Extraer el número de factura referenciado con regex tolerantes. Ejemplos:
   - Parte: `Nro\.?\s*Documento:?\s*12(0*\d{5,8})`
   - Comprobante Cencosud: `Factura\s*A:?\s*0*12(0*\d{5,8})`
   - RECADV: `FACTURA\s*N[°º]?:?\s*0*12\s*-\s*0*(\d{5,8})`
4. Leer también la sucursal, la fecha y el número propio del documento.
5. **Cuidado con los errores de OCR en los dígitos** (por ejemplo, 4 leído como 3). No conviene buscar números sueltos dentro del texto, porque da falsos positivos: aceptar solo los números que aparecen en los campos correctos.

### 5.3 Agrupación factura ↔ documentos
1. **Coincidencia exacta** entre el número referenciado en el documento y el número de una factura del lote → asociar.
2. Si no coincide, usar el **contexto**: misma sucursal (código de sucursal de la factura "ENTREGAR EN" o de la OC contra el del parte o RECADV), fecha de entrega cercana, y que esté **escaneado inmediatamente después** de la factura.
   - Si el contexto coincide pero el número no → asociar **y marcar como problema** ("Cencosud anotó otro número").
   - Si el documento es ilegible → asociar por contexto **y marcar** ("parte ilegible, confirmar").
3. Varias copias de la misma factura (ORIGINAL y DUPLICADO) van al mismo grupo.
4. Una factura sin ningún documento asociado queda sola. Si se esperaba un comprobante, se marca.

### 5.4 Salida
```
Salida/<nombre del lote>/
  Con documentos/        0012-000NNNNN.pdf   (factura + documentos)
  Sin documentos/        0012-000NNNNN.pdf   (solo la factura)
  Otros/                 facturas con problemas + "LEEME - Problemas de cada factura.txt"
                         + documentos que no se pudieron clasificar o asociar
  indice.csv             una fila por factura
  log.txt
```
- **PDF combinado:** primero la factura (ORIGINAL antes que DUPLICADO), después los documentos en orden de escaneo, con las **páginas giradas para que queden derechas** (PyMuPDF: `page.set_rotation()`; ojo, PDF rota en sentido horario y PIL antihorario).
- **Nombre del archivo:** `0012-000NNNNN.pdf`. Si hay colisión, se agrega un sufijo, nunca se sobrescribe.
- **`indice.csv`:** número, tipo, fecha, importe, CUIT del receptor, cliente, sucursal, copias (ORIGINAL/DUPLICADO), documentos asociados (tipo + N°), número que anotó el cliente, estado (OK / PROBLEMA), motivo, método de lectura (QR / QR con limpieza / OCR / IA), archivos de origen y ruta de salida.
- **`LEEME - Problemas de cada factura.txt`:** para cada factura en `Otros`, el número, la fecha, el importe, la sucursal, el problema explicado en castellano simple, qué número anotó el cliente y qué contiene el PDF. Al final, una sección de observaciones generales (por ejemplo, documentos que estaban en una carpeta de entrada equivocada).

### 5.5 Motivos para mandar a `Otros`
- El número referenciado por el cliente no coincide con nuestra factura, aunque el contexto sí coincida.
- El documento asociado es ilegible y la asociación se hizo solo por contexto.
- El operador indicó que tenía comprobante, pero no se encontró ninguno.
- Hay un documento de recepción que no se pudo asociar a ninguna factura del lote.
- No se pudo leer el número de una factura (ni por QR ni por OCR).
- Datos contradictorios, como dos números distintos en el mismo documento.

---

## 6. Caso de prueba: carpeta `Reclamo cencosud DIC 26`

Entrada: 75 PDF de una página en dos subcarpetas. Resultado obtenido a mano, que es el que el programa tiene que reproducir:

- **38 páginas de factura** que corresponden a **35 facturas distintas**. La 31404 y la 36778 tienen ORIGINAL y DUPLICADO; la 35190 tiene dos duplicados.
- **36 documentos de recepción**, todos asociados a alguna factura.
- **1 listado** (otro).
- **6 facturas en `Otros`:**
  1. `0012-00031404`: el Comprobante Recepción N° 0217-001852733 dice 0012-00031304.
  2. `0012-00035190`: el parte y el RECADV (Jumbo Tronador) dicen 0012-00031519. La factura tiene una nota a mano: "Ya se emitió el pago, no se puede liberar".
  3. `0012-00036023`: el RECADV N° 15-0701-10105503 (Disco Directorio) dice 0012-00036026.
  4. `0012-00037685`: el RECADV N° 15-0009-10095223 (Disco Lomas de Zamora) dice 0012-00019014.
  5. `0012-00022245`: el parte (sucursal 0235) está ilegible y se asoció por sucursal y orden de escaneo.
  6. `0012-00036809`: estaba en "Con parte de recepción", pero no tiene ningún documento.
- Observaciones: la `0012-00034787` estaba en "Sin parte", pero tiene su parte con el número correcto. Las 19772, 26983 y 45118 no tienen documentos.

### Tabla esperada por archivo (usar como test automático)

| Carpeta | Archivo escaneado | Tipo | Factura asociada | Nota |
|---|---|---|---|---|
| Con | `20261211163902806_0001.pdf` | Factura A | 0012-00016380 |  |
| Con | `20261211163902806_0002.pdf` | Parte de Recepción del Proveedor | 0012-00016380 |  |
| Con | `20261211163902806_0003.pdf` | Factura A (ORIGINAL) | 0012-00017533 |  |
| Con | `20261211163902806_0004.pdf` | Parte de Recepción del Proveedor | 0012-00017533 |  |
| Con | `20261211163902806_0005.pdf` | Factura A (DUPLICADO) | 0012-00019740 |  |
| Con | `20261211163902806_0006.pdf` | Parte de Recepción del Proveedor | 0012-00019740 |  |
| Con | `20261211163902806_0007.pdf` | Factura A | 0012-00020790 |  |
| Con | `20261211163902806_0008.pdf` | Comprobante Recepción Cencosud | 0012-00020790 |  |
| Con | `20261211163902806_0009.pdf` | Comprobante Recepción Cencosud | 0012-00020790 |  |
| Con | `20261211163902806_0010.pdf` | Factura A (DUPLICADO) | 0012-00021438 |  |
| Con | `20261211163902806_0011.pdf` | RECADV | 0012-00021438 |  |
| Con | `20261211163902806_0012.pdf` | Parte de Recepción del Proveedor | 0012-00021438 |  |
| Con | `20261211163902806_0013.pdf` | Factura A (DUPLICADO) | 0012-00031404 |  |
| Con | `20261211163902806_0014.pdf` | Factura A (ORIGINAL) | 0012-00031404 |  |
| Con | `20261211163902806_0015.pdf` | Comprobante Recepción Cencosud | 0012-00031404 | ⚠ Cencosud dice 31304 |
| Con | `20261211163902806_0016.pdf` | Comprobante Recepción Cencosud | 0012-00031404 | ⚠ Cencosud dice 31304 |
| Con | `20261211163902806_0017.pdf` | Factura A (DUPLICADO) | 0012-00034979 |  |
| Con | `20261211163902806_0018.pdf` | Comprobante Recepción Cencosud | 0012-00034979 |  |
| Con | `20261211163902806_0019.pdf` | Comprobante Recepción Cencosud | 0012-00034979 |  |
| Con | `20261211163902806_0020.pdf` | Factura A (DUPLICADO) | 0012-00035190 |  |
| Con | `20261211163902806_0021.pdf` | Parte de Recepción del Proveedor | 0012-00035190 | ⚠ Cencosud dice 31519 |
| Con | `20261211163902806_0022.pdf` | Factura A (DUPLICADO) | 0012-00035190 |  |
| Con | `20261211163902806_0023.pdf` | RECADV | 0012-00035190 | ⚠ Cencosud dice 31519 |
| Con | `20261211164939577_0001.pdf` | Factura A (DUPLICADO) | 0012-00035402 |  |
| Con | `20261211164939577_0002.pdf` | Parte de Recepción del Proveedor | 0012-00035402 |  |
| Con | `20261211164939577_0003.pdf` | Factura A (DUPLICADO) | 0012-00035871 |  |
| Con | `20261211164939577_0004.pdf` | Parte de Recepción del Proveedor | 0012-00035871 |  |
| Con | `20261211164939577_0005.pdf` | Factura A (DUPLICADO) | 0012-00036607 |  |
| Con | `20261211164939577_0006.pdf` | Parte de Recepción del Proveedor | 0012-00036607 |  |
| Con | `20261211164939577_0007.pdf` | Factura A (DUPLICADO) | 0012-00036899 |  |
| Con | `20261211164939577_0008.pdf` | Parte de Recepción del Proveedor | 0012-00036899 |  |
| Con | `20261211164939577_0009.pdf` | Factura A (DUPLICADO) | 0012-00036809 |  |
| Con | `20261211164939577_0010.pdf` | Factura A (DUPLICADO) | 0012-00036778 |  |
| Con | `20261211164939577_0011.pdf` | Factura A (ORIGINAL) | 0012-00036778 |  |
| Con | `20261211164939577_0012.pdf` | RECADV | 0012-00036778 |  |
| Con | `20261211164939577_0013.pdf` | Factura A (DUPLICADO) | 0012-00037560 |  |
| Con | `20261211164939577_0014.pdf` | Parte de Recepción del Proveedor | 0012-00037560 |  |
| Con | `20261211164939577_0015.pdf` | Factura A (DUPLICADO) | 0012-00037685 |  |
| Con | `20261211164939577_0016.pdf` | RECADV | 0012-00037685 | ⚠ Cencosud dice 19014 |
| Con | `20261211164939577_0017.pdf` | Factura A (DUPLICADO) | 0012-00037696 |  |
| Con | `20261211164939577_0018.pdf` | Parte de Recepción del Proveedor | 0012-00037696 |  |
| Con | `20261211164939577_0019.pdf` | Factura A (DUPLICADO) | 0012-00037802 |  |
| Con | `20261211164939577_0020.pdf` | Parte de Recepción del Proveedor | 0012-00037802 |  |
| Con | `20261211164939577_0021.pdf` | Factura A (DUPLICADO) | 0012-00038638 |  |
| Con | `20261211164939577_0022.pdf` | RECADV | 0012-00038638 |  |
| Con | `20261211165730264_0001.pdf` | Factura A (DUPLICADO) | 0012-00039029 |  |
| Con | `20261211165730264_0002.pdf` | Parte de Recepción del Proveedor | 0012-00039029 |  |
| Con | `20261211165730264_0003.pdf` | Factura A (DUPLICADO) | 0012-00039704 |  |
| Con | `20261211165730264_0004.pdf` | Parte de Recepción del Proveedor | 0012-00039704 |  |
| Con | `20261211165730264_0005.pdf` | Factura A (DUPLICADO) | 0012-00041393 |  |
| Con | `20261211165730264_0006.pdf` | RECADV | 0012-00041393 |  |
| Con | `20261211165730264_0007.pdf` | Factura A (DUPLICADO) | 0012-00043680 |  |
| Con | `20261211165730264_0008.pdf` | RECADV | 0012-00043680 |  |
| Con | `20261211165730264_0009.pdf` | Factura A (DUPLICADO) | 0012-00043736 |  |
| Con | `20261211165730264_0010.pdf` | Parte de Recepción del Proveedor | 0012-00043736 |  |
| Con | `20261211165730264_0011.pdf` | Factura A (DUPLICADO) | 0012-00043989 |  |
| Con | `20261211165730264_0012.pdf` | Parte de Recepción del Proveedor | 0012-00043989 |  |
| Con | `20261211165730264_0013.pdf` | Factura A (DUPLICADO) | 0012-00044301 |  |
| Con | `20261211165730264_0014.pdf` | Parte de Recepción del Proveedor | 0012-00044301 |  |
| Con | `20261211165730264_0015.pdf` | Factura A (DUPLICADO) | 0012-00044318 |  |
| Con | `20261211165730264_0016.pdf` | Parte de Recepción del Proveedor | 0012-00044318 |  |
| Con | `20261211165730264_0017.pdf` | Factura A (DUPLICADO) | 0012-00044320 |  |
| Con | `20261211165730264_0018.pdf` | Parte de Recepción del Proveedor | 0012-00044320 |  |
| Con | `20261211165730264_0019.pdf` | Factura A (ORIGINAL) | 0012-00045570 |  |
| Con | `20261211165730264_0020.pdf` | Parte de Recepción del Proveedor | 0012-00045570 |  |
| Sin | `20261211162555544_0001.pdf` | Factura A (ORIGINAL) | 0012-00045118 |  |
| Sin | `20261211162555544_0002.pdf` | Factura A (DUPLICADO) | 0012-00036023 |  |
| Sin | `20261211162555544_0003.pdf` | RECADV | 0012-00036023 | ⚠ Cencosud dice 36026 |
| Sin | `20261211162555544_0004.pdf` | Factura A | 0012-00034787 |  |
| Sin | `20261211162555544_0005.pdf` | Parte de Recepción del Proveedor | 0012-00034787 |  |
| Sin | `20261211162555544_0006.pdf` | Factura A (DUPLICADO) | 0012-00026983 |  |
| Sin | `20261211162555544_0007.pdf` | Factura A | 0012-00022245 |  |
| Sin | `20261211162555544_0008.pdf` | Parte de Recepción del Proveedor | 0012-00022245 | ⚠ Cencosud dice ilegible |
| Sin | `20261211162555544_0009.pdf` | Factura A (DUPLICADO) | 0012-00019772 |  |
| Sin | `20261211162735185.pdf` | Listado de comprobantes (otro) | — |  |

---

## 7. Stack sugerido
- Python 3.11+, `pymupdf` (rasterizar, combinar y rotar PDF), `pyzbar` + `libzbar0` (QR y códigos de barras), `opencv-python-headless` (QR alternativo y limpieza de imagen), `pytesseract` + Tesseract con el idioma **`spa`** (OCR), `Pillow`, `pandas` / `openpyxl` (índice), `PyYAML` (catálogo por cliente).
- Estructura modular: `escaneo` (leer carpeta madre, hashes, procesados) → `rasterizar` → `qr` → `ocr` → `clasificar` (catálogo) → `extraer` → `agrupar` → `exportar` → `reportar`.
- CLI simple: `python -m clasificador procesar --entrada Escaneos/ --salida Salida/`.
- **Tests con pytest** sobre la carpeta de ejemplo, comparando con la tabla de la sección 6.
- Que funcione en Windows, que probablemente sea el sistema del servidor de la empresa: usar `pathlib`, no depender de rutas de Linux y documentar la instalación de Tesseract y zbar en Windows.

## 8. Plan de trabajo sugerido
1. Proponer la arquitectura y el formato del catálogo de configuración. **Esperar confirmación.**
2. Implementar la lectura del QR y el renombrado de facturas. Test: los 38 números de factura.
3. Implementar la clasificación y extracción de los 3 tipos de documento de Cencosud. Test: tipo y número referenciado de cada archivo.
4. Implementar la agrupación, la combinación de PDF y la carpeta `Otros` con su texto. Test: el resultado completo de la sección 6.
5. Agregar el índice CSV, el log y la idempotencia.
6. Documentar cómo agregar un cliente o tipo de documento nuevo con ejemplos.
7. Etapas siguientes, cada una confirmada antes:
   - IA de visión para casos difíciles: opcional, local con Ollama o por API, solo con recortes.
   - Validación contra un Excel exportado de Tango.
   - Detección de hojas separadoras (patch code) si el escáner las usa.
   - Organización de la salida por Año/Mes/Quincena/Día, igual que las cajas físicas.

## 9. Preguntas para hacerle al usuario antes de arrancar
- ¿En qué sistema operativo va a correr (el servidor de la empresa o una PC)?
- ¿Qué marca y modelo de escáner usan, y siempre genera un PDF por página?
- ¿La carpeta madre tiene una subcarpeta por día o tanda, o todo junto?
- ¿Qué otros clientes y tipos de documento hay que sumar primero? ¿Hay ejemplos escaneados?
- ¿Se puede exportar desde Tango un listado de comprobantes (número, fecha, cliente, importe) para validar?
- ¿Se permite usar IA en la nube para casos difíciles, o todo tiene que ser local?
