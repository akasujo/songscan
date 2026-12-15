# Cómo sumar un cliente o un documento nuevo

## Antes que nada: ¿hace falta?

- **Clientes que solo tienen la factura** (y a veces una nota de crédito o débito), como South:
  **no hay que hacer nada.** El programa ya los procesa. El nombre del cliente sale solo del CUIT
  (de Tango o de lo que ya aprendió); si se quiere fijar a mano, va en `clientes` de `config.yaml`.
- **Clientes que mandan un papel propio** (remito conformado, parte de recepción, RECADV,
  comprobante de recepción…) que hay que juntar con la factura: ese papel hay que enseñárselo
  al programa una vez, con el asistente.

## 1. Enseñarle un documento nuevo con el asistente (sin escribir nada a mano)

1. **Escanear entre 4 y 10 ejemplos**, cada uno **justo después de su factura**:
   factura, documento, factura, documento… Así el asistente sabe a qué factura corresponde cada
   documento y aprende solo dónde figura el número. Guardar todo en una carpeta.
2. **En la ventana: 🧠 Enseñar documentos → Sumar un documento de un cliente.** Escribir el nombre
   del cliente y el del documento, elegir la carpeta y tocar *Empezar* (o arrastrar la carpeta sobre
   `sumar_documento.bat`, que pregunta lo mismo en una consola). Hace el resto (tarda unos minutos):
   - lee cada página;
   - elige las **frases que identifican** al documento: las que se repiten en los ejemplos y no
     aparecen en las facturas ni en otros documentos;
   - busca **dónde figura el número de factura** (por ejemplo, después de "Nro. Documento");
   - lo **prueba** con los ejemplos y con las demás páginas, y muestra el resultado:
     - `✔` lo reconoce y lee bien la factura;
     - `~` lo reconoce pero lee otro número (puede ser que el cliente anotó otra factura: es
       lo que el programa marca para revisar);
     - `✘` no lo reconoce, o confundiría otra página con este documento.
3. Si dice **"Todo bien"**, confirmar y queda guardado en `catalogo/<cliente>/<documento>.yaml`.
   Las tandas que tenían páginas sin identificar se rehacen solas la próxima vez que se procese.

Si los ejemplos no se escanearon después de su factura, el asistente pregunta el número de factura
de cada uno. El texto que leyó queda en la carpeta de resultados, en `Asistente/` (no va al
repositorio), por si hay que mirar qué entendió.

## 2. Guardar los ejemplos como muestra

En **🧠 Enseñar documentos → Muestras**, elegir la misma carpeta (u otra tanda real) y tocar
**Guardar como muestra** (o arrastrarla sobre `guardar_muestra.bat`). La copia a
`tests/muestras/` (no se mueve el original), la procesa y muestra el resultado. Si es el correcto,
se confirma y queda guardado como **lo esperado**.

Desde ese momento, **Probar todas las muestras** (o `probar_muestras.bat`) vuelve a procesar todas las muestras y cuenta qué
cambió, en castellano: "tal archivo tenía que ser parte de la factura X y salió…". Conviene
correrlo después de sumar un documento o de cualquier cambio en el programa, para asegurarse de
que lo que ya andaba sigue andando.

Los escaneos de muestra quedan solo en la PC (no se suben al repositorio). Lo que sí se sube es el
resultado esperado (`tests/aceptacion/<muestra>_esperado.csv` y `muestras.yaml`), que tiene nombres
de archivo, tipos y números de factura.

## 3. Retocar a mano (opcional)

El asistente escribe un YAML comentado que se puede abrir con el Bloc de notas. Lo habitual es
sacar o agregar una frase de `alguna`, o cambiar `minimo`. Para ver el texto que leyó el OCR de
cada página: `Asistente/<cliente_documento>/texto_leido.txt` en la carpeta de resultados.

### El YAML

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

### Probar después de tocar a mano

- `probar_muestras.bat` (o `python -m clasificador probar-muestras`).
- Para programadores: `python -m pytest` corre también todas las muestras.
