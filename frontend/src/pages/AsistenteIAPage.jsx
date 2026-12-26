import { useState, useEffect, useCallback, useRef } from 'react'
import { obtenerConfigBot, actualizarConfigBot, cambiarOverrideLineaBot, obtenerUsoBot, probarBot, subirImagenTraspaso, quitarImagenTraspaso, obtenerImagenTraspaso } from '../api/botIaApi'
import { useToast } from '../hooks/useToast'
import Toast from '../components/common/Toast'
import LoadingSpinner from '../components/common/LoadingSpinner'
import './AsistenteIAPage.css'

// Programación del horario automático: una lista de reglas. Cada regla es
//   { tipo: 'siempre', dias: [0..6], todo_el_dia, franjas: [[desde, hasta]] }   (se repite cada semana)
//   { tipo: 'fechas', desde: 'YYYY-MM-DD', hasta: 'YYYY-MM-DD', todo_el_dia, franjas }  (solo en ese período)
// Una franja con "desde" mayor que "hasta" (ej. 18:00 a 06:00) pasa a la madrugada del día siguiente.
const FRANJA_VACIA = ['', '']

function reglaCompleta(r) {
  if (r.tipo === 'fechas') {
    if (!r.desde || !r.hasta || r.desde > r.hasta) return false
  } else if (!r.dias?.length) {
    return false
  }
  if (r.todo_el_dia) return true
  return r.franjas?.length > 0 && r.franjas.every(([d, h]) => d && h && d !== h)
}

// Horario especial con solo los campos que se guardan (así se compara y se guarda siempre igual).
function normalizarEspecial(e) {
  if (!e) return null
  return { desde: e.desde, hasta: e.hasta, todo_el_dia: !!e.todo_el_dia, franjas: e.todo_el_dia ? [] : (e.franjas || []).map((f) => [f[0], f[1]]) }
}

function fmtHora(hhmm) {
  if (!hhmm) return '…'
  const [h, m] = hhmm.split(':').map(Number)
  const sufijo = h >= 12 ? 'p. m.' : 'a. m.'
  return `${h % 12 === 0 ? 12 : h % 12}:${String(m).padStart(2, '0')} ${sufijo}`
}

function fmtFechaLarga(iso) {
  if (!iso) return '…'
  return new Date(`${iso}T00:00:00`).toLocaleDateString('es-CO', { day: 'numeric', month: 'long', year: 'numeric' })
}

function textoHoras(r) {
  if (r.todo_el_dia) return 'las 24 horas'
  if (!r.franjas?.length) return 'sin horas definidas'
  const partes = r.franjas.map(([d, h]) => (d > h ? `de ${d} a ${h} (hasta la madrugada del día siguiente)` : `de ${d} a ${h}`))
  return partes.length > 1 ? `${partes.slice(0, -1).join(', ')} y ${partes[partes.length - 1]}` : partes[0]
}

function Fila({ titulo, resumen, abierta, onToggle, children }) {
  return (
    <div className={`asistente-ia-page__fila ${abierta ? 'asistente-ia-page__fila--abierta' : ''}`}>
      <button type="button" className="asistente-ia-page__fila-cab" aria-expanded={abierta} onClick={onToggle}>
        <span className="asistente-ia-page__fila-textos">
          <span className="asistente-ia-page__fila-titulo">{titulo}</span>
          <span className="asistente-ia-page__fila-resumen">{resumen}</span>
        </span>
        <span className="asistente-ia-page__fila-accion">{abierta ? 'Cerrar ˄' : 'Editar ›'}</span>
      </button>
      {abierta && <div className="asistente-ia-page__fila-cuerpo">{children}</div>}
    </div>
  )
}

const MODOS_RESPUESTA = [
  { key: 'ia', titulo: 'Solo agente', texto: 'Conversa sobre productos, precios y disponibilidad.', aviso_activo: false, ia_activa: true },
  { key: 'ambos', titulo: 'Bienvenida + agente', texto: 'Envía el mensaje de bienvenida y luego conversa.', aviso_activo: true, ia_activa: true },
  { key: 'aviso', titulo: 'Solo bienvenida', texto: 'Envía el mensaje de bienvenida una vez y no conversa.', aviso_activo: true, ia_activa: false },
]

const CUANDO_OPCIONES = [
  { key: 'siempre', titulo: 'Siempre encendido', texto: 'Responde a toda hora, todos los días.' },
  { key: 'horario', titulo: 'Según horario', texto: 'Solo responde en los horarios que definas.' },
  { key: 'apagado', titulo: 'Apagado', texto: 'No responde nada.' },
]

function recortar(texto, max = 70) {
  const t = (texto || '').replace(/\s+/g, ' ').trim()
  return t.length > max ? `${t.slice(0, max)}…` : t
}

const TABS = [
  { key: 'agente', label: 'Agente' },
  { key: 'creditos', label: 'Créditos' },
  { key: 'probar', label: 'Probar' },
]

const MAX_INSTRUCCIONES = 1500
const MAX_TRASPASO = 1000

const RANGOS = [
  { key: 'hoy', label: 'Hoy', dias: 1 },
  { key: '7d', label: 'Últimos 7 días', dias: 7 },
  { key: '30d', label: 'Últimos 30 días', dias: 30 },
]

function fechaISO(fecha) {
  return fecha.toISOString().slice(0, 10)
}

function fmtUsd(valor) {
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2, maximumFractionDigits: 4 }).format(valor || 0)
}

function fmtTokens(valor) {
  return new Intl.NumberFormat('es-CO').format(valor || 0)
}

function fmtFechaCorta(iso) {
  return new Date(`${iso}T00:00:00`).toLocaleDateString('es-CO', { day: '2-digit', month: 'short' })
}

const MODOS_LINEA = [
  { key: 'auto', label: 'Auto' },
  { key: 'on', label: 'Encendido' },
  { key: 'off', label: 'Apagado' },
]

function etiquetaEstadoLineas(lineas) {
  if (!lineas?.length) return ''
  const activas = lineas.filter((l) => l.activo_ahora).length
  if (activas === lineas.length) return 'Activo ahora mismo'
  if (activas === 0) return 'Apagado ahora mismo'
  return `Activo en ${activas} de ${lineas.length} líneas`
}

export default function AsistenteIAPage() {
  const { toast, showToast, hideToast } = useToast()

  const [tab, setTab] = useState('agente')
  const [filaAbierta, setFilaAbierta] = useState(null)
  const alternarFila = (k) => setFilaAbierta((a) => (a === k ? null : k))
  const [config, setConfig] = useState(null)
  const [loadingConfig, setLoadingConfig] = useState(true)
  const [generalBorrador, setGeneralBorrador] = useState(null)
  const [especialBorrador, setEspecialBorrador] = useState(null)
  const [editandoEspecial, setEditandoEspecial] = useState(false)
  const [guardandoHorario, setGuardandoHorario] = useState(false)

  const [guardandoLinea, setGuardandoLinea] = useState(null)

  const [rango, setRango] = useState('7d')
  const [uso, setUso] = useState(null)
  const [loadingUso, setLoadingUso] = useState(true)

  const [chatPrueba, setChatPrueba] = useState([])
  const [textoPrueba, setTextoPrueba] = useState('')
  const [probando, setProbando] = useState(false)
  const chatTraspasado = chatPrueba.some((m) => m.rol === 'traspaso')
  const chatFinRef = useRef(null)

  const [traspasoMensaje, setTraspasoMensaje] = useState('')
  const [guardandoTraspaso, setGuardandoTraspaso] = useState(false)
  const [imagenTraspasoUrl, setImagenTraspasoUrl] = useState(null)
  const inputImagenRef = useRef(null)

  const [mensajeAsesorBorrador, setMensajeAsesorBorrador] = useState('')
  const [mensajeCierreBorrador, setMensajeCierreBorrador] = useState('')
  const [horarioAtencionBorrador, setHorarioAtencionBorrador] = useState('')

  const [instruccionesBorrador, setInstruccionesBorrador] = useState('')
  const [guardandoInstrucciones, setGuardandoInstrucciones] = useState(false)

  const cargarConfig = useCallback(async () => {
    setLoadingConfig(true)
    try {
      const data = await obtenerConfigBot()
      setConfig(data)
      setGeneralBorrador(data.horario_general)
      setEspecialBorrador(data.horario_especial)
      setInstruccionesBorrador(data.instrucciones_extra || '')
      setTraspasoMensaje(data.traspaso_mensaje || '')
      setMensajeAsesorBorrador(data.mensaje_asesor || '')
      setMensajeCierreBorrador(data.mensaje_cierre || '')
      setHorarioAtencionBorrador(data.horario_atencion || '')
    } catch (e) {
      showToast(e.response?.data?.detail || 'No se pudo cargar la configuración del asistente', 'error')
    } finally {
      setLoadingConfig(false)
    }
  }, [])

  const cargarUso = useCallback(async (rangoKey) => {
    setLoadingUso(true)
    try {
      const dias = RANGOS.find((r) => r.key === rangoKey)?.dias || 7
      const hasta = new Date()
      const desde = new Date()
      desde.setDate(desde.getDate() - (dias - 1))
      const data = await obtenerUsoBot(fechaISO(desde), fechaISO(hasta))
      setUso(data)
    } catch (e) {
      showToast(e.response?.data?.detail || 'No se pudo cargar el gasto en IA', 'error')
    } finally {
      setLoadingUso(false)
    }
  }, [])

  useEffect(() => { cargarConfig() }, [cargarConfig])
  useEffect(() => { cargarUso(rango) }, [rango, cargarUso])

  const cambiarModoLinea = async (lineaId, modo) => {
    setGuardandoLinea(lineaId)
    try {
      const data = await cambiarOverrideLineaBot(lineaId, modo)
      setConfig(data)
    } catch (e) {
      showToast(e.response?.data?.detail || 'No se pudo actualizar la línea', 'error')
    } finally {
      setGuardandoLinea(null)
    }
  }

  const cambiarEspecial = (cambios) => setEspecialBorrador((prev) => ({ ...prev, ...cambios }))

  const crearEspecial = () => {
    setEspecialBorrador({ desde: '', hasta: '', todo_el_dia: true, franjas: [] })
    setEditandoEspecial(true)
  }

  const cancelarEspecial = () => {
    setEspecialBorrador(config.horario_especial)
    setEditandoEspecial(false)
  }

  const cambiarTodoElDia = (todo) => {
    cambiarEspecial({ todo_el_dia: todo, franjas: especialBorrador.franjas?.length ? especialBorrador.franjas : [[...FRANJA_VACIA]] })
  }

  const cambiarFranja = (k, posicion, valor) => {
    cambiarEspecial({ franjas: especialBorrador.franjas.map((f, j) => (j === k ? (posicion === 0 ? [valor, f[1]] : [f[0], valor]) : f)) })
  }

  const agregarFranja = () => cambiarEspecial({ franjas: [...especialBorrador.franjas, [...FRANJA_VACIA]] })

  const quitarFranja = (k) => cambiarEspecial({ franjas: especialBorrador.franjas.filter((_, j) => j !== k) })

  const guardarHorarioConfig = async (cambios, mensajeOk) => {
    setGuardandoHorario(true)
    try {
      const data = await actualizarConfigBot(cambios)
      setConfig(data)
      setGeneralBorrador(data.horario_general)
      setEspecialBorrador(data.horario_especial)
      setEditandoEspecial(false)
      showToast(mensajeOk, 'success')
    } catch (e) {
      showToast(e.response?.data?.detail || 'No se pudo guardar el horario', 'error')
    } finally {
      setGuardandoHorario(false)
    }
  }

  const guardarGeneral = () => guardarHorarioConfig({ horario_general: generalBorrador }, 'Horario general guardado')

  const guardarEspecial = () => guardarHorarioConfig({ horario_especial: normalizarEspecial(especialBorrador) }, 'Horario especial guardado')

  const quitarEspecial = () => {
    if (!config.horario_especial) { setEspecialBorrador(null); setEditandoEspecial(false); return }
    guardarHorarioConfig({ quitar_horario_especial: true }, 'Horario especial eliminado')
  }

  useEffect(() => {
    chatFinRef.current?.scrollIntoView({ block: 'nearest' })
  }, [chatPrueba, probando])

  const enviarPrueba = async (e) => {
    e?.preventDefault()
    const texto = textoPrueba.trim()
    if (!texto || probando) return
    const historial = [...chatPrueba, { rol: 'cliente', texto }]
    setChatPrueba(historial)
    setTextoPrueba('')
    setProbando(true)
    try {
      const data = await probarBot(historial.map(({ rol, texto: t }) => ({ rol, texto: t })))
      setChatPrueba([...historial, data.traspaso
        ? { rol: 'traspaso', texto: data.respuesta, costo: data.costo_usd }
        : { rol: 'asistente', texto: data.respuesta, costo: data.costo_usd }])
      setConfig((c) => (c ? { ...c, saldo_usd: data.saldo_usd, saldo_agotado: data.saldo_usd < c.saldo_minimo_usd } : c))
      cargarUso(rango)
    } catch (err) {
      setChatPrueba([...historial, { rol: 'error', texto: err.response?.data?.detail || 'No se pudo probar el asistente' }])
    } finally {
      setProbando(false)
    }
  }

  // Vista previa de la imagen del aviso (se pide con el token, por eso no va directo en un <img>).
  const hayImagenTraspaso = !!config?.traspaso_tiene_imagen
  useEffect(() => {
    if (!hayImagenTraspaso) return undefined
    let url = null
    let cancelado = false
    obtenerImagenTraspaso()
      .then((blob) => { if (!cancelado) { url = URL.createObjectURL(blob); setImagenTraspasoUrl(url) } })
      .catch(() => {})
    return () => { cancelado = true; if (url) URL.revokeObjectURL(url) }
  }, [hayImagenTraspaso])

  const urlImagenTraspaso = hayImagenTraspaso ? imagenTraspasoUrl : null

  const guardarTraspaso = async (cambios, mensajeOk) => {
    setGuardandoTraspaso(true)
    try {
      const data = await actualizarConfigBot(cambios)
      setConfig(data)
      setTraspasoMensaje(data.traspaso_mensaje || '')
      setMensajeAsesorBorrador(data.mensaje_asesor || '')
      setMensajeCierreBorrador(data.mensaje_cierre || '')
      setHorarioAtencionBorrador(data.horario_atencion || '')
      if (mensajeOk) showToast(mensajeOk, 'success')
    } catch (e) {
      showToast(e.response?.data?.detail || 'No se pudo guardar el traspaso', 'error')
    } finally {
      setGuardandoTraspaso(false)
    }
  }

  const elegirImagenTraspaso = async (e) => {
    const archivo = e.target.files?.[0]
    e.target.value = ''
    if (!archivo) return
    setGuardandoTraspaso(true)
    try {
      const data = await subirImagenTraspaso(archivo)
      setConfig(data)
      showToast('Imagen guardada', 'success')
    } catch (err) {
      showToast(err.response?.data?.detail || 'No se pudo subir la imagen', 'error')
    } finally {
      setGuardandoTraspaso(false)
    }
  }

  const quitarImagen = async () => {
    setGuardandoTraspaso(true)
    try {
      setConfig(await quitarImagenTraspaso())
    } catch (err) {
      showToast(err.response?.data?.detail || 'No se pudo quitar la imagen', 'error')
    } finally {
      setGuardandoTraspaso(false)
    }
  }

  const guardarInstrucciones = async () => {
    setGuardandoInstrucciones(true)
    try {
      const data = await actualizarConfigBot({ instrucciones_extra: instruccionesBorrador })
      setConfig(data)
      setInstruccionesBorrador(data.instrucciones_extra || '')
      showToast('Instrucciones guardadas', 'success')
    } catch (e) {
      showToast(e.response?.data?.detail || 'No se pudieron guardar las instrucciones', 'error')
    } finally {
      setGuardandoInstrucciones(false)
    }
  }

  const hoyISO = new Date().toLocaleDateString('en-CA')
  const especialActivoHoy = !!config?.horario_especial && config.horario_especial.desde <= hoyISO && hoyISO <= config.horario_especial.hasta
  const generalModificado = config && generalBorrador && JSON.stringify(config.horario_general) !== JSON.stringify(generalBorrador)
  const especialModificado = config && especialBorrador && JSON.stringify(normalizarEspecial(config.horario_especial)) !== JSON.stringify(normalizarEspecial(especialBorrador))
  const pctConsumido = config && Number(config.recargas_usd) > 0
    ? Math.min(100, Math.max(0, ((Number(config.recargas_usd) - Number(config.saldo_usd)) / Number(config.recargas_usd)) * 100))
    : 0
  const traspasoMensajeModificado = config && traspasoMensaje !== (config.traspaso_mensaje || '')
  const asesorModificado = config && (mensajeAsesorBorrador !== (config.mensaje_asesor || '') || mensajeCierreBorrador !== (config.mensaje_cierre || ''))
  const horarioAtencionModificado = config && horarioAtencionBorrador !== (config.horario_atencion || '')
  const instruccionesModificadas = config && instruccionesBorrador !== (config.instrucciones_extra || '')

  const maxCosto = uso ? Math.max(1e-6, ...uso.por_dia.map((d) => d.costo_usd)) : 1

  return (
    <div className="asistente-ia-page">
      <div className="asistente-ia-page__header">
        <h1 className="asistente-ia-page__title">Asistente de IA</h1>
        <span className="asistente-ia-page__subtitle">Atiende por WhatsApp</span>
      </div>

      <div className="asistente-ia-page__tabs" role="tablist" aria-label="Secciones del asistente">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            id={`asistente-tab-${t.key}`}
            aria-selected={tab === t.key}
            className={tab === t.key ? 'is-active' : ''}
            onClick={() => setTab(t.key)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'agente' && (
        <>
      {/* ── Estado ── */}
      {config && (
        <div className="asistente-ia-page__estado-linea">
          <span
            className={`asistente-ia-page__estado-badge ${
              config.lineas.every((l) => l.activo_ahora)
                ? 'asistente-ia-page__estado-badge--on'
                : config.lineas.every((l) => !l.activo_ahora)
                  ? 'asistente-ia-page__estado-badge--off'
                  : 'asistente-ia-page__estado-badge--mixto'
            }`}
          >
            {etiquetaEstadoLineas(config.lineas)}
          </span>
        </div>
      )}

        {loadingConfig || !config ? (
          <section className="asistente-ia-page__card">
            <LoadingSpinner text="Cargando configuración..." />
          </section>
        ) : (
          <>
            <section className="asistente-ia-page__card">
              <h2 className="asistente-ia-page__pregunta">¿Cuándo responde?</h2>
              <div>
                <div className="asistente-ia-page__seg-cuando" role="radiogroup" aria-label="¿Cuándo responde?">
                  {CUANDO_OPCIONES.map((o) => (
                    <button
                      key={o.key}
                      type="button"
                      role="radio"
                      aria-checked={config.cuando === o.key}
                      disabled={guardandoTraspaso}
                      className={config.cuando === o.key ? 'is-active' : ''}
                      onClick={() => config.cuando !== o.key && guardarTraspaso({ cuando: o.key }, `Listo: ${o.titulo.toLowerCase()}`)}
                    >
                      {o.titulo}
                    </button>
                  ))}
                </div>
                <p className="asistente-ia-page__hint asistente-ia-page__seg-hint">
                  {CUANDO_OPCIONES.find((o) => o.key === config.cuando)?.texto}
                </p>
              </div>

              {config.cuando === 'horario' && generalBorrador && (
                <div className="asistente-ia-page__horario-detalle">
                  <div className="asistente-ia-page__horario-cajas">
                    <div className="asistente-ia-page__caja">
                      <div className="asistente-ia-page__caja-cab">
                        <h3>Horario general</h3>
                        <button type="button" className="asistente-ia-page__btn-link asistente-ia-page__btn-link--primary" onClick={() => alternarFila('horario')}>
                          {filaAbierta === 'horario' ? 'Cerrar ˄' : 'Cambiar ›'}
                        </button>
                      </div>
                      <div className="asistente-ia-page__caja-cuerpo">
                        <strong>Lunes a sábado</strong>
                        <span>{fmtHora(config.horario_general.noche_desde)} a {fmtHora(config.horario_general.noche_hasta)}</span>
                        <strong>Domingo</strong>
                        <span>{config.horario_general.domingo_todo_dia ? `Todo el día, hasta el lunes ${fmtHora(config.horario_general.noche_hasta)}` : 'Igual que el resto de la semana'}</span>
                      </div>
                    </div>

                    <div className="asistente-ia-page__caja">
                      <div className="asistente-ia-page__caja-cab">
                        <h3>Horario especial <span className="asistente-ia-page__opcional">(opcional)</span></h3>
                        {config.horario_especial && (
                          <span className={`asistente-ia-page__etiqueta ${especialActivoHoy ? 'asistente-ia-page__etiqueta--on' : ''}`}>
                            {especialActivoHoy ? 'Activo ahora' : 'Programado'}
                          </span>
                        )}
                      </div>
                      {config.horario_especial ? (
                        <>
                          <div className="asistente-ia-page__caja-cuerpo">
                            <strong>{fmtFechaLarga(config.horario_especial.desde)} al {fmtFechaLarga(config.horario_especial.hasta)}</strong>
                            <span>{config.horario_especial.todo_el_dia ? 'Todo el día' : textoHoras(config.horario_especial)}</span>
                            <span className="asistente-ia-page__caja-nota">Manda sobre el general y se elimina solo al terminar.</span>
                          </div>
                          <div className="asistente-ia-page__especial-acciones">
                            <button type="button" className="asistente-ia-page__btn-link asistente-ia-page__btn-link--primary" onClick={() => setEditandoEspecial(true)}>Editar</button>
                            <button type="button" className="asistente-ia-page__btn-link asistente-ia-page__btn-link--peligro" disabled={guardandoHorario} onClick={quitarEspecial}>Quitar</button>
                          </div>
                        </>
                      ) : (
                        <>
                          <div className="asistente-ia-page__caja-cuerpo">
                            <span>Para vacaciones o festivos. Solo puede haber uno: manda sobre el general y se elimina solo al terminar.</span>
                          </div>
                          {!editandoEspecial && (
                            <button type="button" className="asistente-ia-page__btn-agregar" onClick={crearEspecial}>+ Crear horario especial</button>
                          )}
                        </>
                      )}
                    </div>
                  </div>

                    {filaAbierta === 'horario' && (
                      <div className="asistente-ia-page__regla">
                        <div className="asistente-ia-page__regla-filas">
                          <div className="asistente-ia-page__regla-fila">
                            <span className="asistente-ia-page__regla-etiqueta">Lunes a sábado</span>
                            <div className="asistente-ia-page__regla-control">
                              <div className="asistente-ia-page__fila-campos">
                                <span>Desde</span>
                                <input type="time" value={generalBorrador.noche_desde} onChange={(e) => setGeneralBorrador({ ...generalBorrador, noche_desde: e.target.value })} aria-label="Hora inicial" />
                                <span>hasta las</span>
                                <input type="time" value={generalBorrador.noche_hasta} onChange={(e) => setGeneralBorrador({ ...generalBorrador, noche_hasta: e.target.value })} aria-label="Hora final" />
                                <span className="asistente-ia-page__hint">del día siguiente</span>
                              </div>
                            </div>
                          </div>
                          <div className="asistente-ia-page__regla-fila">
                            <span className="asistente-ia-page__regla-etiqueta">Domingo</span>
                            <div className="asistente-ia-page__regla-control">
                              <label className="asistente-ia-page__check">
                                <input type="checkbox" checked={generalBorrador.domingo_todo_dia} onChange={(e) => setGeneralBorrador({ ...generalBorrador, domingo_todo_dia: e.target.checked })} />
                                <span>Todo el día, hasta el lunes a las {fmtHora(generalBorrador.noche_hasta)}</span>
                              </label>
                            </div>
                          </div>
                        </div>
                        <div className="asistente-ia-page__horario-acciones">
                          <span />
                          <button
                            type="button"
                            className="asistente-ia-page__btn-guardar"
                            disabled={!generalModificado || guardandoHorario || !generalBorrador.noche_desde || !generalBorrador.noche_hasta || generalBorrador.noche_desde === generalBorrador.noche_hasta}
                            onClick={guardarGeneral}
                          >
                            {guardandoHorario ? 'Guardando...' : 'Guardar horario general'}
                          </button>
                        </div>
                      </div>
                    )}
                    {especialBorrador && editandoEspecial && (
                      <div className="asistente-ia-page__regla">
                        <div className="asistente-ia-page__regla-filas">
                          <div className="asistente-ia-page__regla-fila">
                            <span className="asistente-ia-page__regla-etiqueta">Fechas</span>
                            <div className="asistente-ia-page__regla-control">
                              <div className="asistente-ia-page__fila-campos">
                                <span>Desde</span>
                                <input type="date" value={especialBorrador.desde || ''} max={especialBorrador.hasta || undefined} onChange={(e) => cambiarEspecial({ desde: e.target.value })} aria-label="Fecha inicial" />
                                <span>hasta</span>
                                <input type="date" value={especialBorrador.hasta || ''} min={especialBorrador.desde || undefined} onChange={(e) => cambiarEspecial({ hasta: e.target.value })} aria-label="Fecha final" />
                              </div>
                            </div>
                          </div>
                          <div className="asistente-ia-page__regla-fila">
                            <span className="asistente-ia-page__regla-etiqueta">Horas</span>
                            <div className="asistente-ia-page__regla-control">
                              <div className="asistente-ia-page__segmento" role="group" aria-label="Horas">
                                {[[true, 'Todo el día'], [false, 'Franjas horarias']].map(([val, label]) => (
                                  <button
                                    key={label}
                                    type="button"
                                    aria-pressed={!!especialBorrador.todo_el_dia === val}
                                    className={!!especialBorrador.todo_el_dia === val ? 'is-active' : ''}
                                    onClick={() => !!especialBorrador.todo_el_dia !== val && cambiarTodoElDia(val)}
                                  >
                                    {label}
                                  </button>
                                ))}
                              </div>
                              {!especialBorrador.todo_el_dia && (
                                <div className="asistente-ia-page__franjas">
                                  {especialBorrador.franjas.map((f, k) => (
                                    <div key={k} className="asistente-ia-page__fila-campos">
                                      <span>Desde</span>
                                      <input type="time" value={f[0]} onChange={(e) => cambiarFranja(k, 0, e.target.value)} aria-label="Hora inicial" />
                                      <span>hasta</span>
                                      <input type="time" value={f[1]} onChange={(e) => cambiarFranja(k, 1, e.target.value)} aria-label="Hora final" />
                                      {especialBorrador.franjas.length > 1 && (
                                        <button type="button" className="asistente-ia-page__horario-rango-quitar" onClick={() => quitarFranja(k)} title="Quitar franja" aria-label="Quitar franja">×</button>
                                      )}
                                    </div>
                                  ))}
                                  <button type="button" className="asistente-ia-page__btn-link asistente-ia-page__btn-link--primary" onClick={agregarFranja}>
                                    + Agregar otra franja
                                  </button>
                                </div>
                              )}
                            </div>
                          </div>
                        </div>
                        <div className="asistente-ia-page__horario-acciones">
                          <button type="button" className="asistente-ia-page__btn-secundario" disabled={guardandoHorario} onClick={cancelarEspecial}>
                            Cancelar
                          </button>
                          <button
                            type="button"
                            className="asistente-ia-page__btn-guardar"
                            disabled={!especialModificado || guardandoHorario || !reglaCompleta({ tipo: 'fechas', ...especialBorrador })}
                            onClick={guardarEspecial}
                          >
                            {guardandoHorario ? 'Guardando...' : 'Guardar'}
                          </button>
                        </div>
                      </div>
                    )}
                </div>
              )}
            </section>

            <section className="asistente-ia-page__card">
              <h2 className="asistente-ia-page__pregunta">¿Qué hace el asistente cuando escribe un cliente?</h2>
              <div className="asistente-ia-page__modos" role="radiogroup">
                {MODOS_RESPUESTA.map((m) => {
                  const activo = config.aviso_activo === m.aviso_activo && config.ia_activa === m.ia_activa
                  return (
                    <button
                      key={m.key}
                      type="button"
                      role="radio"
                      aria-checked={activo}
                      disabled={guardandoTraspaso}
                      className={`asistente-ia-page__modo ${activo ? 'asistente-ia-page__modo--activo' : ''}`}
                      onClick={() => !activo && guardarTraspaso(
                        { aviso_activo: m.aviso_activo, ia_activa: m.ia_activa },
                        `Listo: ${m.titulo.toLowerCase()}`,
                      )}
                    >
                      <span className="asistente-ia-page__modo-titulo">{m.titulo}</span>
                      <span className="asistente-ia-page__modo-texto">{m.texto}</span>
                    </button>
                  )
                })}
              </div>
              {!config.aviso_activo && !config.ia_activa && (
                <p className="asistente-ia-page__alerta asistente-ia-page__alerta--aviso">
                  No hay ninguna opción elegida: el asistente no escribirá nada. Elige una de arriba.
                </p>
              )}
            </section>


            <Fila
              titulo="Mensaje de bienvenida"
              resumen={
                !config.aviso_activo ? 'Desactivado (imagen y texto opcionales)' :
                [config.traspaso_tiene_imagen ? 'Imagen' : null, config.traspaso_mensaje ? `«${recortar(config.traspaso_mensaje)}»` : null]
                  .filter(Boolean).join(' + ') || 'Sin configurar'
              }
              abierta={filaAbierta === 'aviso'}
              onToggle={() => alternarFila('aviso')}
            >
            <div className="asistente-ia-page__fila-contenido">
              <div className="asistente-ia-page__aviso">
                <input ref={inputImagenRef} type="file" accept="image/png,image/jpeg" hidden onChange={elegirImagenTraspaso} />
                {urlImagenTraspaso ? (
                  <div className="asistente-ia-page__miniatura">
                    <img src={urlImagenTraspaso} alt="Imagen del aviso" />
                    <div className="asistente-ia-page__miniatura-acciones">
                      <button type="button" title="Cambiar imagen" aria-label="Cambiar imagen" disabled={guardandoTraspaso} onClick={() => inputImagenRef.current?.click()}>
                        <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 20h9" /><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4 12.5-12.5z" /></svg>
                      </button>
                      <button type="button" title="Eliminar imagen" aria-label="Eliminar imagen" className="is-peligro" disabled={guardandoTraspaso} onClick={quitarImagen}>
                        <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 6h18" /><path d="M8 6V4h8v2" /><path d="M19 6l-1 14H6L5 6" /><path d="M10 11v6M14 11v6" /></svg>
                      </button>
                    </div>
                  </div>
                ) : (
                  <button type="button" className="asistente-ia-page__miniatura asistente-ia-page__miniatura--subir" disabled={guardandoTraspaso} onClick={() => inputImagenRef.current?.click()} title="PNG o JPG, hasta 5 MB">
                    <span aria-hidden="true">+</span>
                    Subir imagen
                  </button>
                )}

                <div className="asistente-ia-page__aviso-texto">
                  <textarea
                    className="asistente-ia-page__textarea"
                    rows={4}
                    maxLength={MAX_TRASPASO}
                    placeholder="Ej: Bienvenido a Electromanfer. Atendemos de lunes a sábado de 7:00 a. m. a 6:00 p. m. Escríbenos qué producto buscas."
                    value={traspasoMensaje}
                    onChange={(e) => setTraspasoMensaje(e.target.value)}
                  />
                  <span className="asistente-ia-page__hint">Si quieres que el cliente vea tus horarios de atención, escríbelos aquí.</span>
                  <div className="asistente-ia-page__instrucciones-acciones">
                    <span className="asistente-ia-page__contador">{traspasoMensaje.length}/{MAX_TRASPASO}</span>
                    <button
                      type="button"
                      className="asistente-ia-page__btn-guardar"
                      disabled={!traspasoMensajeModificado || guardandoTraspaso}
                      onClick={() => guardarTraspaso({ traspaso_mensaje: traspasoMensaje }, 'Mensaje guardado')}
                    >
                      {guardandoTraspaso ? 'Guardando...' : 'Guardar mensaje'}
                    </button>
                  </div>
                </div>
              </div>

            </div>
            </Fila>

            <Fila
              titulo="Cómo habla"
              resumen={config.instrucciones_extra ? recortar(config.instrucciones_extra) : 'Tono normal, sin indicaciones extra (opcional)'}
              abierta={filaAbierta === 'habla'}
              onToggle={() => alternarFila('habla')}
            >
            <div className="asistente-ia-page__fila-contenido">
              <p className="asistente-ia-page__hint">
                Tono, promociones vigentes o aclaraciones del negocio. Las reglas de seguridad (no inventar
                precios ni descuentos) están fijas y esto no las puede pisar.
              </p>
              <textarea
                className="asistente-ia-page__textarea"
                rows={4}
                maxLength={MAX_INSTRUCCIONES}
                placeholder='Ej: "Este mes hay 10% de descuento en herramientas eléctricas, mencionalo si preguntan por ese tipo de producto." o "Contamos con domicilio gratis en Pereira."'
                value={instruccionesBorrador}
                onChange={(e) => setInstruccionesBorrador(e.target.value)}
              />
              <div className="asistente-ia-page__instrucciones-acciones">
                <span className="asistente-ia-page__contador">{instruccionesBorrador.length}/{MAX_INSTRUCCIONES}</span>
                <button
                  type="button"
                  className="asistente-ia-page__btn-guardar"
                  disabled={!instruccionesModificadas || guardandoInstrucciones}
                  onClick={guardarInstrucciones}
                >
                  {guardandoInstrucciones ? 'Guardando...' : 'Guardar instrucciones'}
                </button>
              </div>
            </div>
            </Fila>

            <Fila
              titulo="Horario de atención"
              resumen={config.horario_atencion ? recortar(config.horario_atencion) : 'Sin definir: el agente dice que un asesor lo confirma'}
              abierta={filaAbierta === 'atencion'}
              onToggle={() => alternarFila('atencion')}
            >
              <div className="asistente-ia-page__fila-contenido">
                <p className="asistente-ia-page__hint">
                  Cuándo atienden los asesores. Es el único horario que el agente le dirá al cliente si pregunta; no inventa otros.
                </p>
                <textarea
                  className="asistente-ia-page__textarea"
                  rows={3}
                  maxLength={500}
                  placeholder="Ej: Lunes a viernes de 7:00 a. m. a 6:00 p. m.; sábados de 8:00 a. m. a 1:00 p. m."
                  value={horarioAtencionBorrador}
                  onChange={(e) => setHorarioAtencionBorrador(e.target.value)}
                />
                <div className="asistente-ia-page__instrucciones-acciones">
                  <span className="asistente-ia-page__contador">{horarioAtencionBorrador.length}/500</span>
                  <button
                    type="button"
                    className="asistente-ia-page__btn-guardar"
                    disabled={!horarioAtencionModificado || guardandoTraspaso}
                    onClick={() => guardarTraspaso({ horario_atencion: horarioAtencionBorrador }, 'Horario guardado')}
                  >
                    {guardandoTraspaso ? 'Guardando...' : 'Guardar horario'}
                  </button>
                </div>
              </div>
            </Fila>

            <Fila
              titulo="Mensajes de despedida"
              resumen="Cuando pide un asesor y cuando se despide por mensajes sin sentido"
              abierta={filaAbierta === 'despedida'}
              onToggle={() => alternarFila('despedida')}
            >
              <div className="asistente-ia-page__fila-contenido">
                <p className="asistente-ia-page__hint">
                  En los dos casos el asistente se apaga en ese chat y no vuelve a contestar. Se reactiva desde el chat de WhatsApp.
                </p>
                <label className="asistente-ia-page__campo">
                  <span className="asistente-ia-page__aviso-etiqueta">Cuando el cliente pide un asesor</span>
                  <textarea
                    className="asistente-ia-page__textarea"
                    rows={2}
                    maxLength={500}
                    value={mensajeAsesorBorrador}
                    onChange={(e) => setMensajeAsesorBorrador(e.target.value)}
                  />
                </label>
                <label className="asistente-ia-page__campo">
                  <span className="asistente-ia-page__aviso-etiqueta">Cuando escribe cosas sin sentido o satura el chat</span>
                  <textarea
                    className="asistente-ia-page__textarea"
                    rows={3}
                    maxLength={500}
                    value={mensajeCierreBorrador}
                    onChange={(e) => setMensajeCierreBorrador(e.target.value)}
                  />
                </label>
                <div className="asistente-ia-page__instrucciones-acciones">
                  <span />
                  <button
                    type="button"
                    className="asistente-ia-page__btn-guardar"
                    disabled={!asesorModificado || guardandoTraspaso}
                    onClick={() => guardarTraspaso({ mensaje_asesor: mensajeAsesorBorrador, mensaje_cierre: mensajeCierreBorrador }, 'Mensajes guardados')}
                  >
                    {guardandoTraspaso ? 'Guardando...' : 'Guardar mensajes'}
                  </button>
                </div>
              </div>
            </Fila>

            <Fila
              titulo="Líneas de WhatsApp"
              resumen={config.lineas.map((l) => `${l.nombre}: ${l.modo === 'auto' ? 'sigue la configuración' : l.modo === 'on' ? 'siempre encendida' : 'apagada'}`).join(' · ')}
              abierta={filaAbierta === 'lineas'}
              onToggle={() => alternarFila('lineas')}
            >
              <div className="asistente-ia-page__fila-contenido">
                <p className="asistente-ia-page__hint">
                  Por defecto todas las líneas siguen lo que elegiste arriba. Aquí puedes encender o apagar una línea puntual.
                </p>
                {config.lineas.map((linea) => (
                  <div key={linea.id} className="asistente-ia-page__estado-popover-linea">
                    <span>
                      {linea.nombre}
                      <span className="asistente-ia-page__estado-popover-hint">{linea.activo_ahora ? ' (respondiendo ahora)' : ' (sin responder ahora)'}</span>
                    </span>
                    <div className="asistente-ia-page__modo-linea" role="group">
                      {MODOS_LINEA.map((m) => (
                        <button
                          key={m.key}
                          type="button"
                          className={`asistente-ia-page__modo-btn ${linea.modo === m.key ? `asistente-ia-page__modo-btn--activo asistente-ia-page__modo-btn--${m.key}` : ''}`}
                          disabled={guardandoLinea === linea.id}
                          onClick={() => linea.modo !== m.key && cambiarModoLinea(linea.id, m.key)}
                        >
                          {m.label}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </Fila>
          </>
        )}
        </>
      )}

      {tab === 'creditos' && (
        <>
          <section className="asistente-ia-page__card">
            <div className="asistente-ia-page__card-header">
              <h2>Saldo del asistente</h2>
            </div>
            {loadingConfig || !config ? (
              <LoadingSpinner text="Cargando saldo..." />
            ) : (
              <>
            <div className="asistente-ia-page__control-block">
              <p className="asistente-ia-page__control-label">Saldo del asistente</p>
              <div className="asistente-ia-page__saldo-row">
                <span className="asistente-ia-page__saldo-valor">{fmtUsd(config.saldo_usd)}</span>
                <span className="asistente-ia-page__saldo-detalle">
                  de {fmtUsd(config.recargas_usd)} recargados · {fmtUsd(Number(config.recargas_usd) - Number(config.saldo_usd))} consumidos
                </span>
              </div>
              <div
                className="asistente-ia-page__saldo-barra"
                role="img"
                aria-label={`${Math.round(pctConsumido)}% del saldo consumido`}
              >
                <div
                  className={`asistente-ia-page__saldo-barra-fill ${config.saldo_agotado ? 'is-agotado' : ''}`}
                  style={{ width: `${pctConsumido}%` }}
                />
              </div>
              <p className="asistente-ia-page__hint">
                Cuando el saldo baje de {fmtUsd(config.saldo_minimo_usd)}, el asistente se apaga automáticamente
                en todas las líneas sin importar el horario. Para recargar, comunícate con el equipo que
                administra el servicio.
              </p>
              {config.saldo_agotado && (
                <p className="asistente-ia-page__alerta">⚠ El asistente está apagado porque el saldo bajó de {fmtUsd(config.saldo_minimo_usd)}.</p>
              )}
            </div>
              </>
            )}
          </section>

      {/* ── Reporte: cuánto se ha gastado en el asistente ── */}
      <section className="asistente-ia-page__card">
        <div className="asistente-ia-page__card-header">
          <h2>Créditos de IA gastados</h2>
          <div className="asistente-ia-page__rango-selector">
            {RANGOS.map((r) => (
              <button
                key={r.key}
                type="button"
                className={`asistente-ia-page__rango-btn ${rango === r.key ? 'is-active' : ''}`}
                onClick={() => setRango(r.key)}
              >
                {r.label}
              </button>
            ))}
          </div>
        </div>

        {loadingUso ? (
          <LoadingSpinner text="Cargando gasto en IA..." />
        ) : (
          <>
            <div className="asistente-ia-page__totales">
              <div className="asistente-ia-page__total-card">
                <span className="asistente-ia-page__total-label">Costo estimado</span>
                <span className="asistente-ia-page__total-valor">{fmtUsd(uso?.total_usd)}</span>
              </div>
              <div className="asistente-ia-page__total-card">
                <span className="asistente-ia-page__total-label">Tokens de entrada</span>
                <span className="asistente-ia-page__total-valor">{fmtTokens(uso?.total_tokens_entrada)}</span>
              </div>
              <div className="asistente-ia-page__total-card">
                <span className="asistente-ia-page__total-label">Tokens de salida</span>
                <span className="asistente-ia-page__total-valor">{fmtTokens(uso?.total_tokens_salida)}</span>
              </div>
            </div>

            {uso?.por_dia?.length ? (
              <div className="asistente-ia-page__grafico">
                {uso.por_dia.map((dia) => (
                  <div key={dia.fecha} className="asistente-ia-page__barra-fila">
                    <span className="asistente-ia-page__barra-fecha">{fmtFechaCorta(dia.fecha)}</span>
                    <div className="asistente-ia-page__barra-track">
                      <div className="asistente-ia-page__barra-fill" style={{ width: `${Math.max(2, (dia.costo_usd / maxCosto) * 100)}%` }} />
                    </div>
                    <span className="asistente-ia-page__barra-valor">{fmtUsd(dia.costo_usd)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="asistente-ia-page__hint">Sin gasto registrado en este rango.</p>
            )}
          </>
        )}
      </section>
        </>
      )}

      {tab === 'probar' && (
        <>
      {/* ── Probar el asistente ── */}
      <section className="asistente-ia-page__card">
        <div className="asistente-ia-page__card-header">
          <h2>Probar el asistente</h2>
          {chatPrueba.length > 0 && (
            <button type="button" className="asistente-ia-page__btn-link" onClick={() => setChatPrueba([])}>
              Limpiar conversación
            </button>
          )}
        </div>
        <p className="asistente-ia-page__hint">
          Escríbele como si fueras un cliente. Usa las mismas instrucciones que en WhatsApp, pero no envía nada
          a nadie y funciona aunque esté fuera de horario. Cada respuesta gasta un poco de saldo.
        </p>
        {config && !config.ia_activa && (
          <p className="asistente-ia-page__alerta asistente-ia-page__alerta--aviso">
            Esta prueba siempre usa el agente. Hoy las respuestas del agente están apagadas en WhatsApp, así que
            los clientes reales solo reciben el aviso.
          </p>
        )}
        <div className="asistente-ia-page__prueba" aria-live="polite">
          {chatPrueba.length === 0 && (
            <p className="asistente-ia-page__prueba-vacio">Ej: «Hola, ¿tienen taladros?» o «¿Hacen domicilios en Pereira?»</p>
          )}
          {chatPrueba.map((m, i) => (
            <div key={i} className={`asistente-ia-page__burbuja asistente-ia-page__burbuja--${m.rol}`}>
              {m.rol === 'traspaso' && (
                <>
                  <strong>El asistente pasó el chat a un asesor</strong>
                  {urlImagenTraspaso && <img src={urlImagenTraspaso} alt="Imagen del aviso" onLoad={() => chatFinRef.current?.scrollIntoView({ block: 'nearest' })} />}
                </>
              )}
              {m.texto && <span>{m.texto}</span>}
              {m.rol === 'traspaso' && <em>En WhatsApp real, el asistente se apagaría en este chat desde aquí.</em>}
              {m.costo != null && <small>{fmtUsd(m.costo)}</small>}
            </div>
          ))}
          {probando && <div className="asistente-ia-page__burbuja asistente-ia-page__burbuja--asistente">Escribiendo…</div>}
          <div ref={chatFinRef} />
        </div>
        <form className="asistente-ia-page__prueba-form" onSubmit={enviarPrueba}>
          <input
            type="text"
            value={textoPrueba}
            maxLength={1000}
            disabled={chatTraspasado}
            placeholder={chatTraspasado ? 'Chat pasado a un asesor: limpia la conversación para probar de nuevo' : 'Escribe un mensaje como cliente…'}
            aria-label="Mensaje de prueba"
            onChange={(e) => setTextoPrueba(e.target.value)}
          />
          <button type="submit" className="asistente-ia-page__btn-guardar" disabled={probando || chatTraspasado || !textoPrueba.trim()}>
            Enviar
          </button>
        </form>
      </section>
        </>
      )}

      <Toast {...toast} onClose={hideToast} />
    </div>
  )
}
