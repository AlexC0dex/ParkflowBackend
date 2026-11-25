# Guía paso a paso: crear PostgreSQL para ParkFlow en AWS

Esta guía es para crear una base **Amazon RDS for PostgreSQL** usando el sitio
web de AWS. No necesitas AWS CLI. La base quedará conectada de forma privada
a la EC2 de ParkFlow; no estará abierta a Internet.

## Qué vas a crear

- **RDS PostgreSQL**: el servicio de AWS que mantiene la base de datos.
- **Base `parkflow`**: el espacio dentro de PostgreSQL donde estarán las tablas
  de ParkFlow.
- **Conexión EC2 → RDS**: permite que la API en EC2 hable con la base. La
  opción automática de AWS crea la conexión dentro de la red privada.

La base y el almacenamiento generan cargos mientras existan. El importe varía
por región, tipo de instancia y almacenamiento. Antes de crearla, revisa el
estimado que muestra la consola. La cuenta o región puede no tener una opción
gratuita disponible. Puedes contrastar los conceptos en la
[calculadora oficial de AWS](https://calculator.aws/).

## Antes de empezar

1. Entra a [AWS Console](https://console.aws.amazon.com/) e inicia sesión.
2. En la esquina superior derecha selecciona la misma **región** donde está la
   EC2 de ParkFlow. Una región es la ubicación de AWS, por ejemplo São Paulo.
   EC2 y RDS deben estar en la misma región.
3. Comprueba que ya existe la EC2 de ParkFlow y que su estado dice **Running**.
   RDS necesita verla para configurar automáticamente la conexión. Si aún no
   la tienes, primero sigue la sección de EC2 en
   [`CLOUD_DEPLOYMENT.md`](CLOUD_DEPLOYMENT.md).
4. Ten listo un administrador de contraseñas para guardar el usuario y la
   contraseña de la base. No compartas la contraseña ni la pegues en GitHub.

## Crear la base desde la consola

1. En la barra de búsqueda superior de AWS escribe **RDS** y abre
   **Amazon RDS**.
2. En el menú izquierdo selecciona **Databases** (Bases de datos).
3. Pulsa **Create database** (Crear base de datos).
4. En **Choose a database creation method**, selecciona **Standard create**.
   Esto permite escoger la conexión con tu EC2.
5. En **Engine options**, elige **PostgreSQL**.
6. En **Engine version**, elige PostgreSQL 16 si aparece. Esa es la versión de
   referencia del backend ParkFlow.
7. En **Templates**, elige **Free tier** si la consola lo ofrece y tu cuenta
   califica. Si no aparece, selecciona **Dev/Test**. Antes de continuar, mira
   el costo estimado; no supongas que será gratis.
8. Baja a **Settings** y completa:

   | Campo | Valor sugerido | Qué significa |
   |---|---|---|
   | DB instance identifier | `parkflow-db` | Nombre de esta instancia RDS en AWS. |
   | Master username | `parkflow_admin` | Usuario administrador de PostgreSQL. |
   | Credentials management | Self managed | Tú defines y guardas la contraseña. |
   | Master password | Una contraseña larga y única | Contraseña del usuario administrador. |

   Si el formulario no muestra `Credentials management`, define la contraseña
   en **Master password** y vuelve a escribirla en **Confirm password**. Guárdala
   antes de seguir. Para que sea más fácil armar la URL después, puedes generar
   una contraseña aleatoria larga con solo letras y números en tu gestor de
   contraseñas; aun así, confirma que cumpla las reglas que muestra AWS.

   Este usuario maestro tiene permisos administrativos sobre la base. Su
   contraseña es distinta de la contraseña de tu cuenta AWS y debe mantenerse
   privada.

9. En **Instance configuration**, selecciona el tamaño más pequeño que la
   plantilla permita para desarrollo/pruebas. No elijas Multi-AZ para este
   primer despliegue.
10. En **Storage**, conserva el almacenamiento inicial sugerido por la consola.
    Revisa que el costo estimado siga dentro de tu presupuesto.
11. Abre **Connectivity** y configura:

    - **Compute resource**: **Connect to an EC2 compute resource**.
    - **EC2 instance**: selecciona la instancia de ParkFlow.
    - **Public access**: **No**.

    Esta opción requiere que la EC2 ya exista en esa región. AWS configura la
    red para que EC2 llegue a RDS y mantiene RDS privada. [Detalles oficiales de
    la conexión automática EC2-RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_CreateDBInstance.html).

12. Abre **Additional configuration** (Configuración adicional):

    - En **Initial database name**, escribe `parkflow` si aparece el campo.
      Este es el nombre de la base que usará la aplicación.
    - Conserva habilitados los backups automáticos que ofrece la consola.
    - No actives opciones adicionales que no necesites para este primer uso.

13. Revisa el resumen y el costo estimado. Confirma que:

    - Engine: **PostgreSQL**.
    - Deployment: una instancia, no Multi-AZ.
    - Public access: **No**.
    - Instance identifier: `parkflow-db`.

14. Pulsa **Create database**. La creación toma varios minutos. Espera hasta
    que en **Databases** el estado de `parkflow-db` diga **Available**.

### Si no aparece la opción para conectar EC2

No hagas RDS pública para resolverlo. Revisa primero que EC2 esté en estado
**Running** y que elegiste la misma región. Si AWS no permite la configuración
automática, desde la sección de seguridad de RDS permite una regla entrante:

- Type: **PostgreSQL**.
- Port: `5432`.
- Source: el **security group de EC2** (un valor que comienza por `sg-`).

No uses `0.0.0.0/0` como origen: eso expondría el puerto de PostgreSQL a todo
Internet. Las reglas de security group controlan qué recursos pueden
conectarse. [Configuración de red de RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_CreateDBInstance.Settings.html).

## Copiar endpoint, usuario y contraseña

1. En **RDS → Databases**, pulsa `parkflow-db`.
2. Abre la pestaña **Connectivity & security**.
3. Copia el valor **Endpoint**. Es un hostname parecido a:

   ```text
   parkflow-db.abc123xyz.sa-east-1.rds.amazonaws.com
   ```

   Copia el hostname completo; no uses una IP.
4. Anota **Port** (normalmente `5432`).
5. Guarda juntos el endpoint, puerto, nombre de base (`parkflow`), usuario
   administrador y contraseña. Necesitarás estos datos para configurar la API.

## Conectar la API de ParkFlow

RDS ya está creada, pero todavía está vacía. Para que ParkFlow conecte, el
archivo `.env.cloud` de la API necesita una URL como esta:

```dotenv
DATABASE_URL_WRITER=postgresql+psycopg://USUARIO:CONTRASEÑA@ENDPOINT:5432/parkflow?sslmode=verify-full&sslrootcert=/etc/parkflow/rds-ca.pem
DATABASE_URL_READER=
```

Reemplaza `USUARIO`, `CONTRASEÑA` y `ENDPOINT` con tus valores. Si la contraseña
contiene símbolos como `@`, `:`, `/`, `#` o `%`, deben codificarse para que la
URL funcione. No compartas esta línea porque contiene credenciales.

La API también necesita el certificado CA de RDS en el contenedor. La guía de
[despliegue de ParkFlow](CLOUD_DEPLOYMENT.md) explica dónde colocarlo y cómo
arrancar la API. Conexiones TLS con `verify-full` validan el certificado y el
hostname de RDS; sigue la [guía oficial de TLS para PostgreSQL en RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/PostgreSQL.Concepts.General.SSL.html).

## Crear las tablas de ParkFlow

Crear RDS no crea las tablas de la aplicación. Si la base `parkflow` está
vacía, el siguiente paso es aplicar las migraciones desde la terminal de
EC2 Instance Connect, dentro de la carpeta del backend:

```sh
sudo docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud run --rm --no-deps api alembic upgrade head
```

Ejecuta esto una sola vez en una base vacía. Si quieres copiar la base local
con sus datos, primero debes exportarla y restaurarla en RDS. No apliques la
migración inicial sobre una base que ya tenga tablas sin verificar el esquema;
consulta [`migrations/README.md`](../migrations/README.md).

## Comprobar que quedó bien

En la consola de RDS confirma:

- Estado de la instancia: **Available**.
- En **Connectivity & security**: **Publicly accessible: No**.
- Endpoint y puerto visibles.
- En los security groups, acceso PostgreSQL 5432 desde el security group de
  EC2.

Cuando la API esté arrancada, abre `https://TU_DOMINIO/ready`. Si responde
correctamente, la API pudo consultar PostgreSQL. Si `/ready` falla, revisa el
endpoint, la contraseña, la región y el security group asociado.

**Ten presente:** si `/api/v1/sedes` devuelve una lista vacía, puede ser porque
la base nueva todavía no tiene cargados tus datos locales.
