# Despliegue de AIDA

Guía del primer despliegue en una VM Ubuntu Server 24.04 con Docker. La aplicación y PostgreSQL 16 quedan en esa misma máquina. El Compose de desarrollo (`docker-compose.yml`) no se usa aquí: este procedimiento usa `docker-compose.prod.yml`.

La VM prevista es de 6 vCPU, 8 GB de RAM y 200 GB SSD, sin panel de administración. Gunicorn arranca con 3 workers para dejar memoria a PostgreSQL y al proxy. No hace falta abrir más capacidad para 5–20 usuarios.

Hay pasos que no se pueden cerrar hasta conocer el dominio, la IP pública, el certificado y el almacenamiento de respaldos fuera de la VM. Están marcados como **pendiente**.

## 1. Requisitos de la VM

- Ubuntu Server 24.04 LTS actualizado.
- Acceso SSH de administración. No publicar el puerto 5432 ni el 8000.
- Puertos de entrada: 22 para SSH y 80 para HTTP. El 443 se abre cuando exista el certificado (**pendiente de dominio**).
- Docker Engine y el plugin Docker Compose.
- El repositorio de AIDA y un archivo `.env` que no se versiona.

## 2. Docker

```bash
sudo apt update
sudo apt install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo usermod -aG docker "$USER"
```

Cierra la sesión y vuelve a entrar para que el grupo `docker` aplique. Comprueba con `docker compose version`.

## 3. Clonar el repositorio

```bash
git clone <URL-DEL-REPOSITORIO> aida
cd aida
```

La URL del remoto queda **pendiente** si el repositorio todavía no está publicado en el host que usará la VM.

## 4. Crear `.env`

```bash
cp .env.example .env
```

Edita `.env` en la VM. No lo copies desde la máquina de desarrollo y no lo subas a Git.

Valores de este primer arranque, todavía por HTTP:

```text
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=<IP-O-HOSTNAME>
DJANGO_CSRF_TRUSTED_ORIGINS=
DJANGO_SECURE_SSL_REDIRECT=False
DJANGO_SESSION_COOKIE_SECURE=False
DJANGO_CSRF_COOKIE_SECURE=False
DJANGO_USE_PROXY_SSL_HEADER=False
POSTGRES_DB=sgot
POSTGRES_USER=sgot_user
POSTGRES_PASSWORD=<CONTRASEÑA>
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
```

`POSTGRES_HOST=localhost` lo usa un proceso Django en el host. El Compose de producción sustituye ese valor por `db` dentro del contenedor. No cambies el archivo para apuntar a `db` si también quieres poder usar el mismo `.env` fuera de Docker; el servicio `web` ya fuerza `POSTGRES_HOST=db`.

`DJANGO_ALLOWED_HOSTS` es **pendiente de IP o dominio**. Sin ese valor Django responde 400.

Deja las banderas `SECURE_*` y la cookie segura en `False` mientras el sitio se sirva solo por HTTP. Activarlas antes impide iniciar sesión.

## 5. Generar `DJANGO_SECRET_KEY`

En la VM:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(64))"
```

Pega el resultado en `DJANGO_SECRET_KEY`. Tiene que ser distinta de la clave de desarrollo. No la reutilices ni la guardes en el repositorio.

## 6. Contraseña de PostgreSQL

```bash
openssl rand -base64 32
```

Pega el resultado en `POSTGRES_PASSWORD`. Tiene que ser distinta de la de desarrollo.

## 7. Dominio y hosts

**Pendiente de IP y dominio.**

- Si todavía no hay DNS, pon la IP pública en `DJANGO_ALLOWED_HOSTS`.
- Cuando exista el nombre, cámbialo por ese hostname. Puedes incluir ambos separados por coma.
- `DJANGO_CSRF_TRUSTED_ORIGINS` se completa al pasar a HTTPS, con el origen completo, por ejemplo `https://aida.ejemplo.com`.
- No actives HSTS en esta fase. El proyecto no lo enciende por defecto.

## 8. Construir las imágenes

```bash
docker compose -f docker-compose.prod.yml build
```

Eso construye la imagen de la aplicación. Nginx y PostgreSQL se descargan al levantar los servicios. La imagen usa Python 3.12 slim y arranca Gunicorn, no `runserver`.

## 9. Migrar

Con la base todavía vacía, y sin copiar ningún volumen de desarrollo:

```bash
docker compose -f docker-compose.prod.yml run --rm web python manage.py migrate
```

`migrate` no se ejecuta solo al arrancar el contenedor.

## 10. Roles

```bash
docker compose -f docker-compose.prod.yml run --rm web python manage.py setup_roles
```

Crea los grupos Administrador, Almacén, Comercial, Jefe Técnica y Gerencia. No crea usuarios ni datos de órdenes.

## 11. Superusuario

```bash
docker compose -f docker-compose.prod.yml run --rm web python manage.py createsuperuser
```

Ese usuario entra a `/admin/` y no reemplaza al rol Administrador. Las cuentas de trabajo se crean después, desde Usuarios, y no deben usarse como superusuario diario.

## 12. Estáticos

Al arrancar Gunicorn, el entrypoint ejecuta `collectstatic` y escribe en el volumen `staticfiles`. Nginx sirve `/static/` desde ese volumen. No hace falta un paso aparte en el arranque normal.

Para regenerarlos sin levantar el servidor:

```bash
docker compose -f docker-compose.prod.yml run --rm web python manage.py collectstatic --noinput
```

Ese comando suelto no pasa por el arranque de Gunicorn, así que es el modo manual. El CSS de AIDA, el tema y el logo salen de ahí. Bootstrap y Tom Select siguen en sus CDN.

## 13. Levantar los servicios

```bash
docker compose -f docker-compose.prod.yml up -d
```

Quedan tres servicios:

- `db`: PostgreSQL 16, solo en la red interna, sin puerto publicado en el host.
- `web`: Gunicorn en el puerto 8000, solo en esa misma red.
- `proxy`: Nginx publica los puertos 80 y 443 hacia el host y reenvía la aplicación a `web:8000`.

`web` espera a que PostgreSQL pase el healthcheck. Los logs de cada contenedor rotan a 10 MB, con 5 archivos.

## 14. Pruebas

Sustituye la IP cuando la conozcas.

```bash
docker compose -f docker-compose.prod.yml ps
curl -I http://127.0.0.1/
curl -I http://127.0.0.1/static/css/sgot.css
curl -I http://127.0.0.1/static/js/theme.js
curl -I http://127.0.0.1/static/img/logo-centinela.png
```

En el navegador: login, una pantalla autenticada y el logo. Crea los usuarios reales y los datos maestros desde la interfaz. No importes la base local.

## 15. HTTPS (Let's Encrypt)

Requisitos: registro **A** del subdominio hacia la IP de la VM, firewall **IN ACCEPT TCP 443** (y 80 para el desafío ACME).

1. Publica el puerto 443 y monta `certbot` en `docker-compose.prod.yml` (ya incluido en el repositorio).
2. Con la pila en marcha y `deploy/nginx/default.conf` en modo HTTP (incluye `/.well-known/acme-challenge/`):

```bash
mkdir -p certbot/www certbot/conf
AIDA_CERT_EMAIL=tu@correo.com bash scripts/obtain-letsencrypt-cert.sh
chmod 755 certbot/conf/live certbot/conf/archive
chmod 644 certbot/conf/archive/<dominio>/*.pem
bash scripts/enable-https.sh
docker compose -f docker-compose.prod.yml up -d proxy
```

3. En `.env`:

   - `DJANGO_ALLOWED_HOSTS` con el hostname.
   - `DJANGO_CSRF_TRUSTED_ORIGINS=https://<hostname>`.
   - `DJANGO_SECURE_SSL_REDIRECT=True`.
   - `DJANGO_SESSION_COOKIE_SECURE=True`.
   - `DJANGO_CSRF_COOKIE_SECURE=True`.
   - `DJANGO_USE_PROXY_SSL_HEADER=True`.

4. `docker compose -f docker-compose.prod.yml up -d --force-recreate web`

5. Cron de renovación (ejemplo):

```text
15 4,16 * * * docker run --rm -v /opt/aida/certbot/www:/var/www/certbot -v /opt/aida/certbot/conf:/etc/letsencrypt certbot/certbot renew --quiet && docker compose -f /opt/aida/docker-compose.prod.yml exec -T proxy nginx -s reload
```

Comprueba el login por HTTPS antes de plantear HSTS. HSTS no está activado por defecto.

## 16. Backup

El respaldo incluido es local. En producción hay que copiarlo fuera de la VM. El destino externo queda **pendiente**.

Con la pila en marcha, desde el directorio del repositorio:

```bash
bash scripts/backup_postgres.sh
```

Genera `backups/aida_AAAAMMDD_HHMMSS.sql.gz`. Si `pg_dump` falla, el script termina con un código distinto de 0 y no deja el archivo a medias.

La retención no está activa por defecto. Para borrar copias locales con más de 7 días:

```bash
BACKUP_RETENTION_DAYS=7 bash scripts/backup_postgres.sh
```

No hay cron todavía. En la VM, un cron diario puede llamar a ese comando y, a continuación, copiar el archivo nuevo a otro servidor o almacenamiento. Ejemplo de horario, sin instalarlo:

```text
15 2 * * * cd /ruta/aida && BACKUP_RETENTION_DAYS=7 bash scripts/backup_postgres.sh
```

Restaurar, solo de forma deliberada. El script no borra la base: aplica el SQL sobre la base actual y se niega a correr si `web` sigue en marcha.

```bash
docker compose -f docker-compose.prod.yml stop web
AIDA_RESTORE_CONFIRM=YES bash scripts/restore_postgres.sh backups/aida_AAAAMMDD_HHMMSS.sql.gz
docker compose -f docker-compose.prod.yml start web
```

Para una base limpia, hay que vaciarla antes con un procedimiento aparte. No está automatizado.

Prueba una restauración en un momento controlado antes de considerar válido el respaldo.

## 17. Rollback básico

1. `docker compose -f docker-compose.prod.yml stop web proxy`.
2. Conserva el volumen `postgres_data`. No lo borres para deshacer un despliegue.
3. Si el fallo es de datos, restaura el último `.sql.gz` con el comando de la sección 16.
4. Si el fallo es de código, vuelve al commit anterior, reconstruye con `docker compose -f docker-compose.prod.yml build` y levanta de nuevo.
5. `docker compose -f docker-compose.prod.yml start web proxy`.

No hay migraciones nuevas en esta capa. Las que aplica el paso 9 son las que ya trae el repositorio.

## 18. Importación de productos

El catálogo se puede cargar desde un Excel preparado (hoja `PRODUCTOS_AIDA`) con el comando `import_products`. No sustituye a SIIGO: solo registra productos en AIDA.

Hace falta la imagen reconstruida con `openpyxl` (después de un `git pull` que traiga ese cambio: `docker compose -f docker-compose.prod.yml build`).

1. Haga un backup de PostgreSQL antes de una importación masiva (sección 16).
2. Copie el Excel a la VM. No lo deje en un recurso público.
3. Ejecute primero un dry-run. El archivo no está en la imagen, así que móntelo al contenedor:

```bash
docker compose -f docker-compose.prod.yml run --rm \
  -v /ruta/en/la/vm/FORMATO_AIDA_PRODUCCION_LIMPIO.xlsx:/tmp/productos.xlsx:ro \
  web python manage.py import_products /tmp/productos.xlsx --dry-run
```

4. Revise el resumen. Continúe solo si `Errores: 0`.
5. Ejecute la importación real (sin `--dry-run`). Por defecto crea productos nuevos y omite códigos que ya existen. Use `--update-existing` únicamente si quiere actualizar nombre, referencia, categoría, tipo, unidad y activo de códigos ya cargados. Nunca cambia el código de producto.

```bash
docker compose -f docker-compose.prod.yml run --rm \
  -v /ruta/en/la/vm/FORMATO_AIDA_PRODUCCION_LIMPIO.xlsx:/tmp/productos.xlsx:ro \
  web python manage.py import_products /tmp/productos.xlsx
```

6. Verifique los productos en AIDA (listado de productos o admin).
7. Elimine el Excel de la VM si contiene información interna que no necesite permanecer.

Si una fila es inválida, el comando no guarda ningún producto. Corrija el archivo y vuelva a ejecutar.
