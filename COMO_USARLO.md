# Cómo instalarlo y usarlo (PC con Windows)

## Instalación (una sola vez)

1. **Lo más fácil:** bajar solo el archivo **`Instalar songscan.bat`** desde
   <https://github.com/akasujo/songscan/blob/main/Instalar%20songscan.bat> (botón de descarga ⬇ arriba a
   la derecha), y hacerle doble clic. Hace todo solo, con conexión a internet:
   - baja el programa a `C:\songscan`;
   - instala Python y Tesseract (el lector de texto) si faltan; para Tesseract, Windows puede
     preguntar si permitir cambios: tocar **Sí**;
   - baja el idioma español del OCR e instala las librerías;
   - pregunta, con una ventanita, la carpeta donde el escáner deja los PDF y la de resultados (si ya
     están en `config.yaml` y existen, no pregunta);
   - crea el acceso directo **"songscan"** en el escritorio y abre el programa.

   Tarda unos minutos. Para **actualizar** después, el mismo doble clic: baja lo nuevo sin tocar
   `config.yaml`, y si había documentos enseñados que cambiaron, guarda antes una copia en
   `C:\songscan\respaldo <fecha>`.

   Si ya tenés el programa en una carpeta (con `git clone` o el ZIP de GitHub), también sirve el
   doble clic en **`instalar.bat`** dentro de esa carpeta: hace lo mismo menos bajar el programa.

   **Si dice que no hay Python:** el instalador busca Python en todos lados y, si no está, lo baja
   solo de python.org (para el usuario, sin permisos de administrador). Si igual falla (por ejemplo,
   la PC no deja bajar programas), instalarlo a mano desde <https://www.python.org/downloads/>: en
   la primera pantalla **tildar "Add python.exe to PATH"** y tocar *Install Now*. Después cerrar la
   ventana negra y volver a hacer doble clic en `instalar.bat`. El Python que abre la Tienda de
   Windows al escribir `python` no sirve: no es un Python instalado.

   **Si falla Tesseract** (el lector de texto): el instalador lo baja e instala solo. Si Windows
   pregunta si permitir cambios, tocar **Sí**. Si igual falla, instalarlo a mano desde
   <https://github.com/UB-Mannheim/tesseract/wiki> (el instalador de 64 bits, todo *Siguiente*, sin
   cambiar la carpeta) y volver a hacer doble clic en `instalar.bat`. El idioma español no hace
   falta elegirlo: lo pone el instalador.
3. Las carpetas se pueden cambiar después en **`config.yaml`** (con el Bloc de notas):

   ```yaml
   carpeta_madre: D:/Escaneos          # donde el escáner guarda los PDF
   carpeta_salida: D:/Escaneos_Salida  # donde el programa deja los resultados
   ```

   Usar barras `/`. Si el programa corre en el servidor, poner las rutas locales del servidor. Si corre
   en otra PC, la ruta de red (`//SERVIDOR/Escaneos`), **nunca una letra de unidad mapeada** (`Z:`):
   la tarea programada no la ve.

## Carpetas en el servidor

- `Escaneos`: el escáner guarda ahí directamente, todo suelto. Compartida con permiso de escritura para
  quienes escanean.
- `Escaneos_Salida`: compartida **solo lectura** para todas las PCs. Solo el usuario que corre el
  programa escribe en ella. Las demás PCs entran con un acceso directo a `\\SERVIDOR\Escaneos_Salida`.

## Uso diario

1. Escanear una vez por día. El escáner deja los PDF sueltos en `Escaneos`; no hace falta moverlos.
   - Primero la factura (ORIGINAL y/o DUPLICADO) y después sus documentos: partes, RECADV, notas de crédito.
   - No hace falta separar en "con parte" y "sin parte": el programa clasifica por contenido.
2. Abrir el acceso directo **"songscan"** del escritorio (lo crea `instalar.bat`;
   también se abre con `abrir_clasificador.bat`). En la ventana:
   - **Arrastrar los PDF (o una carpeta entera) a la ventana**, o usar *Elegir archivos…*. Se copian a
     la carpeta de escaneos (los originales no se tocan): los PDF sueltos van a la tanda del cuadro
     *Tanda* (por defecto, la fecha de hoy); una carpeta se convierte en una tanda con su nombre.
   - Con **Procesar automáticamente** prendido (en *Configuración*), lo nuevo se procesa solo. Eso incluye lo que el escáner
     guarde directo en la carpeta de escaneos: se espera a que los archivos dejen de cambiar unos segundos.
   - Los PDF que el escáner deja **sueltos** forman **una tanda por día de escaneo**, según la fecha con
     la que empieza el nombre del archivo: *Escaneo 2026-12-11*. No hace falta moverlos.
   - A la izquierda, cada tanda muestra su estado: *Procesando 40%*, *Lista*, *N para revisar*…
   - A la derecha, el resultado: los totales (tocando uno se filtra la lista) y las facturas.
     Rojo = con problemas, amarillo = sin documentos, violeta = diferencias para revisar. Al elegir una
     factura se ve abajo el motivo; **doble clic abre el PDF**. La pestaña *Problemas y avisos* muestra el
     LEEME. El registro técnico (el log) ya no está a la vista: se abre desde *Configuración*.
   - **✏ Corregir…** (en rojo si la tanda tiene algo para revisar; se puede usar siempre). Sirve para
     todo lo que el programa leyó o juntó mal:
     - el **número de una factura** que no se pudo leer o se leyó mal;
     - **con qué factura va** un remito, parte, orden de compra u hoja sin identificar;
     - **qué factura corrige** una nota de crédito o débito;
     - **mandar a Otros** algo que no va con ninguna factura (también una factura que no es nuestra);
     - **deshacer** una corrección hecha antes (vuelve a lo que había leído el programa).

     Arriba se elige qué mostrar: *Para revisar* (lo que tiene problemas), *Factura elegida* (si antes se
     tocó una factura en la lista) o *Todo*, y se puede buscar por número de factura, NC, remito u OC.
     *Ver* abre el papel. En cada caso se elige de la lista o se escribe el número: alcanza con los
     últimos números (`50101`); también se acepta completo o como sale en Tango (`A0001200050101`).
     El programa no deja guardar si algo está mal escrito, y pregunta si el número es dudoso: si hay
     varias facturas que terminan igual, si el número salió cortado (`2045` → ¿20451 o 20452?), si la
     factura no está escaneada, si ya existe otra con ese número o si el número había salido del código
     QR. Antes de guardar muestra un resumen de los cambios. Al tocar **Guardar corrección** la ventana
     queda abierta y la corrección se aplica enseguida, sin rehacer la tanda entera (solo se rearman los PDF
     que cambian): arriba aparece «Listo, ya quedó corregido», con **Ver la factura** y **Deshacer** (vuelve
     todo a como estaba antes de ese guardado). Si en ese momento se está leyendo otra tanda, avisa que se
     aplica apenas termine, y se puede cerrar la ventana. La factura queda con la anotación "asociado a mano". Si se elige una factura de otra tanda, el documento se agrega al PDF de
     esa factura. Las correcciones quedan en `.correcciones.json` de la carpeta de resultados (por el
     contenido de cada hoja: valen aunque se rehaga la tanda). **Los escaneos no se tocan.**
   - **Releer dudosas** (arriba, al lado de «Rehacer»): vuelve a leer, más despacio y con más cuidado, solo
     las hojas de la tanda de las que el programa no está seguro (facturas sin código QR leído, hojas sin
     identificar, documentos sin el número de factura o con un número dudoso, y lo que quedó «para mirar» o
     en Otros). Las demás no se vuelven a leer, así que tarda poco. Cada hoja se relee una sola vez: si se
     toca de nuevo, ya no hay nada para releer. Si la lectura nueva no sale mejor, queda la de antes. El
     registro dice cuántas se leyeron mejor.
   - **Clientes** muestra la lista de clientes con su **código** (el de Tango, el que la factura imprime entre
     paréntesis al lado de la razón social: Cencosud es 100200), nombre y CUIT. Escribiendo el código, el
     nombre o el CUIT aparece el cliente y todas sus facturas y notas de todas las tandas, la más nueva
     primero, con sus documentos. Se puede elegir un mes, abrir cada PDF (doble clic), **juntar todo en un
     PDF** o **pasarlo a Excel** (quedan en `<resultados>/Clientes/<código> <cliente>/`; son copias). Escribir
     el código en el buscador de arriba también lo encuentra.
     El código sale de Tango si se cargó el Excel; si no, se lee de las facturas y se elige el que más se
     repite entre las del mismo CUIT. Si las lecturas no coinciden, el código se muestra con «?» y dice
     «para revisar»: con **Cambiar código** se escribe el bueno (manda sobre lo leído). Las facturas que ya
     estaban procesadas no hace falta procesarlas de nuevo: al abrir «Clientes» se lee el código de unas
     pocas facturas de cada cliente, en segundo plano.
   - **📊 Resumen mensual** arma y abre `Resumen mensual por cliente.xlsx` (se actualiza solo después de
     cada tanda): una hoja por mes con una fila por cliente (facturas, importe, con y sin documentos, con
     problemas, con diferencias, notas de crédito y débito, neto) y una hoja *Detalle* para filtrar.
     Una factura escaneada dos veces cuenta una sola vez. Sin ventana: `procesar.bat` también lo arma, y
     en una consola `python -m clasificador resumen-mensual`.
   - **📨 Reclamos** arma la carpeta para reclamar facturas impagas. Se elige (o se arrastra) el Excel que
     pasa el gerente: sirve cualquier Excel que tenga los números de factura, como en Tango
     (`A0001200048386`), completos (`0012-00048386`) o solo el número (`48386`). Las notas de crédito y los
     recibos del Excel se saltean. La ventana muestra cada factura: **escaneada**, **escaneada con un
     aviso** (amarillo) o **FALTA ESCANEAR** (rojo); doble clic abre el PDF. Se pone un nombre (por ejemplo
     «Cencosud diciembre») y **Armar la carpeta del reclamo** crea `Reclamos/<fecha> <nombre>/` dentro de
     la carpeta de resultados con:
     - una copia del PDF de cada factura escaneada (con sus documentos), numeradas en el orden del Excel,
       y las notas de crédito sueltas que la corrigen;
     - `Todas las facturas juntas.pdf`, listo para mandar por mail;
     - `Detalle del reclamo.xlsx`: cada factura con fecha, cliente, importe, estado y documentos, y una
       hoja *Faltan escanear* con las que hay que buscar en los pilones.
     Si un número corto existe en dos puntos de venta (12 y 13), no adivina: lo marca para revisar. Los
     PDF se copian: las tandas y los escaneos originales no se tocan.
   - En **⚙ Carpetas** se cambian las carpetas y se puede marcar que el programa se abra al iniciar
     Windows, para que procese solo todo el día.

   Sin ventana: doble clic en **`procesar.bat`** (o la tarea nocturna) procesa lo nuevo o lo que cambió:
   un lote por día con los PDF sueltos y uno por cada subcarpeta.
   - Lo guardado hace menos de 2 minutos queda para la próxima corrida (puede estar escaneándose).
     Un PDF que no abre (dañado) se avisa y se saltea.
   - Si ya hay un procesamiento en marcha (la ventana o la tarea nocturna), el otro espera o avisa
     y no hace nada: nunca trabajan dos a la vez sobre la misma carpeta de salida.
3. Revisar en la carpeta de salida:
   - **`Facturas por día`**: una carpeta por **día** (fecha de la factura) y dentro una por
     **cliente**, con un PDF por factura que lleva el número como nombre. Es una sola para todas las
     tandas, igual que los pilones por día de la oficina: una factura de un reclamo queda en su día,
     junto con las demás de ese día, y no separada en la carpeta del reclamo.
   - En la carpeta de cada tanda quedan el índice, el log, `Otros` (lo que hay que revisar, con el
     LEEME), `NC sin factura` y `Facturas repetidas`.
   - **Facturas repetidas:** la tanda se procesa igual aunque traiga facturas ya escaneadas. Si una factura
     ya estaba en otra tanda, o se escaneó dos veces en la misma (dos ORIGINAL, o el mismo PDF dos veces),
     el PDF bueno queda en `Facturas por día` sin hojas repetidas, y lo escaneado de más va a la carpeta
     **`Facturas repetidas`** de la tanda, para revisarlo o tirarlo. En la ventana esas facturas se ven
     en gris y el índice dice dónde estaba la anterior. Si lo nuevo trae algo que la anterior no tenía
     (un remito, una orden de compra), se le agrega al PDF bueno. Una factura de 2 hojas (las dos dicen
     ORIGINAL) no se toma como repetida.
   - **En vivo:** mientras se procesa, la tanda se abre sola y las facturas van apareciendo en la tabla
     a medida que se leen, ya con su número, cliente, fecha e importe, ordenadas por día y cliente. Los PDF
     se arman todos juntos al terminar (así, si se detiene, no quedan archivos a medio hacer); ahí la tabla
     se completa con los documentos y los problemas de cada una.
   - **Detener:** mientras se procesa aparece arriba el recuadro **«Leyendo ahora»** con la hoja que va leyendo, cuántas facturas encontró, cuánto falta y el
     botón **Detener**. Corta después de la hoja que está leyendo, no toca lo que ya había en la salida,
     y las tandas que esperaban su turno quedan en pausa. Quedan como **Detenida** y no arrancan solas
     (salvo que lleguen archivos nuevos). Para seguir, elegila y tocá **Procesar ahora**: las hojas ya
     leídas no se vuelven a leer.
   - El PDF de cada factura lleva el número como nombre. Si tiene documentos (parte, remito, RECADV, nota de
     crédito) van en el mismo PDF, después de la factura. Una factura sola, sin nada más, es lo
     normal para muchos clientes y no se marca como problema.
   - Una **nota de crédito o débito** cuya factura se escaneó otro día va en su propio PDF
     (`NC 0012-00009356.pdf`), en la carpeta del día y del cliente. En el índice figura qué factura corrige y en
     qué tanda está. Si su factura no está en ninguna tanda escaneada, la nota va a la carpeta
     **`NC sin factura`** de su tanda; cuando se escanee la factura, la tanda se rehace sola y la nota
     pasa a la carpeta del cliente.
   - **Diferencias para revisar:** si la cantidad de mercadería de la factura (*CANT. MERCADERIA*) no
     coincide con lo que dice el parte de recepción (fila *Total Parte*: unidades, kilos o bultos) o el
     RECADV, la factura queda en la carpeta de su cliente pero se anota la diferencia (columna
     `diferencias` del índice, tarjeta violeta en la ventana y sección *Diferencias para revisar* del
     LEEME), para que una persona vea si corresponde una nota de crédito. Si alguna cifra no se pudo leer
     bien, no se compara (mejor no avisar algo falso). También se avisa cuando las notas de crédito de una
     factura suman más que la factura.
   - **Factura escaneada otra vez** (por ejemplo, llega el parte días después y se escanea de nuevo con la
     factura): lo que no tenía (el parte, el DUPLICADO) se **agrega al final del PDF que ya existía** en la
     otra tanda; no se arma otro PDF. En el índice de la tanda nueva figura dónde quedó, y el de la tanda
     vieja dice qué se le agregó. Rehacer cualquiera de las dos da lo mismo.
   - **Buscar:** en la barra de arriba de la ventana se escribe el número de factura (sin ceros
     adelante, por ejemplo `45570`, o completo, también como sale en Tango: `A0001200045570`), el de un parte, RECADV o remito, la orden de compra o la sucursal.
     Los remitos propios se encuentran por su número aunque no se hayan escaneado: alcanza con que
     figuren en la factura (columna `remitos` del índice). La orden de compra está en la columna
     `orden_compra` y en la hoja Detalle del resumen mensual.
     Busca en todas las tandas y muestra cada factura con sus documentos y el botón para abrir el PDF.
   - **Para mirar:** arriba de la lista de facturas aparecen **todos** los casos que hay que resolver (una
     factura a revisar o una hoja que fue a Otros), con un contador, su motivo y los botones **Corregir**
     (abre la corrección de ese caso) y **Ver PDF**. Si no entran, se pasan con la rueda del mouse.
   - **Vencen esta semana** (abajo a la izquierda): con la cuenta corriente de Tango cargada, dice cuántas
     facturas sin cobrar vencen de lunes a domingo y de cuántos clientes. **Ver** las muestra por cliente, con
     la fecha, el importe y el PDF si ya se escaneó (las que vencieron a principio de semana, en rojo). En la
     lista de facturas, la columna *Tango (cobro)* dice «VENCE ESTA SEMANA». Las ya cobradas no aparecen.
   - **Configuración** (arriba a la derecha): arriba quedan a la vista solo el buscador y este botón. Adentro
     está todo lo demás, cada cosa con un renglón que dice para qué sirve: *Clientes*, *Reclamos*, *Resumen
     mensual*, *Cuenta corriente de Tango* (cargar el Excel), *Enseñar documentos*, *Carpetas*, abrir la
     carpeta de escaneos, el *Registro técnico* y el interruptor *Procesar automáticamente*. La ventana tiene
     un solo estilo, con letra y botones grandes.
   - **Tamaño (A− y A+)**, al lado de *Configuración*: achica o agranda todo (letra, botones y la lista de
     facturas), de 80 % a 140 %. Lo que se está procesando sigue. Queda guardado en esa computadora.
   - **Ocultar / Mostrar**: *Escaneos nuevos*, *Vencen esta semana* y *Para mirar* tienen un botón para
     esconderlos y dejar más lugar a la lista. Escondido queda solo el título (en *Para mirar*, con el
     contador, para no olvidarse); **Mostrar** lo vuelve a abrir. También se recuerda en esa computadora.
   - **`Otros`**: lo que hay que mirar a mano, con el archivo **"LEEME - Problemas de cada factura.txt"**
     que explica cada caso.
   - `indice.csv`: se abre con Excel. Tiene una fila por factura con fecha, importe, cliente, documentos y estado.

Se puede correr las veces que haga falta: lo que ya se procesó no se repite. **Los escaneos originales
nunca se tocan.** Si se agregan escaneos a un lote (o se escanea más tarde el mismo día), el lote se
rehace solo, sin repetir el OCR de lo que ya estaba. Para rehacer uno que no
cambió, en una consola escribir `procesar.bat --forzar`.

## Song y CALS (dos pestañas)

Arriba, debajo del encabezado, hay dos pestañas: **Song** y **CALS**. Cada una tiene sus propias carpetas
(escaneos y resultados), sus tandas, su cuenta corriente de Tango y su resumen mensual: nunca se mezclan.

- CALS se reconoce por su CUIT (30-70325047-1) y su punto de venta 7: sus facturas quedan como
  `0007-000NNNNN`. Los clientes y los documentos (partes, remitos, OC) son los mismos que en Song.
- Las carpetas de CALS, si no se cambian, son `C:\Escaneos_CALS` y `C:\Escaneos_Salida_CALS`. Para
  cambiarlas: entrar a la pestaña CALS y tocar **⚙ Carpetas**. No pueden ser las mismas que las de Song.
- Las dos se vigilan siempre: si llegan escaneos de Song mientras estás mirando CALS, se procesan solos
  igual (la pestaña muestra ⏳ mientras procesa). Se procesa una tanda a la vez.
- **PDF mezclado (hojas de Song y de CALS):** se ordena igual. Al procesarlo, las hojas de la otra empresa
  (su factura y los documentos que la acompañan) se **copian** a la carpeta de escaneos de esa empresa, en una
  tanda «<tanda> (desde Song)» o «(desde CALS)», y se procesan solas en su pestaña. El escaneo original no se
  toca. El LEEME y el log de la tanda dicen qué hojas se pasaron. Los documentos van con la factura que
  indican (0007-… es de CALS; 0012-/0013-… de Song) y, si no indican ninguna, con la factura escaneada antes.
- La empresa de cada factura se sabe por el QR. Si una factura de la otra empresa no tiene el QR legible,
  no se adivina: va a **Otros** y hay que pasarla a mano a la carpeta de la otra empresa.
- `procesar.bat` y la tarea nocturna procesan solo Song. Para CALS por consola:
  `python -m clasificador --empresa cals procesar --madre C:/Escaneos_CALS --salida C:/Escaneos_Salida_CALS`.

## Sumar un cliente o un documento nuevo

- Un cliente que solo tiene la factura (y a veces una nota de crédito o débito) **no necesita nada**:
  el programa ya lo procesa.
- Si el cliente manda un papel propio para juntar con la factura (remito, parte, conforme…):
  1. escanear 4 a 10 ejemplos, **cada uno justo después de su factura**, en una carpeta;
  2. en la ventana, botón **🧠 Enseñar documentos** → pestaña *Sumar un documento de un cliente*:
     escribir el cliente y el nombre del documento, elegir la carpeta y **Empezar**. El programa
     aprende solo cómo reconocerlo y dónde figura el número de factura, lo prueba y pregunta si lo
     guarda (también se puede arrastrar la carpeta sobre `sumar_documento.bat`);
  3. en la pestaña *Muestras*, elegir la misma carpeta y **Guardar como muestra**.
- Después de cualquier cambio, **Probar todas las muestras** (en la misma pestaña, o
  `probar_muestras.bat`) controla que todas sigan dando lo mismo.
- Nada de esto usa IA ni internet: lee los escaneos con el mismo lector de texto del programa.

## Nombre de los clientes

El nombre sale de Tango (si se cargó el Excel) o de lo que se lee en las facturas: el programa junta
lo leído en todas las facturas de un mismo CUIT y usa el nombre que más se repite, así todas quedan
iguales. Si un cliente figura como «CUIT 30-…» o con el nombre mal leído: **🧠 Enseñar documentos →
Nombres de clientes**, escribirlo y **Guardar nombres**. Lo escrito a mano manda, y las tandas de ese
cliente se rehacen solas.

Más detalle en [docs/agregar_cliente.md](docs/agregar_cliente.md).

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

En el servidor: Programador de tareas de Windows → **Crear tarea básica** → nombre "Clasificador" →
Diariamente, a la hora elegida → **Iniciar un programa** → elegir `C:\songscan\procesar_nocturno.bat`.
Después, en las propiedades de la tarea, marcar **"Ejecutar tanto si el usuario inició sesión como si no"**.
Lo que pasó en cada corrida queda en `C:\songscan\historial.txt`.

## Actualizar el programa

**Desde la ventana (lo más fácil):** cuando hay una versión nueva, el programa **avisa solo** con un cartel
que pregunta «¿Actualizar ahora?» (una vez por versión cada vez que se abre; si se está procesando, pregunta
al terminar). Si se contesta «No», arriba a la derecha queda el botón **«Actualizar a 1.x.y»** para hacerlo
después. Al aceptar, el programa se cierra, se abre una ventana negra que baja lo nuevo
e instala lo que falte, y al terminar el programa se vuelve a abrir solo. Las carpetas de escaneos y
resultados y el `config.yaml` no se tocan. Si se está procesando una tanda, pide esperar a que termine.

Para saber si hay versión nueva, el programa solo consulta el número de versión publicado en GitHub (al
abrir y cada 6 horas); no manda ningún dato. Se puede apagar con `buscar_actualizaciones: false` en
`config.yaml`.

**Otra forma:** doble clic en `Instalar songscan.bat` (hace lo mismo). Con git: cerrar el programa,
`cd C:\songscan`, `git pull` y doble clic en `instalar.bat`.

## Si algo falla

- Abrir una consola en la carpeta del programa y escribir
  `.venv\Scripts\python -m clasificador verificar`. Indica qué falta.
- Si Tesseract está instalado en otra carpeta, poner la ruta en `config.yaml`, en `tesseract_cmd`.
- Para cada lote, `log.txt` dice qué se decidió con cada página y por qué.
- Si dice "Ya hay un procesamiento en marcha" y no hay ninguno, es que una corrida se cortó (por ejemplo,
  un corte de luz). Se libera sola a las 12 horas, o se puede borrar el archivo `.en_proceso` de la
  carpeta de salida.
