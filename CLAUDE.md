# songscan

Clasificador de comprobantes escaneados para una revendedora de frutas y verduras que factura con
Tango Gestión. Especificación completa: `docs/especificacion_clasificador.md`. Estado, decisiones y
pendientes de la sesión anterior: `docs/historial_sesion.md` (leerlo primero). Contexto del proyecto
general (archivo digital, Tango, etapas): `docs/contexto_digitalizacion.txt`.

## Reglas que no se negocian

- Nunca modificar ni borrar los escaneos originales. Solo leer la entrada y escribir en la salida.
- Nunca escribir en Tango. Si se lee Tango, solo lectura (Excel exportado o usuario SQL de solo lectura).
- Datos sensibles (clientes, CUIT, importes): todo corre local. Nunca subir escaneos, Excel ni CSV con
  datos reales al repositorio (`.gitignore` ya los excluye). Los escaneos de prueba van en `tests/muestras/`.
- Ante la duda, no adivinar: mandar el caso a `Otros` con el motivo explicado en castellano simple.
- Registrar cada decisión en `log.txt` e `indice.csv`.
- Debe funcionar en Windows: usar `pathlib`, nada de rutas de Linux.

## Estructura

`escaneo` (lista, hashes, caché) → `analizar` (QR → OCR → catálogo → extracción) → `agrupar`
(puro, sin imágenes) → `exportar` (PDF) → `reportar` (índice, LEEME, log). `procesar` orquesta y
maneja la idempotencia. Los tipos de documento se definen en `catalogo/**/*.yaml`, no en el código.

Si se cambia el análisis de páginas, subir `VERSION_ANALISIS` en `clasificador/escaneo.py` para
invalidar la caché.

## Pruebas

- `python -m pytest -m "not aceptacion"`: rápidas.
- `python -m pytest`: incluye la aceptación sobre las 14 muestras reales (≈15 min en la PC del usuario).
  Cencosud tiene que dar el resultado del cuadro de la sección 6 de la especificación.

## Versión del programa

- Está en `clasificador/__init__.py` (`__version__`) y se ve en el título y el encabezado de la ventana.
- En cada cambio que se sube: función nueva → subir el número del medio (1.2.0 → 1.3.0); arreglo sin
  función nueva → subir el último (1.2.0 → 1.2.1). Después del push, crear y subir la etiqueta git
  `vX.Y.Z` (`git tag vX.Y.Z` y `git push origin vX.Y.Z`).
- No confundir con `VERSION_ANALISIS` / `VERSION_SALIDA`, que son internas (caché y carpetas).

## Decisiones tomadas

- Formato de número: `0012-000NNNNN`.
- Lotes: los PDF sueltos en la carpeta madre van en un lote por día de escaneo (`clasificador/lotes.py`);
  cada subcarpeta es un lote aparte. Un candado en la salida impide dos corridas a la vez.
- Facturas solas (sin otro documento) son lo normal para la mayoría de los clientes (p. ej. South): van
  a Día/Cliente sin problema. Una NC o ND propia cuya factura no está en el lote (se hace días después)
  NUNCA se pega a la factura escaneada antes: va en su propio PDF "NC 0012-000NNNNN" y el índice dice qué
  factura corrige y en qué tanda está. Si la factura no está en ninguna tanda, va a `<lote>/NC sin factura/`
  y la tanda se rehace sola cuando aparece (manifiesto `notas_sin_factura`). Sin factura legible, va a Otros.
- Sumar documentos de clientes: asistente `clasificador/asistente.py` (`nuevo-documento`,
  `sumar_documento.bat`) propone frases y la regla del número a partir de ejemplos escaneados después de
  su factura, y valida contra las otras páginas. En la ventana: botón «Enseñar documentos»
  (`App._ensenar`, pestañas asistente y muestras; las preguntas Sí/No llegan por `confirmar`). El
  usuario quiere poder hacer todo desde la app y sin IA. Muestras: `clasificador/muestras.py`
  (`guardar-muestra`, `probar-muestras`), índice en `tests/aceptacion/muestras.yaml` (lo usa también
  `test_aceptacion.py`). Se comparan hoja por hoja (`muestras.clave_hoja`: «x.pdf», «x.pdf#2»…), así
  un PDF con muchas facturas no hace falta cortarlo. El texto OCR del asistente va a `<salida>/Asistente/`,
  nunca al repositorio.
- Caché y manifiestos guardan la huella del YAML de cada tipo (`catalogo.firmas_catalogo`): al sumar o
  corregir un documento se vuelven a analizar solo las páginas de ese tipo y las desconocidas, y se
  rehacen solas las tandas afectadas (también en la ventana).
- Las subcarpetas de entrada ("Con/Sin parte de recepcion") son solo pistas para avisos, nunca para clasificar.
- Un número de factura anotado con un dígito de menos ("120004301" por 44301), en un documento escaneado
  justo después de esa factura, se asocia sin mandar a Otros, pero queda anotado
  (`tolerar_digito_faltante` en `config.yaml`).
- `indice.csv` usa `;` como separador y BOM UTF-8, para que Excel en castellano lo abra directo.
- Salida (decidido por el usuario, reemplaza "Con documentos / Sin documentos" de la especificación):
  facturas sin problemas en `<salida>/Facturas por día/<AAAA-MM-DD>/<Cliente>/` (fecha de la factura), una
  sola carpeta para todas las tandas, porque en la empresa las facturas se guardan en pilones por día y no
  quieren verlas separadas por reclamo. `Otros`, `NC sin factura`, índice, LEEME y log siguen en la tanda.
  El índice guarda la ruta relativa a la tanda (`../Facturas por día/...`); si una factura es «agregada» a
  otra tanda lo dice `.agregados.json` (`agregados.es_agregada`), no la ruta. Al rehacer una tanda se borra
  solo lo que figura en su manifiesto.
  Índice y app ordenados por día y luego cliente. Si se cambia la forma de las carpetas, subir
  `VERSION_SALIDA` en `clasificador/procesar.py` (las tandas ya procesadas se rehacen solas).
- El programa se llama «songscan» (pedido del usuario): `app.TITULO`, acceso directo `songscan.lnk`; el instalador y la app borran el acceso con el nombre viejo («Clasificador de comprobantes.lnk»).
- App de escritorio: `clasificador/app.py` (customtkinter + tkinterdnd2), `abrir_clasificador.bat`. El acceso directo arranca `clasificador/abrir.py`: si falla al abrir, muestra el error en un cartel y lo guarda en `error_al_abrir.txt`.
- Búsqueda de la ventana: `clasificador/buscar.py` (sin tkinter, probado en `tests/test_buscar.py`).
  Lo importante para el usuario es encontrar por número de factura: corto, completo o como en Tango.
- Nombre del cliente (`clasificador/clientes.py`): config.yaml > escrito a mano en la ventana (pestaña
  «Nombres de clientes», `_a_mano`) > Tango (por número de factura) > CUIT aprendido de Tango >
  razón social por OCR **votada** por CUIT > "CUIT xx-…". La votación junta una lectura por factura
  (`_lecturas_ocr` en `<salida>/.clientes.json`, de todas las tandas), limpia la basura del final y
  pesa menos las lecturas con números o minúsculas: así todas las facturas de un CUIT quedan con el
  mismo nombre. El manifiesto guarda los nombres usados (`clientes`); si se aprende otro, la tanda se
  rehace sola (`hay_que_rehacer`). Sin QR, el CUIT del cliente se lee del texto y solo se acepta si
  cumple el dígito verificador.
- Hojas con QR de ARCA de otro emisor: van a Otros con "Es una factura de otro emisor (CUIT …)".
  El LEEME dice la hoja cuando el PDF tiene varias ("x.pdf, hoja 3").
- Corrida de prueba con los 238 PDF del Drive (872 hojas, 14/12): 98 % identificadas. Muestras por
  cliente en `tests/muestras/<cliente>/` (gate_gourmet y centrapal son copias recortadas, "hojas 1-12").
- Diferencias (`agrupar.comparar_cantidades`): CANT. MERCADERIA de la factura contra el total del parte
  (`cifras_total`: unidades/kilos/bultos, sin columnas vacías; la factura cuenta unidades, kilos o bultos
  según el producto, así que hay diferencia solo si no coincide con ninguna) y del RECADV (`cantidad`).
  Cifra ilegible → no se compara. Es observación (columna `diferencias`), nunca Otros. Validado con el
  reclamo real: 5 de 35, entre ellas una con "cod. 11910 no se recibió" en el parte. NC que suman más que
  su factura: también observación.
- Un PDF que ya se procesó en otra tanda (mismo hash, `<salida>/.registro.json`) NO se saltea: el usuario
  pidió que la tanda se procese igual aunque haya facturas repetidas. Se avisa en el log y sus facturas
  van por `agregados` (no se repiten hojas). El registro guarda la primera tanda donde apareció.
  Lo escaneado de más va a `<tanda>/Facturas repetidas/` (`exportar.REPETIDAS`, en el manifiesto): la
  factura agregada a otra tanda entera, y dentro de la tanda (`exportar.separar_repetidas`) la copia con la
  misma leyenda (ORIGINAL dos veces) o las mismas hojas (mismo hash y página), y los documentos repetidos
  (mismas hojas o mismo tipo y N° propio). Las hojas seguidas del mismo PDF con la misma leyenda son una
  sola copia (factura de 2 páginas). Sin leyenda no se adivina. En la ventana, filas grises (tag «Repetida»).
- Factura reescaneada en otra tanda (`clasificador/agregados.py`, `<salida>/.agregados.json`): lo nuevo
  se agrega al PDF de la tanda dueña, que se rearma desde sus hojas propias + aportes (idempotente). La
  fila de la tanda nueva apunta con `../<tanda>/...`. Si la dueña se rehace y la factura ya no está bien,
  la otra se rehace sola (`procesar.hay_que_rehacer`).
- Correcciones a mano (`clasificador/correcciones.py`, `<salida>/.correcciones.json`, por hash de archivo
  y página): número de cualquier factura o nota (`numero`), factura de un documento o nota (`factura`),
  "otro" (también una factura: `agrupar` mira `p.otro` antes que `es_factura`), y deshacer. Una hoja puede
  tener número y factura a la vez (`combinar`). La tanda guarda `.para_corregir.json` con TODO (cada
  factura, documento y nota, con `problema` si hay) y la huella de sus correcciones en el manifiesto.
  El usuario pidió que sea "a prueba de errores": `resolver` interpreta lo escrito (corto, completo o
  como en Tango), no adivina si hay varias facturas posibles o el número está cortado, avisa si no
  existe, si ya existe otra igual o si salió del QR, y la ventana muestra un resumen antes de guardar.
  La ventana (`App._corregir`) vigila el cuadro de búsqueda cada 300 ms (anda también al pegar).
- Puntos de venta (`config.yaml`): `[12, 13]`. El primero es el principal y se usa cuando el número
  viene sin punto de venta o con uno ilegible; el 13 (facturas MiPyME) solo si está escrito. Una NC
  que indica una factura que no está, pero hay una sola con el mismo número en otro punto de venta, se
  asocia a esa con una observación.
- Resumen mensual por cliente (`clasificador/resumen.py`): Excel desde todos los índices, sin repetir
  números; se arma después de procesar.
- Remitos propios (sobre todo Corporación Afiliada del Sur): tipo `catalogo/propios/remito_propio.yaml`
  (no es `propio: true`, se trata como documento) y campo `remitos` de la factura. Se asocia por la factura
  que indica el remito o, si no se lee, por la factura que lo lista; si las dos dicen cosas distintas, a
  revisar. Columna `remitos` del índice (lista de la factura + escaneados), buscable en la ventana.
  Ajustado con los escaneos reales de Corporación: el remito del sistema ("Remito: R0001500003292",
  punto de venta 0015) NO trae la factura, trae "OC: N" y "Cantidad de Mercaderia"; la factura lista los
  remitos por sus últimas cifras ("3292-3312-3373-" antes de "ENTREGAR EN"). Se asocia por la lista de la
  factura y, si no figura, por la orden de compra (única en el lote); si tampoco, por orden de escaneo y a
  revisar. Las cantidades de los remitos se suman contra CANT. MERCADERIA. Remito que la factura nombra y
  no se escaneó: observación. La OC de Corporación ("Orden de compra STX 37075") es otro documento
  (`catalogo/otros/orden_compra_corporacion.yaml`) y se asocia por OC.
  También el formato con logo de Southex (2 hojas, "Pag. 1 de 2"): el OCR parte "com pra" y el número
  ("STX 31 665"), por eso el formato `junto` del catálogo (junta cifras separadas por espacios). El mail
  impreso de Tamash con "ORDEN DE COMPRA STX 38801" en la 2.ª hoja: las dos hojas son la OC
  (`agrupar._mail_con_orden_de_compra`), no un "otro". La OC de la factura se controla con la del recuadro
  de observaciones, arriba de la lista de remitos (`orden_compra_obs`, `analizar._orden_compra`): si difieren
  en una sola cifra agregada o comida, vale la del recuadro (pasó: "290822" por 29822).
- Remito de talonario ("R N° 00001-00042830", `remito_talonario.yaml`) e informes de recepción de INC
  (`catalogo/inc/`): no traen la factura; van por orden de escaneo con `es_lo_normal: true` (observación,
  no Otros). La nota de recepción de INC trae "Remito R 0012-000NNNNN" y se asocia por ese número.
- NC/ND de Tango con la factura impresa sin el último dígito ("FAC A000120002045"): se guarda como
  `ref_cortada` y se asocia a la única factura del lote que empieza así (`numero_incompleto`); si hay
  varias, a revisar.
- Orden de compra de la factura: formato `orden_compra` (número de 5 a 12 cifras en las 3 líneas que
  siguen al rótulo, sin CUIT ni fechas). Con las muestras: 51 de 53 facturas.
- Reclamos (`clasificador/reclamos.py`, botón «📨 Reclamos», `App._reclamos`): el usuario carga el Excel de
  facturas impagas que le pasa el gerente (formato libre: columna por título N_COMP/Factura/Nro, o cualquier
  celda con número completo) y se arma `<salida>/Reclamos/<fecha> <nombre>/` con copias de los PDF en el orden
  del Excel, las NC sueltas que las corrigen, `Todas las facturas juntas.pdf` y `Detalle del reclamo.xlsx`
  (hoja «Faltan escanear»). Número corto en dos puntos de venta: vale el principal; si no está, a revisar.
  Las carpetas de Reclamos no son tandas (no tienen `indice.csv` arriba).
- Tango (`clasificador/tango.py`): solo lectura del último `.xlsx` en `<salida>/Tango/`. Si cambia
  el Excel, las tandas se rehacen (firma en el manifiesto). Un importe distinto es observación, no Otros.
- Análisis en paralelo a prueba de caídas (`escaneo.analizar_entradas`): si un proceso lector muere
  (BrokenProcessPool: memoria, antivirus, una hoja que rompe el lector; pasó en la PC del usuario con 33 PDF),
  lo leído se guarda en la caché y lo que falta sigue de a una hoja (`_de_a_una`); la hoja culpable va a
  Otros con "No se pudo leer esta hoja" y no se cachea. Si se caen 3 seguidas, sigue sin procesos aparte.
  Un error común en una hoja tampoco frena la tanda (`_trabajo`).
- Botón «⏹ Detener» (`App._detener_proceso`, al lado de la barra de avance): `procesar_lote(detener=...)` →
  `analizar_entradas` corta entre hoja y hoja con `escaneo.Detenido` (cancela lo que faltaba del pool sin
  esperarlo). Lo leído queda en la caché; la salida de la tanda no se toca (se corta antes de exportar).
  La tanda y las que estaban en cola quedan «Detenida» (`intentada = firma`: no se rehacen solas hasta que
  cambien sus archivos o se toque «Procesar ahora»/«Rehacer»).
- Vista en vivo (`clasificador/en_vivo.py`, `Vista`, probado en `tests/test_en_vivo.py`): `analizar_entradas(al_leer=...)`
  manda cada hoja (también las de la caché) a la ventana, que muestra una fila por factura leída (número, cliente
  por config/Directorio/OCR, fecha, importe, documentos que la nombran), redibujando a lo sumo ~2 veces por
  segundo. Es vista previa: los PDF se siguen armando al final (se pidió poder detener sin dejar nada a medias)
  y al terminar se reemplaza por el índice. Las filas llevan `en_vivo` (doble clic avisa que falta el PDF).
- Dos empresas, una pestaña cada una (pedido del usuario: Song y CALS, la de CALS se usa menos). CALS: CUIT
  30703250471, punto de venta 7, mismo Tango, mismos clientes y documentos. Datos en `config.EMPRESAS` (en el
  código, porque la instalación nunca pisa el config.yaml; se pueden cambiar con «empresas: cals:» en config.yaml)
  y `cargar_config(empresa=...)`. Las frases de los YAML para reconocer los comprobantes propios sin QR
  («song», el CUIT) se cambian al cargar el catálogo por las de la empresa (`catalogo._cambiar_emisor`,
  `Config.frases_emisor`); el catálogo de Song queda igual (no se reanaliza nada). En la ventana: `app.Empresa`
  (cfg, carpetas, tandas, cola, selección, Tango); `self.tandas`, `self.salida`… son propiedades de la empresa
  de `self.emp` (`App._en(emp)` para trabajar con otra; en un hilo, la del hilo o la pestaña a la vista). Se
  vigilan las dos; lo de la pestaña oculta no se dibuja (`_se_ve`). Una tanda a la vez (`emp_trabajo`).
  Carpetas de CALS en preferencias.json («empresas»), por defecto `<carpeta de Song>_CALS`; no pueden
  coincidir con las de Song. CLI: `--empresa cals`. Probado con 8 facturas reales de CALS del 19/11.
- PDF con hojas de Song y de CALS (`clasificador/empresas.py`, `procesar._pasar_a_otras_empresas`, antes de
  agrupar): la factura de la otra empresa se reconoce por el aviso «QR de ARCA de otro emisor (CUIT …)» (sin
  campo nuevo ni reanálisis); sus documentos van por la factura que indican (número de la tanda, punto de venta
  de la otra empresa, o el nuestro solo si estaba escrito en `ref_crudo`) y, si no, por orden de escaneo. Esas
  hojas se COPIAN (`copiar_hojas`, «x - hojas 8-10, 15.pdf», no se reescribe si ya existe, fecha del original)
  a `<madre de la otra>/<tanda> (desde Song)` y salen de la tanda (observación en LEEME y log). Sin QR legible,
  Otros como antes. La ventana pasa las carpetas de las pestañas (`otras_empresas`); por consola, las del config.
- Estilo de la ventana (1.12, pedido «más moderna y linda»): encabezado blanco con logo, paleta en las constantes de
  `app.py` (TEXTO, BORDE, acento VERDE, estados suaves), superficies blancas con borde fino y esquinas de 10-16,
  pestañas de empresa con subrayado, tarjetas de números blancas con un punto de color (la elegida se pinta),
  tabla más aireada sin borde del tema. «Sin documentos» ya no pinta la fila de amarillo (es lo normal).
- Dos estilos de ventana (1.13, el usuario eligió dos de cuatro maquetas y pidió poder pasar de uno al otro):
  «Grande» y «Cálido», en `clasificador/temas.py` (sin tkinter; `tests/test_temas.py` controla que todo pase
  contraste 4.5:1). Los colores de `app.py` son variables del módulo que pone `_aplicar_tema` (VERDE = acento,
  OK = «todo bien»); `_t()` agranda la letra en «Grande». `LATERAL_ARMADO` («Cálido») arma barra lateral con
  tandas y secciones y el avance abajo; «Grande», secciones arriba y el avance arriba en oscuro. El cambio
  (`App._cambiar_estilo`) destruye y rearma la ventana sin tocar el proceso en curso (conserva la tanda
  elegida; los cuadros abiertos quedan). Guardado en preferencias.json («estilo»). Recuadro «Leyendo ahora»
  (`_armar_banner`, `_pintar_banner`: hoja, facturas encontradas, tiempo que falta, Detener) y «Para mirar»
  (`_pintar_para_mirar`: hasta 2 casos, 1 en pantallas bajas, con Corregir y Ver PDF). Pantalla baja o angosta
  (`_bajo`, `_angosto`): tarjetas de números en una línea y columnas más finas. Sin emojis en los botones.
  1.13.1: en «Cálido» la zona de carga no tiene recuadro (con la escala de Windows las esquinas se veían cortadas):
  botón «Nueva tanda» a lo ancho y abajo «Tanda» + nombre + «Carpeta»; las pestañas Song/CALS van en grilla pareja.
- Velocidad (1.14, pedido «¿se puede hacer más rápido?»): lo que más tarda es Tesseract. `ocr.ocr_pagina` probaba las
  4 rotaciones salvo que aparecieran 2 frases del catálogo; ahora corta también si la primera lectura tiene
  `DERECHA_SEGURA` (15) palabras comunes (derecha da 20-40, girada 0-5). Con hojas reales: de ~2,5 lecturas por hoja a 1 (168 hojas: 428 → 183), ~40 % menos tiempo por hoja,
  misma rotación en todas. No cambia lo leído, así que no se subió `VERSION_ANALISIS`.
- Actualizar desde la ventana (1.14, pedido «sin entrar a GitHub»): `clasificador/actualizar.py` consulta solo el
  `__version__` publicado en raw.githubusercontent.com (al abrir y cada 6 h; `buscar_actualizaciones: false` lo apaga) y,
  si hay una nueva, aparece «Actualizar a X» en el encabezado (`App._poner_boton_actualizar`, sobrevive al cambio de
  estilo). Al tocarlo (no mientras se procesa) corre una copia en TEMP de `actualizar.bat` (CRLF, `.gitattributes`):
  espera que se cierre la ventana, baja `bajar_e_instalar.ps1` y lo corre con la carpeta del programa; `instalar.ps1`
  vuelve a abrir el programa al final.
- Corregir sin rehacer la tanda (1.17, pedido del usuario): «Guardar corrección» no cierra la ventana; la tanda va
  primera en la cola (`_encolar(rapida=True)`, `Tanda.rapida`: sin «Leyendo ahora» ni vista en vivo, la tabla queda) y
  al terminar `_fin` avisa a la ventana (`App._al_terminar`), que muestra «Listo, ya quedó corregido» con «Ver la factura»
  y «Deshacer» (vuelve las correcciones a como estaban antes de ese guardado). Si se está leyendo otra tanda, dice que se
  aplica apenas termine; «Detener» no borra una corrección en cola. Al rehacer una tanda solo se reescriben los PDF que
  cambian (`exportar.Escritor`, huella de hojas en el manifiesto, `huellas`); «Rehacer» (forzar) sigue reescribiendo todo.
  Las facturas con hojas agregadas desde otras tandas se reescriben siempre (`no_reusar`: `rearmar` cuenta sus páginas).
- Ventana más simple (1.18, aprobado por Mia, pensado para gente grande): un solo estilo (el de letra grande; se sacó
  «Cálido», `LATERAL_ARMADO` y el selector; `temas.py` queda con uno solo para el control de contraste). Encabezado:
  nombre, empresas, buscador y «Configuración» (`App._configuracion`: un renglón por cosa con su botón, se cierra al
  elegir una; tiene Clientes, Reclamos, Resumen, Tango, Enseñar, Carpetas, carpeta de escaneos, `_ver_registro` y el
  interruptor «Procesar automáticamente»). La pestaña «Registro» ya no se ve (`txt_registro` sigue armado, sin
  mostrar). «Para mirar» muestra todos los casos con contador, en una lista con barra si no entran; «Corregir» de un
  caso abre `_corregir(fila)`. «Vencen esta semana» (`clasificador/vencimientos.py`, sin tkinter, probado en
  `tests/test_vencimientos.py`): facturas de la cuenta corriente de Tango sin cobrar (estado distinto de «Imputada»)
  con FECHA_VTO de lunes a domingo, por cliente (nombre de las tandas o RAZON_SOC), con su PDF si se escaneó; recuadro
  abajo a la izquierda (`_mostrar_tango`), ventana `_vencimientos` y «VENCE ESTA SEMANA» en la columna «Tango (cobro)»,
  que pasó al lado del importe para que se vea sin correr la tabla.
- Tamaño y paneles plegables (1.19, pedido «poder agrandar y achicar las cosas y ocultar cosas con botones»): A−/A+ en el
  encabezado (`App._cambiar_tamano`, `TAMANOS` 0,8-1,4) usan `ctk.set_widget_scaling` y rearman la ventana (`_rearmar`;
  la tabla ttk se agranda aparte en `_estilo_tabla` y sus columnas). No se reescala en vivo: customtkinter pierde
  bordes y corta textos. Al rearmar, lo viejo se esconde y se destruye 600 ms después con la vuelta de sus CTkTextbox
  cortada (`_apagar_relojes`): si no, el after() pendiente de un cuadro destruido caía en una lambda nueva con el
  mismo nombre en Tcl (clic fantasma en las tarjetas). «Ocultar»/«Mostrar» (`_boton_plegar`, `PLEGABLES`): Escaneos
  nuevos, Vencen esta semana y Para mirar (oculto deja el título con el contador). Las dos cosas en
  preferencias.json («tamano», «ocultos»), por PC.
- `docs/Cómo songscan lee cada factura.pdf`: explicación para el usuario (datos inventados), hecha con HTML + Playwright.
- Código de cliente y ventana «Clientes» (1.15, pedido «buscar todos los documentos de una empresa con el código que
  está en la factura, Cencosud es 100200»): `clasificador/codigos.py`. La factura lo imprime entre paréntesis tras
  «RAZON SOCIAL:» con letra de máquina; el OCR confunde cifras con letras («(UUU/UU)» = 000700) y en muchas se saltea
  el renglón (toca la línea del recuadro), por eso `leer_codigo_imagen` mira el texto y, si no, solo esa franja sin
  líneas (`_franja`), y `_CIFRAS` traduce las confusiones. Con 409 facturas reales: 225 leídas y el votado por CUIT
  dio bien en todos los clientes conocidos. Código de una fila (`codigo_de_fila`): a mano > COD_CLI de Tango >
  votado del CUIT (la lectura suelta de una factura NO, partiría al cliente); se muestra como está impreso (6 cifras)
  y se compara sin ceros (`normal`). `dudoso` (lecturas que no coinciden o que no son de 6 cifras) → «?» y «para
  revisar». Se guarda en `.clientes.json` (`_codigos`, `_codigos_tango`, `_codigos_a_mano`, `_codigos_intentados`).
  Campo nuevo `Pagina.cod_cliente` para lo que se analiza desde ahora; NO se subió `VERSION_ANALISIS` ni se tocó el
  YAML de la factura (eso habría vuelto a leer todas las facturas): lo viejo se completa al abrir «Clientes» leyendo
  hasta 3 facturas por CUIT sin código (`pendientes`, `leer_de_pdf`, en un hilo, hasta 3 vueltas). `App._clientes`
  (lista, comprobantes, mes, Abrir PDF, Juntar en un PDF y Excel en `<salida>/Clientes/`, Cambiar código). El buscador
  general reconoce el código y ofrece «Ver todo en Clientes».
- «Releer dudosas» (1.16, pedido «volver a procesar una sola vez si hay facturas con dudas, aprovechando que ya se
  procesó»): `procesar_lote(releer_dudosas=True)` → `procesar.hojas_dudosas` (las de `escaneo.es_dudosa`: sin
  identificar, factura sin QR, aviso de número dudoso, documento de un tipo con `factura_ref` que no lo leyó; más las
  claves de los ítems de `.para_corregir.json` con problema o en Otros) → `analizar_entradas(releer=...)` las pasa por
  `analizar_pagina(a_fondo=True)` (imagen a `dpi_reintento`, las 4 rotaciones, QR aunque no parezca factura con alta
  a 1,25 × `dpi_reintento`, `_releer_campo` también si no apareció el número). Queda la lectura nueva solo si es
  mejor (`escaneo.mejor`); igual la hoja queda con `_a_fondo` en la caché y no se relee más. No cambia la lectura
  normal: no se subió `VERSION_ANALISIS`. En la ventana, `App._releer_dudosas` encola con `forzar="dudosas"`.
  Con la salida de prueba del Drive (142 hojas): 6 releídas en ~1,5 min, una factura recuperada por QR.
- Aviso de versión nueva (1.16.1, pedido «que avise si hay una versión disponible y actualice»): además del botón,
  `App._ofrecer_actualizacion` pregunta con un cartel (una vez por versión y por apertura; nunca mientras se procesa
  o hay tandas en cola: pregunta al terminar, desde el mensaje «fin»). «Sí» → `_actualizar(preguntar=False)`.
  La versión publicada y la descarga salen de la rama main (`__init__.py` y el zip de `refs/heads/main`), no de las
  etiquetas: que falten etiquetas en GitHub no afecta la actualización.
