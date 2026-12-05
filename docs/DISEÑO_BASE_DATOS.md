# Diseño lógico de base de datos de Cantra

**Estado:** diseño lógico alineado con la implementación inicial de Cantra.  
**Fuente principal:** `docs/4toAvance_Grupo05_Alessandra-Becerra.txt`.  
**Alcance:** diseño lógico para Django, Django REST Framework y PostgreSQL. La app `cantra` contiene los modelos y la migración inicial; los detalles implementados se describen abajo.

## 1. Propósito y alcance del sistema

Cantra centraliza los planes de alimentación de los caninos atendidos por un establecimiento, genera las actividades programadas y registra su ejecución, responsable, estado y observaciones. El historial permite supervisar el cumplimiento y consultar reportes. Scikit-learn con **Isolation Forest** analiza características de los registros y señala posibles anomalías para revisión humana; no diagnostica, prescribe dietas ni confirma errores automáticamente.

El diseño cubre las HU01–HU20 y RNF01–RNF06 del cuarto avance. No incorpora cuentas ni portal para propietarios, historias clínicas, medicamentos, inventario, IoT ni vigilancia.

**Arquitectura documentada:** React + TypeScript; Python + Django y Django REST Framework; PostgreSQL; Scikit-learn con Isolation Forest. Pandas y NumPy aparecen como herramientas de procesamiento en el informe.

## 2. Requisitos y criterios del informe

Las frases siguientes resumen los criterios de aceptación; el informe sigue siendo la fuente de sus formulaciones completas.

| Código | Necesidad y criterio resumido | Entidades / respaldo |
|---|---|---|
| HU01 | Usuario inicia sesión; credenciales inválidas o falta de sesión no permiten acceder. | Usuario y autenticación nativos de Django; RB01 |
| HU02 | Administrador crea cuentas del personal, asigna rol, rechaza nombres de usuario duplicados y limita la gestión de usuarios. | Usuario, grupos y permisos Django; RB01–RB02 |
| HU03 | Personal registra un canino con identificación y restricciones; campos obligatorios se validan. | Canino, RestricciónCanina; RB03–RB04 |
| HU04 | Personal consulta y edita la ficha; edición inválida no reemplaza los valores guardados. La prueba menciona peso y restricciones. | Canino, RestricciónCanina; RB03–RB04 |
| HU05 | Administrador da de baja al canino, impide nuevas actividades y conserva su historial. | Canino, plan, actividad; RB03, RB08, RB17 |
| HU06 | Administrador o Personal registra un plan asociado al canino con alimento, cantidad, horarios y frecuencia; las indicaciones particulares/temporales pertenecen al plan y las restricciones permanentes a la ficha del canino. | Plan, VersiónPlan, HorarioPlan, Canino, RestricciónCanina; RB04–RB07 |
| HU07 | Modificaciones y desactivaciones conservan versiones anteriores y quién/cuándo efectuó el cambio. | VersiónPlan, Usuario Django; RB05–RB06 |
| HU08 | Al iniciar la jornada programada, se genera una actividad pendiente por horario de cada plan activo. | HorarioPlan, Actividad; RB07–RB08 |
| HU09 | Personal ve actividades del día ordenadas por hora, con estado y filtros. | Actividad; RB09–RB10 |
| HU10 | Personal registra estado, observaciones y ejecución; el sistema guarda automáticamente fecha, hora y responsable. | Actividad, Usuario Django, CambioActividad; RB09, RB11 |
| HU11 | Administrador filtra historial por canino, fecha, estado y responsable. | Canino, Actividad, Usuario Django; RB10 |
| HU12 | Administrador ve cantidades pendientes, realizadas y retrasadas; una actividad vencida sin ejecución se muestra retrasada. | Actividad; RB09–RB10 |
| HU13 | Administrador obtiene resumen por período y descarga Excel (`.xlsx`). | Actividad; consulta y exportación bajo demanda; RB10 |
| HU14 | Se guardan características necesarias para analizar las alimentaciones; ejemplos: retraso, hora y estado; las características usadas no quedan vacías. | SnapshotCaracterísticas; RB12 |
| HU15 | Equipo entrena Isolation Forest y conserva un modelo que pueda cargarse para puntuar. | ModeloAnomalía; RB13 |
| HU16 | Cada alimentación analizada obtiene una puntuación conservada. | SnapshotCaracterísticas, Puntuación; RB12–RB14 |
| HU17 | La puntuación se compara con el umbral del modelo y resulta habitual o posible anomalía. | ModeloAnomalía, Puntuación; RB13–RB14 |
| HU18 | Administrador ve posibles anomalías con puntuación y detalle del registro. | Puntuación, SnapshotCaracterísticas, Actividad; RB14 |
| HU19 | Administrador confirma o descarta una posible anomalía y guarda comentario, fecha y usuario. | RevisiónAnomalía, Usuario Django; RB15 |
| HU20 | Equipo evalúa con datos de prueba y registros revisados; genera resultados y precisión, recall y F1 cuando existan etiquetas. | EvaluaciónModelo, ModeloAnomalía; RB16 |
| RNF01 | Autenticación, contraseñas no legibles y funciones restringidas por rol. | Autenticación, grupos y permisos de Django; RB01–RB02 |
| RNF02 | Registro de una alimentación en tres pasos o menos. | No requiere tabla adicional; se atiende en interfaz/flujo; actividad con captura breve; RB09 |
| RNF03 | Vistas principales cargan en 3 segundos o menos con volumen representativo. | Índices y consultas sobre Actividad, Canino y Puntuación; RB18 |
| RNF04 | Navegadores actuales Chrome, Edge y Firefox; escritorio y tableta. | No determina entidades ni columnas. |
| RNF05 | Código/documentación en control de versiones y arquitectura por capas. | No determina entidades ni columnas. |
| RNF06 | No se eliminan registros de alimentación; las correcciones conservan valor anterior, fecha y usuario. | Actividad y CambioActividad; RB11, RB17 |

## 3. Decisiones de diseño

### 3.1 Requisitos confirmados

- Los propietarios son beneficiarios indirectos, no usuarios de Cantra.
- La ficha del canino distingue alergias/restricciones permanentes de las indicaciones particulares o temporales del plan.
- Cada canino tiene como máximo un plan lógico; ese plan puede tener versiones sucesivas.
- Actividades existentes conservan el horario y la versión de plan que las originaron.
- Una ejecución posterior a la hora programada es `realizada_con_retraso` y requiere motivo.
- Correcciones de alimentación las realiza el administrador y mantienen valores anteriores/nuevos, fecha, hora y responsable.
- El análisis utiliza Isolation Forest. Una anomalía es una señal de revisión, no diagnóstico ni confirmación automática.
- La mejora UX aprobada agrega estancias por canino, con fechas no solapadas, horario general diario y excepciones persistentes por fecha, incluso días sin comidas.

### 3.2 Recomendaciones técnicas elegidas

1. **Autorización:** usar el modelo estándar de usuario de Django, sus grupos y permisos. Los grupos operativos son `Administrador` y `Personal`; no se crean tablas Cantra para usuarios, contraseñas, roles ni permisos. El flujo HU02 asigna un solo grupo operativo a cada cuenta. La aplicación valida esa regla y los permisos en cada operación.
2. **Identificación del canino:** requerir `nombre`; ofrecer `codigo_identificacion` opcional y único para el identificador local del establecimiento. El informe exige datos de identificación, pero no especifica estos campos; por eso son una propuesta explícita, no requisitos textuales.
3. **Alergias/restricciones:** filas individuales tipadas por canino, para admitir varias sin listas codificadas en una columna. Se usa descripción de texto libre porque el informe no define un catálogo.
4. **Frecuencia y días:** representar la recurrencia mediante filas de horario semanal: día ISO (1=lunes … 7=domingo) y hora local. La frecuencia se deriva del número de horarios por día/semana; no se guarda un campo de frecuencia duplicado.
5. **Generación:** materializar actividades al inicio de cada jornada local desde las versiones activas. La clave única por horario y hora programada, junto con inserción transaccional idempotente, evita duplicados ante reintentos.
6. **Vigencia y cambios:** cada versión tiene intervalo semiabierto `[vigente_desde, vigente_hasta)` en fechas locales, con `vigente_hasta` NULL para la versión abierta. Una restricción de exclusión PostgreSQL impide solapamientos por plan; el servicio bloquea el plan y crea/cierra versiones dentro de una transacción. Una modificación cierra la versión previa y crea otra para la siguiente jornada local, de modo que no altera las actividades ya generadas ese día. Las versiones y horarios existentes no se editan ni eliminan. La desactivación marca el plan como inactivo para detener inmediatamente futuras generaciones y cierra su versión sin borrar historial; no existe una operación de reactivación.
7. **Zona horaria:** el sistema corresponde a un único establecimiento y usa `America/Lima`. `dia_semana_iso` y `hora_local` se interpretan en esa zona; al generar se combinan con la fecha local y se convierten a un instante consciente de zona. PostgreSQL almacena instantes en `timestamptz`; se muestran de nuevo en `America/Lima`.
8. **Vencimiento y retraso:** `pendiente` sigue siendo el estado persistido de una actividad no ejecutada. El panel calcula tres categorías excluyentes: pendiente no vencida; retrasada (pendiente vencida o ejecución tardía); realizada a tiempo. Una ejecución tardía se guarda como `realizada_con_retraso`.
9. **Restricciones caninas:** no borrar una alergia/restricción para retirarla de la ficha; marcarla inactiva y conservar fecha y responsable de desactivación.
10. **Auditoría:** guardar en cada evento el snapshot completo anterior y nuevo de los campos corregibles (`programada_para`, estado, ejecución, responsable, observaciones y motivo), en la misma transacción que actualiza la actividad. Las operaciones de aplicación no exponen borrado ni edición de eventos; para producción se recomienda restringir también los permisos SQL del usuario de ejecución.
11. **Isolation Forest:** guardar cada snapshot numérico de entrada; versionar el pipeline, esquema de características, parámetros y umbral. `cantra-v4` usa día ISO, hora/minuto programados, cantidad planeada, indicador de ejecución, desfase temporal con signo y magnitud absoluta. El signo conserva la dirección; la magnitud representa simétricamente anticipaciones y retrasos extremos. Configura `n_estimators=100`, `contamination='auto'` y `random_state=42`; calibra el umbral con un conjunto separado de actividades normales. Guarda cada puntuación contra el snapshot y modelo exactos; deriva la clasificación en vez de duplicarla. Las versiones de esquema previas no se reescriben.
12. **Separación entrenamiento/prueba:** al entrenar, guardar los IDs y el hash de los snapshots exactos incluidos. La evaluación rechaza cualquier snapshot presente en ese conjunto, y requiere puntuación y revisión para la versión evaluada. Los registros de versiones antiguas sin esa procedencia no se pueden evaluar. Así se impide medir el modelo con observaciones usadas para ajustarlo.
13. **Artefactos y evaluación:** el artefacto del modelo se guarda fuera de PostgreSQL; la BD guarda su referencia/hash y el conjunto de entrenamiento. La evaluación conserva referencia/hash del conjunto de prueba, conteo y métricas agregadas.
14. **Reportes:** generar `.xlsx` bajo demanda desde la consulta del período, con resumen de categorías y hoja de detalle; no persistir cada archivo como entidad. La descarga está reservada al administrador.
15. **Borrado:** baja lógica de caninos y restricciones; vencimiento/desactivación de planes. Las relaciones históricas usan `PROTECT`/`RESTRICT`; actividad y auditoría no se eliminan.
16. **Estancias y agenda diaria:** una estancia es un período individual e inclusivo (`fecha_ingreso`…`fecha_salida`); PostgreSQL impide solapamientos del mismo canino. Cada estancia conserva versiones inmutables de horario, con horas generales y sustituciones por fecha. Una excepción sin horas representa explícitamente un día sin comidas. Las versiones usan intervalos `[vigente_desde, vigente_hasta)` locales y una edición se hace efectiva desde la siguiente jornada local (o desde el ingreso si la estancia aún no comienza).
17. **Compatibilidad e historial de estancias:** caninos sin estancias siguen usando la recurrencia semanal heredada de `horario_plan`. Una vez que el canino tiene estancias, no se generan actividades fuera de ellas. Las actividades nuevas conservan la versión exacta del horario y del plan; cambiar el horario cancela, sin borrar, solo las actividades futuras pendientes desde la vigencia nueva y registra el cambio en `cambio_actividad`. Ejecuciones realizadas y su historial no se modifican. Las fechas de una estancia registrada son inmutables; para otro período se registra otra estancia.
18. **Cancelación trazable:** `cancelada` es un estado operativo para ocurrencias futuras sustituidas por una versión de horario. Conserva hora y relaciones originales, actor y fecha de cancelación, y queda fuera de los indicadores de cumplimiento; no reemplaza los tres estados de ejecución ni se ofrece como corrección manual.

### 3.3 Convenciones

- Todas las tablas Cantra usan nombres conceptuales en español y `snake_case`. El nombre final puede mapearse a `db_table` de Django.
- Claves internas: `bigint GENERATED BY DEFAULT AS IDENTITY` (equivalente conceptual a `BigAutoField`). Las FK a la cuenta usan el tipo de la PK de `AUTH_USER_MODEL`.
- `timestamptz` representa un instante y se almacena normalizado por PostgreSQL. `TIME_ZONE = 'America/Lima'`; los horarios semanales son `time` local y se combinan con la fecha local antes de generar cada actividad.
- `NULL` significa desconocido/no registrado; no equivale a confirmar que no existe una alergia o restricción.
- Los campos JSONB son snapshots de estructura versionada, no sustituyen columnas relacionales ni catálogos que aún no existen.
- En las tablas siguientes, `NN` = NOT NULL, `NULL` = opcional, `PK` = clave primaria y `FK` = clave foránea.

## 4. Entidades y atributos

### 4.1 Usuario y autorización (tablas administradas por Django)

No forman parte del esquema propio de Cantra. Se referencian mediante `settings.AUTH_USER_MODEL`; con el usuario estándar, la tabla usual es `auth_user`. Django gestiona nombre de usuario único, estado de la cuenta, hash de contraseña, grupos y permisos. No guardar contraseñas en una tabla Cantra.

| Tabla externa | Uso en Cantra |
|---|---|
| Usuario (`AUTH_USER_MODEL`) | Actor de ejecución, creador/desactivador de versiones, administrador de correcciones, revisor de anomalías y cuenta autenticada. |
| `auth_group` | Grupos operativos Administrador y Personal. |
| `auth_permission` | Permisos asignados a grupos/usuarios mediante el sistema nativo. |
| `auth_user_groups`, `auth_group_permissions` | Relaciones M:N intermedias que Django crea y mantiene; no se duplican. |

La pertenencia única a uno de los dos grupos operativos se valida al asignar roles. Las cuentas pueden desactivarse, no borrarse si son referenciadas por actividad o auditoría. Los permisos finos y grupos se configuran en Django; no son valores enumerados en filas Cantra.

### 4.2 `canino`

Ficha vigente del animal. Una baja no elimina la ficha ni la trazabilidad.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `codigo_identificacion` | `varchar(50)` | NULL, UNIQUE | Recomendado para código local; no requerido por el informe. Múltiples NULL permitidos. |
| `nombre` | `varchar(120)` | NN | Propuesta técnica para identificar al canino; HU03 requiere datos de identificación. |
| `peso_kg` | `numeric(7,3)` | NULL | HU04 menciona editar el peso; kg y precisión son propuestas. Si se registra, debe ser mayor que cero. |
| `activo` | `boolean` | NN, DEFAULT `true` | HU05; baja lógica. |
| `creado_en` | `timestamptz` | NN | Recomendado. |
| `actualizado_en` | `timestamptz` | NN | Recomendado. |
| `dado_de_baja_en` | `timestamptz` | NULL | Fecha de baja, recomendada para trazabilidad. |
| `dado_de_baja_por_id` | `bigint` | NULL, FK → usuario | Actor administrador de la baja. FK protegida. |

**Restricciones:** `CHECK (peso_kg IS NULL OR peso_kg > 0)`; si `activo=false`, `dado_de_baja_en` y `dado_de_baja_por_id` son obligatorios; si `activo=true`, ambos son NULL. No hacer único `nombre`, pues puede repetirse.

### 4.3 `restriccion_canina`

Cada fila registra una alergia alimentaria o restricción permanente de la ficha. Las indicaciones de duración limitada no se guardan aquí.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `canino_id` | `bigint` | NN, FK → `canino.id` | `PROTECT`; conserva la referencia histórica. |
| `tipo` | `varchar(30)` | NN | `alergia` o `restriccion_permanente`. |
| `descripcion` | `text` | NN | Descripción libre, no vacía tras quitar espacios. |
| `creado_en` | `timestamptz` | NN | Recomendado. |
| `activa` | `boolean` | NN, DEFAULT `true` | Desactivar conserva la restricción y permite ocultarla de instrucciones vigentes. |
| `desactivada_en` | `timestamptz` | NULL | Instante de la desactivación. |
| `desactivada_por_id` | `bigint` | NULL, FK → usuario | Responsable que la desactiva; FK protegida. |

**Restricciones:** `CHECK (tipo IN ('alergia', 'restriccion_permanente'))`; `CHECK (btrim(descripcion) <> '')`; si `activa=true`, los campos de desactivación son NULL; si `activa=false`, ambos son obligatorios. No se impone catálogo médico ni se modelan diagnósticos.

### 4.4 `plan_alimentacion`

Identidad estable del plan propio de un canino. La versión y el contenido están en `version_plan`.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `canino_id` | `bigint` | NN, FK → `canino.id`, UNIQUE | Un plan lógico como máximo por canino; un canino puede aún no tenerlo. |
| `creado_en` | `timestamptz` | NN | Recomendado. |
| `activo` | `boolean` | NN, DEFAULT `true` | Estado operativo; al desactivar se excluye el plan de nuevas generaciones. |

Un plan inactivo conserva sus versiones y actividades, pero no puede modificarse ni generar nuevas actividades. La desactivación no elimina ni reescribe datos funcionales de las versiones.

### 4.5 `version_plan`

Contenido versionado. Los valores de alimento, cantidad, unidad y horarios de una versión usada no se sobrescriben. Una modificación crea versión nueva; una desactivación conserva la versión y registra actor/fecha.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `plan_id` | `bigint` | NN, FK → `plan_alimentacion.id` | `PROTECT`. |
| `numero_version` | `integer` | NN | Positivo; UNIQUE (`plan_id`, `numero_version`). |
| `tipo_alimento` | `text` | NN | HU06; texto libre hasta que se apruebe catálogo. |
| `cantidad` | `numeric(10,3)` | NN | HU06; `CHECK (cantidad > 0)`. |
| `unidad` | `varchar(30)` | NN | HU06; valor libre (por ejemplo, unidad definida por el establecimiento), sin inventar catálogo. |
| `indicaciones` | `text` | NULL | Indicaciones particulares/temporales, decisión aprobada. |
| `indicaciones_desde` | `date` | NULL | Inicio local de vigencia de las indicaciones particulares. |
| `indicaciones_hasta` | `date` | NULL | Fin local exclusivo; si ambas fechas existen, desde < hasta. |
| `vigente_desde` | `date` | NN | Inicio local inclusivo de la versión. |
| `vigente_hasta` | `date` | NULL | Fin local exclusivo; NULL significa sin cierre programado. |
| `creada_en` | `timestamptz` | NN | Fecha de versión (HU07). |
| `creada_por_id` | `bigint` | NN, FK → usuario | Responsable del cambio (HU07); FK protegida. |
| `cerrada_en` | `timestamptz` | NULL | Instante en que se registra el cierre del intervalo. |
| `cerrada_por_id` | `bigint` | NULL, FK → usuario | Actor que cierra/sustituye la versión; FK protegida. |

**Restricciones:** `CHECK (numero_version > 0)`; `CHECK (vigente_hasta IS NULL OR vigente_desde < vigente_hasta)`; misma validación para las fechas de indicaciones. Si `vigente_hasta` es NULL, `cerrada_en` y `cerrada_por_id` también son NULL; si se cierra, ambos son obligatorios. Los intervalos `[vigente_desde, vigente_hasta)` de un mismo plan no se solapan. Las actividades ya materializadas conservan la FK a su horario/version de origen aunque la versión se cierre después. Una versión cerrada no puede reabrirse ni cambiar sus datos funcionales; el cierre de vigencia es el único cambio permitido. Los horarios asociados son inmutables: cualquier cambio crea otra versión con sus propias filas de horario.

### 4.6 `horario_plan`

Un horario es una recurrencia semanal de una versión: día ISO de la semana y hora local. Varias filas para un día representan varias alimentaciones ese día. La frecuencia se deriva de estas filas, por lo que no se duplica en `version_plan`.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `version_plan_id` | `bigint` | NN, FK → `version_plan.id` | `PROTECT`; conserva la versión origen. |
| `dia_semana_iso` | `smallint` | NN | `1` lunes … `7` domingo. |
| `hora_local` | `time` | NN | Hora local de la recurrencia. |

**Restricciones:** `CHECK (dia_semana_iso BETWEEN 1 AND 7)`; UNIQUE (`version_plan_id`, `dia_semana_iso`, `hora_local`). Cada versión se crea con uno o más horarios en una sola transacción. Un horario no se actualiza ni elimina; su reemplazo ocurre al crear una nueva versión.

### 4.7 `actividad_alimentacion`

Materialización de una ocurrencia concreta de una programación. Las actividades heredadas usan `horario_plan_id`; las actividades de estancia guardan la estancia y las versiones exactas de horario y plan que las originaron.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `horario_plan_id` | `bigint` | NULL, FK → `horario_plan.id` | `PROTECT`; origen de actividades semanales heredadas. |
| `estancia_id` | `bigint` | NULL, FK → `estancia.id` | `PROTECT`; origen de una actividad generada dentro de una estancia. |
| `version_horario_id` | `bigint` | NULL, FK → `version_horario_estancia.id` | `PROTECT`; snapshot de la configuración diaria aplicada. |
| `version_plan_snapshot_id` | `bigint` | NULL, FK → `version_plan.id` | `PROTECT`; versión exacta del alimento/cantidad aplicada. |
| `programada_para` | `timestamptz` | NN | Fecha y hora planificadas. |
| `estado` | `varchar(24)` | NN | `pendiente`, `realizada`, `realizada_con_retraso` o `cancelada`. |
| `ejecutada_en` | `timestamptz` | NULL | Hora real capturada al confirmar ejecución. |
| `responsable_id` | `bigint` | NULL, FK → usuario | Nulo hasta la ejecución; no se borra la cuenta referenciada. |
| `observaciones` | `text` | NULL | HU10, cuando corresponda. |
| `motivo_retraso` | `text` | NULL | Obligatorio, no vacío si la ejecución ocurrió tarde; NULL si no fue tardía. |
| `cancelada_en` | `timestamptz` | NULL | Instante en que una revisión de horario sustituyó una actividad futura pendiente. |
| `cancelada_por_id` | `bigint` | NULL, FK → usuario | Actor de la nueva versión de horario; las cancelaciones conservan esta referencia. |
| `generada_en` | `timestamptz` | NN | Instante de materialización, recomendado. |

**Restricciones e índices:** un `CHECK` exige un único origen: horario semanal heredado, o estancia + versión de horario + versión de plan. UNIQUE (`horario_plan_id`, `programada_para`) mantiene idempotencia heredada; UNIQUE parcial (`estancia_id`, `programada_para`) para actividades no canceladas evita duplicados en estancias y permite conservar ocurrencias sustituidas. Un `CHECK` valida estados y campos: pendiente implica sin ejecución, responsable ni cancelación; realizada y realizada con retraso mantienen sus reglas originales; cancelada implica sin ejecución/responsable y requiere fecha/actor. La cancelación no borra el registro ni la hora original. Las correcciones no permiten crear una cancelación manual.

Las tres categorías de cumplimiento son mutuamente excluyentes: **pendiente** si `estado='pendiente'` y `programada_para >= ahora`; **retrasada** si `estado='realizada_con_retraso'` o (`estado='pendiente'` y `programada_para < ahora`); **realizada** si `estado='realizada'`. La condición de retrasada es prioritaria al contar, por lo que ninguna actividad aparece en dos indicadores. La actividad pendiente vencida mantiene `estado='pendiente'` en la tabla. No se aplica tolerancia no definida.

### 4.8 `cambio_actividad`

Evento append-only de corrección administrativa o cancelación de una actividad futura por cambio de horario. Los snapshots incluyen programación, estado, ejecución, responsable, observaciones, motivo, referencias de origen y datos de cancelación.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `actividad_id` | `bigint` | NN, FK → `actividad_alimentacion.id` | `PROTECT`. |
| `administrador_id` | `bigint` | NN, FK → usuario | Actor autorizado como administrador. |
| `cambiado_en` | `timestamptz` | NN | Fecha/hora del evento. |
| `valores_anteriores` | `jsonb` | NN | Snapshot completo previo de los campos corregibles. |
| `valores_nuevos` | `jsonb` | NN | Snapshot completo resultante. |

Una operación de corrección guarda el evento y modifica la actividad dentro de la misma transacción. No se actualizan ni borran eventos. La autorización del actor se valida en Django; se recomienda separar el usuario de migraciones del usuario de ejecución de la aplicación y denegar a este último `UPDATE`/`DELETE` sobre `cambio_actividad`.

### 4.9 `snapshot_caracteristicas`

Instantánea inmutable de los valores numéricos exactos entregados al modelo. Cambios del registro o del esquema de características generan otro snapshot; no se recalcula sobreescribiendo el anterior.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `actividad_id` | `bigint` | NN, FK → `actividad_alimentacion.id` | `PROTECT`. |
| `numero_snapshot` | `integer` | NN | Positivo; UNIQUE (`actividad_id`, `numero_snapshot`). |
| `version_esquema` | `varchar(50)` | NN | Identifica nombres, unidades y transformaciones de características. |
| `valores` | `jsonb` | NN | Objeto no vacío con valores numéricos finitos; HU14. |
| `calculado_en` | `timestamptz` | NN | Instante de captura. |

El esquema de características se valida en la aplicación; JSONB no permite fijar mediante un `CHECK` genérico que todos los nombres/valores del esquema versionado estén presentes y sean finitos. La hora y el estado fuente permanecen en Actividad; las transformaciones que use el modelo se guardan en este snapshot. No se duplican como columnas operativas.

El esquema `cantra-v1` conserva `delay_minutes`, que solo representa retrasos. `cantra-v2` agrega `temporal_offset_minutes`, calculada como `(ejecutada_en - programada_para)` en minutos. `cantra-v4` conserva ese desfase firmado y agrega `absolute_temporal_offset_minutes` para representar la magnitud en ambas direcciones sin perder el signo. Cada snapshot se puntúa solo con un modelo del mismo esquema. Los snapshots y modelos v1/v2/v3 se conservan sin reescritura; el entrenamiento nuevo selecciona únicamente snapshots v4. No se requiere cambio estructural en PostgreSQL porque `valores` es JSONB.

### 4.10 `modelo_anomalia`

Versión reproducible del modelo/pipeline. El artefacto serializado reside fuera de PostgreSQL; la tabla identifica exactamente el archivo, las entradas, parámetros y umbral usados.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `version` | `varchar(50)` | NN, UNIQUE | Identificador inmutable de versión. |
| `algoritmo` | `varchar(30)` | NN | Valor `IsolationForest`; no sustituible por otro. |
| `metodo_puntuacion` | `varchar(30)` | NN | `decision_function` en esta propuesta. |
| `version_esquema` | `varchar(50)` | NN | Debe coincidir con `snapshot_caracteristicas.version_esquema`. |
| `parametros` | `jsonb` | NN | Parámetros de Scikit-learn usados para entrenar. |
| `preprocesamiento` | `jsonb` | NN | Transformaciones/codificaciones incluidas en el pipeline versionado. |
| `umbral` | `double precision` | NN | Umbral aplicado a `decision_function`; score menor al umbral = posible anomalía. |
| `entrenado_en` | `timestamptz` | NN | Fecha de entrenamiento. |
| `artefacto_uri` | `text` | NN | Referencia de almacenamiento del modelo serializado. |
| `artefacto_sha256` | `char(64)` | NN | Huella del artefacto para identificar/integridad. |
| `conjunto_entrenamiento_uri` | `text` | NULL en versiones heredadas | Referencia a los IDs exactos de snapshots usados para ajustar el modelo. |
| `conjunto_entrenamiento_sha256` | `char(64)` | NULL en versiones heredadas | Huella del conjunto de entrenamiento, incluidos sus valores. |
| `cantidad_entrenamiento` | `integer` | NULL en versiones heredadas | Cantidad de snapshots realmente incorporados al ajuste. |
| `activo` | `boolean` | NN, DEFAULT `false` | Identifica el modelo usado para puntuar ejecuciones nuevas; solo puede haber uno activo. |

Una versión registrada no cambia sus parámetros, umbral ni procedencia de entrenamiento; cualquier reentrenamiento, transformación o cambio del umbral crea otra versión. Las tres columnas del conjunto de entrenamiento se guardan juntas; son NULL solo para modelos preexistentes que no tienen procedencia recuperable y que, por tanto, no son elegibles para evaluación. La activación/desactivación es el único atributo operativo mutable; una restricción parcial garantiza como máximo un modelo activo. Cada puntuación conserva FK a esa versión. La ubicación concreta del archivo se configura para el entorno de despliegue.

### 4.11 `puntuacion_anomalia`

Resultado cuantitativo de puntuar un snapshot con una versión específica. La clasificación habitual/posible anomalía se deriva comparando `puntuacion` con el `umbral` del modelo; no se almacena una segunda copia de esa clasificación.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `snapshot_id` | `bigint` | NN, FK → `snapshot_caracteristicas.id` | Snapshot exacto analizado; `PROTECT`. |
| `modelo_id` | `bigint` | NN, FK → `modelo_anomalia.id` | Versión exacta utilizada; `PROTECT`. |
| `puntuacion` | `double precision` | NN | Resultado de `decision_function`. |
| `calculada_en` | `timestamptz` | NN | Instante de cálculo. |

**Restricción:** UNIQUE (`snapshot_id`, `modelo_id`) evita repetir el mismo cálculo para igual entrada/modelo. Una versión diferente puede volver a puntuar el snapshot. La actividad y el canino se obtienen por relaciones, evitando FK redundantes.

### 4.12 `revision_anomalia`

Decisión humana final para una puntuación marcada como posible anomalía.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `puntuacion_id` | `bigint` | NN, FK → `puntuacion_anomalia.id`, UNIQUE | Una revisión final como máximo por puntuación. |
| `decision` | `varchar(12)` | NN | `confirmada` o `descartada`. |
| `comentario` | `text` | NN | HU19; no vacío. |
| `revisada_en` | `timestamptz` | NN | Fecha y hora de revisión. |
| `revisada_por_id` | `bigint` | NN, FK → usuario | Administrador responsable. |

**Restricciones:** `CHECK (decision IN ('confirmada', 'descartada'))`; comentario no vacío. La elegibilidad de la puntuación y el rol administrador se validan en la aplicación. La decisión no es diagnóstico. Se guarda una única decisión final por puntuación y no se modifica una revisión ya registrada.

### 4.13 `evaluacion_modelo`

Resumen persistido de una corrida de evaluación. El conjunto de prueba debe ser distinto del conjunto de entrenamiento del mismo modelo. El endpoint rechaza conjuntos sin etiquetas.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `modelo_id` | `bigint` | NN, FK → `modelo_anomalia.id` | Versión evaluada; `PROTECT`. |
| `ejecutada_en` | `timestamptz` | NN | Instante de evaluación. |
| `conjunto_prueba_uri` | `text` | NN | Referencia versionada a los IDs exactos de snapshots usados. |
| `conjunto_prueba_sha256` | `char(64)` | NN | Identifica el conjunto exacto. |
| `cantidad_registros` | `integer` | NN | No negativo; cantidad evaluada. |
| `cantidad_etiquetados` | `integer` | NN | Entre 0 y `cantidad_registros`. |
| `precision_score` | `numeric(6,5)` | NULL | Métrica de precisión, entre 0 y 1 si calculable. |
| `recall` | `numeric(6,5)` | NULL | Entre 0 y 1 si calculable. |
| `f1_score` | `numeric(6,5)` | NULL | Entre 0 y 1 si calculable. |

La fila conserva las métricas y referencia reproducible que conforman el resumen del informe de resultados. No se agrega tabla de detalle por observación: HU20 requiere métricas y un informe, no la persistencia de cada predicción. En la implementación, la evaluación usa las decisiones administrativas como etiquetas de prueba (`confirmada` positiva, `descartada` negativa) y calcula las métricas estándar sobre los casos etiquetados, incluso si solo hay una clase (`zero_division=0`). Como la revisión de Cantra etiqueta posibles alertas, estos resultados describen únicamente la muestra revisada y no deben interpretarse como una estimación representativa de recall/F1 para toda la población. El entrenamiento de Isolation Forest sigue siendo no supervisado.

### 4.14 `estancia`

Período individual de permanencia de un canino en el establecimiento. No es un atributo permanente de `canino`; una ficha puede tener varias estancias históricas.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `canino_id` | `bigint` | NN, FK → `canino.id` | `PROTECT`; el canino conserva su historial. |
| `fecha_ingreso` | `date` | NN | Primer día incluido. |
| `fecha_salida` | `date` | NN | Último día incluido; no puede anteceder al ingreso. |
| `creada_en` | `timestamptz` | NN | Fecha de registro. |
| `creada_por_id` | `bigint` | NN, FK → usuario | Administrador que registra la estancia. |

**Restricciones:** `CHECK (fecha_salida >= fecha_ingreso)`; exclusión PostgreSQL por canino sobre `daterange(fecha_ingreso, fecha_salida, '[]')`, que permite estancias adyacentes pero no fechas compartidas. Las fechas son inmutables tras el registro; no se borra una estancia.

### 4.15 `version_horario_estancia`

Versión inmutable de la programación diaria de una estancia. Se conserva al reconfigurar comidas futuras.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `estancia_id` | `bigint` | NN, FK → `estancia.id` | `PROTECT`. |
| `numero_version` | `integer` | NN | Positivo; UNIQUE (`estancia_id`, `numero_version`). |
| `vigente_desde` | `date` | NN | Inicio inclusivo dentro de la estancia. |
| `vigente_hasta` | `date` | NN | Fin exclusivo; como máximo `fecha_salida + 1 día`. Una revisión puede cerrar una versión sin actividad con intervalo vacío para conservarla. |
| `creada_en` | `timestamptz` | NN | Fecha de creación. |
| `creada_por_id` | `bigint` | NN, FK → usuario | Administrador que crea la versión. |

**Restricciones:** `CHECK (vigente_desde <= vigente_hasta)`; exclusión por estancia para los intervalos `[vigente_desde, vigente_hasta)`. El cierre es el único cambio permitido a una versión anterior. Los horarios de cada versión son inmutables.

### 4.16 `horario_estancia`

Filas de horario pertenecientes a una versión. Una fila general no tiene fecha; las filas con fecha sustituyen el horario general de ese día.

| Atributo | PostgreSQL | Null / clave | Regla y procedencia |
|---|---|---|---|
| `id` | `bigint` identidad | NN, PK | Clave técnica. |
| `version_horario_id` | `bigint` | NN, FK → `version_horario_estancia.id` | `PROTECT`; conserva la versión. |
| `fecha` | `date` | NULL | NULL indica horario general; de otro modo, fecha excepcional dentro de la estancia y vigencia. |
| `hora_local` | `time` | NULL solo en marcador de excepción | Hora de una comida. Una fila con fecha y hora NULL marca explícitamente un día sin comidas. |

**Restricciones:** horario general requiere hora; filas de una misma versión y fecha no duplican horas; cada fecha excepcional puede tener un único marcador vacío y no puede combinarlo con horas. Cada estancia se crea con al menos una hora general. Las filas no se editan ni eliminan.

## 5. Relaciones y cardinalidades

| Desde → hacia | Cardinalidad | Implementación / significado |
|---|---|---|
| Canino → RestricciónCanina | 1:N | Restricciones tipadas del mismo canino. |
| Canino → Plan | 1:0..1 | Cada canino puede no tener plan aún o tener un plan lógico; `plan.canino_id` es UNIQUE. |
| Canino → Estancia | 1:N | Períodos individuales no solapados; un canino puede tener varias estancias. |
| Estancia → VersiónHorarioEstancia | 1:N | Versiones sucesivas de la agenda para el período. |
| VersiónHorarioEstancia → HorarioEstancia | 1:N | Horario general y, si aplica, filas de excepción por fecha. |
| Plan → VersiónPlan | 1:N | Versiones sucesivas; cada versión pertenece a un plan. |
| VersiónPlan → HorarioPlan | 1:N | Una versión se crea con uno o más horarios semanales. |
| HorarioPlan → Actividad | 1:N opcional | Ocurrencias del calendario semanal heredado; UNIQUE horario + instante evita duplicados. |
| Estancia → Actividad | 1:N opcional | Ocurrencias generadas dentro del período; UNIQUE estancia + instante entre actividades no canceladas. |
| VersiónHorarioEstancia → Actividad | 1:N opcional | Snapshot exacto de la programación diaria de origen. |
| VersiónPlan → Actividad | 1:N opcional | Snapshot de la versión de alimentación para actividades de estancia. |
| Usuario → Canino | 1:N opcional | Actor de baja lógica (`dado_de_baja_por_id`). |
| Usuario → VersiónPlan | 1:N | Actor que crea versiones; opcionalmente actor de desactivación. |
| Usuario → Actividad | 1:N opcional | Responsable de las ejecuciones; NULL mientras esté pendiente. |
| Actividad → CambioActividad | 1:N | Un evento append-only por cada corrección. |
| Usuario → CambioActividad | 1:N | Administrador que corrige. |
| Actividad → SnapshotCaracterísticas | 1:N | Snapshots inmutables de entradas a lo largo del tiempo. |
| SnapshotCaracterísticas → Puntuación | 1:N | Un snapshot puede puntuarse con diferentes versiones de modelo. |
| Modelo → Puntuación | 1:N | Una versión puede puntuar muchos snapshots. |
| Puntuación → RevisiónAnomalía | 1:0..1 | Como máximo una decisión final. |
| Usuario → RevisiónAnomalía | 1:N | Administrador que revisa. |
| Modelo → EvaluaciónModelo | 1:N | Corridas de evaluación separadas por conjunto/fecha. |
| Usuario Django ↔ Grupo Django | N:M | Mantenida por la tabla intermedia nativa de Django. |
| Grupo Django ↔ Permiso Django | N:M | Mantenida por la tabla intermedia nativa de Django. |

Las FK históricas usan protección de borrado (`PROTECT`/`RESTRICT`). Para una actividad heredada se informa `horario_plan_id`; para una actividad de estancia se informan `estancia_id`, `version_horario_id` y `version_plan_snapshot_id`. Un `CHECK` exige exactamente uno de esos dos orígenes. Las relaciones con usuario se refieren a `AUTH_USER_MODEL`; la tabla concreta no se duplica en Cantra.

## 6. Diagrama entidad-relación

Entidades propias de Cantra están en el primer grupo; `auth_user`, `auth_group` y `auth_permission` son tablas externas administradas por Django. Se muestran solo los campos de autenticación usados por el dominio; los demás campos y tablas intermedias pertenecen al esquema estándar de Django. Las relaciones M:N del diagrama son las que Django materializa en `auth_user_groups` y `auth_group_permissions`.

```mermaid
erDiagram
    auth_user {
        bigint id PK
        varchar username UK
        boolean is_active
    }
    auth_group {
        int id PK
        varchar name UK
    }
    auth_permission {
        int id PK
        varchar codename
    }
    canino {
        bigint id PK
        varchar codigo_identificacion UK
        varchar nombre
        numeric peso_kg
        boolean activo
        timestamptz creado_en
        timestamptz actualizado_en
        timestamptz dado_de_baja_en
        bigint dado_de_baja_por_id FK
    }
    estancia {
        bigint id PK
        bigint canino_id FK
        date fecha_ingreso
        date fecha_salida
        timestamptz creada_en
        bigint creada_por_id FK
    }
    restriccion_canina {
        bigint id PK
        bigint canino_id FK
        varchar tipo
        text descripcion
        timestamptz creado_en
        boolean activa
        timestamptz desactivada_en
        bigint desactivada_por_id FK
    }
    plan_alimentacion {
        bigint id PK
        bigint canino_id FK
        timestamptz creado_en
        boolean activo
    }
    version_plan {
        bigint id PK
        bigint plan_id FK
        integer numero_version
        text tipo_alimento
        numeric cantidad
        varchar unidad
        text indicaciones
        date indicaciones_desde
        date indicaciones_hasta
        date vigente_desde
        date vigente_hasta
        timestamptz creada_en
        bigint creada_por_id FK
        timestamptz cerrada_en
        bigint cerrada_por_id FK
    }
    horario_plan {
        bigint id PK
        bigint version_plan_id FK
        smallint dia_semana_iso
        time hora_local
    }
    version_horario_estancia {
        bigint id PK
        bigint estancia_id FK
        integer numero_version
        date vigente_desde
        date vigente_hasta
        timestamptz creada_en
        bigint creada_por_id FK
    }
    horario_estancia {
        bigint id PK
        bigint version_horario_id FK
        date fecha
        time hora_local
    }
    actividad_alimentacion {
        bigint id PK
        bigint horario_plan_id FK
        bigint estancia_id FK
        bigint version_horario_id FK
        bigint version_plan_snapshot_id FK
        timestamptz programada_para
        varchar estado
        timestamptz ejecutada_en
        bigint responsable_id FK
        text observaciones
        text motivo_retraso
        timestamptz cancelada_en
        bigint cancelada_por_id FK
        timestamptz generada_en
    }
    cambio_actividad {
        bigint id PK
        bigint actividad_id FK
        bigint administrador_id FK
        timestamptz cambiado_en
        jsonb valores_anteriores
        jsonb valores_nuevos
    }
    snapshot_caracteristicas {
        bigint id PK
        bigint actividad_id FK
        integer numero_snapshot
        varchar version_esquema
        jsonb valores
        timestamptz calculado_en
    }
    modelo_anomalia {
        bigint id PK
        varchar version UK
        varchar algoritmo
        varchar metodo_puntuacion
        varchar version_esquema
        jsonb parametros
        jsonb preprocesamiento
        float8 umbral
        timestamptz entrenado_en
        text artefacto_uri
        char artefacto_sha256
        text conjunto_entrenamiento_uri
        char conjunto_entrenamiento_sha256
        integer cantidad_entrenamiento
        boolean activo
    }
    puntuacion_anomalia {
        bigint id PK
        bigint snapshot_id FK
        bigint modelo_id FK
        float8 puntuacion
        timestamptz calculada_en
    }
    revision_anomalia {
        bigint id PK
        bigint puntuacion_id FK
        varchar decision
        text comentario
        timestamptz revisada_en
        bigint revisada_por_id FK
    }
    evaluacion_modelo {
        bigint id PK
        bigint modelo_id FK
        timestamptz ejecutada_en
        text conjunto_prueba_uri
        char conjunto_prueba_sha256
        integer cantidad_registros
        integer cantidad_etiquetados
        numeric precision_score
        numeric recall
        numeric f1_score
    }

    auth_user }o--o{ auth_group : grupos_Django
    auth_group }o--o{ auth_permission : permisos_Django
    auth_user o|--o{ canino : da_de_baja
    canino ||--o{ restriccion_canina : registra
    auth_user o|--o{ restriccion_canina : desactiva
    canino ||--o| plan_alimentacion : tiene
    canino ||--o{ estancia : permanece
    auth_user ||--o{ estancia : registra
    estancia ||--|{ version_horario_estancia : versiona
    auth_user ||--o{ version_horario_estancia : configura
    version_horario_estancia ||--|{ horario_estancia : define
    plan_alimentacion ||--|{ version_plan : versiona
    auth_user ||--o{ version_plan : crea
    auth_user o|--o{ version_plan : desactiva
    version_plan ||--|{ horario_plan : programa
    horario_plan ||--o{ actividad_alimentacion : genera
    estancia ||--o{ actividad_alimentacion : acota
    version_horario_estancia ||--o{ actividad_alimentacion : programa
    version_plan ||--o{ actividad_alimentacion : snapshot_plan
    auth_user o|--o{ actividad_alimentacion : responsable
    auth_user o|--o{ actividad_alimentacion : cancela
    actividad_alimentacion ||--o{ cambio_actividad : audita
    auth_user ||--o{ cambio_actividad : corrige
    actividad_alimentacion ||--o{ snapshot_caracteristicas : caracteriza
    snapshot_caracteristicas ||--o{ puntuacion_anomalia : recibe
    modelo_anomalia ||--o{ puntuacion_anomalia : puntua
    puntuacion_anomalia ||--o| revision_anomalia : revisada
    auth_user ||--o{ revision_anomalia : decide
    modelo_anomalia ||--o{ evaluacion_modelo : evalua
```

## 7. Reglas de negocio e integridad

Esta es la sección única de reglas consolidadas. “Aplicación” indica validación/autorización Django; “BD” indica constraint, FK o índice PostgreSQL.

| ID | Regla | Aplicación / base de datos |
|---|---|---|
| RB01 | Toda función requiere autenticación; la contraseña se gestiona con hash de Django y no se guarda en Cantra. | Django auth y permisos; RNF01. |
| RB02 | Administrador gestiona cuentas, versiones y baja de planes, y da de baja caninos. Administrador y Personal pueden crear planes y estancias; Personal también registra/edita caninos y ejecuta alimentaciones. Propietarios no tienen cuenta. | Grupos/permisos Django y autorización de endpoints; HU01–HU06. |
| RB03 | Baja de canino es lógica; no genera actividades futuras. Restricciones se desactivan sin borrar y conservan fecha/actor; ficha, planes y registros históricos se mantienen. | Campos de baja/desactivación, generación filtrada por canino activo y FK protegidas; HU05. |
| RB04 | Alergias y restricciones permanentes pertenecen a `restriccion_canina`; indicaciones de plan se almacenan en `version_plan`. | FK y tipo de restricción; HU03, HU06. |
| RB05 | Cada canino tiene como máximo un plan lógico. Las versiones numeradas conservan cada configuración y registran creador/fecha. Modificar contenido crea una nueva versión; no se sobrescriben contenido ni horarios usados. | UNIQUE en `plan.canino_id` y (`plan_id`, `numero_version`); transacción de versionado; HU06–HU07. |
| RB06 | Las versiones aplican en intervalos semiabiertos `[vigente_desde, vigente_hasta)` no solapados por plan. Desactivar marca el plan inactivo y cierra la versión con actor/fecha; las versiones inactivas no se modifican ni generan actividades. | `activo` en `plan_alimentacion`, `CHECK` de intervalo, restricción PostgreSQL `EXCLUDE` por solapamiento, bloqueo transaccional y validación de cierre; HU05, HU07. |
| RB07 | La recurrencia semanal se define con día ISO y hora local. Al menos un horario por versión; frecuencia se deriva de sus filas. | UNIQUE por versión/día/hora y `CHECK` de día; creación validada en una transacción; HU06, HU08. |
| RB08 | Al consultar la agenda o ejecutar `manage.py generate_activities`, la generación es idempotente por fecha local. Caninos sin estancias conservan el calendario semanal heredado. Si un canino tiene estancias, solo se generan ocurrencias dentro de una estancia, con el horario de estancia y la versión de plan vigente en esa fecha. Las actividades ya realizadas no cambian por cambios posteriores. | Conversión de hora local a `timestamptz`, bloqueos transaccionales, selección de versiones vigentes y UNIQUE por origen/instante; HU05, HU08. |
| RB09 | Sin ejecución, la actividad es pendiente. A tiempo: realizada. Después de hora: realizada con retraso y motivo obligatorio no vacío. | `CHECK` entre estado, horas, responsable y motivo; captura del servidor; HU10. |
| RB10 | El panel usa categorías excluyentes: pendiente no vencida, retrasada (pendiente vencida o ejecución tardía) y realizada a tiempo. Las actividades canceladas se conservan en historial/reportes pero no se cuentan en indicadores. Historial filtra por canino/fecha/estado/responsable; el administrador descarga Excel por período. | Predicados disjuntos usando `America/Lima`; índices en fecha/estado/FK y permiso AdminOnly para exportación; HU09, HU11–HU13. |
| RB11 | Administrador corrige; cada operación conserva snapshots anterior/nuevo, actor y hora, y modifica el registro atómicamente. No se borra la actividad ni auditoría. | Servicio Django transaccional, validación de grupo, FK protegidas y privilegios sin `DELETE`; RNF06. |
| RB12 | Cada vector de entrada se almacena como snapshot numérico no vacío, con versión de esquema. `cantra-v4` conserva el desfase de ejecución con signo y añade su magnitud; correcciones/esquemas nuevos crean otro snapshot. El puntaje se programa después del commit para que una falla del artefacto ML no deshaga una alimentación o corrección válida; Django la registra en logs. | Validación de estructura/valores en aplicación; FK protegida y `transaction.on_commit(..., robust=True)`; HU14. |
| RB13 | El algoritmo es Isolation Forest. Versiones de pipeline, parámetros, esquema, umbral, artefacto y conjunto de entrenamiento son inmutables; se conserva la referencia/hash de cada snapshot realmente usado. Solo una versión puede estar activa para puntuaciones nuevas. Umbral se interpreta con `decision_function`; todo cambio crea versión nueva. | `CHECK algoritmo`, versión única, índice único parcial de activo y SHA-256; HU15, HU17. |
| RB14 | Cada puntuación se vincula al snapshot exacto y modelo exacto; los nombres de características y versión de esquema deben coincidir. Habitual/posible anomalía se deriva del score y umbral de esa versión; el modelo no confirma errores. | UNIQUE (`snapshot_id`, `modelo_id`); compatibilidad de esquema y variables validada antes de puntuar; relación a modelo/snapshot protegida; HU16–HU18. |
| RB15 | Una posible anomalía puede recibir una decisión final confirmada/descartada con comentario, fecha y administrador. | UNIQUE `puntuacion_id`, `CHECK decision`, comentario no vacío y permiso de administrador; HU19. |
| RB16 | Evaluaciones conservan referencia/hash del conjunto de prueba, cantidad, métricas y versión evaluada. El servicio rechaza solapamiento con los IDs de entrenamiento y exige que cada caso de prueba tenga puntuación y revisión del modelo seleccionado. Calcula precision/recall/F1 sobre las etiquetas disponibles con `zero_division=0`; si no hay casos etiquetados, la evaluación se rechaza. | Separación por IDs registrada en `modelo_anomalia`, validación de aplicación, `CHECK` de rangos/cantidades y FK al modelo; HU20. |
| RB17 | Las FK históricas no permiten borrar en cascada caninos, usuarios, versiones, actividades, snapshots ni resultados referenciados. | `PROTECT`/`RESTRICT`; baja lógica; RNF06. |
| RB18 | Índices para rendimiento de listados e historial. | PostgreSQL: índice compuesto (`estado`, `programada_para`), `programada_para`, FK (incluidas las usadas en filtros), `calculada_en` y FK de puntuación; validar con datos representativos; RNF03. |
| RB19 | Una estancia usa fechas inclusivas, no puede solaparse con otra del mismo canino y requiere un plan activo con versiones que cubran todo el período. La agenda general aplica diariamente; una excepción sustituye todas las comidas de esa fecha y puede declarar explícitamente cero comidas. | `CHECK` de fechas, `EXCLUDE` con rango de fechas inclusivo, validación de cobertura del plan y filas versionadas de `horario_estancia`. |
| RB20 | Una nueva configuración de estancia rige desde la siguiente jornada local (o desde el ingreso si aún no empieza). Solo cancela ocurrencias pendientes futuras desde su vigencia, sin eliminarlas; se conserva auditoría de actor/valores y se generan nuevas ocurrencias bajo la versión nueva. Las ya realizadas y las versiones previas permanecen intactas. | Versiones de horario no solapadas e inmutables, `estado='cancelada'`, marcas de actor/fecha, `cambio_actividad` y UNIQUE parcial para generación idempotente. |

**Categorías del panel (sin doble conteo):** `pendientes` incluye actividades `pendiente` cuya hora programada aún no pasó; `retrasadas` incluye ejecuciones `realizada_con_retraso` y actividades `pendiente` vencidas; `realizadas` incluye solo estado `realizada` (a tiempo). Son predicados mutuamente excluyentes para ocurrencias activas. `cancelada` es un estado histórico de planificación y queda fuera de las tres métricas.

## 8. Trazabilidad de requisitos a entidades y reglas

| Requisito | Entidades | Reglas que lo respaldan |
|---|---|---|
| HU01 | Usuario, grupos/permisos Django | RB01–RB02 |
| HU02 | Usuario, grupos/permisos Django | RB01–RB02 |
| HU03 | Canino, RestricciónCanina | RB02, RB04 |
| HU04 | Canino, RestricciónCanina | RB02, RB04 |
| HU05 | Canino, Plan, VersiónPlan, Actividad | RB03, RB05–RB08, RB17 |
| HU06 | Canino, Plan, VersiónPlan, HorarioPlan, Estancia, VersiónHorarioEstancia, HorarioEstancia | RB04–RB07, RB19 |
| HU07 | Plan, VersiónPlan, HorarioPlan, Usuario | RB05–RB08 |
| HU08 | Canino, VersiónPlan, HorarioPlan, Estancia, HorarioEstancia, Actividad | RB03, RB06–RB08, RB19–RB20 |
| HU09 | Actividad, HorarioPlan, Estancia, VersiónHorarioEstancia | RB08–RB10, RB19 |
| HU10 | Actividad, Usuario, CambioActividad | RB09, RB11 |
| HU11 | Canino, Actividad, Usuario | RB10 |
| HU12 | Actividad | RB09–RB10 |
| HU13 | Actividad | RB10 |
| HU14 | Actividad, SnapshotCaracterísticas | RB12 |
| HU15 | ModeloAnomalía | RB13 |
| HU16 | SnapshotCaracterísticas, ModeloAnomalía, Puntuación | RB12–RB14 |
| HU17 | ModeloAnomalía, Puntuación | RB13–RB14 |
| HU18 | Puntuación, SnapshotCaracterísticas, Actividad | RB14 |
| HU19 | Puntuación, RevisiónAnomalía, Usuario | RB14–RB15 |
| HU20 | ModeloAnomalía, EvaluaciónModelo | RB13, RB16 |
| RNF01 | Usuario, grupos/permisos Django | RB01–RB02 |
| RNF02 | Actividad | Flujo de registro breve de RB09; verificar en interfaz |
| RNF03 | Actividad, Canino, Puntuación | RB18 |
| RNF04 | Ninguna entidad; React/UI y pruebas de navegador | Compatibilidad y adaptabilidad verificadas en pruebas |
| RNF05 | Ninguna entidad; repositorio y arquitectura | Control de versiones y capas se verifican en desarrollo |
| RNF06 | Actividad, CambioActividad, Usuario | RB11, RB17 |

Cada HU01–HU20 y RNF01–RNF06 tiene una fila de trazabilidad. RNF04 y RNF05 son requisitos de interfaz/proceso, no motivos para agregar tablas.

## 9. Decisiones que requieren validación

Estas son las únicas decisiones de dominio que el informe no permite confirmar y que podrían alterar campos o reglas:

1. **Ficha del canino:** confirmar que `nombre` satisface la identificación local, si el establecimiento tiene código propio y si requiere más identificadores. Confirmar la unidad kg para `peso_kg`; el informe menciona peso en un escenario, pero no unidad ni obligatoriedad.
2. **Periodicidad:** los planes heredados conservan recurrencia semanal; para estancias, la agenda general se aplica cada día y puede tener excepciones por fecha. Validar si el establecimiento necesita, además, ciclos no diarios/no semanales. La zona horaria queda fijada en `America/Lima` para el establecimiento único.
3. **Catálogos y unidades:** validar vocabulario de tipos de alimento y unidades de cantidad con el establecimiento. El diseño usa texto libre inicialmente y no restringe valores que el informe no define.
4. **Características y evaluación ML:** definir con datos disponibles las características, transformaciones, conjunto de entrenamiento/prueba y calibración del umbral. El diseño fija dónde versionarlos y conservarlos, no inventa valores ni métricas.

Las decisiones de modelado restantes —autenticación Django, versionado, generación idempotente, política de cambios durante el día, auditoría append-only, exportación bajo demanda y referencia externa de artefactos/datasets— están resueltas como recomendaciones técnicas en la sección 3.2 y no bloquean la estructura lógica.

## 10. Correspondencia con la implementación

Los modelos propios del dominio, sus restricciones y migraciones están en `backend/cantra`; la configuración de PostgreSQL, `America/Lima`, DRF y sesiones está en `backend/config/settings.py`. La migración 0005 agrega estancia, versiones/horarios, referencias opcionales de actividad y cancelación trazable, sin modificar filas históricas; los caninos sin estancia siguen usando la generación heredada. La API ofrece creación atómica de plan+primera estancia, consulta/creación de estancias y versionado de horarios. La generación es idempotente tanto al consultar la agenda como mediante `python manage.py generate_activities`; para automatizarla en producción se debe programar ese comando al inicio de cada jornada local. Los puntos de la sección 9 siguen siendo validaciones del establecimiento/equipo, no bloquean la estructura implementada.
