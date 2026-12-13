# Diagramas de Invoice Extractor

- [Arquitectura OCI](oci.html) muestra los servicios regionales, los flujos de facturas y el respaldo opcional con OCI Generative AI. Descarga el HTML para abrir el diagrama interactivo en un navegador.
- [Modelo de datos](../modelo/README.md) explica las tablas de `INV_DATA` y enlaza con el diagrama interactivo y el DDL.

Los JSON editables fijan la revisión del código que respalda los diagramas. La arquitectura describe los recursos y flujos del despliegue definidos en Terraform y el instalador.

![Flujo entre Oracle APEX, Autonomous Database, Object Storage, Events y OCI Functions](../assets/oci-invoice-extractor-architecture.png)

## Del despliegue a la primera factura

| Etapa | Qué hace |
| --- | --- |
| Preparación | El worker de Deploy Studio valida las entradas y publica en OCIR la imagen asociada a la release. |
| Infraestructura | OCI Resource Manager construye el plan y aprovisiona la Function. La red, el bucket, Autonomous Database, Vault y las políticas IAM se crean o se reutilizan según el formulario. |
| Instalación | El hook instala los esquemas y la aplicación APEX. Invoca la Function con una consulta de solo lectura y habilita la regla de Events si la respuesta confirma acceso a la base. |
| Ingesta | Object Storage conserva los ZIP y los PDF directos. OCI Events activa la Function, que extrae los campos y escribe los resultados mediante `INV_FN`. Cuando Terraform crea la aplicación de Functions, configura OCI Logging con 30 días de retención. |
| Revisión | APEX presenta la evidencia y permite confirmar o corregir los campos que requieren revisión. `INV_DATA` conserva el valor extraído y las decisiones del operador. |

OCI Events filtra por bucket, namespace y prefijo. Para un PDF directo, APEX registra la ejecución y guarda el original en `<prefijo><carpeta>/<test_id>/original/<archivo.pdf>`. El bucket, Vault o la base reutilizados siguen bajo control de su propietario. Los datos de acceso del instalador y de la Function se gestionan por separado del usuario final de APEX. [Terraform](../../terraform) · [Instalador](../../deploy/hooks/post_apply.py) · [Modelo](../modelo/inv-data.html)

## OCI Generative AI

La Function intenta primero leer el texto nativo del PDF y usa RapidOCR cuando hace falta. Si un campo obligatorio queda ausente o inválido y el respaldo visual está habilitado, envía al servicio regional hasta tres páginas renderizadas y las definiciones de los campos que debe buscar. La Function valida los valores y la evidencia devueltos antes de guardarlos como sugerencias. APEX los presenta para revisión humana. [Worker](../../extractor/worker.py) · [Respaldo visual](../../extractor/vision.py) · [OCI Generative AI](https://docs.oracle.com/en-us/iaas/Content/generative-ai/home.htm)

El respaldo visual viene desactivado. Habilitarlo requiere elegir un modelo admitido y conceder a la identidad de recursos de la Function acceso a inferencia en OCI Generative AI. Los modelos externos requieren una habilitación explícita y pueden procesar las páginas mediante el proveedor del modelo. [Configuración y revisión](../../database/api.sql) · [Políticas del despliegue](../../terraform/ingestion.tf)

## Regenerar

Desde la raíz del repositorio, asignar a `$archify` la carpeta de la skill Archify 3.2.0 y ejecutar:

```powershell
uv run --locked python docs/arquitectura/render_architecture.py $archify --out-dir build/archify/arquitectura-revision
uv run --locked python docs/arquitectura/render_architecture.py $archify --erd --out-dir build/archify/modelo-revision
```

Usar una carpeta de evidencia nueva cuando cambie un diagrama. Para actualizar las vistas previas de GitHub, ejecutar `archify visual-check` sobre cada HTML generado y usar la captura en tema oscuro. Encuadrar el lienzo de arquitectura con su leyenda y el modelo con todas sus tablas. Revisar el fondo opaco, las conexiones y la lectura al ancho de GitHub. Guardar los PNG como `docs/assets/oci-invoice-extractor-architecture.png` y `docs/assets/oci-invoice-extractor-data-model.png`. El HTML conserva las vistas y las notas. El generador de arquitectura prepara una copia temporal de Archify y carga solo los contornos SVG de `assets/`. Los iconos son blancos en el tema oscuro y usan tinta oscura en el tema claro para conservar el contraste. Los derechos de los iconos pertenecen a Oracle. [Toolkit de Oracle](https://docs.oracle.com/en-us/iaas/Content/General/Reference/graphicsfordiagrams.htm) · [Aviso de los recursos](assets/licenses/oci-NOTICE.txt)
