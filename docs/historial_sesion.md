# Historial de la sesión de desarrollo (resumen para continuar en otra sesión)

Este archivo resume lo hablado y decidido en la sesión en la nube donde se armó la versión 1.
Leerlo junto con `CLAUDE.md`, `docs/especificacion_clasificador.md` y `COMO_USARLO.md`.

## Estado actual

- Versión 1 terminada y probada en Linux. Pasan todas las pruebas, incluida la aceptación
  sobre las dos muestras reales:
  - **Cencosud** ("Reclamo cencosud DIC 26", 76 páginas): 35 facturas, 26 con documentos, 3 sin documentos,
    y en Otros las mismas 6 del cuadro de la especificación (31404, 35190, 36023, 37685, 22245, 36809).
  - **Grupo L** ("Reclamo grupo L 28_11", 20 páginas): 18 facturas y 2 notas de crédito propias, cada una
    con la factura que corrige (`Factura: FAC A0001200046153`). El CSV esperado lo armó Claude mirando las
    imágenes: el usuario todavía tiene que confirmarlo.
- Instalación en Windows con `instalar.bat` / `procesar.bat` / `procesar_nocturno.bat` y el comando
  `python -m clasificador verificar`. **Nunca se probó en un Windows real.**
- El usuario lo instaló en su PC y "no hace nada". **Pendiente diagnosticar**: correr `verificar` y
  `procesar` desde una consola y ver qué muestran. Causas probables: los PDF están sueltos en la carpeta
  madre en vez de en una subcarpeta por lote, las carpetas de `config.yaml` no coinciden, o falló
  `instalar.bat` (Python sin PATH, Tesseract sin idioma español).

## Decisiones tomadas

- Todo corre local, sin IA y sin consumir tokens. No se usa MarkItDown para el OCR: con estos escaneos
  (imágenes sin capa de texto) no extrae nada, y su plugin `markitdown-ocr` usa una IA de visión
  (tokens y datos a la nube). Idea pendiente: agregar una capa de texto OCR (Tesseract) a los PDF de salida
  para poder buscarlos y para que MarkItDown/Claude lean texto en vez de imágenes.
- Los escaneos, Excel y fotos reales nunca van al repositorio (`.gitignore`). Las muestras para las pruebas
  van en `tests/muestras/<lote>/` en la PC.
- Formato de número `0012-000NNNNN`.
- Lotes: el escáner manda todo suelto a la carpeta del servidor y se escanea una vez por día. Los PDF
  sueltos de la carpeta madre forman un lote por día (`Escaneo AAAA-MM-DD`, fecha del nombre del archivo
  o, si no la trae, la de guardado). Las subcarpetas siguen siendo lotes armados a mano.
  Se saltean archivos con menos de `minutos_espera` (2) y PDF que no abren; un candado (`.en_proceso` en
  la salida, vence a las 12 h) evita dos corridas a la vez; `.archivos.json` recuerda hash y páginas por
  ruta+tamaño+fecha para no releer todo cada noche. Probado con las dos muestras sueltas: mismo resultado
  que por separado, salvo la 36809, que solo iba a Otros por la pista de la subcarpeta "Con parte".
  La ventana (`app.py`) muestra los PDF sueltos como tandas "Escaneo AAAA-MM-DD" y también toma el
  candado: si la tarea nocturna está corriendo, la tanda queda "Esperando otro proceso" y reintenta
  cada minuto. Probado en Linux con pantalla virtual; falta probarlo en Windows.
- La mayoría de los clientes (p. ej. South) solo tienen la factura y, a veces, una NC o ND. Antes, una NC
  cuya factura no estaba en el lote se pegaba a la factura escaneada justo antes y la mandaba a Otros. Ahora
  va sola en "NC 0012-000NNNNN.pdf" (Día/Cliente), con la ubicación de su factura si ya se procesó.
  Probado con Grupo L separando las NC en otro día. Decidido por el usuario: no se agrega al PDF de la
  factura; si la factura no está en ninguna tanda anterior, la nota va a "NC sin factura" (y la tanda se
  rehace sola cuando aparece la factura: `notas_sin_factura` en el manifiesto, `facturas_aparecidas`).
- Rendimiento medido (Linux, 4 núcleos): ≈2,4 s por página, ≈300 MB de RAM por proceso.
- Las subcarpetas "Con/Sin parte de recepcion" son solo pistas para avisos.
- Número anotado por el cliente con un dígito de menos ("120004301" para la 44301), escaneado justo después
  de esa factura: se asocia sin mandar a Otros, pero queda anotado (`tolerar_digito_faltante`). Es un
  criterio a confirmar con el usuario.
- Destino final: el usuario quiere instalarlo en la PC del **servidor** (siempre prendida), donde
  probablemente está Tango. Recomendación: carpetas compartidas `\\SERVIDOR\Escaneos` y
  `\\SERVIDOR\Escaneos_Salida`, el escáner guardando a carpeta de red, tarea nocturna "ejecutar aunque no
  haya sesión iniciada", un usuario propio con permisos mínimos y aprobación de quien administra el
  servidor. No exponer Escritorio remoto a internet (usar VPN). No desarrollar directo sobre ese servidor.

- Sumar clientes y muestras sin tocar YAML: `sumar_documento.bat` (asistente que aprende un documento de
  4-10 ejemplos escaneados después de su factura), `guardar_muestra.bat` y `probar_muestras.bat`.
  Prueba: se sacó el parte de Cencosud del catálogo y el asistente lo reaprendió solo (misma regla
  "Nro. Documento"); procesando el reclamo, 34 de 35 facturas idénticas (el parte borroso va a Otros como
  documento sin asociar en vez de pegarse por orden). Caché y manifiestos ahora tienen en cuenta el
  catálogo. Los .bat nuevos no se probaron en Windows.

- Pedido del usuario (14/12): diferencias factura/partes para revisar NC, factura reescaneada al mismo
  PDF, aviso de NC mayor que la factura, corregir desde la ventana y resumen mensual por cliente. La
  planilla de reclamos quedó para más adelante (decisión del usuario). El parte de Cencosud trae
  cantidades (unidades, kilos, bultos), no importes: se compara cantidad. La factura a veces cuenta
  unidades (480 empanadas) y a veces bultos (6 maples), por eso se acepta cualquier columna.

- Escaneos de Drive (14/12, cuenta "Song"): se bajaron 33 PDF (232 páginas) de Corporación, South,
  Distribuidora Cañón, RSC, Masok, INC, Central de Restaurantes, OMINT, Centrapal, Grupo L y 14 "oc".
  Resultado: 90 facturas; Corporación junta OC + remitos por la lista de la factura o la OC y marca
  diferencias de cantidad (p. ej. factura 780 contra remitos 749,50). Las facturas FCE MiPyME salen con
  punto de venta 0013. Sin identificar: factura C.A.L.S., una hoja de Centrapal, una de Grupo L, un mail
  impreso y una hoja de oc37600.

- Sesión local del 14/12 (versiones 1.0.0 → 1.2.0): número de versión visible y regla de subirlo en cada
  cambio. El usuario quiere **hacer todo desde la app y sin IA**: se sumó «🧠 Enseñar documentos»
  (asistente, muestras y nombres de clientes en la ventana). Se procesaron los 238 PDF del Drive de
  Song desde la unidad sincronizada (G:\, copia en `tests/muestras/drive`): 860 hojas, 843
  identificadas; 454 comprobantes, 19 a revisar. Sin identificar: 12 hojas de facturas de otro emisor
  (CUIT 30-70325047-1, ¿C.A.L.S.? — confirmar con el usuario qué son), una hoja ilegible de Centrapal,
  una factura cortada en oc37600 y una planilla de Excel impresa que el OCR casi no lee. Nombres de
  cliente: votación por CUIT (antes cada factura tenía lo suyo, la mayoría "CUIT …"). Quedan 9 CUIT
  sin razón social legible (INC, Masok, RSC…): el usuario los puede escribir en la ventana. Los CSV
  esperados de las muestras nuevas los armó Claude con el resultado del programa: falta que el
  usuario los confirme.

- 15/12: el usuario pidió poder corregir a mano todo ("a prueba de boludos"). Versión 1.3.0: ventana
  «Corregir…» con todos los casos, validación y resumen; NC de facturas MiPyME (punto de venta 13).
  Probado con los escaneos de Drive en una ventana real (Xvfb + Python 3.12 con tkinter): NC ambigua de
  Grupo L pasada a su factura y deshecha, remito pasado a otra factura, factura a Otros y de vuelta.

## Datos de contexto

- Emisor: Industrias Alimenticias Song S.A., CUIT 30-65558762-0, punto de venta 12.
- El Excel de cuenta corriente de Tango (`cta_cte.xlsx`: COD_CLI, RAZON_SOC, FECHA, T_COMP, N_COMP como
  `A0001200042869`, FECHA_VTO, FECHA_APL, TCOMP_APL, NCOMP_APL, IMPORTE, IMP_CTA) solo trae comprobantes con
  saldo (las facturas cobradas no aparecen) y no trae CUIT. Las NC "IMPUTADO" aparecen debajo de su factura;
  las "A CUENTA" no están vinculadas a ninguna. Para validar contra Tango conviene un informe de
  comprobantes emitidos o el Libro IVA Ventas.
- Comprobante Recepción Cencosud: la columna "unidades" cuenta bolsas para la verdura (los kilos están en la
  última columna), así que su total no se compara directo con las cantidades de la factura.

## Pendiente / ideas

1. Diagnosticar la instalación en la PC del usuario.
2. Confirmar el CSV esperado de Grupo L y el criterio del dígito faltante.
3. Capa de texto OCR en los PDF de salida (búsqueda en Windows, menos tokens).
4. Validación contra un listado exportado de Tango (solo lectura).
5. Comparar cantidades por artículo (hoy se compara el total), con una tabla de equivalencias entre
   códigos propios y de Cencosud (p. ej. 10513 ↔ 31911463007). El Comprobante Recepción todavía no se
   compara (su total por OCR sale muy sucio).
7. Planilla de reclamos (Excel con las diferencias para mandar al cliente): el usuario la dejó para más
   adelante.
8. Remitos: ajustados con los escaneos de Drive (ver abajo). Falta confirmar con el usuario la
   factura de C.A.L.S. (otro emisor), si los remitos de talonario e informes de INC por orden de escaneo
   está bien, y procesar el resto de los archivos de Drive (≈30 "oc37xxx" más; "gate gourmet.pdf" pesa más
   de 10 MB y el conector no lo baja).
6. Carpetas Año/Mes/Quincena/Día, otros clientes y tipos de documento, IA local (Ollama) para casos
   ilegibles.
