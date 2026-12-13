# Diagramas de Invoice Extractor

- [Arquitectura OCI](oci.html) muestra los servicios regionales, el respaldo visual y Select AI. Descarga el HTML para abrir el diagrama interactivo en un navegador.
- [Modelo de datos](../modelo/README.md) explica las tablas de `INV_DATA` y enlaza con el diagrama interactivo y el DDL.

El JSON editable fija la revisión pública del código y enlaza con Terraform, el instalador y los paquetes SQL.

![OCI Functions y Oracle Autonomous AI Database conectan con OCI Generative AI por dos flujos distintos](../assets/oci-invoice-extractor-architecture.png)

## Del despliegue a la primera factura

| Etapa | Qué hace |
| --- | --- |
| Preparación | El worker de Deploy Studio valida las entradas y publica en OCIR la imagen asociada a la release. |
| Infraestructura | OCI Resource Manager construye el plan y aprovisiona la Function. La red, el bucket, Oracle Autonomous AI Database, Vault y las políticas IAM se crean o se reutilizan según el formulario. |
| Instalación | El hook instala los esquemas y la aplicación APEX. Invoca la Function con una consulta de solo lectura y habilita la regla de Events si la respuesta confirma acceso a la base. |
| Ingesta | Object Storage conserva los ZIP y los PDF directos. OCI Events activa la Function, que extrae los campos y escribe los resultados mediante `INV_FN`. Logging registra las invocaciones. |
| Revisión | APEX presenta la evidencia y permite confirmar o corregir los campos que requieren revisión. `INV_DATA` conserva el valor extraído y las decisiones del operador. |

El bucket, Vault o la base reutilizados siguen bajo control de su propietario. Los datos de acceso del instalador y de la Function se gestionan por separado del usuario final de APEX. [Terraform](../../terraform) · [Instalador](../../deploy/hooks/post_apply.py) · [Modelo](../modelo/inv-data.html)

## OCI Generative AI

**Oracle Autonomous AI Database** es el nombre oficial del servicio. El proyecto usa **Oracle Autonomous AI Transaction Processing**, la carga transaccional, con 26ai y el esquema `INV_DATA`. [Anuncio oficial de Oracle](https://docs.oracle.com/en-us/iaas/releasenotes/autonomous-database-serverless/2025-10-oracle-autonomous-ai-database.htm) · [Terraform](../../terraform/database.tf)

La Function intenta primero leer el texto nativo del PDF y usa RapidOCR cuando hace falta. Si un campo obligatorio queda ausente o inválido y el respaldo visual está habilitado, envía al servicio regional hasta tres páginas renderizadas y las definiciones de los campos que debe buscar. La Function valida los valores y la evidencia devueltos antes de guardarlos como sugerencias. APEX los presenta para revisión humana. [Worker](../../extractor/worker.py) · [Respaldo visual](../../extractor/vision.py) · [OCI Generative AI](https://docs.oracle.com/en-us/iaas/Content/generative-ai/home.htm)

En **Settings → Extraction**, el administrador elige el modelo de visión entre las opciones compatibles de su región. Si Gemini 2.5 Flash está disponible en el catálogo regional, es una opción recomendada. Al activarla, se pide confirmar el envío de imágenes a Google a través de OCI Generative AI. [Configuración de extracción](../../apex/app/pages/p00010-settings.apx)

**AI Assistant** usa `DBMS_CLOUD_AI.GENERATE` en Oracle Autonomous AI Database para invocar el modelo del perfil mediante OCI Generative AI. El modelo interpreta la pregunta usando las instrucciones y los filtros previos y devuelve filtros estructurados. La base valida esos filtros, ejecuta consultas predefinidas y entrega los resultados a APEX. El instalador prepara el perfil opcional con Grok 4.7. **Settings → AI Assistant** permite elegir Grok 4.7 o Grok 4.3. Oracle guarda la elección y la aplica por consulta mediante el atributo del modelo. Grok 4.7 es el valor inicial. [Agente](../../database/query_agent.sql) · [Identidad y alcance IAM](../../terraform/ingestion.tf) · [Regiones y procesamiento de xAI](https://docs.oracle.com/en-us/iaas/Content/generative-ai/xai-grok-regions.htm)

**Select AI query profile** permite preparar Grok en Ashburn, Chicago y Phoenix. Si se omite el perfil, el instalador desactiva el asistente. Terraform crea la política de inferencia cuando el stack administra IAM. Con **Use existing IAM policies**, la identidad de esa base requiere acceso de chat para los dos modelos admitidos. [Manifiesto de Deploy Studio](../../terraform/deploy-studio.json) · [Política de Select AI](../../terraform/ingestion.tf)

### Tamaño de la consulta

La aplicación valida hasta **2.000 caracteres** de instrucciones Markdown y de **1 a 1.000 caracteres** por pregunta, con **500** por defecto. El contador y Oracle cuentan los caracteres Unicode de las instrucciones. El límite de la pregunta usa las unidades UTF-16 del campo de chat. La pregunta, las instrucciones, los filtros previos y las descripciones de las vistas se reúnen en un prompt de tipo `CLOB`.

Oracle documenta la entrada `CLOB` de `GENERATE` y no indica un máximo universal en caracteres para la acción `chat`. OCI publica ventanas de contexto de **500.000 tokens** para Grok 4.7 y **1 millón de tokens** para Grok 4.3. [DBMS_CLOUD_AI.GENERATE](https://docs.oracle.com/en-us/iaas/autonomous-database-serverless/doc/dbms-cloud-ai-package.html) · [Grok 4.7](https://docs.oracle.com/en-us/iaas/Content/generative-ai/x-ai-grok-4-7.htm) · [Grok 4.3](https://docs.oracle.com/en-us/iaas/Content/generative-ai/xai-grok-4-3.htm)

## Regenerar

Desde la raíz del repositorio, asignar a `$archify` la carpeta de la skill Archify 3.2.0 y ejecutar:

```powershell
uv run --locked python docs/arquitectura/render_architecture.py $archify --out-dir build/archify/arquitectura-revision
uv run --locked python docs/arquitectura/render_architecture.py $archify --erd --out-dir build/archify/modelo-revision
```

Usar una carpeta de evidencia nueva cuando cambie un diagrama. Para la vista previa, ejecutar `archify visual-check` sobre el HTML, encuadrar el lienzo y la leyenda de la captura oscura y guardar el PNG en `docs/assets/oci-invoice-extractor-architecture.png`.

El generador de arquitectura prepara una copia temporal de Archify y carga solo los contornos SVG de `assets/`. Los iconos son blancos en el tema oscuro y usan tinta oscura en el tema claro para conservar el contraste. Los derechos de los iconos pertenecen a Oracle. [Toolkit de Oracle](https://docs.oracle.com/en-us/iaas/Content/General/Reference/graphicsfordiagrams.htm) · [Aviso de los recursos](assets/licenses/oci-NOTICE.txt)
