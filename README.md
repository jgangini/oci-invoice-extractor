<p align="center">
  <img src="docs/assets/invoice-scanner.png" alt="Escáner rojo que destaca dos campos de una factura" width="224">
</p>

<h3 align="center">OCI Invoice Extractor</h3>

<p align="center">Extrae campos de facturas PDF y revisa su evidencia y sus correcciones en Oracle APEX.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/Licencia-MIT-165D63?style=flat-square" alt="Licencia MIT"></a>
  <a href="https://github.com/jgangini/oci-invoice-extractor/releases/latest"><img src="https://img.shields.io/github/v/release/jgangini/oci-invoice-extractor?style=flat-square" alt="Última release"></a>
</p>

<p align="center"><strong>Tecnologías</strong></p>
<p align="center">
  <a href="terraform/ingestion.tf"><img src="https://img.shields.io/badge/OCI-Functions-C74634?style=flat-square" alt="OCI Functions"></a>
  <a href="apex/app"><img src="https://img.shields.io/badge/Oracle-APEX-C74634?style=flat-square" alt="Oracle APEX"></a>
  <a href="terraform/database.tf"><img src="https://img.shields.io/badge/Oracle-Autonomous%20AI%20Database-C74634?style=flat-square" alt="Autonomous AI Database"></a>
  <a href="terraform"><img src="https://img.shields.io/badge/Infraestructura-Terraform-654FF0?style=flat-square" alt="Terraform"></a>
</p>

<p align="center">
  <a href="#desplegar-en-otro-tenancy-con-deploy-studio">Despliegue</a> ·
  <a href="docs/tutorial.md">Tutorial de uso</a> ·
  <a href="docs/arquitectura/README.md">Arquitectura</a> ·
  <a href="docs/testing.md">Pruebas</a> ·
  <a href="docs/modelo/README.md">Modelo de datos</a>
</p>

OCI Events entrega a OCI Functions los lotes ZIP que llegan a Object Storage. La Function registra el objeto, despacha el procesamiento y usa RapidOCR cuando el PDF tiene texto ilegible o escaneado. Oracle Autonomous AI Database conserva los resultados y Oracle APEX permite revisar facturas y administrar plantillas.

## Desplegar en otro tenancy con Deploy Studio

Cada instalación utiliza los recursos, IAM, secretos y datos de la tenencia de destino. La configuración de OCIR está orientada al realm comercial de OCI. La fuente de la release es pública y el registro de imágenes y el bucket del despliegue son privados. El perfil que despliega debe poder invocar la Function en el compartimento elegido. `manage functions-family` ya incluye ese permiso. Para un perfil con permisos granulares se requiere `use fn-invocation`. [Permisos de OCI Functions](https://docs.oracle.com/en-us/iaas/Content/Functions/Tasks/functionsrestrictinguseraccess.htm)

En **Identity and Access Management (IAM)**, **Create IAM policies** es el modo predeterminado. Terraform crea cinco sentencias repartidas en tres políticas. La identidad que ejecuta Resource Manager necesita crear y eliminar esas políticas en sus compartimentos. Comprueba la capacidad disponible en las jerarquías correspondientes. La política de objetos se adjunta al compartimento real del bucket, que puede ser distinto al de la Function. [Límite de sentencias por jerarquía](https://docs.oracle.com/en-us/iaas/Content/Identity/policymgmt/policy-limits-compartment-hierarchy.htm)

**Use existing IAM policies** omite las tres políticas. El stack no las busca, importa, actualiza ni elimina. Elige este modo para un stack nuevo cuando el equipo IAM ya cubra estas operaciones con los recursos concretos de la instalación:

- OCI Events y el principal de recurso de Oracle Autonomous AI Database pueden invocar `extract`.
- La Function puede consultarse e invocarse a sí misma, leer los ZIP del bucket bajo el prefijo elegido y leer el secreto de ejecución de Vault.
- El principal de recurso de Oracle Autonomous AI Database necesita `OBJECT_CREATE` para las cargas desde APEX y `OBJECT_READ` para abrir y descargar los PDF y ZIP originales. Limita ambos permisos al bucket y prefijo de origen de la instalación. El principal de la Function requiere además `OBJECT_CREATE` limitado a los objetos bajo `extracted/` para conservar los miembros de los ZIP.

Las políticas pueden estar adjuntas a un compartimento superior. Las sentencias que nombran un OCID concreto de otro despliegue no cubren una Function o un secreto nuevos. **Validate** avisa sobre este requisito. El instalador comprueba después que la identidad de despliegue pueda invocar la Function y que la Function lea el secreto y consulte la base antes de habilitar Events. Prueba una carga desde APEX y una carga ZIP para confirmar el acceso restante de extremo a extremo. Este modo evita exigir permisos para gestionar estas políticas. La identidad de despliegue sigue necesitando permisos sobre los demás recursos del stack. Si gestionas Terraform directamente, conserva el modo de IAM con el que creaste cada estado. Cambiar de **Create IAM policies** a **Use existing IAM policies** en un estado previo planearía eliminar las políticas que ya administra Terraform.

1. En Deploy Studio elegir **OCI Invoice Extractor**, la release y la región. Cargar el perfil OCI y la clave mediante los controles del instalador. Seleccionar o crear el compartimento.
2. En **Object Storage**, elegir **Create new bucket** e indicar un nombre disponible, o **Use existing bucket** y elegir uno por nombre. Deploy Studio propone `oci-invoice-extractor` para un bucket nuevo y crea la carpeta `source/`. Un bucket reutilizado debe ser privado, de almacenamiento Standard, admitir escritura y tener habilitados los eventos de objetos. Al reutilizar un bucket, **Input folder prefix** indica el prefijo de entrada.
3. En **OCI Vault**, **Use existing vault** permite seleccionar por nombre un vault y su clave AES habilitada. **Create new vault** crea un vault dedicado. Durante el mismo APPLY, Terraform consulta directamente el primer servidor de `/etc/resolv.conf` en el ejecutor y espera hasta 15 minutos por un registro A del endpoint de administración. Con esa respuesta, Terraform pasa a crear la clave. La espera aparece como **Vault management DNS readiness**. Si vence el plazo, Jobs muestra el motivo registrado por la última consulta DNS. Cada instalación tiene sus propios secretos.
4. En **Oracle AI Database**, elegir **Create new database** y el perfil **Oracle AI Database 26ai · Transaction Processing (OLTP)**. La base se crea con 4 ECPU y 1 TB con licencia incluida y sin autoescalado de CPU. Introducir o generar la contraseña en **Database admin password**. **Use existing database** permite elegir por nombre una base OLTP 26ai en estado AVAILABLE e introducir la contraseña ADMIN para la instalación. Este modo requiere un endpoint público sin ACL que admita TLS sin wallet, APEX y ORDS habilitados, y el principal de recurso de ADMIN. El instalador comprueba acceso TLS desde el worker y la disponibilidad de los nombres reservados. Si los esquemas INV_DATA, INV_FN o INV_APEX, el workspace INVOICES o la aplicación 100 pertenecen a otra instalación, el preflight detiene el despliegue antes de modificar la base. La capacidad, ACL, credenciales ADMIN y ciclo de vida de la base existente permanecen bajo el control de su propietario.
5. En **Networking**, elegir **Create new VCN and subnet** para crear la VCN y la subred privada. El formulario propone `10.80.0.0/24` para la VCN y `10.80.0.0/25` para la subred. Si cambias los valores, la subred debe quedar dentro de la VCN. Para reutilizar una red, elegir **Use existing VCN and subnet**, seleccionar el compartimento de red y elegir una VCN y una subred privada de ese compartimento en la región seleccionada. El compartimento de la red puede ser distinto al del despliegue. El propietario de la red debe habilitar las rutas y permisos para OCI Functions, Oracle Services Network y la base. Terraform lee la red seleccionada y deja su configuración bajo control del propietario. Con **Create new database**, ambos modos de red muestran **Public IPv4 ranges for ADB and APEX**. El valor inicial `0.0.0.0/0` permite conexiones desde cualquier IPv4 al endpoint público mediante TLS y autenticación. Para restringirlo antes del despliegue, reemplazar ese valor por los CIDR públicos de salida del worker y de los usuarios de APEX, separados por comas. Usar prefijos /24 a /32 y /32 para cada IP individual. En ese modo, Terraform agrega la VCN de Functions a la ACL junto con los rangos indicados. [Requisitos de red de OCI Functions](https://docs.oracle.com/en-us/iaas/Content/Functions/Tasks/functionscreatingvcn.htm)
6. En **OCI Functions**, elegir **Create new Functions application** o **Use existing Functions application**. Para reutilizar una aplicación, seleccionar un compartimento de despliegue existente y la única subred privada ya asociada a esa aplicación. La aplicación debe estar activa en el mismo compartimento y región, ser x86, aceptar la imagen sin firma y tener libre el nombre `extract`. Se crea la Function y se conserva la configuración de la aplicación, incluido su logging. **Destroy** elimina la Function del despliegue y conserva la aplicación compartida.
7. Elegir **Create IAM policies** o **Use existing IAM policies** y definir el operador APEX y su contraseña. Pulsar **Validate** y luego **Deploy**. El worker prepara la imagen versionada de la release en el registro privado de destino. Resource Manager muestra el plan y el estado de sus recursos. El instalador crea el workspace **INVOICES**, instala la aplicación 100 y verifica que la Function lea su secreto de Vault y ejecute una consulta de solo lectura como `INV_FN`. OCI Events se habilita después de esa comprobación. Este flujo requiere una versión de Deploy Studio compatible con el inventario de aplicaciones, la preparación de imágenes y los hooks del manifiesto.

En modo reutilización, **Validate** comprueba el acceso de lectura a la aplicación y a su subred, además del permiso para listar sus funciones. La identidad que ejecuta el stack necesita `FN_FUNCTION_CREATE` para agregar `extract` y `FN_FUNCTION_DELETE` para retirarla. OCI confirma esos permisos al ejecutar la operación correspondiente. El despliegue también necesita las políticas de invocación desde Events y APEX y de lectura de objetos y secretos desde la Function. Reutilizar la aplicación evita consumir otra unidad de `application-count`. La nueva Function usa una unidad de `function-count`. [Permisos de OCI Functions](https://docs.oracle.com/en-us/iaas/Content/Identity/policyreference/functionspolicyreference.htm) · [Límites de OCI Functions](https://docs.oracle.com/en-us/iaas/Content/Functions/Tasks/functionsviewinglimits.htm)
8. En el correo del job terminado, abrir **Oracle APEX → Access URL** e iniciar sesión con el usuario y la contraseña iniciales. **Object Storage** indica el bucket y el prefijo para los ZIP. Usa el [tutorial de APEX](docs/tutorial.md) para comprobar la carga y la revisión con una factura sintética.

Deploy Studio muestra un ejemplo breve cuando se introduce un CIDR inválido. Terraform configura una ACL explícita con la VCN de Functions y el valor inicial `0.0.0.0/0` o los rangos públicos indicados. OCI exige esta ACL para TLS sin wallet en un endpoint público. Después del despliegue, el propietario puede ajustar los rangos públicos del worker y de los usuarios de APEX en OCI. Una IP dinámica nueva requiere actualizar la ACL. [Controles de acceso de Autonomous AI Database](https://docs.oracle.com/en-us/iaas/autonomous-database-serverless/doc/access-control-rules-autonomous.html)

La Function llega a los servicios de Oracle por la red privada. Para producción con usuarios desde cualquier red, Oracle describe un balanceador HTTPS público con dominio y certificado, Autonomous en endpoint privado y acceso privado del instalador. Ese perfil de red requiere infraestructura adicional. [Arquitectura de producción de Oracle](https://docs.oracle.com/en/solutions/deploy-autonomous-database-and-app/) · [Acceso APEX mediante un dominio propio](https://docs.oracle.com/en/cloud/paas/apex/gsadd/access-apex-using-vanity-url.html)

## Desarrollo y pruebas

Requiere Python 3.11 o 3.12, uv y Docker para comprobar la imagen Linux. Desde el checkout:

```powershell
uv sync --locked
uv run --locked python -m pytest -q
uv run --locked python scripts/sample_zip.py build/demo.zip
uv run --locked python invoke_local.py fixtures/object-create.json --archive build/demo.zip
```

La última orden usa el handler FDK y un almacenamiento local de prueba. Solo imprime conteos. Para probar la ruta OCR, pasar `--scan` al generar un segundo ZIP. Con el corpus privado instalado, `uv run --locked python scripts/check-corpus.py` lee los PDF y compara el número extraído con los CSV después de procesarlos. Los archivos de control nunca forman parte de la entrada al extractor.

El plugin **OCI Functions Workbench** ofrece `bootstrap`, `test`, `invoke`, `build`, `doctor`, `release-inputs` y `logs`. Para `invoke` desde el plugin definir `INVOICE_LOCAL_ARCHIVE` con el ZIP local y pasar el fixture a `--event`. Los mismos comandos de Python y Docker funcionan por sí solos en un checkout público.

## Modelo, plantillas y APEX

El esquema **INV_DATA** posee el modelo y los paquetes. **INV_FN** solo ejecuta la API de ingesta. **INV_APEX** consulta vistas y ejecuta la API de configuración y revisión. Las operaciones comprueban la identidad de la sesión APEX en el servidor. Se usan los roles ADMIN y REVIEW en INV_OPERATOR. Para incorporar revisores, crear sus cuentas de usuario final en el workspace y registrar su nombre en mayúsculas con el rol REVIEW mediante la cuenta de instalación autorizada. [Modelo de datos](docs/modelo/inv-data.html) · [Migraciones Oracle](database/schema.sql)

La instalación carga la plantilla **Billing**, con doce campos, y crea `source/billing/` en el bucket predeterminado. Si Studio crea el bucket, también deja una copia del catálogo en `source/invoice-catalog.json`. Cada campo declara su clave, tipo, etiquetas y aplicabilidad. Los nombres visibles de los campos, las etiquetas de búsqueda y la documentación del catálogo están en español. Los códigos y NIT mantienen sus ceros iniciales. Un campo ausente o ambiguo conserva su estado. [Catálogo inicial](source/invoice-catalog.json)

En **Templates**, el administrador puede crear una plantilla con **Add**, importar un JSON UTF-8 con **Import** o abrir una plantilla existente desde **Actions**. Al guardar una plantilla nueva, APEX crea su carpeta en Object Storage a partir del nombre y muestra el prefijo en **Source prefix**. Las ediciones conservan ese prefijo. **Template fields** muestra un formulario desplegable por campo. La descarga JSON está en **Actions**. Los JSON con la propiedad `version` se aceptan y esa propiedad se omite al guardar y exportar. Cada ejecución conserva su versión de plantilla.

En **Direct Processing**, el revisor elige una plantilla y selecciona o arrastra un PDF de hasta 12 MiB. **Run extraction** se habilita cuando ambos están seleccionados. Al pulsar el botón, los campos de carga se ocultan y aparece un indicador junto a **Run extraction** hasta que el documento termine. APEX recibe el PDF por partes verificadas y devuelve el identificador de la prueba cuando recibe el archivo completo. APEX guarda el original en Object Storage y consulta cada segundo el estado. OCI Events invoca la Function cuando se crea el objeto original. El nombre de la plantilla utilizada se muestra encima de las etapas. Si falla el envío, vuelve a mostrar el formulario con un mensaje. Durante el envío y la extracción, el visor y el panel de resultados muestran sus esqueletos. Cuando la extracción termina con éxito, el visor revela las páginas de evidencia o el PDF original en cuanto se cargan. Al terminar, el formulario sigue oculto. La flecha a la izquierda de **Direct Processing** pide confirmación. **Accept** vuelve al formulario y **Cancel** mantiene abierta la revisión. La vista previa y las páginas de evidencia usan direcciones propias de cada extracción, validadas en la sesión de APEX. Si falla una consulta, la reintenta. La Function aplica el mismo extractor que procesa los ZIP. Los selectores **Page** y **Overlay** están junto al visor. Cuando los paneles aparecen lado a lado, el documento y la lista de campos tienen barras de desplazamiento independientes bajo sus controles. **Template fields** muestra **Found** en verde junto a los campos encontrados y **Missing** en gris sobre una fila de fondo gris suave. Combina **Field** y **Field status** para filtrar la lista y los recuadros del visor por nombre y estado. Cada valor localizado enlaza con su recuadro de color. **Extracted fields** muestra el total y los campos encontrados. **Recognized text** muestra los fragmentos de texto nativo o de RapidOCR, incluso los que quedan fuera del catálogo, y su cabecera indica cuántos hay en la página. **Text region** permite aislar uno de esos fragmentos y su recuadro. Al pasar el puntero sobre una fila con evidencia, el visor oscurece gradualmente el resto de la página y destaca el área correspondiente. Si el resaltado queda fuera de vista, solo se desplaza el panel Document. El desplazamiento respeta la preferencia de movimiento reducido. Pulsa la fila o su marca para fijar el resaltado. Haz clic fuera de la hoja, pulsa una zona sin marcar o usa Escape para quitarlo. La etiqueta aparece separada del valor impreso. Para los servicios de una tabla, el visor puede recuperar las coordenadas de las celdas guardadas cuando todas se ubican de forma inequívoca en la misma columna.

El visor renderiza hasta 16 páginas por prueba, priorizando las que contienen campos. La capa de texto admite hasta 120 líneas por página y 800 en total e indica cuántas presenta. En **Monitoring**, la cuenta que inició la carga puede consultar los campos extraídos con el ojo y recuperar el original disponible con **Download**. La aplicación conserva los objetos sin un vencimiento de 24 horas. Las pruebas antiguas con un BLOB temporal mantienen su límite original.

Para procesar un ZIP, súbelo a Object Storage bajo el prefijo asignado a su plantilla, por ejemplo `source/billing/`. OCI Events invoca la Function cuando se crea el objeto. En **Monitoring**, el ojo del lote abre los documentos, su plantilla, los campos detectados y los tiempos registrados. El diálogo de campos muestra la evidencia y permite abrir una corrección con motivo.

### Respaldo visual opcional

En **Settings → Extraction**, un administrador puede elegir un modelo de visión bajo demanda del catálogo regional. La opción empieza desactivada. Para cambiarla, usa **Enable vision fallback**, pulsa **Save** y confirma. Si se activa, la Function intenta recuperar campos obligatorios ausentes o inválidos a partir de un máximo de tres imágenes de página. Conserva los valores ya encontrados y marca los candidatos recuperados como **Generative AI** y **Needs review**. Si el servicio no está disponible, conserva los resultados de la primera extracción.

Settings usa el compartimento de Deploy Studio y la región del despliegue. El paso de instalación actualiza el catálogo cuando se ejecuta con una identidad autorizada. **Gemini 2.5 Flash** requiere que el administrador confirme el envío de imágenes a Google a través de OCI Generative AI. Al guardar la activación, la Function verifica su acceso con una solicitud fija de texto. Los demás modelos externos se pueden guardar como preferencia con la extracción visual desactivada. Para habilitar un modelo alojado en OCI, la base valida su disponibilidad con `GENERATIVE_AI_MODEL_INSPECT`. La Function necesita `GENERATIVE_AI_CHAT` en el mismo compartimento y acceso al endpoint regional de inferencia. La política puede limitar la inferencia con `target.model.id`. [Permisos del catálogo](https://docs.oracle.com/en-us/iaas/Content/generative-ai/models-api-permissions.htm) · [Permisos de inferencia](https://docs.oracle.com/en-us/iaas/Content/generative-ai/model-permissions.htm)

Cada carga desde APEX guarda el archivo intacto en `source/<plantilla>/<nombre>/<id>/original/<archivo>`. La Function conserva los PDF de un ZIP en `extracted/`. Si el ZIP se carga directamente en el bucket, la copia de sus PDF queda en una carpeta junto al ZIP, dentro del prefijo de la plantilla. El registro de lotes nuevos exige un prefijo registrado. Los archivos de la raíz y de carpetas sin plantilla se ignoran.

La fuente editable está en `apex/app`. La release lleva un export SQL generado con SQLcl contra APEX 26.1. Validar con `apex validate -input apex/app`; importar en un workspace de construcción, exportar la aplicación 100 y probar la reinstalación del export sobre datos existentes. El instalador necesita una versión de APEX compatible con ese export. [Fuentes y licencia de la plantilla APEX](apex/NOTICE.md)

### Consultar con Select AI

En Deploy Studio, selecciona **Prepare Grok 4.7 profile** al crear o reutilizar Oracle Autonomous AI Database en Ashburn, Chicago o Phoenix. En APEX, un administrador activa **Settings → AI Assistant** y confirma el envío de preguntas a OCI Generative AI y xAI. En **Model**, Grok 4.7 es el valor inicial y Grok 4.3 es la alternativa. El máximo por pregunta admite de 1 a 1.000 caracteres y empieza en 500. **Query instructions** muestra un contador de hasta 2.000 caracteres de Markdown.

Abre **AI Assistant** para consultar ejecuciones, plantillas o importes extraídos de lotes por campo y moneda. Puedes guardar las visualizaciones en **Dashboards**. [Tutorial](docs/tutorial.md#guardar-una-visualización-en-dashboards) · [Flujo de Select AI](docs/arquitectura/README.md#oci-generative-ai)


## Operación y diagnóstico

**Destroy** elimina los recursos creados para esa instalación. Al confirmarlo se eliminan también los ZIP, las versiones históricas y las cargas incompletas de un bucket creado por el despliegue. Un bucket reutilizado conserva su contenido. En una base reutilizada, Studio solicita la contraseña ADMIN para retirar la aplicación 100, el workspace INVOICES y los esquemas propios INV_DATA, INV_APEX e INV_FN, incluidos los resultados. El instalador comprueba la identidad de cada esquema y del workspace antes de eliminarlos. Si se reutilizaron el vault y su clave, solo se programa la eliminación de los secretos de esa instalación. Los servicios de OCI sujetos a un periodo obligatorio de retención terminan de eliminarse en la fecha asignada por Oracle.

- **No aparece un lote.** Comprobar la regla activa, el evento de creación de objeto, bucket, namespace, extensión y subprefijo. Los subprefijos sin ruta activa se ignoran. Correlacionar el ID de evento, invocación y lote en Logging.
- **Un lote queda pendiente.** Revisar el permiso de autoinvocación y el acceso desde la Function a Vault, Object Storage y Autonomous. Reprocesar desde APEX. Se conserva el avance por PDF. Una ejecución concurrente no duplica la misma generación del documento.
- **Errores de un PDF.** Archivos protegidos, miembros duplicados, nombres inválidos o documentos que exceden el presupuesto producen estados de diagnóstico. El ZIP se procesa en memoria, los nombres de sus miembros no se escriben al sistema de archivos y las cadenas de error de terceros no se publican en los logs.
- **Calidad OCR.** El motor CPU se distribuye dentro de la imagen. El lockfile fija las dependencias y hashes de los paquetes. Se usan los modelos ONNX incluidos en rapidocr-onnxruntime 1.4.4. En páginas rasterizadas, el extractor distingue `TOTAL$644.000` del encabezado de columna `Total`. También admite `TOTALS` y `TOTA1S` cuando el importe completo tiene separadores de miles. Las coordenadas permiten leer la columna de servicios bajo los cinco encabezados esperados y asignar NIT a bloques alineados de prestador y pagador. Los valores conservan la lectura del OCR y pueden contener errores de reconocimiento. En cuatro escaneos sintéticos, volver a leer recortes no recuperó dígitos que el OCR inicial hubiera perdido. GenAI permanece desactivada. [RapidOCR](https://github.com/RapidAI/RapidOCR)
- **Actualizar o recuperar.** Conservar la versión de la imagen, el tag y los backups del esquema. Una reinstalación de APEX no elimina los resultados. Revisar el plan de Resource Manager antes de reemplazar almacenamiento o base. Las sentencias DDL de Oracle pueden confirmar cambios parciales; el hook reanuda la instalación mediante objetos y semillas idempotentes.

Los scripts de preflight/postflight controlan las exclusiones, Graphify y el gate Sentrux de cada checkout. Los grafos, baselines, claves, datos de prueba privados y directorios de herramientas se mantienen locales.

## Licencia

El código y la documentación propios de OCI Invoice Extractor se distribuyen bajo [MIT](LICENSE). Los componentes de Oracle y sus iconos se rigen por sus respectivos avisos. [Oracle APEX y UPL](apex/NOTICE.md) · [Iconos de OCI](docs/arquitectura/assets/licenses/oci-NOTICE.txt)

## Documentación

- [Tutorial de Oracle APEX](docs/tutorial.md)
- [Arquitectura y modelo de datos](docs/arquitectura/README.md)
- [Pruebas locales y aceptación en Deploy Studio](docs/testing.md)

