# Revisar una factura en Oracle APEX

Este recorrido usa una factura de ejemplo para comprobar que la aplicación extrae el número y el importe, y para registrar una corrección con su motivo. Necesitas una instancia de OCI Invoice Extractor y una cuenta de operador o revisor. Si acabas de instalarla, abre el enlace HTTPS de **Oracle APEX** en el correo del job. [Guía de despliegue](../README.md#desplegar-en-otro-tenancy-con-deploy-studio)

## Probar una factura individual

1. Desde el checkout, ejecuta `uv run --locked python scripts/sample_zip.py build/demo.zip`. El ZIP contiene `demo.pdf` con datos inventados. Descomprímelo para usar el PDF directamente.
2. En APEX, abre **Direct Processing**, elige **Billing** y `demo.pdf`, y pulsa **Run extraction**. El botón se habilita al elegir la plantilla y el PDF. En la vista de dos columnas, el visor y los resultados se desplazan por separado. Al navegar con el teclado, la etiqueta integrada se subraya para indicar el foco. Pulsa la flecha a la izquierda de **Direct Processing** y elige **Accept** para volver al formulario o **Cancel** para seguir revisando.
3. Busca **Número de factura** y **Total de la factura**. Con el catálogo inicial deberías obtener `DEMO-001` y un importe de 25.000 COP. Selecciona un campo encontrado para localizar su evidencia en la página. Un campo ausente, como el CUFE en este ejemplo, aparece como **Missing**.
4. Abre **Monitoring**, busca `demo.pdf` y, si hace falta, filtra por **Status**. **Template** muestra la plantilla aplicada. Usa el ojo para consultar los campos extraídos y **Download** para guardar el original cuando esté disponible. Los campos siguen accesibles para registros anteriores cuyo original temporal ya venció.

## Procesar el ZIP y guardar una revisión

1. Con una cuenta autorizada en OCI, sube `demo.zip` a Object Storage bajo **Source prefix** de **Billing** en **Templates**, por ejemplo `source/billing/demo.zip`.
2. Abre **Monitoring** y busca `demo.zip`. El ojo en la fila **Batch** abre los PDF, las plantillas y los campos detectados. El resultado esperado es un PDF procesado con el mismo número y total de la prueba individual.
3. En la fila del PDF, abre **View fields** y luego **Review** junto al campo. Introduce **Approved value** y **Reason**, y pulsa **Save correction**. La revisión se conserva junto al valor extraído. Si una extracción posterior difiere de una corrección vigente, APEX muestra la discrepancia.

## Qué ocurre con el archivo

**Direct Processing** guarda el PDF en `source/<plantilla>/<nombre>/<id>/original/<archivo>` del bucket privado. **Billing** usa `source/billing/`. En **Templates**, usa **Add** o **Import** para crear una plantilla, o usa el lápiz para editar una existente. La flecha a la izquierda del título vuelve a **Templates**. La papelera elimina la plantilla activa y sus campos de la lista y desactiva su prefijo tras confirmar. Las ejecuciones conservan la versión que usaron. Al guardar una plantilla nueva, el prefijo aparece en la lista y en Object Storage. Los archivos ZIP deben quedar bajo el prefijo de una plantilla. OCI Events invoca la Function y `INV_DATA` guarda la versión exacta de la plantilla aplicada. Los PDF del ZIP quedan en `extracted/`, bajo ese mismo prefijo. [Arquitectura](arquitectura/README.md) · [Pruebas](testing.md)

En **Monitoring**, el ojo de una fila **Direct** abre los campos extraídos sobre el historial. Al cerrar el diálogo puedes seguir consultando la lista con los filtros aplicados. El ojo de una fila **Batch** abre la lista de documentos del lote. La flecha de descarga recupera el original disponible. Los documentos del lote muestran la fecha de finalización y la duración `HH:MM:SS` cuando hay marcas de inicio y fin. El diálogo muestra los campos en filas numeradas.

La **X** del buscador borra el texto y actualiza el historial con el **Status** seleccionado. En el editor de plantillas, cada campo tiene un número, una papelera que pide confirmación antes de quitarlo del borrador y un lápiz para editarlo. El icono de guardar del campo y **Save** en la cabecera se habilitan cuando hay cambios pendientes. Al abrir un campo, el anterior se pliega y la lista se desplaza si hace falta para mostrar el formulario. La flecha junto a **Add field** despliega o pliega toda la lista. Si pulsas la flecha de regreso con cambios pendientes, **Save** guarda y vuelve a **Templates**, **Discard changes** vuelve sin guardar y **Cancel** conserva el borrador en el editor.

En una ejecución **Direct**, abre la acción de revisión de un campo **Needs review**. Usa **Approve suggestion** para aceptar el valor de Gemini o **Correct** para ingresar un valor con el motivo de la corrección. El campo pasa a **Approved** y conserva la evidencia de extracción. Cuando ya no quedan campos pendientes, la ejecución aparece como **Complete**.

Un administrador puede usar la papelera y confirmar con **Delete**. La ejecución se oculta del historial y quedan registrados el usuario y la hora. Se conservan el original, los datos extraídos y sus revisiones.

En **Description**, indica qué representa cada campo y cómo distinguirlo de otros parecidos. Cuando se habilita la extracción visual y falta un campo obligatorio, la Function incluye esa pista junto a las etiquetas de búsqueda. Los candidatos que devuelve el modelo quedan para revisión con su evidencia.

## Guardar una visualización en Dashboards

1. Con el asistente habilitado, abre **AI Assistant** y pregunta, por ejemplo, «¿Cuántas ejecuciones hay por estado?». Puedes abrir **Conversations** para continuar un chat. Al recargar, se recuperan la vista y el borrador de la pregunta.
2. Elige una visualización disponible para la respuesta. **SQL** abre la consulta parametrizada. Usa **Add visualization** para añadir la tarjeta a un dashboard existente o crear uno nuevo.
3. Abre **Dashboards** y pulsa **Save**. Haz clic en el título de una tarjeta para renombrarla o usa su menú para cambiar el tamaño, ver el SQL o quitarla. Arrastra su control de movimiento o usa las flechas del teclado. Pulsa **Save** para aplicar los cambios.
4. Pulsa **Refresh** para recalcular las tarjetas. El cuadro muestra la visualización, el estado y el tiempo transcurrido. Una actualización fallida conserva su último resultado. Haz clic en el nombre de un tablero para renombrarlo o para abrir la confirmación de borrado.

Cada tablero es privado. Oracle conserva los filtros validados, la distribución y el último resultado de cada visualización. Al actualizar, vuelve a aplicar los filtros sobre las vistas que permite el rol vigente. Los importes se agrupan por moneda. La consulta de importes usa campos de lotes extraídos por texto u OCR que siguen sin revisión.

El flujo de consultas y visualizaciones se adaptó de [Select AI Analyzer, revisión 4f0238c](https://github.com/jgangini/select-ai-analyzer/blob/4f0238c48f1d8db2b3c3cf20f5b4dbc01c8d4828/docs/tutorial.md).
