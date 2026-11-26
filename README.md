# Cantra

Aplicación para la trazabilidad de la alimentación de caninos. Arquitectura: React/TypeScript, Django REST Framework, PostgreSQL y Scikit-learn (Isolation Forest).

## Requisitos

- Python 3.12
- PostgreSQL 17
- Node.js `^20.19.0` o `>=22.12.0` (requisito de Vite 8)
- npm

## Configuración local desde cero (Windows PowerShell)

### 1. Crear la base de datos

En una instalación nueva, crea un usuario dedicado y una base de datos propiedad de ese usuario desde `psql` como administrador de PostgreSQL. Introduce la contraseña en el prompt, no en un comando compartido:

```sql
CREATE ROLE cantra_user LOGIN;
\password cantra_user
CREATE DATABASE cantra_db OWNER cantra_user;
```

La migración instala la extensión `btree_gist`; el usuario de la base debe poder crear esa extensión. No uses otra base de datos para Cantra.

### 2. Crear entorno Python y variables de entorno

Desde la raíz del proyecto:

```powershell
py -3.12 -m venv .venv
Copy-Item backend\.env.example backend\.env
```

Edita `backend\.env` localmente y sustituye los marcadores de `SECRET_KEY` y `DB_PASSWORD`. Para generar una clave local:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(50))"
```

`backend\.env` requiere `SECRET_KEY`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST` y `DB_PORT`. `DEBUG`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` y `CSRF_TRUSTED_ORIGINS` son ajustes de entorno. El archivo está excluido de Git; no compartas ni confirmes sus valores.

`DEBUG=true` en el ejemplo es solo para desarrollo local por HTTP. Si reutilizas un `backend\.env` existente, comprueba este valor: con `DEBUG=false`, Django marca las cookies de sesión/CSRF como `Secure` y el navegador no las enviará por HTTP. En despliegues HTTPS, usa `DEBUG=false`, configura `ALLOWED_HOSTS` y los orígenes permitidos, y mantén las cookies seguras.

### 3. Instalar dependencias y preparar el backend

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe backend\manage.py check
.\.venv\Scripts\python.exe backend\manage.py migrate
.\.venv\Scripts\python.exe backend\manage.py createsuperuser
.\.venv\Scripts\python.exe backend\manage.py runserver 127.0.0.1:8000
```

`migrate` crea las tablas de Django y Cantra. El primer superusuario tiene acceso de Administrador. Mantén el backend activo mientras uses la interfaz.

### 4. Instalar y ejecutar el frontend

En una segunda terminal:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev -- --host 127.0.0.1
```

Abre `http://127.0.0.1:5173/`. Por defecto, la interfaz llama a la API del mismo host en el puerto `8000`. Si el backend está en otro origen, define `VITE_API_URL` como URL completa terminada en `/api` y permite ese origen en CORS/CSRF del backend.

## Generación diaria de actividades

La agenda genera actividades de forma idempotente al consultar el día. En producción, programa también `generate_activities` una vez al día poco después de las 00:00 de `America/Lima`, para que la agenda quede preparada aunque nadie abra la aplicación.

En el Programador de tareas de Windows configura:

- **Programa:** ruta completa a `.venv\Scripts\python.exe`
- **Argumentos:** `backend\manage.py generate_activities`
- **Iniciar en:** ruta raíz de Cantra
- **Desencadenador:** diariamente, después de las 00:00 hora de Lima

Para ejecutar manualmente o reintentar una fecha:

```powershell
.\.venv\Scripts\python.exe backend\manage.py generate_activities
.\.venv\Scripts\python.exe backend\manage.py generate_activities --fecha 2026-11-26
```

Repetir el comando para una fecha no duplica actividades. Si el servidor usa otra zona horaria, configura el desencadenador según la hora local equivalente a Lima.

## Estancias y horarios diarios

Cada estancia guarda fechas inclusivas, un horario general que se aplica a todos los días y excepciones por fecha. Una excepción reemplaza el horario general de ese día; una lista de horas vacía significa que no hay comidas programadas. Las estancias de un mismo canino no pueden solaparse.

- Para crear un plan junto con su primera estancia, usa `POST /api/planes/con-estancia/`.
- Para administrar períodos posteriores de un canino con plan activo, usa `GET`/`POST /api/estancias/`; filtra con `?canino=<id>`.
- Para versionar el horario futuro de una estancia, usa `PUT /api/estancias/<id>/` y envía el rango original junto con el nuevo horario general y las excepciones. El cambio entra en vigor desde la siguiente fecha local (o desde el ingreso si la estancia aún no empieza); las fechas del período registrado no se editan.

Las versiones anteriores del horario se conservan. Al reconfigurar, solo se cancelan —sin borrarse— actividades pendientes futuras desde la fecha de vigencia; la cancelación queda auditada y la nueva agenda se genera idempotentemente. Las actividades realizadas y sus datos históricos no se modifican. Los caninos sin estancias siguen usando sus planes semanales existentes.

En la interfaz, el alta de caninos guía por ficha, cuidados y confirmación; `POST /api/caninos/` acepta opcionalmente `restricciones_nuevas` para guardar alergias/restricciones junto con el canino en una sola transacción. La creación del primer plan incluye su estancia y calendario; los planes existentes permiten registrar otras estancias o versionar sus horarios. La agenda muestra vistas de día y semana y consulta intervalos de hasta siete días.

## Pruebas y verificaciones

```powershell
.\.venv\Scripts\python.exe backend\manage.py test cantra
.\.venv\Scripts\python.exe backend\manage.py makemigrations --check --dry-run
Set-Location frontend
npm.cmd run lint
npm.cmd run build
```

Django crea una base PostgreSQL temporal para su suite. En el entorno de desarrollo actual, el rol no tiene permiso `CREATEDB`, así que `manage.py test cantra` se detiene antes de ejecutar los casos. No se debe conceder ese permiso al usuario de aplicación ni apuntar las pruebas a `cantra_db`. Para ejecutar la suite, solicita al administrador de PostgreSQL un rol de pruebas y una base temporal/aislada con los permisos de creación requeridos; la limitación no afecta `check`, migraciones ni el uso normal de la aplicación.

## Estructura

- `backend/cantra`: modelos, reglas de negocio, API y migraciones.
- `backend/config`: configuración Django y conexión PostgreSQL.
- `frontend/src`: interfaz React/TypeScript.
- `docs/DISEÑO_BASE_DATOS.md`: diseño lógico, reglas y trazabilidad.
