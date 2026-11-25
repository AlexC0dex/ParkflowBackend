# Guía paso a paso: desplegar el backend ParkFlow en AWS

Esta guía explica cómo publicar **solo la API** de ParkFlow en AWS. La API
correrá en una máquina virtual EC2, y PostgreSQL estará en RDS. Caddy dará
HTTPS al dominio de la API.

No se usa AWS CLI. Crearás recursos en la página de AWS y escribirás unos
comandos Linux en la terminal que se abre dentro del navegador con EC2 Instance
Connect. Esos comandos instalan Docker y arrancan la aplicación.

## Qué necesitas antes de comenzar

- Una cuenta de AWS con permiso para crear EC2 y RDS.
- Un dominio que controles, por ejemplo `tudominio.com`. El dominio puede
  estar registrado con cualquier proveedor; no necesitas comprar Route 53.
- El código de ParkFlow en GitHub. El repositorio configurado es
  `https://github.com/AlexC0dex/ParkflowBackend.git`. Si es privado, tu instancia
  necesitará permiso para descargarlo.
- Un administrador de contraseñas para guardar la contraseña de RDS.
- Tiempo para que AWS cree EC2 y RDS; pueden tardar varios minutos.

**Costo:** EC2, RDS, almacenamiento y el dominio pueden generar cargos. Los
precios dependen de tu cuenta y región. Revisa el estimado en las pantallas de
AWS antes de pulsar **Launch instance** o **Create database**. No asumas que la
opción gratuita estará disponible.

## Paso 1: elegir la región

1. Entra a [AWS Console](https://console.aws.amazon.com/).
2. En la esquina superior derecha elige una región. Una región es la ubicación
   de AWS; por ejemplo, São Paulo aparece como `sa-east-1`.
3. Usa esa misma región para EC2 y RDS. No cambies de región durante estos
   pasos.

## Paso 2: crear el servidor EC2

EC2 es el servidor que ejecutará la API y Docker.

1. En la búsqueda superior escribe **EC2** y abre el servicio **EC2**.
2. En el menú izquierdo abre **Instances** y pulsa **Launch instances**.
3. En **Name and tags**, escribe `parkflow-api`.
4. En **Application and OS Images**, elige **Ubuntu Server 24.04 LTS**.
5. En **Instance type**, elige el tamaño pequeño disponible que tu presupuesto
   permita. La opción gratuita depende de tu cuenta; revisa el costo estimado.
6. En **Key pair**, si aparece la opción, puedes elegir **Proceed without a key
   pair** porque usarás la conexión del navegador de AWS. Si tu consola no ofrece
   esa opción, crea un key pair y guarda el archivo descargado en un lugar
   seguro.
7. En **Network settings**, pulsa **Edit** y configura el firewall de la EC2:

   - **Auto-assign public IP**: habilitado.
   - Regla **HTTP**, puerto 80, origen **Anywhere-IPv4**.
   - Regla **HTTPS**, puerto 443, origen **Anywhere-IPv4**.
   - Regla **SSH**, puerto 22, origen: la lista de prefijos administrada por
     AWS para EC2 Instance Connect de tu región. El nombre se parece a
     `com.amazonaws.sa-east-1.ec2-instance-connect`.
   - No agregues una regla para PostgreSQL/5432 en la EC2.

   La regla SSH permite que funcione el botón **Connect** de la consola. AWS
   explica cómo seleccionar la lista de prefijos en
   [esta guía de EC2 Instance Connect](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-connect-tutorial.html).
8. En **Configure storage**, conserva el tamaño sugerido si el estimado está
   dentro de tu presupuesto.
9. Revisa el resumen y pulsa **Launch instance**.
10. Vuelve a **EC2 → Instances** y espera a que `parkflow-api` muestre:
    - **Instance state**: `Running`.
    - **Status check**: `2/2 checks passed`.

### Conectarte a EC2 desde el navegador

1. Selecciona `parkflow-api` en la lista de instancias.
2. Pulsa **Connect**.
3. Abre la pestaña **EC2 Instance Connect**.
4. En **Connection type**, elige conexión con **Public IP** si se pregunta.
5. Comprueba que **Username** diga `ubuntu` y pulsa **Connect**.

Se abrirá una pantalla negra con una línea de texto: esa es la terminal de
Ubuntu dentro del navegador. Los siguientes comandos se escriben allí; no son
comandos de AWS CLI. [Pasos oficiales para conectar desde la consola](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-connect-methods.html).

## Paso 3: crear la base PostgreSQL

Sigue la [guía paso a paso de PostgreSQL en RDS](AWS_POSTGRES_QUICKSTART.md).
En resumen, en AWS abre **RDS → Databases → Create database**, elige
PostgreSQL, selecciona **Connect to an EC2 compute resource**, elige
`parkflow-api` y deja **Public access: No**. La base RDS queda privada y AWS
prepara la comunicación con EC2. [Instrucciones oficiales de RDS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_CreateDBInstance.html).

Cuando el estado de la base diga **Available**, en los detalles de RDS abre
**Connectivity & security** y copia el **Endpoint**. También necesitarás:

- Puerto: normalmente `5432`.
- Nombre de base: `parkflow`.
- Usuario y contraseña definidos al crear RDS.

El endpoint es un nombre largo parecido a
`parkflow-db.abc123xyz.sa-east-1.rds.amazonaws.com`. Copia todo el nombre; no
lo reemplaces con una dirección IP.

## Paso 4: apuntar el dominio a EC2

Caddy necesita un dominio que llegue a EC2 para activar HTTPS automáticamente.

1. En **EC2 → Instances → parkflow-api**, copia **Public IPv4 address**.
2. En la página web que administra tu dominio, abre los registros DNS.
3. Crea un registro con estos valores:

   - **Type**: `A`.
   - **Name/Host**: `api` (esto crea `api.tudominio.com`).
   - **Value/Points to**: la IPv4 pública copiada de EC2.
   - **TTL**: deja el valor predeterminado.

4. Si usas Route 53, la pantalla está en **Route 53 → Hosted zones → tu
   dominio → Create record**. Si usas otro proveedor, busca su sección de
   DNS/records. AWS también describe el registro A en
   [esta guía de Route 53](https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/routing-to-ec2-instance.html).
5. Anota el nombre completo, por ejemplo `api.tudominio.com`. Lo pondrás en
   `PUBLIC_DOMAIN`.

La IP pública puede cambiar si detienes y vuelves a iniciar la instancia. Si
eso ocurre, actualiza el valor del registro DNS con la IP nueva. Una Elastic IP
puede conservarla, pero no es necesaria para la primera prueba.

## Paso 5: instalar Docker y descargar el backend

En la terminal de Ubuntu abierta en el navegador, copia y ejecuta este bloque:

```sh
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 git curl
sudo systemctl enable --now docker
sudo docker --version
sudo docker compose version
git clone https://github.com/AlexC0dex/ParkflowBackend.git ~/parkflow
cd ~/parkflow
```

Si al final ves versiones de Docker y Compose y la terminal cambia a una ruta
que termina en `parkflow`, este paso terminó bien. Si `git clone` dice que no
puede acceder al repositorio, puede ser privado y necesitar autorización de
GitHub.

## Paso 6: configurar las direcciones y secretos

Este archivo contiene la contraseña de RDS y la clave de autenticación de la
API. Se crea en EC2 y no se sube al repositorio.

1. En la terminal, genera una clave aleatoria para los tokens de la API:

   ```sh
   python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
   ```

2. Copia el resultado en un administrador de contraseñas temporalmente.
3. Abre un editor para crear el archivo:

   ```sh
   nano .env.cloud
   ```

4. Pega esta configuración, reemplazando los ejemplos:

   ```dotenv
   APP_ENV=production
   API_WORKERS=1
   DATABASE_URL_WRITER=postgresql+psycopg://USUARIO:CONTRASEÑA@ENDPOINT_RDS:5432/parkflow?sslmode=verify-full&sslrootcert=/etc/parkflow/rds-ca.pem
   DATABASE_URL_READER=
   ALLOWED_ORIGINS=
   ENABLE_API_DOCS=
   JWT_SECRET_KEY=PEGA_AQUI_LA_CLAVE_ALEATORIA
   PUBLIC_DOMAIN=api.tudominio.com
   RDS_CA_CERT_FILE=/home/ubuntu/parkflow/rds-ca.pem
   ```

   Cambia `USUARIO`, `CONTRASEÑA`, `ENDPOINT_RDS`, el texto de la clave y el
   dominio por los valores reales. La URL lleva el usuario y la contraseña de
   PostgreSQL. Si la contraseña tiene símbolos como `@`, `:`, `/`, `#` o `%`,
   estos deben codificarse para que la URL funcione. No pegues los secretos en
   esta conversación.

5. Para guardar en `nano`, presiona **Ctrl+O**, luego **Enter**; para salir,
   presiona **Ctrl+X**.
6. Protege el archivo:

   ```sh
   chmod 600 .env.cloud
   ```

7. Descarga el certificado público de confianza de RDS:

   ```sh
   curl -fsSL https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem -o rds-ca.pem
   ```

   Docker montará ese archivo para verificar que la conexión TLS llega a RDS.
   AWS publica este certificado en su [guía de TLS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.SSL.html).

## Paso 7: crear las tablas y arrancar la API

Una RDS nueva no trae tablas ni sedes. Si la base está vacía, ejecuta primero
la migración para crear las tablas:

```sh
sudo docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud run --rm --no-deps api alembic upgrade head
```

Hazlo **una sola vez** en una base vacía. Si quieres importar los datos que ya
tienes en PostgreSQL local, no ejecutes aún este comando; importar datos y
migrar una base existente requiere revisar primero su esquema. La guía de
[`migrations/README.md`](../migrations/README.md) explica esa diferencia.

Ahora construye e inicia la API y el proxy HTTPS:

```sh
sudo docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud up -d --build api caddy
```

Espera un minuto y comprueba el estado:

```sh
sudo docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud ps
```

`api` y `caddy` deberían decir `Up` o `running`. La primera compilación puede
demorar mientras Docker descarga los componentes.

## Paso 8: probar desde el navegador

Reemplaza `api.tudominio.com` por el nombre que configuraste en DNS y abre:

1. `https://api.tudominio.com/health` — debe responder que la API está viva.
2. `https://api.tudominio.com/ready` — además comprueba que la API alcanza
   PostgreSQL.
3. `https://api.tudominio.com/openapi.json` — muestra el contrato de la API.
4. `https://api.tudominio.com/api/v1/sedes` — consulta las sedes disponibles.

Caddy obtiene el certificado HTTPS cuando el DNS ya apunta a EC2 y los puertos
80 y 443 son accesibles. [Cómo funciona HTTPS automático en Caddy](https://caddyserver.com/docs/automatic-https).

Si una dirección no abre, vuelve a la terminal EC2 y mira los mensajes de los
contenedores:

```sh
sudo docker compose --env-file .env.cloud -f compose.yaml -f compose.cloud.yaml --profile cloud logs --tail=100 api caddy
```

Si `/ready` falla, confirma primero que RDS dice **Available**, que copiaste
el endpoint completo, que la contraseña es correcta y que RDS permite el
puerto 5432 desde EC2. Si `/api/v1/sedes` devuelve `[]`, la base probablemente
no tiene tus datos todavía.

## Qué queda desplegado

- EC2: ejecuta Docker, la API y Caddy.
- RDS: PostgreSQL privado.
- DNS: el nombre público de la API.

Esta guía no inicia el worker ni configura IoT Core/SQS. No prueba la
telemetría cloud y no importa automáticamente tu base local. Para comprobar
esa ingesta se necesita una fase posterior.
