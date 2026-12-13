# Modelo de datos de Invoice Extractor

`INV_DATA` es el esquema propietario en Oracle Database. El DDL define las tablas, índices y restricciones. Los paquetes SQL aplican las reglas de ingesta, configuración y revisión. [Diagrama interactivo](inv-data.html) · [Fuente editable de Archify](inv-data.erd.json) · [DDL](../../database/schema.sql)

Descarga el HTML para abrir el diagrama interactivo en un navegador. Incluye las 21 tablas, sus columnas, las claves foráneas y los enlaces al DDL de la revisión documentada.

![Relaciones entre las tablas de extracción, consultas y dashboards](../assets/oci-invoice-extractor-data-model.png)

`PK` indica clave primaria, `FK` clave foránea y `UK` clave única.

| Área | Tablas | Qué conservan |
| --- | --- | --- |
| Acceso y configuración | `INV_OPERATOR`, `INV_SETTINGS`, `INV_EXTRACTION_SETTING` | Roles de operador, configuración de la instalación y preferencias de visión. |
| Plantillas y rutas | `INV_TEMPLATE`, `INV_FIELD`, `INV_ROUTE`, `INV_TARGET` | Definiciones versionadas, campos de extracción y asociación entre prefijo, versión y destino. |
| Lotes ZIP | `INV_BATCH`, `INV_DOCUMENT`, `INV_DOC_CHECKPOINT` | Revisión del archivo, miembros PDF y avance por documento y generación. |
| Extracción de lotes | `INV_RUN`, `INV_RESULT`, `INV_REVIEW` | Ejecuciones, valores extraídos con evidencia y decisiones humanas. |
| Procesamiento directo | `INV_PDF_TEST`, `INV_TEST_PAGE`, `INV_DIRECT_REVIEW` | Original identificado en Object Storage, resultados JSON, miniaturas y decisiones por campo. |
| Select AI | `INV_QUERY_SETTING`, `INV_QUERY_MEMORY` | Modelo seleccionado, instrucciones, límite de pregunta y últimos filtros validados por operador y sesión. |
| Dashboards | `INV_DASHBOARD`, `INV_DASHBOARD_TILE`, `INV_DASHBOARD_TILE_SNAPSHOT` | Propietario, visualizaciones, disposición y último resultado válido por tarjeta. |

## Identidad e integridad

- Un lote se identifica por `object_key` y la versión de Object Storage, o por el ETag cuando el evento carece de versión. Dentro de un lote, `member_name` identifica el PDF. Cada documento admite una ejecución por generación y cada ejecución admite un resultado por campo.
- El lote y el PDF directo conservan la versión de plantilla utilizada al ingresar. Las claves foráneas compuestas mantienen esa versión a lo largo de la cadena de lotes. `INV_RESULT` relaciona `(run_id, version_id)` con la ejecución y `(version_id, field_key)` con el campo de plantilla. Si una plantilla se retira de la lista, sus campos y definición se conservan mientras existan ejecuciones o rutas que los referencien.
- La vista `INV_V_RESULTS` reúne la última extracción y la última revisión por documento y campo, y señala discrepancias. En procesamiento directo, la API valida el campo contra la plantilla y el resultado JSON antes de guardar una decisión por `(test_id, field_key)`. Una corrección requiere un motivo.
- Ocultar una ejecución en **Monitoring** conserva los registros y su evidencia. Un borrado físico de un registro de `INV_PDF_TEST` en Oracle elimina en cascada sus páginas y decisiones de revisión.
- Cada tablero pertenece a un operador. El borrado de un tablero elimina sus tarjetas y sus resultados guardados. La lectura y actualización aplican el rol vigente a los filtros y resultados de cada tarjeta. El historial del chat vive en colecciones de la sesión APEX.

[Paquetes y vista de resultados](../../database/api.sql) · [Carga y recuperación de originales](../../database/uploads.sql)

## Instalación, compatibilidad y datos privados

El DDL inicial incluye las columnas vigentes de configuración, historial y evidencia. Las migraciones condicionales incorporan esas columnas en instalaciones anteriores. El lector conserva la ruta por BLOB para PDF antiguos y usa el localizador de Object Storage en cargas nuevas.

Los PDF, textos extraídos y datos de revisión pertenecen a la instalación. El repositorio público contiene estructura, documentación y ejemplos sintéticos. Las credenciales y la configuración de cada entorno se gestionan fuera del código y de los artefactos públicos.
