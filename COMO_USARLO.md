# Cómo instalarlo y usarlo (PC con Windows)

## Instalación (una sola vez)

1. **Python.** Bajarlo de <https://www.python.org/downloads/> e instalarlo.
   En la primera pantalla, marcar **"Add python.exe to PATH"**.
2. **Tesseract (el OCR).** Bajar el instalador de <https://github.com/UB-Mannheim/tesseract/wiki>
   (el archivo `tesseract-ocr-w64-setup-....exe`). Durante la instalación, en
   **"Additional language data"**, marcar **Spanish**. Dejar la carpeta que propone.
3. **El programa.** Descomprimir `songscan_v1.zip` en una carpeta fija, por ejemplo `C:\songscan`.
4. Hacer doble clic en **`instalar.bat`**. Tarda unos minutos y al final muestra una verificación:
   tiene que decir **"Todo listo."**.
5. Abrir **`config.yaml`** con el Bloc de notas y revisar las dos carpetas:

   ```yaml
   carpeta_madre: C:/Escaneos          # donde se guardan los escaneos
   carpeta_salida: C:/Escaneos_Salida  # donde el programa deja los resultados
   ```

   Pueden ser carpetas de red, por ejemplo `//SERVIDOR/Escaneos`. Usar barras `/`.

## Uso diario

1. Escanear cada tanda a **una subcarpeta dentro de la carpeta madre**, una por lote. Por ejemplo
   `C:\Escaneos\Reclamo cencosud DIC 26` o `C:\Escaneos\2026-12-12`.
   - Primero la factura (ORIGINAL y/o DUPLICADO) y después sus documentos: partes, RECADV, notas de crédito.
   - No hace falta separar en "con parte" y "sin parte": el programa clasifica por contenido.
2. Abrir el acceso directo **"Clasificador de comprobantes"** del escritorio (lo crea `instalar.bat`;
   también se abre con `abrir_clasificador.bat`). En la ventana:
   - **Arrastrar los PDF (o una carpeta entera) a la ventana**, o usar *Elegir archivos…*. Se copian a
     la carpeta de escaneos (los originales no se tocan): los PDF sueltos van a la tanda del cuadro
     *Tanda* (por defecto, la fecha de hoy); una carpeta se convierte en una tanda con su nombre.
   - Con **Procesar automáticamente** prendido, lo nuevo se procesa solo. Eso incluye lo que el escáner
     guarde directo en la carpeta de escaneos: se espera a que los archivos dejen de cambiar unos segundos.
   - A la izquierda, cada tanda muestra su estado: *Procesando 40%*, *Lista*, *N para revisar*…
   - A la derecha, el resultado: los totales (tocando uno se filtra la lista) y las facturas.
     Rojo = con problemas, amarillo = sin documentos. Al elegir una factura se ve abajo el motivo;
     **doble clic abre el PDF**. Las pestañas *Problemas y avisos* y *Registro* muestran el LEEME y el log.
   - En **⚙ Carpetas** se cambian las carpetas y se puede marcar que el programa se abra al iniciar
     Windows, para que procese solo todo el día.

   Sin ventana: doble clic en **`procesar.bat`** procesa todas las subcarpetas nuevas o que cambiaron.
3. Revisar en la carpeta de salida, dentro de la carpeta del lote:
   - Una carpeta por **día** (fecha de la factura) y dentro una por **cliente**, con un PDF por
     factura que lleva el número como nombre. Si tiene documentos (parte, remito, RECADV, nota de
     crédito) van en el mismo PDF, después de la factura.
   - **Buscar:** en la barra de arriba de la ventana se escribe el número de factura (sin ceros
     adelante, por ejemplo `45570`), el de un parte, RECADV o remito, la orden de compra o la sucursal.
     Busca en todas las tandas y muestra cada factura con sus documentos y el botón para abrir el PDF.
   - **`Otros`**: lo que hay que mirar a mano, con el archivo **"LEEME - Problemas de cada factura.txt"**
     que explica cada caso.
   - `indice.csv`: se abre con Excel. Tiene una fila por factura con fecha, importe, cliente, documentos y estado.

Se puede correr las veces que haga falta: lo que ya se procesó no se repite. **Los escaneos originales
nunca se tocan.** Si se agregan escaneos a un lote, el lote se rehace solo. Para rehacer uno que no
cambió, en una consola escribir `procesar.bat --forzar`.

## Cambiar el ícono

Arrastrar cualquier imagen (PNG, JPG o ICO, por ejemplo el logo de la empresa) **encima de
`cambiar_icono.bat`**. Se guarda como `icono.ico` en la carpeta del programa y se actualiza el acceso
directo del escritorio. La ventana lo toma la próxima vez que se abra. Para volver al ícono original,
borrar `icono.ico` de la carpeta del programa.

## Cuenta corriente de Tango (opcional, solo lectura)

El programa **nunca escribe en Tango**: solo lee el Excel que exporta Tango.

1. En Tango Gestión, exportar la cuenta corriente de clientes a Excel (**.xlsx**). Tiene que tener
   las columnas `COD_CLI`, `RAZON_SOC`, `FECHA`, `T_COMP`, `N_COMP`, `FECHA_VTO`, `TCOMP_APL`,
   `NCOMP_APL`, `IMPORTE` e `IMP_CTA`. Si Tango lo guarda como `.xls`, abrirlo con Excel y
   guardarlo como *Libro de Excel (.xlsx)*.
2. **Arrastrar el Excel a la ventana** (o *Cargar Excel…*, abajo a la izquierda). Se guarda una copia
   en `C:\Escaneos_Salida\Tango`. También se puede guardar directamente en esa carpeta: se usa siempre
   el más nuevo.
3. Las tandas se actualizan solas. Con el Excel, para cada factura:
   - se completa el **nombre del cliente** y su código de Tango (el QR solo trae el CUIT);
   - si no se pudo leer la fecha o el importe, se toman de Tango;
   - se muestra si está **pendiente de cobro** y su vencimiento, y las **notas de crédito o recibos**
     aplicados;
   - si el importe de Tango no coincide con el de la factura, queda anotado como observación.

El programa aprende qué nombre corresponde a cada CUIT y lo recuerda (en
`C:\Escaneos_Salida\.clientes.json`), así que las facturas ya cobradas, que no figuran en la cuenta
corriente, también salen con el nombre del cliente.

## Que corra solo todas las noches (opcional)

Programador de tareas de Windows → **Crear tarea básica** → nombre "Clasificador" → Diariamente, a la
hora elegida → **Iniciar un programa** → elegir `C:\songscan\procesar_nocturno.bat`.
Lo que pasó en cada corrida queda en `C:\songscan\historial.txt`.

## Si algo falla

- Abrir una consola en la carpeta del programa y escribir
  `.venv\Scripts\python -m clasificador verificar`. Indica qué falta.
- Si Tesseract está instalado en otra carpeta, poner la ruta en `config.yaml`, en `tesseract_cmd`.
- Para cada lote, `log.txt` dice qué se decidió con cada página y por qué.
