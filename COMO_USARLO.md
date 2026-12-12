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
2. Doble clic en **`procesar.bat`**. Procesa todas las subcarpetas nuevas o que cambiaron.
   Tarda alrededor de 2 segundos por página.
3. Revisar en la carpeta de salida, dentro de la carpeta del lote:
   - `Con documentos` y `Sin documentos`: un PDF por factura, con el número como nombre.
   - **`Otros`**: lo que hay que mirar a mano, con el archivo **"LEEME - Problemas de cada factura.txt"**
     que explica cada caso.
   - `indice.csv`: se abre con Excel. Tiene una fila por factura con fecha, importe, cliente, documentos y estado.

Se puede correr las veces que haga falta: lo que ya se procesó no se repite. **Los escaneos originales
nunca se tocan.** Si se agregan escaneos a un lote, el lote se rehace solo. Para rehacer uno que no
cambió, en una consola escribir `procesar.bat --forzar`.

## Que corra solo todas las noches (opcional)

Programador de tareas de Windows → **Crear tarea básica** → nombre "Clasificador" → Diariamente, a la
hora elegida → **Iniciar un programa** → elegir `C:\songscan\procesar_nocturno.bat`.
Lo que pasó en cada corrida queda en `C:\songscan\historial.txt`.

## Si algo falla

- Abrir una consola en la carpeta del programa y escribir
  `.venv\Scripts\python -m clasificador verificar`. Indica qué falta.
- Si Tesseract está instalado en otra carpeta, poner la ruta en `config.yaml`, en `tesseract_cmd`.
- Para cada lote, `log.txt` dice qué se decidió con cada página y por qué.
