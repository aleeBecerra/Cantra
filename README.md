# Cantra

Cantra es una aplicación web para la trazabilidad y supervisión de la alimentación de perros en establecimientos de cuidado canino. Permite al personal consultar la agenda diaria, registrar las comidas realizadas y crear planes y estancias; los administradores también pueden gestionar usuarios, caninos y restricciones alimentarias, además de versionar o desactivar planes y supervisar el historial y los reportes.

La aplicación conserva las versiones de los horarios y el historial de actividades, permite revisar correcciones y exportar reportes a Excel. Incluye una herramienta de apoyo para señalar posibles patrones inusuales mediante Isolation Forest; sus alertas sirven para la supervisión y no constituyen diagnósticos veterinarios ni recomendaciones de dieta.

**Arquitectura:** frontend React + TypeScript, backend Django REST Framework, PostgreSQL y Scikit-learn.

GitHub contiene el código fuente, no la base de datos ni los registros de una instalación. Cada persona debe conectar Cantra a su propia base PostgreSQL local o a una instancia compartida configurada por el equipo.

## Requisitos

- Python 3.12
- PostgreSQL 17
- Node.js `^20.19.0` o `>=22.12.0` (requisito de Vite 8)
- npm

## Configuración local desde cero (Windows PowerShell)

### 1. Descargar el proyecto

Desde PowerShell:

```powershell
Set-Location "$HOME\Documents"
git clone https://github.com/aleeBecerra/Cantra.git
Set-Location Cantra
```

### 2. Crear la base de datos

Si la persona ya tiene PostgreSQL configurado con un rol y base para Cantra, puede reutilizarlos. Si no, abre SQL Shell (psql) o una terminal con `psql` y conéctate como administrador de PostgreSQL, por ejemplo, con el usuario `postgres`. En una instalación nueva, ejecuta estos comandos dentro de `psql` para crear un usuario dedicado y su base de datos:

```sql
CREATE ROLE cantra_user LOGIN;
\password cantra_user
CREATE DATABASE cantra_db OWNER cantra_user;
```

Luego sal de `psql` con `\q`. Si el rol o la base ya existen, no repitas estos comandos; confirma los datos de conexión con quien administre PostgreSQL. La migración instala la extensión `btree_gist`; el usuario de la base debe poder crear esa extensión. No uses otra base de datos para Cantra.

### 3. Crear entorno Python y variables de entorno

Desde la raíz del proyecto:

```powershell
py -3.12 -m venv .venv
Copy-Item backend\.env.example backend\.env
notepad backend\.env
```

En el Bloc de notas, reemplaza el marcador de `DB_PASSWORD` con la contraseña elegida para `cantra_user` y el de `SECRET_KEY` con una clave generada localmente. Para generarla:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(50))"
```

`backend\.env` requiere `SECRET_KEY`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST` y `DB_PORT`. `DEBUG`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` y `CSRF_TRUSTED_ORIGINS` son ajustes de entorno. El archivo está excluido de Git; no compartas ni confirmes sus valores.

`DEBUG=true` en el ejemplo es solo para desarrollo local por HTTP. Si reutilizas un `backend\.env` existente, comprueba este valor: con `DEBUG=false`, Django marca las cookies de sesión/CSRF como `Secure` y el navegador no las enviará por HTTP. En despliegues HTTPS, usa `DEBUG=false`, configura `ALLOWED_HOSTS` y los orígenes permitidos, y mantén las cookies seguras.

### 4. Instalar dependencias y preparar el backend

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe backend\manage.py check
.\.venv\Scripts\python.exe backend\manage.py migrate
.\.venv\Scripts\python.exe backend\manage.py createsuperuser
.\.venv\Scripts\python.exe backend\manage.py runserver 127.0.0.1:8000
```

`migrate` crea las tablas de Django y Cantra. El primer superusuario tiene acceso de Administrador. Mantén el backend activo mientras uses la interfaz.

### 5. Instalar y ejecutar el frontend

En una segunda terminal, desde la raíz de la carpeta clonada:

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

## Isolation Forest y alertas

Cantra conserva Isolation Forest como señal de apoyo para la revisión administrativa. Las comidas que superen el límite operativo de retraso se muestran como **alertas operativas** separadas; no se convierten automáticamente en anomalías de IA. El límite inicial es de 60 minutos y puede configurarse con `CANTRA_OPERATIONAL_DELAY_MINUTES`.

Los valores iniciales del archivo `backend\.env.example` establecen:

- 100 actividades independientes para el entrenamiento.
- Al menos 10 patrones distintos entre esas actividades de entrenamiento, para que una colección de registros repetidos no parezca suficiente solo por su tamaño.
- 30 actividades para calibración y 30 para una prueba temporal reservada.
- Un mínimo de 30 revisiones humanas, incluyendo ejemplos confirmados y descartados, para presentar métricas como confiables.
- `CANTRA_ML_TARGET_FALSE_ALERT_RATE=0.05`: percentil inferior objetivo usado para derivar el umbral desde el conjunto de calibración. Es un objetivo de alertas, no una garantía de que la tasa real de falsos positivos sea 5%.

Los conteos, la diversidad mínima y el límite de retraso son configurables por variables de entorno; los mínimos deben ser enteros positivos y la tasa objetivo debe estar entre 0 y 0.5. Los snapshots repetidos de una misma comida no aumentan el número de actividades independientes: se usa solo el snapshot más reciente de cada actividad. Los datos se separan cronológicamente por actividad en entrenamiento, calibración y prueba.

Un administrador puede consultar el estado y la configuración del modelo en **Anomalías**. Los entrenamientos se guardan como candidatos inactivos; con datos insuficientes pueden generarse solo de forma experimental y no se pueden activar. Para evaluar un candidato, el administrador revisa las muestras de prueba reservadas; solo una evaluación con suficientes etiquetas y ambas clases habilita la activación. La activación es explícita y conserva las versiones y puntuaciones previas. Una versión antigua sin conjuntos separados o calibración aparece como insuficiente para uso operativo, pero sus registros históricos se conservan.

No se deben interpretar métricas como confiables cuando la muestra no cumple los mínimos. La calidad real de detección depende de datos representativos y revisiones humanas suficientes; los valores iniciales no sustituyen esa validación.

### Artefacto experimental sintético

El repositorio también incluye un modelo experimental entrenado con datos generados localmente. Entrénalo de nuevo solo si necesitas reproducir o reemplazar explícitamente ese artefacto:

```powershell
.\.venv\Scripts\python.exe backend\manage.py train_synthetic_isolation_forest
```

La ejecución usa 360 actividades sintéticas independientes de diez perfiles simulados, divididas cronológicamente en 240 para entrenamiento, 60 para calibración y 60 para prueba. Compara las características v2 y v4 con los mismos conjuntos; las etiquetas se usan solo en la evaluación de prueba. No crea ni consulta registros en PostgreSQL. El artefacto v4, manifiesto, dataset generado y resultados quedan bajo `backend\cantra\model_artifacts\synthetic\signed_offset_v4\`. Para cargar y probar el artefacto guardado en un proceso nuevo:

```powershell
.\.venv\Scripts\python.exe backend\manage.py predict_synthetic_isolation_forest
```

Django verifica y carga este artefacto al iniciar cuando los archivos están presentes. En **Anomalías** se muestra una sección de demostración separada que vuelve a puntuar el conjunto de prueba sintético. El análisis de comidas ejecutadas con snapshots v4 está habilitado por defecto: el artefacto las puntúa y la interfaz las identifica como **DEMO**. Esas puntuaciones no se guardan en las tablas operativas ni activan una versión de producción. El modelo ya está entrenado: los registros ingresados se puntúan, no se usan para reentrenarlo. En instalaciones que manejen datos reales, desactiva el análisis sintético con `CANTRA_SYNTHETIC_DEMO_MODE=false`. Las métricas de prueba se refieren exclusivamente al conjunto sintético y no son evidencia de rendimiento en producción. Las versiones y artefactos anteriores bajo `backend\cantra\model_artifacts\synthetic\` se conservan; la propuesta nueva se guarda separadamente en `signed_offset_v4`.

El esquema `cantra-v4` conserva `temporal_offset_minutes` con signo y agrega `absolute_temporal_offset_minutes`. El signo sigue distinguiendo anticipación, puntualidad y retraso; la magnitud permite al bosque encontrar desviaciones grandes en ambas direcciones sin duplicar la información direccional en más columnas. Estas características se derivan de las marcas de tiempo existentes, no requieren columnas ni migraciones. Los snapshots y modelos `cantra-v1`, `cantra-v2` y `cantra-v3` permanecen intactos; un modelo de una versión anterior no puntúa snapshots v4. Las desviaciones temporales no se convierten en alertas operativas ni confirman automáticamente anomalías. El entrenamiento candidato nuevo selecciona únicamente snapshots v4.

El dataset v4 simula diez perfiles con horarios recurrentes y cantidades estables, desviaciones normales simétricas de hasta 45 minutos y casos de prueba de anticipaciones y retrasos extremos. Se separa cronológicamente en entrenamiento, calibración y prueba; las etiquetas solo se usan para evaluar la partición de prueba. Sus métricas no son evidencia de rendimiento real ni habilitan la activación del modelo. No se requiere una migración de base de datos para cambiar el contenido JSON de los nuevos snapshots.

Si actualizas una instalación existente, aplica las nuevas columnas aditivas antes de volver a iniciar el backend:

```powershell
.\.venv\Scripts\python.exe backend\manage.py migrate
```

Estas migraciones agregan metadatos de calibración, evaluación y diversidad; no borran ni reescriben actividades, snapshots, puntuaciones, revisiones o versiones previas. En una instalación nueva ya quedan aplicadas por el paso `migrate` de la configuración inicial.

## Estancias y horarios diarios

Cada estancia guarda fechas inclusivas, un horario general que se aplica a todos los días y excepciones por fecha. Una excepción reemplaza el horario general de ese día; una lista de horas vacía significa que no hay comidas programadas. Las estancias de un mismo canino no pueden solaparse.

- Para crear un plan junto con su primera estancia, usa `POST /api/planes/con-estancia/`.
- Para administrar períodos posteriores de un canino con plan activo, usa `GET`/`POST /api/estancias/`; filtra con `?canino=<id>`.
- Para versionar el horario futuro de una estancia, usa `PUT /api/estancias/<id>/` y envía el rango original junto con el nuevo horario general y las excepciones. El cambio entra en vigor desde la siguiente fecha local (o desde el ingreso si la estancia aún no empieza); las fechas del período registrado no se editan.

Las versiones anteriores del horario se conservan. Al reconfigurar, solo se cancelan —sin borrarse— actividades pendientes futuras desde la fecha de vigencia; la cancelación queda auditada y la nueva agenda se genera idempotentemente. Las actividades realizadas y sus datos históricos no se modifican. Los caninos sin estancias siguen usando sus planes semanales existentes.

Al dar de baja un plan o un canino, las actividades pendientes futuras ya generadas se cancelan con auditoría y dejan de aparecer en la agenda. La consulta de historial incluye las actividades anteriores y las comidas realizadas no se modifican.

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
