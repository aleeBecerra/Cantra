import { type FormEvent, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import './App.css'

const API = import.meta.env.VITE_API_URL
  ?? `${window.location.protocol}//${window.location.hostname}:8000/api`

function localDateString() {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/Lima',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date())
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]))
  return `${values.year}-${values.month}-${values.day}`
}
type ExecutionInput = { observaciones: string; motivo_retraso: string }

type User = {
  id: number
  username: string
  first_name: string
  last_name: string
  role: 'Administrador' | 'Personal' | null
  is_active: boolean
}
type SessionState = { authenticated: boolean; user: User | null }

type Restriction = {
  id: number
  tipo: string
  descripcion: string
  activa: boolean
}

type Canine = {
  id: number
  nombre: string
  codigo_identificacion: string | null
  peso_kg: string | null
  activo: boolean
  restricciones: Restriction[]
}

type Activity = {
  id: number
  canino_id: number
  canino_nombre: string
  programada_para: string
  ejecutada_en: string | null
  estado: string
  categoria_panel: 'pendiente' | 'realizada' | 'retrasada'
  alerta_operativa_retraso: boolean
  minutos_retraso_operativo: number
  limite_retraso_operativo_minutos: number
  responsable: number | null
  responsable_nombre: string | null
  observaciones: string | null
  motivo_retraso: string | null
}
type ActivityCorrection = {
  programada_para: string
  estado: string
  ejecutada_en: string | null
  responsable: number | null
  observaciones: string
  motivo_retraso: string
}

type Dashboard = {
  fecha: string
  caninos_total: number
  anomalias_pendientes: number | null
  alertas_operativas: number
  limite_retraso_operativo_minutos: number
  conteos: Record<'pendiente' | 'realizada' | 'retrasada', number> & { programadas: number }
  actividades: Activity[]
}

type Plan = {
  id: number
  canino: number
  canino_nombre: string
  activo: boolean
  versiones: Array<{
    id: number
    numero_version: number
    tipo_alimento: string
    cantidad: string
    unidad: string
    indicaciones: string | null
    vigente_desde: string
    vigente_hasta: string | null
    horarios: Array<{ dia_semana_iso: number; hora_local: string }>
  }>
}

type StayScheduleVersion = {
  id: number
  numero_version: number
  vigente_desde: string
  vigente_hasta: string | null
  horario_general: string[]
  excepciones: Array<{ fecha: string; horarios: string[] }>
}

type Stay = {
  id: number
  canino: number
  canino_nombre: string
  fecha_ingreso: string
  fecha_salida: string
  versiones_horario: StayScheduleVersion[]
}

type Anomaly = {
  id: number
  actividad_id: number
  canino_nombre: string
  actividad_programada: string
  actividad_estado: string
  puntuacion: number
  umbral: number | null
  clasificacion: string
  modelo_version: string
  revision: null | { decision: string; comentario: string }
}

type ModelVersion = {
  id: number
  version: string
  activo: boolean
  estado: 'insuficiente' | 'candidato' | 'activo' | 'inactivo'
  umbral: number | null
  metodo_calibracion: string | null
  tasa_objetivo_alertas: number | null
  actividades_entrenamiento_distintas: number
  cantidad_patrones_entrenamiento_distintos: number | null
  cantidad_calibracion: number | null
  cantidad_prueba: number | null
  evaluacion_confiable: boolean
}
type ModelConfiguration = {
  minimo_actividades_entrenamiento: number
  minimo_patrones_entrenamiento_distintos: number
  minimo_actividades_calibracion: number
  minimo_actividades_prueba: number
  minimo_etiquetas_evaluacion: number
  tasa_objetivo_alertas: number
  limite_retraso_operativo_minutos: number
}
type SyntheticDemo = {
  demo_only: true
  demo_mode: boolean
  model_version: string
  feature_schema_version: string
  threshold: number
  training_records: number
  calibration_records: number
  test_records: number
  predicted_anomalies: number
  entered_activities_analyzed: number
  entered_activities: Array<{
    activity_id: number
    canino_nombre: string
    programada_para: string
    estado: string
    deviation_minutes: number
    score: number
    predicted_anomaly: boolean
  }>
  metrics: {
    accuracy: number
    balanced_accuracy: number
    precision: number
    recall: number
    f1: number
    roc_auc: number
    real_world_reliable: boolean
  }
  activities: Array<{
    id: string
    date: string
    scenario: string
    deviation_minutes: number
    score: number
    predicted_anomaly: boolean
  }>
}

type EvaluationSnapshot = {
  id: number
  score_id: number
  actividad_id: number
  canino: string
  decision: string | null
  puntuacion: number
  clasificacion: string
}
type EvaluationResult = {
  id: number
  precision: number | null
  recall: number | null
  f1: number | null
  balanced_accuracy: number | null
  roc_auc: number | null
  cantidad_registros: number
  cantidad_etiquetados: number
  metricas_confiables: boolean
  motivo_confiabilidad: string
}
type ApiOptions = RequestInit & { body?: BodyInit | null }

type IconName = 'home' | 'paw' | 'bowl' | 'calendar' | 'history' | 'users' | 'alert' | 'logout' | 'plus' | 'left' | 'right' | 'check' | 'clock'

function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  const shapes: Record<IconName, ReactNode> = {
    home: <><path d="m3 10 9-7 9 7" /><path d="M5 9v11h14V9M9 20v-6h6v6" /></>,
    paw: <><ellipse cx="12" cy="15.5" rx="5.2" ry="4" /><ellipse cx="5.8" cy="9" rx="1.8" ry="2.4" /><ellipse cx="10" cy="6.3" rx="1.8" ry="2.4" /><ellipse cx="14.5" cy="6.3" rx="1.8" ry="2.4" /><ellipse cx="18.2" cy="9" rx="1.8" ry="2.4" /></>,
    bowl: <><path d="M4 12h16l-2 8H6l-2-8Z" /><path d="M3 9h18M8 5h.01M12 4h.01M16 5h.01" /></>,
    calendar: <><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M16 3v4M8 3v4M3 10h18" /></>,
    history: <><path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5M12 7v5l3 2" /></>,
    users: <><circle cx="9" cy="8" r="3" /><path d="M3 20v-1a6 6 0 0 1 12 0v1M16 5.5a3 3 0 0 1 0 5.8M18 14a5 5 0 0 1 3 5v1" /></>,
    alert: <><path d="m12 3 10 18H2L12 3Z" /><path d="M12 9v5M12 17h.01" /></>,
    logout: <><path d="M10 17l5-5-5-5M15 12H3" /><path d="M12 3h7a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-7" /></>,
    plus: <><path d="M12 5v14M5 12h14" /></>,
    left: <><path d="m15 18-6-6 6-6" /></>,
    right: <><path d="m9 18 6-6-6-6" /></>,
    check: <><path d="m5 12 4 4L19 6" /></>,
    clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
  }
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{shapes[name]}</svg>
}

function readCookie(name: string) {
  return document.cookie
    .split('; ')
    .find((cookie) => cookie.startsWith(`${name}=`))
    ?.split('=')
    .slice(1)
    .join('=')
}

async function api<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json')
  }
  const csrf = readCookie('csrftoken')
  if (csrf) headers.set('X-CSRFToken', decodeURIComponent(csrf))
  const response = await fetch(`${API}${path}`, {
    ...options,
    headers,
    credentials: 'include',
  })
  if (response.status === 204) return undefined as T
  const contentType = response.headers.get('content-type') ?? ''
  const payload = contentType.includes('application/json')
    ? await response.json()
    : await response.text()
  if (!response.ok) {
    const detail = typeof payload === 'string'
      ? payload
      : payload.detail ?? Object.values(payload).flat().join(' ')
    throw new Error(String(detail || `Error ${response.status}`))
  }
  return payload as T
}

function list<T>(payload: T[] | { results: T[] }) {
  return Array.isArray(payload) ? payload : payload.results
}

function dateLabel(value: string) {
  return new Intl.DateTimeFormat('es-PE', {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: 'America/Lima',
  }).format(new Date(value))
}

function dateTimeLocal(value: string | null) {
  if (!value) return ''
  const parts = new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'America/Lima',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(new Date(value))
  const values = Object.fromEntries(parts.map((part) => [part.type, part.value]))
  return `${values.year}-${values.month}-${values.day}T${values.hour}:${values.minute}`
}

function App() {
  const [user, setUser] = useState<User | null>(null)
  const [page, setPage] = useState('hoy')
  const [dashboard, setDashboard] = useState<Dashboard | null>(null)
  const [canines, setCanines] = useState<Canine[]>([])
  const [plans, setPlans] = useState<Plan[]>([])
  const [stays, setStays] = useState<Stay[]>([])
  const [history, setHistory] = useState<Activity[]>([])
  const [anomalies, setAnomalies] = useState<Anomaly[]>([])
  const [models, setModels] = useState<ModelVersion[]>([])
  const [modelConfiguration, setModelConfiguration] = useState<ModelConfiguration | null>(null)
  const [syntheticDemo, setSyntheticDemo] = useState<SyntheticDemo | null>(null)
  const [users, setUsers] = useState<User[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [selectedDate, setSelectedDate] = useState(localDateString())
  const [historyRange, setHistoryRange] = useState({
    desde: localDateString(),
    hasta: localDateString(),
  })
  const [historyFilters, setHistoryFilters] = useState({ canino: '', estado: '', responsable: '' })
  const [responsibles, setResponsibles] = useState<Array<{ id: number; username: string }>>([])
  const [activeCanine, setActiveCanine] = useState<number | null>(null)

  const admin = user?.role === 'Administrador'
  const canCreatePlansAndStays = admin || user?.role === 'Personal'

  const loadSession = useCallback(async () => {
    try {
      await api('/csrf/')
      const current = await api<SessionState>('/auth/me/')
      setUser(current.authenticated ? current.user : null)
    } catch {
      setUser(null)
    } finally {
      setLoading(false)
    }
  }, [])

  const loadDashboard = useCallback(async () => {
    const result = await api<Dashboard>('/actividades/hoy/')
    setDashboard(result)
  }, [])

  const loadCanines = useCallback(async () => {
    setCanines(list(await api<Canine[] | { results: Canine[] }>('/caninos/')))
  }, [])

  const loadPlans = useCallback(async () => {
    setPlans(list(await api<Plan[] | { results: Plan[] }>('/planes/')))
  }, [])

  const loadStays = useCallback(async () => {
    setStays(list(await api<Stay[] | { results: Stay[] }>('/estancias/')))
  }, [])

  const loadPageData = useCallback(async () => {
    if (!user) return
    try {
      if (page === 'hoy') await loadDashboard()
      if (page === 'caninos') await loadCanines()
      if (page === 'agenda') await loadCanines()
      if (page === 'planes') {
        await Promise.all([loadPlans(), loadCanines(), loadStays()])
      }
      if (page === 'historial') {
        const query = new URLSearchParams({ fecha: selectedDate })
        query.set('incluir_inactivos', 'true')
        Object.entries(historyFilters).forEach(([key, value]) => {
          if (value) query.set(key, value)
        })
        const [activities, dogList, staff] = await Promise.all([
          api<Activity[] | { results: Activity[] }>(`/actividades/?${query}`),
          api<Canine[] | { results: Canine[] }>('/caninos/?incluir_inactivos=true'),
          api<Array<{ id: number; username: string }>>('/responsables/'),
        ])
        setHistory(list(activities))
        setCanines(list(dogList))
        setResponsibles(staff)
      }
      if (page === 'usuarios' && admin) {
        setUsers(list(await api<User[] | { results: User[] }>('/usuarios/')))
      }
      if (page === 'anomalias' && admin) {
        const [alerts, versions, configuration, demo] = await Promise.all([
          api<Anomaly[] | { results: Anomaly[] }>('/anomalias/?pendientes=true'),
          api<ModelVersion[] | { results: ModelVersion[] }>('/modelos/'),
          api<ModelConfiguration>('/modelos/configuracion/'),
          api<SyntheticDemo>('/anomalias/demo/'),
        ])
        await loadDashboard()
        setAnomalies(list(alerts))
        setModels(list(versions))
        setModelConfiguration(configuration)
        setSyntheticDemo(demo)
      }
      setError('')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo cargar la información.')
    }
  }, [
    admin, historyFilters, loadCanines, loadDashboard, loadPlans, loadStays, page, selectedDate, user,
  ])

  useEffect(() => {
    const timer = window.setTimeout(() => { void loadSession() }, 0)
    return () => window.clearTimeout(timer)
  }, [loadSession])

  useEffect(() => {
    const timer = window.setTimeout(() => { void loadPageData() }, 0)
    return () => window.clearTimeout(timer)
  }, [loadPageData])

  const navigate = (next: string) => {
    setError('')
    setNotice('')
    setPage(next)
  }

  const submitLogin = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setError('')
    try {
      await api('/auth/login/', {
        method: 'POST',
        body: JSON.stringify({
          username: form.get('username'),
          password: form.get('password'),
        }),
      })
      const current = await api<SessionState>('/auth/me/')
      setUser(current.user)
      setPage('hoy')
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo iniciar sesión.')
    }
  }

  const signOut = async () => {
    try {
      await api('/auth/logout/', { method: 'POST' })
      setUser(null)
      setDashboard(null)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo cerrar sesión.')
    }
  }

  const perform = async (action: () => Promise<void>, message: string): Promise<boolean> => {
    setError('')
    setNotice('')
    try {
      await action()
      setNotice(message)
      await loadPageData()
      return true
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo completar la operación.')
      return false
    }
  }

  const downloadReport = async () => {
    setError('')
    try {
      const query = new URLSearchParams(historyRange)
      const response = await fetch(`${API}/reportes/alimentacion.xlsx?${query}`, {
        credentials: 'include',
        headers: { 'X-CSRFToken': decodeURIComponent(readCookie('csrftoken') ?? '') },
      })
      if (!response.ok) throw new Error('No se pudo descargar el reporte.')
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = 'cantra-reporte.xlsx'
      link.click()
      URL.revokeObjectURL(url)
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'No se pudo descargar el reporte.')
    }
  }

  if (loading) return <div className="loading-screen">Cargando Cantra…</div>
  if (!user) {
    return (
      <main className="login-page">
        <form className="login-card" onSubmit={submitLogin}>
          <div className="brand-mark"><Icon name="paw" size={23} /></div>
          <p className="eyebrow">CANTRA · CONTROL DE ALIMENTACIÓN</p>
          <h1>Bienvenido</h1>
          <p className="muted">Ingresa con tu cuenta del establecimiento.</p>
          {error && <div className="alert error">{error}</div>}
          <label>Usuario<input name="username" autoComplete="username" required /></label>
          <label>Contraseña<input name="password" type="password" autoComplete="current-password" required /></label>
          <button className="button primary wide" type="submit">Iniciar sesión</button>
        </form>
      </main>
    )
  }

  const nav = [
    { id: 'hoy', label: 'Hoy', icon: 'home' as IconName },
    { id: 'caninos', label: 'Caninos', icon: 'paw' as IconName },
    { id: 'planes', label: 'Planes', icon: 'bowl' as IconName },
    { id: 'agenda', label: 'Agenda', icon: 'calendar' as IconName },
    { id: 'historial', label: 'Historial', icon: 'history' as IconName },
    ...(admin
      ? [
          { id: 'usuarios', label: 'Usuarios', icon: 'users' as IconName },
          { id: 'anomalias', label: 'Anomalías', icon: 'alert' as IconName },
        ]
      : []),
  ]

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><Icon name="paw" size={23} /></div><span>cantra</span></div>
        <div className="workspace-label">ESTABLECIMIENTO</div>
        <nav>
          {nav.map((item) => (
            <button
              className={`nav-item ${page === item.id ? 'selected' : ''}`}
              key={item.id}
              onClick={() => navigate(item.id)}
            >
              <span className="nav-icon"><Icon name={item.icon} size={17} /></span>{item.label}
              {item.id === 'anomalias' && anomalies.length > 0 && (
                <span className="nav-count">{anomalies.length}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="user-badge">
            <div className="avatar">{(user.first_name || user.username).slice(0, 1).toUpperCase()}</div>
            <div><strong>{user.first_name || user.username}</strong><small>{user.role}</small></div>
          </div>
          <button className="logout-button" onClick={signOut}>Cerrar sesión <Icon name="logout" size={16} /></button>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="mobile-brand"><div className="brand-mark"><Icon name="paw" size={18} /></div>cantra</div>
          <div className="breadcrumb">Alimentación <span>/</span> <b>{nav.find((item) => item.id === page)?.label}</b></div>
          <div className="today-label">{dashboard ? new Intl.DateTimeFormat('es-PE', {
            dateStyle: 'full',
            timeZone: 'America/Lima',
          }).format(new Date(`${dashboard.fecha}T12:00:00`)) : '—'}</div>
        </header>

        <div className="page-content">
          {error && <div className="alert error">{error}<button onClick={() => setError('')}>×</button></div>}
          {notice && <div className="alert success">{notice}<button onClick={() => setNotice('')}>×</button></div>}
          {page === 'hoy' && dashboard && (
            <TodayPage
              dashboard={dashboard}
              admin={admin}
              onOpenCalendar={() => navigate('agenda')}
              onExecute={(activity, values) => perform(
                () => api(`/actividades/${activity.id}/ejecutar/`, {
                  method: 'POST',
                  body: JSON.stringify(values),
                }).then(() => undefined),
                'Alimentación registrada.',
              )}
            />
          )}
          {page === 'agenda' && (
            <CalendarPage
              canines={canines}
              onExecute={(activity, values) => perform(
                () => api(`/actividades/${activity.id}/ejecutar/`, {
                  method: 'POST',
                  body: JSON.stringify(values),
                }).then(() => undefined),
                'Alimentación registrada.',
              )}
            />
          )}
          {page === 'caninos' && (
            <CaninesPage
              canines={canines}
              error={error}
              admin={admin}
              activeCanine={activeCanine}
              setActiveCanine={setActiveCanine}
              onSave={(payload, id) => perform(
                async () => {
                  const saved = await api<Canine>(id ? `/caninos/${id}/` : '/caninos/', {
                    method: id ? 'PATCH' : 'POST',
                    body: JSON.stringify(payload),
                  })
                  if (!id) setActiveCanine(saved.id)
                },
                id ? 'Ficha actualizada.' : 'Canino y restricciones registrados.',
              )}
              onDeactivate={(id) => perform(
                () => api(`/caninos/${id}/baja/`, { method: 'POST' }).then(() => undefined),
                'Canino dado de baja; su historial se conserva.',
              )}
              onAddRestriction={(id, tipo, descripcion) => perform(
                () => api('/restricciones/', {
                  method: 'POST',
                  body: JSON.stringify({ canino: id, tipo, descripcion }),
                }).then(() => undefined),
                'Restricción registrada.',
              )}
              onDeactivateRestriction={(id) => perform(
                () => api(`/restricciones/${id}/desactivar/`, { method: 'POST' }).then(() => undefined),
                'Restricción desactivada; el historial se conserva.',
              )}
            />
          )}
          {page === 'planes' && (
            <PlansPage plans={plans} stays={stays} canines={canines} admin={admin} canCreatePlansAndStays={canCreatePlansAndStays} error={error} onSave={(payload, planId) => perform(
              () => api(
                planId ? `/planes/${planId}/` : '/planes/con-estancia/',
                {
                  method: planId ? 'PUT' : 'POST',
                  body: JSON.stringify(payload),
                },
              ).then(() => undefined),
              planId ? 'Nueva versión guardada. Las actividades anteriores permanecen intactas.' : 'Plan y estancia programados.',
            )} onCreateStay={(payload) => perform(
              () => api('/estancias/', { method: 'POST', body: JSON.stringify(payload) }).then(() => undefined),
              'Estancia y horarios guardados.',
            )} onReviseStay={(stayId, payload) => perform(
              () => api(`/estancias/${stayId}/`, { method: 'PUT', body: JSON.stringify(payload) }).then(() => undefined),
              'Nueva versión de horarios guardada. Las actividades realizadas se conservaron.',
            )} onDeactivate={(id) => perform(
              () => api(`/planes/${id}/`, { method: 'DELETE' }).then(() => undefined),
              'Plan desactivado sin borrar sus versiones.',
            )} />)}
          {page === 'historial' && (
            <HistoryPage
              history={history}
              error={error}
              selectedDate={selectedDate}
              setSelectedDate={setSelectedDate}
              filters={historyFilters}
              setFilters={setHistoryFilters}
              canines={canines}
              responsibles={responsibles}
              range={historyRange}
              setRange={setHistoryRange}
              admin={admin}
              onCorrect={(activity, changes) => perform(
                () => api(`/actividades/${activity.id}/corregir/`, {
                  method: 'PATCH',
                  body: JSON.stringify(changes),
                }).then(() => undefined),
                'Corrección guardada y auditada.',
              )}
              onDownload={downloadReport}
            />
          )}
          {page === 'usuarios' && admin && (
            <UsersPage users={users} onCreate={(payload) => perform(
              () => api('/usuarios/', { method: 'POST', body: JSON.stringify(payload) }).then(() => undefined),
              'Cuenta creada y rol asignado.',
            )} onActiveChange={(id, is_active) => perform(
              () => api(`/usuarios/${id}/`, {
                method: 'PATCH',
                body: JSON.stringify({ is_active }),
              }).then(() => undefined),
              is_active ? 'Cuenta activada.' : 'Cuenta desactivada.',
            )} currentUserId={user.id} />
          )}
          {page === 'anomalias' && admin && (
            <AnomaliesPage
              anomalies={anomalies}
              models={models}
              configuration={modelConfiguration}
              syntheticDemo={syntheticDemo}
              operationalAlerts={dashboard?.actividades.filter((activity) => activity.alerta_operativa_retraso) ?? []}
              onReview={(id, decision, comentario) => perform(
                () => api(`/anomalias/${id}/revision/`, {
                  method: 'POST',
                  body: JSON.stringify({ decision, comentario }),
                }).then(() => undefined),
                'Revisión guardada.',
              )}
              onTrain={(version, experimental) => perform(
                () => api('/modelos/', {
                  method: 'POST',
                  body: JSON.stringify({ version, experimental }),
                }).then(() => undefined),
                'Modelo candidato creado; todavía no está activo.',
              )}
              onActivate={(modelId) => perform(
                () => api(`/modelos/${modelId}/activar/`, { method: 'POST' }).then(() => undefined),
                'Modelo validado y activado.',
              )}
              onEvaluate={(modelId, snapshotIds) => api<EvaluationResult>(`/modelos/${modelId}/evaluaciones/`, {
                  method: 'POST',
                  body: JSON.stringify({ snapshot_ids: snapshotIds }),
                })}
            />
          )}
        </div>
      </main>
    </div>
  )
}

function PageTitle({ eyebrow, title, description, action }: {
  eyebrow: string
  title: string
  description: string
  action?: ReactNode
}) {
  return (
    <div className="page-heading">
      <div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p className="muted">{description}</p></div>
      {action}
    </div>
  )
}

function TodayPage({ dashboard, admin, onOpenCalendar, onExecute }: {
  dashboard: Dashboard
  admin: boolean
  onOpenCalendar: () => void
  onExecute: (activity: Activity, values: ExecutionInput) => Promise<boolean>
}) {
  const [open, setOpen] = useState<number | null>(null)
  const activities = dashboard.actividades
  const upcoming = activities
    .filter((activity) => activity.estado === 'pendiente')
    .sort((a, b) => a.programada_para.localeCompare(b.programada_para))
    .slice(0, 4)
  const completed = dashboard.conteos.realizada + dashboard.conteos.retrasada
  const completionRate = dashboard.conteos.programadas ? Math.round((completed / dashboard.conteos.programadas) * 100) : 0
  return (
    <>
      <section className="dashboard-hero">
        <div><p className="eyebrow">CANTRA · CUIDADO CON TRAZABILIDAD</p><h1>Un día bien cuidado empieza aquí.</h1><p>Supervisa las comidas programadas y registra cada atención en un solo lugar.</p></div>
        <div className="hero-date"><span>HOY EN EL ESTABLECIMIENTO</span><strong>{new Intl.DateTimeFormat('es-PE', { dateStyle: 'full', timeZone: 'America/Lima' }).format(new Date(`${dashboard.fecha}T12:00:00-05:00`))}</strong><button className="button secondary" onClick={onOpenCalendar}><Icon name="calendar" size={15} /> Abrir agenda</button></div>
        <div className="hero-decoration"><Icon name="paw" size={116} /></div>
      </section>
      <section className="metric-grid">
        <Metric label="Caninos registrados" count={dashboard.caninos_total} tone="sage" icon="paw" unit="perros" />
        <Metric label="Programadas hoy" count={dashboard.conteos.programadas} tone="cream" icon="calendar" unit="comidas" />
        <Metric label="Pendientes" count={dashboard.conteos.pendiente} tone="amber" icon="clock" unit="comidas" />
        <Metric label="Realizadas" count={dashboard.conteos.realizada} tone="green" icon="check" unit="comidas" />
        <Metric label="Con retraso" count={dashboard.conteos.retrasada} tone="rose" icon="alert" unit="comidas" />
        <Metric label="Alertas operativas" count={dashboard.alertas_operativas} tone="amber" icon="clock" unit="comidas" />
        {admin && dashboard.anomalias_pendientes !== null && <Metric label="Alertas IA por revisar" count={dashboard.anomalias_pendientes} tone="violet" icon="alert" unit="alertas" />}
      </section>
      <div className="dashboard-columns">
        <section className="content-card next-meals">
          <div className="section-heading"><div><h2>Próximas comidas</h2><p>Lo que el equipo debe atender a continuación.</p></div><button className="table-action" onClick={onOpenCalendar}>Ver agenda <Icon name="right" size={14} /></button></div>
          {upcoming.length ? <div className="upcoming-list">{upcoming.map((activity) => <div className="upcoming-row" key={activity.id}><span className="upcoming-time">{new Intl.DateTimeFormat('es-PE', { timeStyle: 'short', timeZone: 'America/Lima' }).format(new Date(activity.programada_para))}</span><Icon name="paw" size={17} /><strong>{activity.canino_nombre}</strong><span className="status pendiente">Pendiente</span></div>)}</div> : <div className="soft-note"><Icon name="check" size={16} /> No hay comidas pendientes para hoy.</div>}
        </section>
        <section className="content-card daily-progress">
          <div className="section-heading"><div><h2>Ritmo del día</h2><p>Avance de las comidas programadas.</p></div><span className="progress-value">{completionRate}%</span></div>
          <div className="progress-track"><span style={{ width: `${completionRate}%` }} /></div>
          <div className="progress-caption"><span>{completed} realizadas</span><span>{dashboard.conteos.programadas} programadas</span></div>
          <div className="progress-breakdown"><span><i className="dot pending-dot" />Pendientes <b>{dashboard.conteos.pendiente}</b></span><span><i className="dot done-dot" />A tiempo <b>{dashboard.conteos.realizada}</b></span><span><i className="dot late-dot" />Con retraso <b>{dashboard.conteos.retrasada}</b></span></div>
          {dashboard.alertas_operativas > 0 && <div className="dashboard-alert operational-alert"><Icon name="clock" size={16} /><span><strong>{dashboard.alertas_operativas} alertas operativas</strong><small>Comidas con retraso igual o superior a {dashboard.limite_retraso_operativo_minutos} minutos.</small></span></div>}
          {admin && dashboard.anomalias_pendientes !== null && dashboard.anomalias_pendientes > 0 && <div className="dashboard-alert"><Icon name="alert" size={16} /><span><strong>{dashboard.anomalias_pendientes} posibles anomalías de IA</strong><small>Requieren revisión del administrador.</small></span></div>}
        </section>
      </div>
      <div className="section-heading agenda-heading"><div><h2>Detalle de hoy</h2><p>{activities.length} comidas en la agenda</p></div><span className="date-chip">{dashboard.fecha}</span></div>
      {activities.length === 0 ? <EmptyState title="No hay comidas programadas" text="Al crear una estancia, podrás definir las comidas de cada día." /> : (
        <div className="activity-list">
          {activities.map((activity) => (
            <article className={`activity-card ${activity.categoria_panel}`} key={activity.id}>
              <div className="activity-time">{new Intl.DateTimeFormat('es-PE', {
                timeStyle: 'short',
                timeZone: 'America/Lima',
              }).format(new Date(activity.programada_para))}</div>
              <div className="activity-main">
                <div className="activity-title-row"><h3>{activity.canino_nombre}</h3><span className={`status ${activity.categoria_panel}`}>{activity.categoria_panel === 'realizada' ? 'Realizada' : activity.categoria_panel === 'retrasada' ? 'Retrasada' : 'Pendiente'}</span>{activity.alerta_operativa_retraso && <span className="status operational">Retraso operativo · {Math.floor(activity.minutos_retraso_operativo)} min</span>}</div>
                <p>{activity.responsable_nombre ? `Responsable: ${activity.responsable_nombre}` : 'Aún sin responsable'}</p>
                {activity.motivo_retraso && <small className="delay-note">Motivo: {activity.motivo_retraso}</small>}
              </div>
              {activity.estado === 'pendiente' && (
                <div className="activity-action">
                  {open === activity.id ? (
                    <form className="quick-form" onSubmit={async (event) => {
                      event.preventDefault()
                      const reason = event.currentTarget.elements.namedItem('motivo_retraso')
                      if (
                        Date.now() > Date.parse(activity.programada_para)
                        && reason instanceof HTMLInputElement
                        && !reason.value.trim()
                      ) {
                        reason.setCustomValidity('Indica el motivo de la ejecución tardía.')
                        reason.reportValidity()
                        return
                      }
                      const data = new FormData(event.currentTarget)
                      if (await onExecute(activity, {
                        observaciones: String(data.get('observaciones') ?? ''),
                        motivo_retraso: String(data.get('motivo_retraso') ?? ''),
                      })) setOpen(null)
                    }}>
                      <input name="observaciones" placeholder="Observaciones (opcional)" />
                      <input
                        name="motivo_retraso"
                        placeholder="Motivo del retraso (obligatorio si es tardía)"
                        onChange={(event) => event.currentTarget.setCustomValidity('')}
                      />
                      <button className="button primary" type="submit">Registrar</button>
                    </form>
                  ) : <button className="button primary" onClick={() => setOpen(activity.id)}>Registrar alimentación</button>}
                </div>
              )}
            </article>
          ))}
        </div>
      )}
    </>
  )
}

function addDays(date: string, offset: number) {
  const value = new Date(`${date}T12:00:00Z`)
  value.setUTCDate(value.getUTCDate() + offset)
  return value.toISOString().slice(0, 10)
}

function weekRange(date: string) {
  const day = new Date(`${date}T12:00:00Z`).getUTCDay()
  const monday = addDays(date, -((day + 6) % 7))
  return { start: monday, end: addDays(monday, 6) }
}

function limaDate(value: string) {
  return new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'America/Lima',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date(value))
}

function CalendarPage({ canines, onExecute }: {
  canines: Canine[]
  onExecute: (activity: Activity, values: ExecutionInput) => Promise<boolean>
}) {
  const [date, setDate] = useState(localDateString())
  const [mode, setMode] = useState<'day' | 'week'>('week')
  const [canineId, setCanineId] = useState('')
  const [activities, setActivities] = useState<Activity[]>([])
  const [loadedKey, setLoadedKey] = useState('')
  const [loadError, setLoadError] = useState<{ key: string; message: string } | null>(null)
  const [reload, setReload] = useState(0)
  const [open, setOpen] = useState<number | null>(null)
  const range = mode === 'day' ? { start: date, end: date } : weekRange(date)
  const days = datesInRange(range.start, range.end)
  const requestKey = `${mode}:${date}:${canineId}:${reload}`
  const loading = loadedKey !== requestKey
  const error = loadError?.key === requestKey ? loadError.message : ''

  useEffect(() => {
    let active = true
    const query = new URLSearchParams(mode === 'day'
      ? { fecha: date }
      : { desde: range.start, hasta: range.end })
    if (canineId) query.set('canino', canineId)
    api<Activity[] | { results: Activity[] }>(`/actividades/?${query}`)
      .then((result) => {
        if (active) {
          setActivities(list(result).filter((activity) => activity.estado !== 'cancelada'))
          setLoadError(null)
        }
      })
      .catch((reason: unknown) => {
        if (active) setLoadError({
          key: requestKey,
          message: reason instanceof Error ? reason.message : 'No se pudo cargar la agenda.',
        })
      })
      .finally(() => {
        if (active) setLoadedKey(requestKey)
      })
    return () => { active = false }
  }, [canineId, date, mode, range.end, range.start, reload, requestKey])

  const changeDate = (direction: number) => setDate(addDays(date, direction * (mode === 'week' ? 7 : 1)))
  const title = mode === 'day'
    ? new Intl.DateTimeFormat('es-PE', { dateStyle: 'full', timeZone: 'America/Lima' }).format(new Date(`${date}T12:00:00-05:00`))
    : `${formatStayRange(range.start, range.end)}`

  return <>
    <PageTitle eyebrow="AGENDA INTERACTIVA" title="Calendario de comidas" description="Consulta por día o semana, filtra por canino y registra cada comida desde su actividad." />
    <div className="calendar-toolbar">
      <div className="calendar-navigation"><button className="icon-button" aria-label="Período anterior" onClick={() => changeDate(-1)}><Icon name="left" /></button><button className="button secondary today-button" onClick={() => setDate(localDateString())}>Hoy</button><button className="icon-button" aria-label="Período siguiente" onClick={() => changeDate(1)}><Icon name="right" /></button><input className="calendar-date-picker" type="date" aria-label="Elegir fecha" value={date} onChange={(event) => setDate(event.target.value)} /><strong>{title}</strong></div>
      <div className="calendar-filters"><label>Canino<select value={canineId} onChange={(event) => setCanineId(event.target.value)}><option value="">Todos los caninos</option>{canines.map((dog) => <option value={dog.id} key={dog.id}>{dog.nombre}</option>)}</select></label><div className="view-switch" aria-label="Vista de calendario"><button className={mode === 'day' ? 'selected' : ''} onClick={() => setMode('day')}>Día</button><button className={mode === 'week' ? 'selected' : ''} onClick={() => setMode('week')}>Semana</button></div></div>
    </div>
    {error && <div className="alert error">{error}</div>}
    {loading ? <div className="calendar-loading">Cargando actividades…</div> : <div className={`calendar-grid ${mode}`}>
      {days.map((day) => {
        const dayActivities = activities.filter((activity) => limaDate(activity.programada_para) === day).sort((a, b) => a.programada_para.localeCompare(b.programada_para))
        return <section className={`calendar-day-column ${day === localDateString() ? 'today' : ''}`} key={day}>
          <button className="calendar-day-title" onClick={() => { setDate(day); setMode('day') }}><span>{weekdayFor(day)}</span><strong>{new Intl.DateTimeFormat('es-PE', { day: 'numeric', month: 'short', timeZone: 'America/Lima' }).format(new Date(`${day}T12:00:00-05:00`))}</strong><small>{dayActivities.length} {dayActivities.length === 1 ? 'comida' : 'comidas'}</small></button>
          <div className="calendar-day-events">{dayActivities.length ? dayActivities.map((activity) => <article className={`calendar-event ${activity.categoria_panel}`} key={activity.id}>
            <div className="calendar-event-time">{new Intl.DateTimeFormat('es-PE', { timeStyle: 'short', timeZone: 'America/Lima' }).format(new Date(activity.programada_para))}</div>
            <div className="activity-title-row"><Icon name="paw" size={15} /><strong>{activity.canino_nombre}</strong></div>
            <div className="calendar-statuses"><span className={`status ${activity.categoria_panel}`}>{activity.categoria_panel === 'realizada' ? 'Realizada' : activity.categoria_panel === 'retrasada' ? 'Con retraso' : 'Pendiente'}</span>{activity.alerta_operativa_retraso && <span className="status operational">Alerta operativa</span>}</div>
            <details className="calendar-event-details"><summary>Detalles</summary><p>{activity.responsable_nombre ? `Responsable: ${activity.responsable_nombre}` : 'Sin responsable registrado'}</p>{activity.alerta_operativa_retraso && <p>Retraso: {Math.floor(activity.minutos_retraso_operativo)} min (límite operativo: {activity.limite_retraso_operativo_minutos} min).</p>}{activity.observaciones && <p>Observaciones: {activity.observaciones}</p>}{activity.motivo_retraso && <p>Motivo del retraso: {activity.motivo_retraso}</p>}</details>
            {activity.estado === 'pendiente' && <div className="calendar-register">
              {open === activity.id ? <form onSubmit={async (event) => {
                event.preventDefault()
                const data = new FormData(event.currentTarget)
                const reason = String(data.get('motivo_retraso') ?? '')
                if (Date.now() > Date.parse(activity.programada_para) && !reason.trim()) {
                  const input = event.currentTarget.elements.namedItem('motivo_retraso')
                  if (input instanceof HTMLInputElement) {
                    input.setCustomValidity('Indica el motivo de la ejecución tardía.')
                    input.reportValidity()
                  }
                  return
                }
                if (await onExecute(activity, {
                  observaciones: String(data.get('observaciones') ?? ''),
                  motivo_retraso: reason,
                })) {
                  setOpen(null)
                  setReload((value) => value + 1)
                }
              }}><input name="observaciones" placeholder="Observaciones opcionales" /><input name="motivo_retraso" placeholder="Motivo si se registra tarde" onChange={(event) => event.currentTarget.setCustomValidity('')} /><button className="button primary" type="submit">Guardar registro</button></form> : <button className="button primary" onClick={() => setOpen(activity.id)}>Registrar comida</button>}
            </div>}
          </article>) : <div className="calendar-empty">{mode === 'day' ? 'Sin comidas programadas' : 'Día libre'}</div>}</div>
        </section>
      })}
    </div>}
    {!loading && activities.length === 0 && <p className="calendar-period-note">No hay actividades registradas para este período. Las fechas seleccionadas se consultan en la zona horaria de Lima.</p>}
  </>
}

function Metric({ label, count, tone, icon, unit }: { label: string; count: number; tone: string; icon: IconName; unit: string }) {
  return <div className={`metric-card ${tone}`}><div className="metric-top"><span>{label}</span><span className="metric-icon"><Icon name={icon} size={17} /></span></div><strong>{count}</strong><small>{unit}</small></div>
}

function CaninesPage({ canines, admin, error, activeCanine, setActiveCanine, onSave, onDeactivate, onAddRestriction, onDeactivateRestriction }: {
  canines: Canine[]
  admin: boolean
  error: string
  activeCanine: number | null
  setActiveCanine: (id: number | null) => void
  onSave: (payload: object, id?: number) => Promise<boolean>
  onDeactivate: (id: number) => void
  onAddRestriction: (id: number, tipo: string, description: string) => Promise<boolean>
  onDeactivateRestriction: (id: number) => void
}) {
  const [editing, setEditing] = useState<Canine | null>(null)
  const [formOpen, setFormOpen] = useState(false)
  const [restriction, setRestriction] = useState({ tipo: 'alergia', descripcion: '' })
  return (
    <>
      <PageTitle eyebrow="FICHA Y RESTRICCIONES" title="Caninos" description="Información general y restricciones permanentes de alimentación." action={<button className="button primary" onClick={() => { setEditing(null); setFormOpen(true) }}><Icon name="plus" size={16} /> Registrar canino</button>} />
      {formOpen && <CanineForm canine={editing} error={error} onClose={() => setFormOpen(false)} onSave={async (payload) => {
        const saved = await onSave(payload, editing?.id)
        if (saved) setFormOpen(false)
        return saved
      }} />}
      <div className="card-grid">
        {canines.map((canine) => (
          <article className="content-card canine-card" key={canine.id}>
            <div className="canine-header"><div className="dog-avatar"><Icon name="paw" size={21} /></div><div><h3>{canine.nombre}</h3><p>{canine.codigo_identificacion || 'Sin código de identificación'}</p></div><span className={`active-dot ${canine.activo ? 'on' : ''}`} title={canine.activo ? 'Activo' : 'Inactivo'} /></div>
            <div className="canine-facts"><span>Peso</span><strong>{canine.peso_kg ? `${canine.peso_kg} kg` : 'No registrado'}</strong></div>
            <div className="restriction-list"><div className="subheading">Alergias y restricciones</div>
              {canine.restricciones.filter((item) => item.activa).length === 0 && <p className="muted small">Sin restricciones activas</p>}
              {canine.restricciones.filter((item) => item.activa).map((item) => <div className="restriction-pill" key={item.id}><span>{item.tipo === 'alergia' ? 'Alergia' : 'Restricción'}</span><strong>{item.descripcion}</strong>{admin && <button aria-label="Desactivar restricción" onClick={() => onDeactivateRestriction(item.id)}>×</button>}</div>)}
            </div>
            <div className="card-actions">
              <button className="button secondary" onClick={() => { setEditing(canine); setFormOpen(true) }}>Editar ficha</button>
              {admin && canine.activo && <button className="button text-danger" onClick={() => {
                if (window.confirm(`¿Dar de baja a ${canine.nombre}? Su historial se conservará.`)) {
                  onDeactivate(canine.id)
                }
              }}>Dar de baja</button>}
              <button className="button text-button" onClick={() => setActiveCanine(activeCanine === canine.id ? null : canine.id)}>{activeCanine === canine.id ? 'Cerrar restricción' : '＋ Restricción'}</button>
            </div>
            {activeCanine === canine.id && (
              <form className="restriction-form" onSubmit={async (event) => {
                event.preventDefault()
                if (!restriction.descripcion.trim()) return
                if (await onAddRestriction(canine.id, restriction.tipo, restriction.descripcion)) {
                  setRestriction({ ...restriction, descripcion: '' })
                  setActiveCanine(null)
                }
              }}>
                <select value={restriction.tipo} onChange={(event) => setRestriction({ ...restriction, tipo: event.target.value })}><option value="alergia">Alergia</option><option value="restriccion_permanente">Restricción permanente</option></select>
                <input value={restriction.descripcion} onChange={(event) => setRestriction({ ...restriction, descripcion: event.target.value })} placeholder="Descripción" required />
                <button className="button primary" type="submit">Guardar</button>
              </form>
            )}
          </article>
        ))}
      </div>
      {canines.length === 0 && <EmptyState title="Aún no hay caninos" text="Registra el primer canino para empezar." />}
    </>
  )
}

function CanineForm({ canine, error, onClose, onSave }: {
  canine: Canine | null
  error: string
  onClose: () => void
  onSave: (payload: object) => Promise<boolean>
}) {
  const [step, setStep] = useState(0)
  const [profile, setProfile] = useState({
    nombre: canine?.nombre ?? '',
    codigo_identificacion: canine?.codigo_identificacion ?? '',
    peso_kg: canine?.peso_kg ?? '',
  })
  const [restrictions, setRestrictions] = useState<Array<{ tipo: string; descripcion: string }>>([])
  const [newRestriction, setNewRestriction] = useState({ tipo: 'alergia', descripcion: '' })
  const [saving, setSaving] = useState(false)
  const formRef = useRef<HTMLFormElement>(null)

  const addRestriction = () => {
    if (!newRestriction.descripcion.trim()) return
    setRestrictions([...restrictions, { ...newRestriction, descripcion: newRestriction.descripcion.trim() }])
    setNewRestriction({ ...newRestriction, descripcion: '' })
  }

  return (
    <div className="modal-backdrop"><form ref={formRef} className="modal-card wide-modal wizard-card" onSubmit={async (event) => {
      event.preventDefault()
      if (step !== 2 || saving) return
      setSaving(true)
      try {
        await onSave({
          ...profile,
          codigo_identificacion: profile.codigo_identificacion || null,
          peso_kg: profile.peso_kg || null,
          ...(!canine ? { restricciones_nuevas: restrictions } : {}),
        })
      } finally {
        setSaving(false)
      }
    }}>
      <div className="modal-heading"><div><p className="eyebrow">FICHA CANINA</p><h2>{canine ? 'Editar canino' : 'Registrar canino'}</h2><p className="muted">{canine ? 'Actualiza los datos disponibles de su ficha.' : 'Unos pocos pasos para dejar la ficha lista.'}</p></div><button type="button" className="close-button" onClick={onClose} aria-label="Cerrar">×</button></div>
      {!canine && <div className="wizard-progress" aria-label={`Paso ${step + 1} de 3`}>
        {['Información', 'Cuidados', 'Confirmación'].map((label, index) => <button type="button" key={label} className={index === step ? 'current' : index < step ? 'complete' : ''} onClick={() => index < step && setStep(index)}><span>{index < step ? <Icon name="check" size={14} /> : index + 1}</span>{label}</button>)}
      </div>}
      {error && <div className="alert error" role="alert">{error}</div>}
      {(canine || step === 0) && <section className="wizard-section">
        <div><h3>Información del canino</h3><p className="muted">Solo mostramos los datos que la ficha actual permite registrar.</p></div>
        <label>Nombre<input value={profile.nombre} onChange={(event) => setProfile({ ...profile, nombre: event.target.value })} required maxLength={120} autoFocus /></label>
        <label>Código de identificación <span className="optional">opcional</span><input value={profile.codigo_identificacion} onChange={(event) => setProfile({ ...profile, codigo_identificacion: event.target.value })} maxLength={50} placeholder="Ej. CAN-024" /></label>
        <label>Peso en kg <span className="optional">opcional</span><input value={profile.peso_kg} onChange={(event) => setProfile({ ...profile, peso_kg: event.target.value })} type="number" step="0.001" min="0.001" placeholder="Ej. 12.5" /></label>
      </section>}
      {!canine && step === 1 && <section className="wizard-section">
        <div><h3>Cuidados alimentarios</h3><p className="muted">Registra alergias o restricciones permanentes para que el equipo las tenga presentes.</p></div>
        <div className="restriction-entry">
          <label>Tipo<select value={newRestriction.tipo} onChange={(event) => setNewRestriction({ ...newRestriction, tipo: event.target.value })}><option value="alergia">Alergia</option><option value="restriccion_permanente">Restricción permanente</option></select></label>
          <label>Descripción<input value={newRestriction.descripcion} onChange={(event) => setNewRestriction({ ...newRestriction, descripcion: event.target.value })} placeholder="Ej. Alergia al pollo" /></label>
          <button type="button" className="button secondary" onClick={addRestriction}><Icon name="plus" size={15} /> Añadir</button>
        </div>
        {restrictions.length > 0 ? <div className="draft-restrictions">{restrictions.map((item, index) => <div className="restriction-pill" key={`${item.tipo}-${index}`}><span>{item.tipo === 'alergia' ? 'Alergia' : 'Restricción'}</span><strong>{item.descripcion}</strong><button type="button" aria-label="Quitar restricción" onClick={() => setRestrictions(restrictions.filter((_, itemIndex) => itemIndex !== index))}>×</button></div>)}</div> : <div className="soft-note"><Icon name="check" size={17} /> No se han añadido cuidados permanentes. Podrás agregarlos o actualizarlos desde la ficha.</div>}
        <p className="help-note">Las indicaciones específicas de cada comida se configuran en el plan de alimentación.</p>
      </section>}
      {!canine && step === 2 && <section className="wizard-section">
        <div><h3>Revisa la ficha</h3><p className="muted">Confirma los datos antes de guardar. Puedes regresar para hacer cambios.</p></div>
        <div className="review-panel"><div className="review-paw"><Icon name="paw" size={26} /></div><div><span>Canino</span><strong>{profile.nombre || 'Sin nombre'}</strong></div><div><span>Código</span><strong>{profile.codigo_identificacion || 'No registrado'}</strong></div><div><span>Peso</span><strong>{profile.peso_kg ? `${profile.peso_kg} kg` : 'No registrado'}</strong></div><div><span>Alergias y restricciones</span><strong>{restrictions.length ? restrictions.map((item) => item.descripcion).join(', ') : 'Ninguna indicada'}</strong></div></div>
      </section>}
      {canine && <div className="soft-note"><Icon name="alert" size={17} /> Las restricciones existentes se administran desde la ficha del canino.</div>}
      <div className="modal-actions wizard-actions">
        <button type="button" className="button secondary" onClick={step > 0 ? () => setStep(step - 1) : onClose}>{step > 0 ? 'Atrás' : 'Cancelar'}</button>
        {canine ? <button className="button primary" type="submit" disabled={saving}>{saving ? 'Guardando…' : 'Guardar cambios'}</button> : step < 2 ? <button type="button" className="button primary" onClick={() => {
          if (step === 0 && !formRef.current?.reportValidity()) return
          if (step === 1 && newRestriction.descripcion.trim()) addRestriction()
          setStep(step + 1)
        }}>Continuar <Icon name="right" size={15} /></button> : <button className="button primary" type="submit" disabled={saving}>{saving ? 'Guardando…' : 'Confirmar registro'}</button>}
      </div>
    </form></div>
  )
}

function PlansPage({ plans, stays, canines, admin, canCreatePlansAndStays, error, onSave, onCreateStay, onReviseStay, onDeactivate }: {
  plans: Plan[]
  stays: Stay[]
  canines: Canine[]
  admin: boolean
  canCreatePlansAndStays: boolean
  error: string
  onSave: (payload: object, planId?: number) => Promise<boolean>
  onCreateStay: (payload: object) => Promise<boolean>
  onReviseStay: (stayId: number, payload: object) => Promise<boolean>
  onDeactivate: (id: number) => void
}) {
  const [formMode, setFormMode] = useState<'new' | 'revision' | 'stay' | null>(null)
  const [selected, setSelected] = useState<Plan | null>(null)
  const [selectedStay, setSelectedStay] = useState<Stay | null>(null)
  const withPlan = useMemo(() => new Set(plans.map((plan) => plan.canino)), [plans])
  const currentVersion = (plan: Plan) => [...plan.versiones].sort((a, b) => b.numero_version - a.numero_version)[0]
  const closeForm = () => {
    setFormMode(null)
    setSelectedStay(null)
  }
  return (
    <>
      <PageTitle eyebrow="PLANIFICACIÓN INDIVIDUAL" title="Planes y estancias" description="Programa comidas durante cada estancia. Los cambios futuros quedan versionados y no alteran el historial." action={canCreatePlansAndStays && canines.some((dog) => dog.activo && !withPlan.has(dog.id)) ? <button className="button primary" onClick={() => { setSelected(null); setFormMode('new') }}><Icon name="plus" size={16} /> Nuevo plan y estancia</button> : undefined} />
      {formMode === 'new' && <StayPlanWizard
        canines={canines.filter((dog) => dog.activo && !withPlan.has(dog.id))}
        error={error}
        onClose={closeForm}
        onSave={async (payload) => {
          if (await onSave(payload)) closeForm()
        }}
      />}
      {formMode === 'revision' && selected && <PlanRevisionForm
        plan={selected}
        error={error}
        onClose={closeForm}
        onSave={async (payload) => {
          if (await onSave(payload, selected.id)) closeForm()
        }}
      />}
      {formMode === 'stay' && selected && <StayWizard
        plan={selected}
        stay={selectedStay}
        error={error}
        onClose={closeForm}
        onCreate={async (payload) => {
          if (await onCreateStay(payload)) closeForm()
        }}
        onRevise={async (stayId, payload) => {
          if (await onReviseStay(stayId, payload)) closeForm()
        }}
      />}
      <div className="card-grid">
        {plans.map((plan) => {
          const current = currentVersion(plan)
          const active = plan.activo
          const warnings = canines.find((dog) => dog.id === plan.canino)?.restricciones.filter((item) => item.activa) ?? []
          const canineStays = stays.filter((stay) => stay.canino === plan.canino).sort((a, b) => a.fecha_ingreso.localeCompare(b.fecha_ingreso))
          return <article className="content-card plan-card" key={plan.id}>
            <div className="plan-header"><div className="dog-avatar"><Icon name="bowl" size={21} /></div><div><p className="eyebrow">PLAN INDIVIDUAL</p><h3>{plan.canino_nombre}</h3></div><span className={`status ${active ? 'realizada' : 'neutral'}`}>{active ? 'Activo' : 'Inactivo'}</span></div>
            {current && <><div className="food-name">{current.tipo_alimento}</div><div className="plan-quantity">{current.cantidad} <span>{current.unidad}</span></div>{current.indicaciones && <p className="muted small">{current.indicaciones}</p>}</>}
            {current && canineStays.length === 0 && current.horarios.length > 0 && <div className="legacy-schedule"><div className="subheading">Horario semanal vigente</div><div className="schedule-list">{current.horarios.map((slot, index) => <span key={index}>{['', 'Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb', 'Dom'][slot.dia_semana_iso]} · {slot.hora_local.slice(0, 5)}</span>)}</div></div>}
            {warnings.length > 0 && <div className="diet-warning"><strong>Precauciones alimentarias</strong>{warnings.map((item) => <span key={item.id}>{item.tipo === 'alergia' ? 'Alergia' : 'Restricción'}: {item.descripcion}</span>)}</div>}
            <details className="version-history"><summary>Historial de versiones ({plan.versiones.length})</summary>{plan.versiones.map((version) => <p key={version.id}>v{version.numero_version} · desde {version.vigente_desde} {version.vigente_hasta ? `hasta ${version.vigente_hasta}` : '· vigente'}</p>)}</details>
            <section className="stay-list"><div className="section-heading"><div><h4>Estancias</h4><p>Fechas incluidas; los horarios tienen su propio historial.</p></div><span className="count-chip">{canineStays.length}</span></div>
              {canineStays.map((stay) => {
                const schedules = stay.versiones_horario.slice().sort((a, b) => b.numero_version - a.numero_version)
                const schedule = schedules[0]
                return <div className="stay-row" key={stay.id}><div className="stay-date"><Icon name="calendar" size={15} /><strong>{formatStayRange(stay.fecha_ingreso, stay.fecha_salida)}</strong><small>{dateRangeDays(stay.fecha_ingreso, stay.fecha_salida)} días · {schedule?.horario_general.map((time) => time.slice(0, 5)).join(' · ') || 'Horario sin comidas'}{schedule?.excepciones.length ? ` · ${schedule.excepciones.length} días personalizados` : ''}</small>{schedules.length > 1 && <details className="schedule-version-history"><summary>Historial de horarios · {schedules.length} versiones</summary>{schedules.map((item) => <p key={item.id}>v{item.numero_version} · desde {item.vigente_desde} · {item.horario_general.map((time) => time.slice(0, 5)).join(' · ') || 'sin comidas'}{item.excepciones.length ? ` · ${item.excepciones.length} excepciones` : ''}</p>)}</details>}</div>{admin && active && <button className="table-action" onClick={() => { setSelected(plan); setSelectedStay(stay); setFormMode('stay') }}>Editar horarios</button>}</div>
              })}
              {canineStays.length === 0 && <p className="muted small">Aún no se han programado estancias.</p>}
            </section>
            <div className="card-actions">{canCreatePlansAndStays && <button className="button secondary" onClick={() => { setSelected(plan); setFormMode('stay'); setSelectedStay(null) }} disabled={!active}>＋ Nueva estancia</button>}{admin && <><button className="button text-button" onClick={() => { setSelected(plan); setFormMode('revision') }} disabled={!active}>Nueva versión del alimento</button>{active && <button className="button text-danger" onClick={() => onDeactivate(plan.id)}>Desactivar plan</button>}</>}</div>
          </article>
        })}
      </div>
      {plans.length === 0 && <EmptyState title="Sin planes de alimentación" text="Crea un plan y programa la primera estancia para empezar." />}
      {admin && canines.length > 0 && !canines.some((dog) => dog.activo && !withPlan.has(dog.id)) && plans.length > 0 && <p className="muted small">Todos los caninos activos ya tienen un plan asignado.</p>}
    </>
  )
}

function datesInRange(start: string, end: string) {
  if (!start || !end || end < start) return []
  const dates: string[] = []
  const current = new Date(`${start}T12:00:00Z`)
  const last = new Date(`${end}T12:00:00Z`)
  while (current <= last) {
    dates.push(current.toISOString().slice(0, 10))
    current.setUTCDate(current.getUTCDate() + 1)
  }
  return dates
}

function dateRangeDays(start: string, end: string) {
  return datesInRange(start, end).length
}

function formatStayRange(start: string, end: string) {
  const format = (value: string) => new Intl.DateTimeFormat('es-PE', {
    day: 'numeric',
    month: 'short',
    timeZone: 'America/Lima',
  }).format(new Date(`${value}T12:00:00-05:00`))
  return `${format(start)} – ${format(end)}`
}

function weekdayFor(date: string) {
  return new Intl.DateTimeFormat('es-PE', {
    weekday: 'long',
    timeZone: 'America/Lima',
  }).format(new Date(`${date}T12:00:00-05:00`))
}

function hasDuplicateTimes(hours: string[]) {
  return new Set(hours).size !== hours.length
}

function nextFreeTime(hours: string[]) {
  const preferred = ['08:00', '14:00', '20:00', '09:00', '12:00', '18:00', '10:00', '16:00']
  const usual = preferred.find((hour) => !hours.includes(hour))
  if (usual) return usual
  for (let minute = 0; minute < 1440; minute += 1) {
    const hour = `${String(Math.floor(minute / 60)).padStart(2, '0')}:${String(minute % 60).padStart(2, '0')}`
    if (!hours.includes(hour)) return hour
  }
  return ''
}

function exceptionsInRange(start: string, end: string, exceptions: Record<string, string[]>) {
  return Object.fromEntries(
    Object.entries(exceptions).filter(([date]) => date >= start && date <= end),
  )
}

function PlanScheduleEditor({ start, end, times, exceptions, setTimes, setExceptions }: {
  start: string
  end: string
  times: string[]
  exceptions: Record<string, string[]>
  setTimes: (times: string[]) => void
  setExceptions: (exceptions: Record<string, string[]>) => void
}) {
  const days = datesInRange(start, end)
  const updateDay = (date: string, hours: string[]) => setExceptions({ ...exceptions, [date]: hours })
  const addHour = (date?: string) => {
    if (date) {
      const current = Object.prototype.hasOwnProperty.call(exceptions, date) ? exceptions[date] : times
      updateDay(date, [...current, nextFreeTime(current)])
    } else {
      setTimes([...times, nextFreeTime(times)])
    }
  }
  const removeHour = (index: number, date?: string) => {
    if (date) {
      const current = exceptions[date] ?? []
      updateDay(date, current.filter((_, hourIndex) => hourIndex !== index))
    } else {
      setTimes(times.filter((_, hourIndex) => hourIndex !== index))
    }
  }
  const changeHour = (index: number, value: string, date?: string) => {
    if (date) {
      const current = exceptions[date] ?? []
      updateDay(date, current.map((hour, hourIndex) => hourIndex === index ? value : hour))
    } else {
      setTimes(times.map((hour, hourIndex) => hourIndex === index ? value : hour))
    }
  }
  return <section className="schedule-editor">
    <div className="general-schedule">
      <div className="section-heading"><div><h3>Horario general</h3><p>Se repetirá cada día, excepto donde personalices.</p></div><button type="button" className="button secondary compact" disabled={!nextFreeTime(times)} onClick={() => addHour()}><Icon name="plus" size={14} /> Añadir comida</button></div>
      {times.map((hour, index) => <div className="hour-chip" key={`${index}-${hour}`}><Icon name="clock" size={16} /><input type="time" value={hour} onChange={(event) => changeHour(index, event.target.value)} aria-label={`Hora general ${index + 1}`} /><button type="button" className="icon-button" disabled={times.length <= 1} aria-label="Quitar horario general" onClick={() => removeHour(index)}>×</button></div>)}
    </div>
    <div className="stay-calendar">
      <div className="section-heading"><div><h3>Calendario de comidas</h3><p>{days.length} días · selecciona un día para personalizar sus horas</p></div></div>
      {days.length === 0 ? <p className="soft-note">Elige primero un período de estancia válido.</p> : <div className="stay-day-grid">{days.map((day) => {
        const customized = Object.prototype.hasOwnProperty.call(exceptions, day)
        const hours = customized ? exceptions[day] : times
        return <article className={`stay-day ${customized ? 'customized' : ''}`} key={day}>
          <div className="stay-day-heading"><div><strong>{weekdayFor(day)}</strong><span>{new Intl.DateTimeFormat('es-PE', { day: 'numeric', month: 'short', timeZone: 'America/Lima' }).format(new Date(`${day}T12:00:00-05:00`))}</span></div>{customized && <span className="exception-tag">Personalizado</span>}</div>
          <div className="day-hours">{hours.length ? hours.map((hour, index) => <div className="day-hour" key={`${day}-${index}`}><input type="time" value={hour} aria-label={`Hora de comida ${index + 1} ${day}`} onChange={(event) => changeHour(index, event.target.value, day)} /><button type="button" className="icon-button" aria-label="Eliminar comida del día" onClick={() => removeHour(index, day)}>×</button></div>) : <span className="no-meals">Sin comidas este día</span>}</div>
          <div className="day-actions">{customized ? <button type="button" className="table-action" onClick={() => {
            const next = { ...exceptions }
            delete next[day]
            setExceptions(next)
          }}>Restaurar horario general</button> : <button type="button" className="table-action" onClick={() => updateDay(day, [...times])}>Personalizar este día</button>}
            {customized && <button type="button" className="table-action" disabled={!nextFreeTime(hours)} onClick={() => addHour(day)}><Icon name="plus" size={13} /> Añadir comida</button>}
          </div>
        </article>
      })}</div>}
      {(hasDuplicateTimes(times) || days.some((day) => Object.prototype.hasOwnProperty.call(exceptions, day) && hasDuplicateTimes(exceptions[day]))) && <p className="schedule-warning">Cada comida del mismo día debe tener una hora distinta.</p>}
    </div>
  </section>
}

function StayPlanWizard({ canines, error, onClose, onSave }: {
  canines: Canine[]
  error: string
  onClose: () => void
  onSave: (payload: object) => Promise<void>
}) {
  const [step, setStep] = useState(0)
  const [canineId, setCanineId] = useState('')
  const [food, setFood] = useState({ tipo_alimento: '', cantidad: '', unidad: 'g', indicaciones: '' })
  const [start, setStart] = useState(localDateString())
  const [end, setEnd] = useState(localDateString())
  const [times, setTimes] = useState(['08:00', '14:00'])
  const [exceptions, setExceptions] = useState<Record<string, string[]>>({})
  const [saving, setSaving] = useState(false)

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (step < 3 || saving) return
    const hourlySchedule = Array.from({ length: 7 }, (_, index) => index + 1).flatMap((day) => times.map((hour) => ({
      dia_semana_iso: day,
      hora_local: `${hour}:00`,
    })))
    const activeExceptions = exceptionsInRange(start, end, exceptions)
    const stay = {
      fecha_ingreso: start,
      fecha_salida: end,
      horario_general: times.map((hour) => `${hour}:00`),
      excepciones: Object.entries(activeExceptions).map(([fecha, horarios]) => ({
        fecha,
        horarios: horarios.map((hour) => `${hour}:00`),
      })),
    }
    setSaving(true)
    try {
      await onSave({
        canino: Number(canineId),
        ...food,
        horarios: hourlySchedule,
        estancia: stay,
      })
    } finally {
      setSaving(false)
    }
  }

  const canContinue = step === 0
    ? Boolean(canineId && food.tipo_alimento.trim() && food.cantidad && Number(food.cantidad) > 0 && food.unidad.trim())
    : step === 1
      ? Boolean(start && end && end >= start && times.length > 0 && !hasDuplicateTimes(times))
      : step === 2
        ? !hasDuplicateTimes(times) && Object.values(exceptions).every((hours) => !hasDuplicateTimes(hours))
        : true

  return <div className="modal-backdrop"><form className="modal-card wide-modal wizard-card" onSubmit={submit}>
    <div className="modal-heading"><div><p className="eyebrow">NUEVO PLAN Y ESTANCIA</p><h2>Organiza su alimentación</h2><p className="muted">Define el plan, el período de cuidado y las comidas.</p></div><button type="button" className="close-button" onClick={onClose} aria-label="Cerrar">×</button></div>
    <div className="wizard-progress">{['Plan', 'Estancia', 'Calendario', 'Confirmar'].map((label, index) => <button type="button" key={label} className={index === step ? 'current' : index < step ? 'complete' : ''} onClick={() => index < step && setStep(index)}><span>{index < step ? <Icon name="check" size={14} /> : index + 1}</span>{label}</button>)}</div>
    {error && <div className="alert error" role="alert">{error}</div>}
    {step === 0 && <section className="wizard-section"><div><h3>Plan de alimentación</h3><p className="muted">El personal verá estas indicaciones junto a las comidas.</p></div>
      <label>Canino<select value={canineId} onChange={(event) => setCanineId(event.target.value)} required><option value="">Selecciona un canino</option>{canines.map((dog) => <option value={dog.id} key={dog.id}>{dog.nombre}</option>)}</select></label>
      <label>Tipo de alimento<input value={food.tipo_alimento} onChange={(event) => setFood({ ...food, tipo_alimento: event.target.value })} placeholder="Ej. Alimento balanceado" required /></label>
      <div className="form-row"><label>Cantidad<input type="number" step="0.001" min="0.001" value={food.cantidad} onChange={(event) => setFood({ ...food, cantidad: event.target.value })} placeholder="Ej. 250" required /></label><label>Unidad<input value={food.unidad} onChange={(event) => setFood({ ...food, unidad: event.target.value })} placeholder="g, kg, taza…" maxLength={30} required /></label></div>
      <label>Indicaciones para el equipo <span className="optional">opcional</span><textarea value={food.indicaciones} onChange={(event) => setFood({ ...food, indicaciones: event.target.value })} rows={2} placeholder="Notas para la preparación o entrega" /></label>
    </section>}
    {step === 1 && <section className="wizard-section"><div><h3>Período de estancia</h3><p className="muted">Las actividades solo se programarán dentro de estas fechas, ambas incluidas.</p></div>
      <div className="form-row"><label>Fecha de ingreso<input type="date" value={start} onChange={(event) => setStart(event.target.value)} required /></label><label>Fecha de salida<input type="date" min={start} value={end} onChange={(event) => setEnd(event.target.value)} required /></label></div>
      <div className="stay-period-summary"><Icon name="calendar" size={19} /><div><strong>{start && end && end >= start ? formatStayRange(start, end) : 'Revisa las fechas seleccionadas'}</strong><span>{start && end && end >= start ? `${dateRangeDays(start, end)} días de cuidado` : 'La salida debe ser igual o posterior al ingreso.'}</span></div></div>
      <div><div className="section-heading"><div><h3>Horario general</h3><p>Se aplicará automáticamente a cada día.</p></div><button type="button" className="button secondary compact" disabled={!nextFreeTime(times)} onClick={() => setTimes([...times, nextFreeTime(times)])}><Icon name="plus" size={14} /> Añadir comida</button></div>
        {times.map((hour, index) => <div className="hour-chip" key={`${index}-${hour}`}><Icon name="clock" size={16} /><input type="time" value={hour} onChange={(event) => setTimes(times.map((item, itemIndex) => itemIndex === index ? event.target.value : item))} aria-label={`Hora general ${index + 1}`} /><button type="button" className="icon-button" disabled={times.length <= 1} aria-label="Quitar comida" onClick={() => setTimes(times.filter((_, itemIndex) => itemIndex !== index))}>×</button></div>)}
      </div>
    </section>}
    {step === 2 && <PlanScheduleEditor start={start} end={end} times={times} exceptions={exceptions} setTimes={setTimes} setExceptions={setExceptions} />}
    {step === 3 && <section className="wizard-section"><div><h3>Resumen antes de guardar</h3><p className="muted">Comprueba los datos y la cantidad de comidas que se programarán.</p></div>
      <div className="review-panel"><div className="review-paw"><Icon name="paw" size={26} /></div><div><span>Canino</span><strong>{canines.find((dog) => dog.id === Number(canineId))?.nombre ?? '—'}</strong></div><div><span>Período</span><strong>{formatStayRange(start, end)} · {dateRangeDays(start, end)} días</strong></div><div><span>Alimento</span><strong>{food.tipo_alimento} · {food.cantidad} {food.unidad}</strong></div><div><span>Horario general</span><strong>{times.map((hour) => `${hour} h`).join(' · ')}</strong></div><div><span>Días personalizados</span><strong>{Object.keys(exceptionsInRange(start, end, exceptions)).length ? Object.keys(exceptionsInRange(start, end, exceptions)).map((day) => `${weekdayFor(day)} ${day}`).join(', ') : 'Ninguno'}</strong></div><div><span>Total de comidas</span><strong>{datesInRange(start, end).reduce((total, day) => total + (Object.prototype.hasOwnProperty.call(exceptions, day) ? exceptions[day].length : times.length), 0)}</strong></div></div>
    </section>}
    <div className="modal-actions wizard-actions"><button type="button" className="button secondary" onClick={step ? () => setStep(step - 1) : onClose}>{step ? 'Atrás' : 'Cancelar'}</button>{step < 3 ? <button type="button" className="button primary" disabled={!canContinue} onClick={() => setStep(step + 1)}>Continuar <Icon name="right" size={15} /></button> : <button type="submit" className="button primary" disabled={saving}>{saving ? 'Guardando…' : 'Confirmar plan y estancia'}</button>}</div>
  </form></div>
}

function StayWizard({ plan, stay, error, onClose, onCreate, onRevise }: {
  plan: Plan
  stay: Stay | null
  error: string
  onClose: () => void
  onCreate: (payload: object) => Promise<void>
  onRevise: (stayId: number, payload: object) => Promise<void>
}) {
  const existingSchedule = stay?.versiones_horario.slice().sort((a, b) => b.numero_version - a.numero_version)[0]
  const [step, setStep] = useState(0)
  const [start, setStart] = useState(stay?.fecha_ingreso ?? localDateString())
  const [end, setEnd] = useState(stay?.fecha_salida ?? localDateString())
  const [times, setTimes] = useState(existingSchedule?.horario_general.map((hour) => hour.slice(0, 5)) ?? ['08:00', '14:00'])
  const [exceptions, setExceptions] = useState<Record<string, string[]>>(Object.fromEntries(
    (existingSchedule?.excepciones ?? []).map((item) => [item.fecha, item.horarios.map((hour) => hour.slice(0, 5))]),
  ))
  const [saving, setSaving] = useState(false)
  const version = plan.versiones.slice().sort((a, b) => b.numero_version - a.numero_version)[0]

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (step < 2 || saving) return
    const schedule = {
      fecha_ingreso: start,
      fecha_salida: end,
      horario_general: times.map((hour) => `${hour}:00`),
      excepciones: Object.entries(exceptionsInRange(start, end, exceptions)).map(([fecha, horarios]) => ({ fecha, horarios: horarios.map((hour) => `${hour}:00`) })),
    }
    setSaving(true)
    try {
      if (stay) await onRevise(stay.id, schedule)
      else await onCreate({ canino: plan.canino, ...schedule })
    } finally {
      setSaving(false)
    }
  }

  const canContinue = Boolean(start && end >= start && times.length > 0)
    && (step !== 1 || (!hasDuplicateTimes(times) && Object.values(exceptions).every((hours) => !hasDuplicateTimes(hours))))
  return (
    <div className="modal-backdrop"><form className="modal-card wide-modal wizard-card" onSubmit={submit}>
      <div className="modal-heading"><div><p className="eyebrow">{stay ? 'VERSIONAR HORARIOS' : 'NUEVA ESTANCIA'}</p><h2>{stay ? `Ajustar estancia · ${plan.canino_nombre}` : `Programar estancia · ${plan.canino_nombre}`}</h2><p className="muted">El plan vigente es {version?.tipo_alimento ?? '—'} · {version?.cantidad ?? '—'} {version?.unidad ?? ''}.</p></div><button type="button" className="close-button" onClick={onClose} aria-label="Cerrar">×</button></div>
      <div className="wizard-progress">{['Período y horario', 'Calendario', 'Confirmar'].map((label, index) => <button type="button" key={label} className={index === step ? 'current' : index < step ? 'complete' : ''} onClick={() => index < step && setStep(index)}><span>{index < step ? <Icon name="check" size={14} /> : index + 1}</span>{label}</button>)}</div>
      {error && <div className="alert error" role="alert">{error}</div>}
      {step === 0 && <section className="wizard-section"><div><h3>{stay ? 'Horario general actualizado' : 'Período de estancia'}</h3><p className="muted">{stay ? 'La vigencia de la estancia no cambia. Solo se crea una nueva versión de sus horarios.' : 'Las comidas se generarán solo entre el ingreso y la salida.'}</p></div>
        {stay ? <div className="stay-period-summary"><Icon name="calendar" size={19} /><div><strong>{formatStayRange(start, end)}</strong><span>{dateRangeDays(start, end)} días · fechas originales conservadas</span></div></div> : <div className="form-row"><label>Fecha de ingreso<input type="date" value={start} onChange={(event) => setStart(event.target.value)} required /></label><label>Fecha de salida<input type="date" min={start} value={end} onChange={(event) => setEnd(event.target.value)} required /></label></div>}
        {!stay && <div className="stay-period-summary"><Icon name="calendar" size={19} /><div><strong>{start && end && end >= start ? formatStayRange(start, end) : 'Revisa las fechas seleccionadas'}</strong><span>{start && end && end >= start ? `${dateRangeDays(start, end)} días de cuidado` : 'La salida debe ser igual o posterior al ingreso.'}</span></div></div>}
        <div><div className="section-heading"><div><h3>Horario general</h3><p>Se repetirá todos los días no personalizados.</p></div><button type="button" className="button secondary compact" disabled={!nextFreeTime(times)} onClick={() => setTimes([...times, nextFreeTime(times)])}><Icon name="plus" size={14} /> Añadir comida</button></div>{times.map((hour, index) => <div className="hour-chip" key={`${index}-${hour}`}><Icon name="clock" size={16} /><input type="time" value={hour} onChange={(event) => setTimes(times.map((item, itemIndex) => itemIndex === index ? event.target.value : item))} /><button type="button" className="icon-button" disabled={times.length <= 1} aria-label="Quitar horario" onClick={() => setTimes(times.filter((_, itemIndex) => itemIndex !== index))}>×</button></div>)}</div>
      </section>}
      {step === 1 && <PlanScheduleEditor start={start} end={end} times={times} exceptions={exceptions} setTimes={setTimes} setExceptions={setExceptions} />}
      {step === 2 && <section className="wizard-section"><div><h3>Confirma la programación</h3><p className="muted">Los cambios crean una versión nueva; las comidas realizadas no se modifican.</p></div><div className="review-panel"><div className="review-paw"><Icon name="paw" size={26} /></div><div><span>Canino</span><strong>{plan.canino_nombre}</strong></div><div><span>Estancia</span><strong>{formatStayRange(start, end)} · {dateRangeDays(start, end)} días</strong></div><div><span>Horario general</span><strong>{times.map((hour) => `${hour} h`).join(' · ')}</strong></div><div><span>Días personalizados</span><strong>{Object.keys(exceptions).length ? Object.keys(exceptions).map((day) => `${weekdayFor(day)} ${day}`).join(', ') : 'Ninguno'}</strong></div><div><span>Total de comidas</span><strong>{datesInRange(start, end).reduce((total, day) => total + (Object.prototype.hasOwnProperty.call(exceptions, day) ? exceptions[day].length : times.length), 0)}</strong></div></div></section>}
      <div className="modal-actions wizard-actions"><button type="button" className="button secondary" onClick={step ? () => setStep(step - 1) : onClose}>{step ? 'Atrás' : 'Cancelar'}</button>{step < 2 ? <button type="button" className="button primary" disabled={!canContinue} onClick={() => setStep(step + 1)}>Continuar <Icon name="right" size={15} /></button> : <button className="button primary" type="submit" disabled={saving}>{saving ? 'Guardando…' : 'Confirmar estancia'}</button>}</div>
    </form></div>
  )
}

function PlanRevisionForm({ plan, error, onClose, onSave }: {
  plan: Plan
  error: string
  onClose: () => void
  onSave: (payload: object) => Promise<void>
}) {
  const version = plan.versiones.slice().sort((a, b) => b.numero_version - a.numero_version)[0]
  const [slots, setSlots] = useState(version?.horarios.map((slot) => ({ day: slot.dia_semana_iso, time: slot.hora_local.slice(0, 5) })) ?? [])
  return <div className="modal-backdrop"><form className="modal-card wide-modal" onSubmit={async (event) => {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    await onSave({
      tipo_alimento: data.get('tipo_alimento'),
      cantidad: data.get('cantidad'),
      unidad: data.get('unidad'),
      indicaciones: data.get('indicaciones') || '',
      horarios: slots.map((slot) => ({ dia_semana_iso: slot.day, hora_local: slot.time })),
    })
  }}>
    <div className="modal-heading"><div><p className="eyebrow">VERSIONAR PLAN</p><h2>Nueva versión · {plan.canino_nombre}</h2><p className="muted">El cambio aplica desde la próxima vigencia; el historial no se reescribe.</p></div><button type="button" className="close-button" onClick={onClose} aria-label="Cerrar">×</button></div>
    {error && <div className="alert error" role="alert">{error}</div>}
    <div className="form-row"><label>Tipo de alimento<input name="tipo_alimento" defaultValue={version?.tipo_alimento} required /></label><label>Cantidad<input name="cantidad" type="number" step="0.001" min="0.001" defaultValue={version?.cantidad} required /></label><label>Unidad<input name="unidad" defaultValue={version?.unidad ?? 'g'} required maxLength={30} /></label></div>
    <label>Indicaciones particulares o temporales<textarea name="indicaciones" defaultValue={version?.indicaciones ?? ''} rows={2} /></label>
    <div className="subheading">Horario semanal del plan</div>
    {slots.map((slot, index) => <div className="schedule-input" key={index}><select value={slot.day} onChange={(event) => setSlots(slots.map((item, itemIndex) => itemIndex === index ? { ...item, day: Number(event.target.value) } : item))}>{['Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado', 'Domingo'].map((day, dayIndex) => <option value={dayIndex + 1} key={day}>{day}</option>)}</select><input type="time" value={slot.time} onChange={(event) => setSlots(slots.map((item, itemIndex) => itemIndex === index ? { ...item, time: event.target.value } : item))} required /><button type="button" className="close-button" onClick={() => setSlots(slots.filter((_, itemIndex) => itemIndex !== index))} disabled={slots.length === 1}>×</button></div>)}
    <button type="button" className="button text-button" onClick={() => setSlots([...slots, { day: 1, time: '08:00' }])}><Icon name="plus" size={14} /> Añadir horario semanal</button>
    <div className="modal-actions"><button type="button" className="button secondary" onClick={onClose}>Cancelar</button><button className="button primary" type="submit">Guardar nueva versión</button></div>
  </form></div>
}

function HistoryPage({
  history, error, selectedDate, setSelectedDate, filters, setFilters, canines, responsibles,
  range, setRange, admin, onCorrect, onDownload,
}: {
  history: Activity[]
  error: string
  selectedDate: string
  setSelectedDate: (date: string) => void
  filters: { canino: string; estado: string; responsable: string }
  setFilters: (filters: { canino: string; estado: string; responsable: string }) => void
  canines: Canine[]
  responsibles: Array<{ id: number; username: string }>
  range: { desde: string; hasta: string }
  setRange: (range: { desde: string; hasta: string }) => void
  admin: boolean
  onCorrect: (activity: Activity, changes: ActivityCorrection) => Promise<boolean>
  onDownload: () => void
}) {
  return <>
    <PageTitle eyebrow="TRAZABILIDAD" title="Historial de alimentación" description={admin ? 'Consulta por fecha y descarga reportes del período en Excel.' : 'Consulta las actividades y su trazabilidad por fecha.'} />
    <div className="filter-bar">
      <label>Fecha de actividades<input type="date" value={selectedDate} onChange={(event) => setSelectedDate(event.target.value)} /></label>
      <label>Canino<select value={filters.canino} onChange={(event) => setFilters({ ...filters, canino: event.target.value })}><option value="">Todos</option>{canines.map((dog) => <option value={dog.id} key={dog.id}>{dog.nombre}</option>)}</select></label>
      <label>Estado<select value={filters.estado} onChange={(event) => setFilters({ ...filters, estado: event.target.value })}><option value="">Todos</option><option value="pendiente">Pendiente</option><option value="realizada">Realizada</option><option value="realizada_con_retraso">Realizada con retraso</option></select></label>
      <label>Responsable<select value={filters.responsable} onChange={(event) => setFilters({ ...filters, responsable: event.target.value })}><option value="">Todos</option>{responsibles.map((person) => <option value={person.id} key={person.id}>{person.username}</option>)}</select></label>
      {admin && <div className="report-controls"><span className="subheading">Exportar período</span><input aria-label="Desde" type="date" value={range.desde} onChange={(event) => setRange({ ...range, desde: event.target.value })} /><input aria-label="Hasta" type="date" value={range.hasta} onChange={(event) => setRange({ ...range, hasta: event.target.value })} /><button className="button secondary" type="button" onClick={onDownload}>Descargar .xlsx</button></div>}
    </div>
    <ActivityTable activities={history} admin={admin} error={error} responsibles={responsibles} onCorrect={onCorrect} />
  </>
}

function ActivityTable({ activities, admin, error, responsibles, onCorrect }: {
  activities: Activity[]
  admin: boolean
  error: string
  responsibles: Array<{ id: number; username: string }>
  onCorrect: (activity: Activity, changes: ActivityCorrection) => Promise<boolean>
}) {
  const [editing, setEditing] = useState<Activity | null>(null)
  return <div className="table-card"><table><thead><tr><th>Canino</th><th>Programada</th><th>Ejecutada</th><th>Estado</th><th>Responsable</th><th>Observaciones</th>{admin && <th />}</tr></thead><tbody>
    {activities.map((activity) => <tr key={activity.id}><td><strong>{activity.canino_nombre}</strong></td><td>{dateLabel(activity.programada_para)}</td><td>{activity.ejecutada_en ? dateLabel(activity.ejecutada_en) : '—'}</td><td><span className={`status ${activity.categoria_panel}`}>{activity.categoria_panel}</span>{activity.alerta_operativa_retraso && <span className="status operational history-operational">Alerta operativa</span>}</td><td>{activity.responsable_nombre ?? '—'}</td><td>{activity.observaciones || activity.motivo_retraso || '—'}</td>{admin && <td><button className="table-action" onClick={() => setEditing(activity)}>Corregir</button></td>}</tr>)}
    {activities.length === 0 && <tr><td colSpan={admin ? 7 : 6} className="empty-cell">No se encontraron actividades para esta fecha.</td></tr>}
  </tbody></table>
    {editing && <div className="modal-backdrop"><form className="modal-card wide-modal" onSubmit={async (event) => {
      event.preventDefault()
      const data = new FormData(event.currentTarget)
      const changes: ActivityCorrection = {
        programada_para: String(data.get('programada_para') ?? ''),
        estado: String(data.get('estado') ?? ''),
        ejecutada_en: data.get('ejecutada_en') ? String(data.get('ejecutada_en')) : null,
        responsable: data.get('responsable') ? Number(data.get('responsable')) : null,
        observaciones: String(data.get('observaciones') ?? ''),
        motivo_retraso: String(data.get('motivo_retraso') ?? ''),
      }
      if (await onCorrect(editing, changes)) setEditing(null)
    }}>
      <div className="modal-heading"><div><p className="eyebrow">AUDITORÍA</p><h2>Corregir actividad · {editing.canino_nombre}</h2></div><button type="button" className="close-button" onClick={() => setEditing(null)}>×</button></div>
      {error && <div className="alert error" role="alert">{error}</div>}
      <div className="form-row"><label>Programada para<input name="programada_para" type="datetime-local" defaultValue={dateTimeLocal(editing.programada_para)} required /></label><label>Estado<select name="estado" defaultValue={editing.estado}><option value="pendiente">Pendiente</option><option value="realizada">Realizada a tiempo</option><option value="realizada_con_retraso">Realizada con retraso</option></select></label></div>
      <div className="form-row"><label>Ejecutada en<input name="ejecutada_en" type="datetime-local" defaultValue={dateTimeLocal(editing.ejecutada_en)} /></label><label>Responsable<select name="responsable" defaultValue={editing.responsable ?? ''}><option value="">Sin responsable</option>{responsibles.map((person) => <option value={person.id} key={person.id}>{person.username}</option>)}</select></label></div>
      <label>Observaciones<textarea name="observaciones" defaultValue={editing.observaciones ?? ''} rows={2} /></label>
      <label>Motivo del retraso<textarea name="motivo_retraso" defaultValue={editing.motivo_retraso ?? ''} rows={2} /></label>
      <div className="modal-actions"><button type="button" className="button secondary" onClick={() => setEditing(null)}>Cancelar</button><button className="button primary" type="submit">Guardar corrección auditada</button></div>
    </form></div>}
  </div>
}

function UsersPage({ users, onCreate, onActiveChange, currentUserId }: {
  users: User[]
  onCreate: (payload: object) => Promise<boolean>
  onActiveChange: (id: number, active: boolean) => void
  currentUserId: number
}) {
  return <>
    <PageTitle eyebrow="ACCESO Y PERMISOS" title="Usuarios" description="Administra las cuentas del personal y asigna su rol de acceso." />
    <div className="two-column">
      <form className="content-card form-card" onSubmit={async (event) => {
        event.preventDefault()
        const form = event.currentTarget
        const data = new FormData(form)
        if (await onCreate({
          username: data.get('username'),
          password: data.get('password'),
          first_name: data.get('first_name'),
          last_name: data.get('last_name'),
          email: data.get('email'),
          role: data.get('role'),
        })) form.reset()
      }}>
        <div className="subheading">Crear cuenta de personal</div>
        <label>Usuario<input name="username" required /></label>
        <label>Contraseña inicial<input name="password" type="password" minLength={8} required /></label>
        <div className="form-row"><label>Nombres<input name="first_name" /></label><label>Apellidos<input name="last_name" /></label></div>
        <label>Correo electrónico<input name="email" type="email" /></label>
        <label>Rol<select name="role"><option>Personal</option><option>Administrador</option></select></label>
        <button className="button primary" type="submit">Crear usuario</button>
      </form>
      <section className="content-card">
        <div className="subheading">Cuentas registradas <span className="count-chip">{users.length}</span></div>
        <div className="user-list">{users.map((item) => <div className="user-row" key={item.id}><div className="avatar">{(item.first_name || item.username).slice(0, 1).toUpperCase()}</div><div><strong>{item.first_name || item.username} {item.last_name}</strong><small>@{item.username}{!item.is_active && ' · Inactivo'}</small></div><span className="role-tag">{item.role ?? 'Sin rol'}</span>{item.id !== currentUserId && <button className="table-action" onClick={() => onActiveChange(item.id, !item.is_active)}>{item.is_active ? 'Desactivar' : 'Activar'}</button>}</div>)}</div>
      </section>
    </div>
  </>
}

function AnomaliesPage({ anomalies, models, configuration, syntheticDemo, operationalAlerts, onReview, onTrain, onActivate, onEvaluate }: {
  anomalies: Anomaly[]
  models: ModelVersion[]
  configuration: ModelConfiguration | null
  syntheticDemo: SyntheticDemo | null
  operationalAlerts: Activity[]
  onReview: (id: number, decision: string, comment: string) => Promise<boolean>
  onTrain: (version: string, experimental: boolean) => Promise<boolean>
  onActivate: (modelId: number) => Promise<boolean>
  onEvaluate: (modelId: number, snapshotIds: number[]) => Promise<EvaluationResult>
}) {
  const [modelId, setModelId] = useState('')
  const [snapshots, setSnapshots] = useState<EvaluationSnapshot[]>([])
  const [selected, setSelected] = useState<number[]>([])
  const [evaluationError, setEvaluationError] = useState('')
  const [evaluationResult, setEvaluationResult] = useState<EvaluationResult | null>(null)
  const [snapshotRefresh, setSnapshotRefresh] = useState(0)

  useEffect(() => {
    const onlyModel = models.length === 1 ? models[0] : null
    const onlyModelId = onlyModel ? String(onlyModel.id) : ''
    const modelIsAvailable = models.some((model) => String(model.id) === modelId)
    if (onlyModel && modelId !== onlyModelId) {
      setModelId(onlyModelId)
      setSnapshots([])
      setSelected([])
      setEvaluationResult(null)
      setEvaluationError('')
    } else if (modelId && !modelIsAvailable) {
      setModelId('')
      setSnapshots([])
      setSelected([])
      setEvaluationResult(null)
      setEvaluationError('')
    }
  }, [models, modelId])

  useEffect(() => {
    if (!modelId) {
      setSnapshots([])
      setSelected([])
      return
    }
    let active = true
    api<{ snapshots: EvaluationSnapshot[] }>(`/modelos/${modelId}/evaluaciones/`)
      .then((result) => {
        if (active) {
          setSnapshots(result.snapshots)
          setSelected(result.snapshots.filter((snapshot) => snapshot.decision !== null).map((snapshot) => snapshot.id))
        }
      })
      .catch((reason: unknown) => {
        if (active) setEvaluationError(reason instanceof Error ? reason.message : 'Error al cargar snapshots')
      })
    return () => { active = false }
  }, [modelId, snapshotRefresh])

  const selectedModel = models.find((model) => String(model.id) === modelId)
  const enteredActivities = syntheticDemo?.entered_activities ?? []
  const demoAnomalyCount = enteredActivities.filter((activity) => activity.predicted_anomaly).length
  const demoUsualCount = enteredActivities.length - demoAnomalyCount
  const delayedActivities = enteredActivities.filter((activity) => activity.deviation_minutes > 0)
  const averageDelay = delayedActivities.length
    ? delayedActivities.reduce((total, activity) => total + activity.deviation_minutes, 0) / delayedActivities.length
    : null
  const maximumDelay = delayedActivities.length
    ? Math.max(...delayedActivities.map((activity) => activity.deviation_minutes))
    : null

  return <>
    <PageTitle eyebrow="SUPERVISIÓN ASISTIDA" title="Alertas y modelos" description="Las alertas operativas y las posibles anomalías de IA se muestran por separado." />
    <section className="content-card model-status-section">
      <div className="section-heading"><div><h2>Versiones del modelo</h2><p>Un candidato no se activa hasta contar con entrenamiento, calibración y evaluación suficientes.</p></div></div>
      {syntheticDemo && <article className="model-version-card">
        <div className="model-version-heading"><div><strong>Isolation Forest {syntheticDemo.model_version} · Demo</strong><small>{syntheticDemo.training_records} entrenamiento · {syntheticDemo.calibration_records} calibración · {syntheticDemo.test_records} prueba</small></div><span className="status neutral">No operativo</span></div>
        <p className="muted small">Artefacto experimental con datos generados. No se guarda como modelo operativo ni modifica las puntuaciones de producción.</p>
      </article>}
      {models.length ? <div className="model-version-list">{models.map((model) => <article className="model-version-card" key={model.id}>
        <div className="model-version-heading"><div><strong>Isolation Forest {model.version}</strong><small>{model.actividades_entrenamiento_distintas} actividades · {model.cantidad_patrones_entrenamiento_distintos ?? '—'} patrones distintos · {model.cantidad_calibracion ?? '—'} calibración · {model.cantidad_prueba ?? '—'} prueba</small></div><span className={`status model-${model.estado}`}>{model.estado === 'insuficiente' ? 'Insuficiente' : model.estado === 'candidato' ? 'Candidato' : model.estado === 'activo' ? 'Activo' : 'Inactivo'}</span></div>
        <p className="muted small">{model.metodo_calibracion ? `Calibración: percentil inferior (${((model.tasa_objetivo_alertas ?? 0) * 100).toFixed(1)}% objetivo)` : 'Sin calibración independiente'} · Umbral: {model.umbral === null ? 'No disponible' : model.umbral.toFixed(5)}</p>
        {model.estado === 'insuficiente' && <p className="model-warning">Se requieren {configuration?.minimo_actividades_entrenamiento ?? '—'} actividades independientes y {configuration?.minimo_patrones_entrenamiento_distintos ?? '—'} patrones de entrenamiento distintos, además de conjuntos separados de calibración y prueba. Este modelo no puede activarse.</p>}
        {model.estado === 'candidato' && <div className="model-activation-row"><span className={model.evaluacion_confiable ? 'model-ready' : 'model-warning'}>{model.evaluacion_confiable ? 'Evaluación con muestra suficiente' : 'Falta una evaluación con suficientes revisiones y ambas clases'}</span><button className="button primary" disabled={!model.evaluacion_confiable} onClick={() => void onActivate(model.id)}>Activar versión</button></div>}
      </article>)}</div> : <p className="muted small">Aún no hay versiones operativas registradas.</p>}
    </section>
    <form className="train-bar" onSubmit={async (event) => {
      event.preventDefault()
      const form = event.currentTarget
      const data = new FormData(form)
      const version = String(data.get('version') ?? '').trim()
      const experimental = data.get('experimental') === 'on'
      if (version && await onTrain(version, experimental)) form.reset()
    }}><div><strong>Crear modelo candidato</strong><small>Entrenamiento temporal; la activación es un paso separado.</small></div><input name="version" placeholder="Ej. 1.1.0" required /><label className="experimental-toggle"><input type="checkbox" name="experimental" /> Permitir prueba experimental aunque falten datos</label><button className="button secondary" type="submit">Crear candidato</button></form>
    <p className="model-method-note">Mínimos configurados: {configuration?.minimo_actividades_entrenamiento ?? '—'} actividades independientes, {configuration?.minimo_patrones_entrenamiento_distintos ?? '—'} patrones de entrenamiento distintos, {configuration?.minimo_actividades_calibracion ?? '—'} actividades de calibración y {configuration?.minimo_actividades_prueba ?? '—'} de prueba. Tasa objetivo de calibración: {configuration ? `${(configuration.tasa_objetivo_alertas * 100).toFixed(1)}%` : '—'}; no equivale a una tasa de falsos positivos validada. Para métricas concluyentes se requieren {configuration?.minimo_etiquetas_evaluacion ?? '—'} revisiones y ambas clases.</p>
    <section className="content-card operational-alert-section">
      <div className="section-heading"><div><h2>Alertas operativas</h2><p>Regla independiente de Isolation Forest: retraso igual o superior a {configuration?.limite_retraso_operativo_minutos ?? '—'} minutos.</p></div><span className="status operational">{operationalAlerts.length} hoy</span></div>
      {operationalAlerts.length ? <div className="operational-alert-list">{operationalAlerts.map((activity) => <article className="operational-alert-row" key={activity.id}><Icon name="clock" size={17} /><div><strong>{activity.canino_nombre}</strong><small>Actividad #{activity.id} · {dateLabel(activity.ejecutada_en ?? activity.programada_para)}</small></div><span>{Math.floor(activity.minutos_retraso_operativo)} / {activity.limite_retraso_operativo_minutos} min</span></article>)}</div> : <p className="muted small">No hay comidas que superen el límite operativo hoy.</p>}
    </section>
    {syntheticDemo && <section className="content-card synthetic-demo-card">
      <div className="section-heading"><div><h2>Demostración de Isolation Forest</h2><p>Modelo {syntheticDemo.model_version} · esquema {syntheticDemo.feature_schema_version}</p></div><span className="status neutral">Datos sintéticos</span></div>
      <p className="synthetic-demo-warning">{syntheticDemo.demo_mode
        ? `Modo demostración: también se analizaron ${syntheticDemo.entered_activities_analyzed} comidas ejecutadas que registraste en Cantra. Las puntuaciones no se guardan como alertas operativas.`
        : 'El análisis de comidas ingresadas está desactivado en esta instalación. La prueba fija usa datos generados artificialmente y sus métricas no representan rendimiento en producción.'}</p>
      <div className="synthetic-demo-metrics">
        <div><small>Entrenamiento</small><strong>{syntheticDemo.training_records}</strong></div>
        <div><small>Calibración</small><strong>{syntheticDemo.calibration_records}</strong></div>
        <div><small>Prueba</small><strong>{syntheticDemo.test_records}</strong></div>
        <div><small>Posibles anomalías</small><strong>{syntheticDemo.predicted_anomalies}</strong></div>
        <div><small>Exactitud sintética</small><strong>{(syntheticDemo.metrics.accuracy * 100).toFixed(1)}%</strong></div>
        <div><small>Recall sintético</small><strong>{(syntheticDemo.metrics.recall * 100).toFixed(1)}%</strong></div>
      </div>
      <div className="synthetic-demo-table-wrap"><table className="synthetic-demo-table"><thead><tr><th>Fecha simulada</th><th>Escenario</th><th>Desvío (min)</th><th>Puntuación</th><th>Resultado del modelo</th></tr></thead><tbody>
        {syntheticDemo.activities.map((activity) => <tr key={activity.id}>
          <td>{activity.date}</td>
          <td>{({
            punctual: 'Puntual',
            slightly_early: 'Anticipación leve',
            moderate_early: 'Anticipación moderada',
            mild_delay: 'Retraso leve',
            moderate_delay: 'Retraso moderado',
            excessive_early: 'Anticipación extrema',
            excessive_delay: 'Retraso extremo',
          } as Record<string, string>)[activity.scenario] ?? activity.scenario}</td>
          <td>{activity.deviation_minutes > 0 ? '+' : ''}{activity.deviation_minutes}</td>
          <td>{activity.score.toFixed(4)}</td>
          <td><span className={`status ${activity.predicted_anomaly ? 'retrasada' : 'neutral'}`}>{activity.predicted_anomaly ? 'Posible anomalía' : 'Habitual'}</span></td>
        </tr>)}
      </tbody></table></div>
    </section>}
    {models.length > 0 && <section className="content-card evaluation-card">
      <div><strong>Evaluar modelo operativo</strong><p className="muted small">Solo se usan snapshots revisados por un administrador; las métricas de demo se muestran por separado.</p></div>
      {models.length > 0 && <div className="evaluation-controls">
        {models.length > 1
          ? <select value={modelId} onChange={(event) => {
              setModelId(event.target.value)
              setSnapshots([])
              setSelected([])
              setEvaluationResult(null)
              setEvaluationError('')
            }}>
              <option value="">Selecciona versión de modelo</option>
              {models.map((model) => <option value={model.id} key={model.id}>{model.version} · {model.estado}</option>)}
            </select>
          : <span className="muted small">Versión única: {models[0].version} · {models[0].estado}</span>}
        <button className="button primary" disabled={!selected.length || selectedModel?.estado === 'insuficiente'} onClick={async () => {
          setEvaluationError('')
          try {
            setEvaluationResult(await onEvaluate(Number(modelId), selected))
          } catch (reason) {
            setEvaluationError(reason instanceof Error ? reason.message : 'No se pudo evaluar el modelo.')
          }
        }}>Evaluar {selected.length} seleccionados</button>
      </div>}
      {selectedModel?.estado === 'insuficiente' && <p className="muted small">Esta versión no tiene datos suficientes ni una partición de prueba validable; no se puede evaluar o activar.</p>}
      {evaluationError && <p className="alert error">{evaluationError}</p>}
      {evaluationResult && <div className={`evaluation-result ${evaluationResult.metricas_confiables ? '' : 'evaluation-provisional'}`}><strong>Evaluación #{evaluationResult.id} · {evaluationResult.metricas_confiables ? 'Muestra suficiente' : 'Métricas no concluyentes'}</strong><span>Precisión: {evaluationResult.precision?.toFixed(3) ?? 'No disponible'}</span><span>Recall: {evaluationResult.recall?.toFixed(3) ?? 'No disponible'}</span><span>F1: {evaluationResult.f1?.toFixed(3) ?? 'No disponible'}</span><span>Exactitud balanceada: {evaluationResult.balanced_accuracy?.toFixed(3) ?? 'No disponible'}</span><span>ROC AUC: {evaluationResult.roc_auc?.toFixed(3) ?? 'No disponible'}</span><small>{evaluationResult.cantidad_etiquetados} etiquetas de {evaluationResult.cantidad_registros} registros · {evaluationResult.motivo_confiabilidad}</small></div>}
      {modelId && snapshots.length === 0 && <p className="muted small">No hay snapshots revisados disponibles para esta versión.</p>}
      {snapshots.length > 0 && <div className="candidate-snapshot-list">{snapshots.map((snapshot) => <article className="candidate-snapshot-row" key={snapshot.id}><label><input type="checkbox" checked={selected.includes(snapshot.id)} onChange={(event) => setSelected(event.target.checked ? [...selected, snapshot.id] : selected.filter((id) => id !== snapshot.id))} />#{snapshot.id} · Actividad #{snapshot.actividad_id} · {snapshot.canino}</label><span className={`status ${snapshot.clasificacion === 'posible_anomalia' ? 'retrasada' : 'neutral'}`}>{snapshot.clasificacion === 'posible_anomalia' ? 'Posible anomalía' : 'Habitual'}</span><small>Puntuación {snapshot.puntuacion.toFixed(4)} · {snapshot.decision ? `Revisión: ${snapshot.decision}` : 'Sin revisión'}</small>{selectedModel?.estado === 'candidato' && !snapshot.decision && <div className="card-actions"><button className="button secondary" onClick={async () => { if (await onReview(snapshot.score_id, 'confirmada', 'Etiqueta humana para evaluación del candidato.')) setSnapshotRefresh((value) => value + 1) }}>Marcar anomalía</button><button className="button text-button" onClick={async () => { if (await onReview(snapshot.score_id, 'descartada', 'Etiqueta humana para evaluación del candidato.')) setSnapshotRefresh((value) => value + 1) }}>Marcar habitual</button></div>}</article>)}</div>}
    </section>}
    {syntheticDemo && <section className="content-card synthetic-demo-card">
      <div className="section-heading"><div><h2>Resultado sobre comidas ingresadas</h2><p>Evaluación del modelo sintético sobre ejecuciones guardadas en esta demostración.</p></div><span className="status neutral">DEMO · Ficticio</span></div>
      {syntheticDemo.demo_mode
        ? <p className="muted small">Se analiza cada comida ejecutada que tenga un snapshot de características. Una demora operativa no implica automáticamente una anomalía de IA.</p>
        : <p className="muted small">El análisis de comidas ingresadas está desactivado para esta instalación.</p>}
      {syntheticDemo.demo_mode && <div className="synthetic-demo-metrics">
        <div><small>Comidas analizadas</small><strong>{enteredActivities.length}</strong></div>
        <div><small>Posibles anomalías IA</small><strong>{demoAnomalyCount}</strong></div>
        <div><small>Clasificadas habituales</small><strong>{demoUsualCount}</strong></div>
        <div><small>Comidas con retraso</small><strong>{delayedActivities.length}</strong></div>
        <div><small>Retraso promedio · tardías</small><strong>{averageDelay === null ? '—' : `${averageDelay.toFixed(1)} min`}</strong></div>
        <div><small>Mayor retraso</small><strong>{maximumDelay === null ? '—' : `${maximumDelay.toFixed(1)} min`}</strong></div>
      </div>}
      {syntheticDemo.demo_mode && syntheticDemo.entered_activities.length > 0
        ? <div className="synthetic-demo-table-wrap"><table className="synthetic-demo-table"><thead><tr><th>Comida</th><th>Estado</th><th>Programada</th><th>Desvío (min)</th><th>Puntuación</th><th>Resultado IA · Demo</th></tr></thead><tbody>
          {syntheticDemo.entered_activities.map((activity) => <tr key={activity.activity_id}>
            <td>{activity.canino_nombre} · #{activity.activity_id}</td>
            <td>{activity.estado.replace(/_/g, ' ')}</td>
            <td>{dateLabel(activity.programada_para)}</td>
            <td>{activity.deviation_minutes > 0 ? '+' : ''}{activity.deviation_minutes.toFixed(1)}</td>
            <td>{activity.score.toFixed(4)}</td>
            <td><span className={`status ${activity.predicted_anomaly ? 'retrasada' : 'neutral'}`}>{activity.predicted_anomaly ? 'Posible anomalía' : 'Habitual'}</span></td>
          </tr>)}
        </tbody></table></div>
        : <EmptyState
            title={syntheticDemo.demo_mode ? 'Aún no hay comidas ejecutadas para analizar' : 'Modo de análisis de demo desactivado'}
            text={syntheticDemo.demo_mode ? 'Al registrar la ejecución de una comida, Cantra generará sus características y las puntuará con Isolation Forest.' : 'Las comidas registradas no se puntúan mientras el modo de demostración esté desactivado.'}
          />}
    </section>}
    {anomalies.length > 0 && <section className="anomaly-section"><div className="section-heading"><div><h2>Alertas de modelos operativos</h2><p>Estas alertas provienen de versiones operativas guardadas y son distintas de los resultados sintéticos de demostración.</p></div></div><div className="anomaly-list">{anomalies.map((item) => <article className="content-card anomaly-card" key={item.id}><div className="anomaly-mark">!</div><div className="anomaly-content"><div className="activity-title-row"><h3>{item.canino_nombre}</h3><span className="status retrasada">Posible anomalía · IA</span></div><p>Actividad #{item.actividad_id} · {dateLabel(item.actividad_programada)} · estado: {item.actividad_estado} · modelo {item.modelo_version}</p><p className="muted small">Puntuación: {item.puntuacion.toFixed(4)} · umbral: {item.umbral?.toFixed(4) ?? 'sin calibrar'} · No constituye un diagnóstico ni confirma un error.</p><div className="card-actions"><button className="button secondary" onClick={() => {
      const comentario = window.prompt('Comentario de revisión:')
      if (comentario?.trim()) void onReview(item.id, 'confirmada', comentario.trim())
    }}>Confirmar anomalía</button><button className="button text-button" onClick={() => {
      const comentario = window.prompt('Comentario de revisión:')
      if (comentario?.trim()) void onReview(item.id, 'descartada', comentario.trim())
    }}>Descartar</button></div></div></article>)}
    </div></section>}
  </>
}

function EmptyState({ title, text }: { title: string; text: string }) {
  return <div className="empty-state"><div className="empty-icon">✳</div><h3>{title}</h3><p>{text}</p></div>
}

export default App
