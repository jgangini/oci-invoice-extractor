# Pruebas de OCI Invoice Extractor

Ejecuta las comprobaciones desde la raíz con Python 3.11 o 3.12, uv y Terraform. Para los dobles de proveedor de `terraform test` se requiere Terraform 1.7 o posterior. Las pruebas de controles APEX usan Chromium cuando está disponible en el entorno.

```powershell
uv sync --locked
uv run --locked python -m pytest -q
terraform -chdir=terraform init -backend=false
terraform -chdir=terraform fmt -check -recursive
terraform -chdir=terraform validate
terraform -chdir=terraform test
```

Python cubre la extracción, la previsualización, los controles de APEX y los hooks de instalación. Las pruebas de Terraform usan un proveedor simulado y comprueban los modos de creación y reutilización sin aprovisionar recursos OCI. La prueba `reuse_functions_application` comprueba que la Function pertenece al estado del despliegue y apunta a la aplicación compartida, que queda fuera del estado junto con sus logs. Terraform ejecuta el Destroy sobre ese estado simulado al terminar el archivo de pruebas.

## Pruebas de Select AI

Chromium ejercita el asistente, el borrador tras recargar, las conversaciones, el cambio de modelo con confirmación, la configuración del límite, el contador de instrucciones y el guardado y actualización de tarjetas. Las pruebas del export comparan las regiones y los procesos APEX con el código editable. Terraform verifica que la política de inferencia se crea al preparar el perfil con IAM administrado y limita el acceso a la base y a los dos modelos admitidos.

El siguiente comando usa un contenedor Oracle Free desechable. Usa datos sintéticos y un doble de Select AI para probar filtros, importes por moneda, aislamiento por rol y sesión, y guardado y actualización de dashboards.

```powershell
docker run -d --rm --name invoice-select-ai-oracle -e ORACLE_RANDOM_PASSWORD=yes gvenzl/oracle-free:23-full-faststart
uv run --locked python scripts/prove_select_ai.py
uv run --locked python scripts/prove_select_ai.py --baseline-schema ruta/al/schema-anterior.sql
docker stop invoice-select-ai-oracle
```

El doble de Select AI comprueba que cada solicitud usa el modelo guardado y recibe el prompt CLOB con ambos campos en sus límites. Con el DDL anterior, la prueba verifica que la actualización asigna Grok 4.7 y conserva las preferencias y los datos existentes. Para validar el flujo con Grok en OCI, usa un despliegue de prueba y compara consultas sintéticas con resultados Oracle de referencia. [Prueba SQL](../tests/sql/query_agent.sql)

En un despliegue APEX de prueba con el workspace `INVOICES` y el operador `INVOICE_ADMIN`, ejecuta `tests/sql/direct_review.sql` en el esquema `INV_DATA` con una conexión que pueda crear sesiones APEX del workspace. La prueba revierte los registros sintéticos y comprueba aprobación, corrección, conservación del original, estado pendiente y aislamiento por operador. En la misma conexión, `tests/sql/template_delete.sql` comprueba el borrado de una plantilla sin uso, la baja de su prefijo y la conservación de las versiones usadas por el historial. También revierte sus datos sintéticos.

La prueba `runtime_policies_scope_actions_to_each_principal` comprueba las cinco sentencias IAM del modo predeterminado, el alcance de lectura y escritura de APEX y el compartimento de la política de objetos cuando se reutiliza un bucket externo al compartimento del despliegue. `reuse_iam_policies_without_managing_them` comprueba que el modo de reutilización planifica la regla de Events deshabilitada y mantiene las políticas fuera del stack. En OCI, verifica que **Download** devuelva el ZIP de la versión procesada desde el historial y que rechace un objeto cuyo ETag ya no coincide.

Al crear una base, Terraform solicita APEX y ORDS habilitados. OCI devuelve después su lista completa de herramientas. Un plan posterior debe conservar esa lista y evitar un `UpdateAutonomousDatabase` que solo vuelva a enviar APEX y ORDS.

`uv run --locked python scripts/sample_zip.py build/demo.zip` crea una factura reproducible. `uv run --locked python invoke_local.py fixtures/object-create.json --archive build/demo.zip` ejecuta el handler FDK con el catálogo del proyecto y muestra solo conteos. Usa otro nombre de ZIP y `--scan` para probar una entrada rasterizada.

## Aceptación en Deploy Studio

1. Comprueba el manifiesto de la revisión y la ficha con `deploy_studio.py check <proyecto> --studio <checkout-cloudtechnext> --check-presentation` del plugin OCI Deploy Studio. La ficha enumera los servicios que intervienen con las opciones de creación o reutilización. El orden refleja las fases del despliegue y las dependencias entre servicios. Terraform puede ejecutar en paralelo los recursos independientes. Fija el tag y el SHA de esa misma revisión para la prueba en vivo.
2. Revisa los recursos de PLAN y APPLY en Jobs. Después de Apply, el hook instala APEX e invoca la Function antes de habilitar Events. Espera una respuesta de solo lectura para un lote inexistente. Eso comprueba la red de la Function, su permiso de Vault, el inicio de sesión en Autonomous Database y el permiso del paquete de ingesta. El evento esperado es **APEX installed, Function database access verified and Events rule enabled.**
3. Comprueba el enlace HTTPS y el inicio de sesión con el operador inicial desde una red autorizada. Sigue el [tutorial de APEX](tutorial.md) para verificar el PDF directo, el ZIP, los valores de muestra y una corrección. Este paso comprueba el acceso a ORDS y el recorrido completo del archivo.
4. Verifica en el correo la sección **Oracle APEX** con **Access URL**, **Username** y **Password**, los datos del despliegue y el adjunto `deployment.log`. Registra los resultados de aceptación con el ID del job y conserva los datos de acceso dentro del entorno de prueba.

La [imagen de la ficha](assets/oci-invoice-extractor-card.png) corresponde al archivo público `/assets/oci-invoice-extractor-card.png` del portal. Antes de verificar una instalación del portal, comprueba que esa ruta devuelva la imagen con `Content-Type: image/png`.
