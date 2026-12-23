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
const DIAS = [
  { n: 0, letra: 'L', nombre: 'Lunes', plural: 'lunes' },
  { n: 1, letra: 'M', nombre: 'Martes', plural: 'martes' },
  { n: 2, letra: 'X', nombre: 'Miércoles', plural: 'miércoles' },
  { n: 3, letra: 'J', nombre: 'Jueves', plural: 'jueves' },
  { n: 4, letra: 'V', nombre: 'Viernes', plural: 'viernes' },
  { n: 5, letra: 'S', nombre: 'Sábado', plural: 'sábados' },
  { n: 6, letra: 'D', nombre: 'Domingo', plural: 'domingos' },
]

const FRANJA_VACIA = ['', '']

// Una regla nueva empieza en blanco: el usuario elige días, fechas y horas.
function reglaNueva() {
  return { tipo: 'siempre', dias: [], todo_el_dia: false, franjas: [[...FRANJA_VACIA]] }
}

function reglaCompleta(r) {
  if (r.tipo === 'fechas') {
    if (!r.desde || !r.hasta || r.desde > r.hasta) return false
  } else if (!r.dias?.length) {
    return false
  }
  if (r.todo_el_dia) return true
  return r.franjas?.length > 0 && r.franjas.every(([d, h]) => d && h && d !== h)
}

// Deja la regla con solo los campos que corresponden a su tipo (así se
// compara y se guarda siempre igual).
function normalizarRegla(r) {
  const base = r.tipo === 'fechas'
    ? { tipo: 'fechas', desde: r.desde, hasta: r.hasta }
    : { tipo: 'siempre', dias: [...(r.dias || [])].sort((x, y) => x - y) }
  return { ...base, todo_el_dia: !!r.todo_el_dia, franjas: r.todo_el_dia ? [] : (r.franjas || []).map((f) => [f[0], f[1]]) }
}

function fmtFechaLarga(iso) {
  if (!iso) return '…'
  return new Date(`${iso}T00:00:00`).toLocaleDateString('es-CO', { day: 'numeric', month: 'long', year: 'numeric' })
}

function textoDias(dias) {
  const ds = [...dias].sort((a, b) => a - b)
  if (ds.length === 7) return 'todos los días'
  const seguidos = ds.every((d, i) => i === 0 || d === ds[i - 1] + 1)
  if (ds.length >= 3 && seguidos) return `de ${DIAS[ds[0]].plural.replace(/s$/, '')} a ${DIAS[ds[ds.length - 1]].plural.replace(/s$/, '')}`
  const nombres = ds.map((d) => DIAS[d].plural)
  return nombres.length > 1 ? `${nombres.slice(0, -1).join(', ')} y ${nombres[nombres.length - 1]}` : nombres[0]
}

function textoHoras(r) {
  if (r.todo_el_dia) return 'las 24 horas'
  if (!r.franjas?.length) return 'sin horas definidas'
  const partes = r.franjas.map(([d, h]) => (d > h ? `de ${d} a ${h} (hasta la madrugada del día siguiente)` : `de ${d} a ${h}`))
  return partes.length > 1 ? `${partes.slice(0, -1).join(', ')} y ${partes[partes.length - 1]}` : partes[0]
}

function resumenRegla(r) {
  if (!reglaCompleta(r)) return r.tipo === 'fechas' ? 'Completa las fechas y las horas.' : 'Marca los días y completa las horas.'
  if (r.tipo === 'fechas') {
    return `Del ${fmtFechaLarga(r.desde)} al ${fmtFechaLarga(r.hasta)}, todos los días, ${textoHoras(r)}.`
  }
  if (!r.dias?.length) return 'Elige al menos un día de la semana.'
  const dias = textoDias(r.dias)
  return `${dias.charAt(0).toUpperCase()}${dias.slice(1)}, ${textoHoras(r)}.`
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
  const [config, setConfig] = useState(null)
  const [loadingConfig, setLoadingConfig] = useState(true)
  const [guardandoEstado, setGuardandoEstado] = useState(false)
  const [reglas, setReglas] = useState(null)
  const [guardandoHorario, setGuardandoHorario] = useState(false)

  const [mostrarLineas, setMostrarLineas] = useState(false)
  const [guardandoLinea, setGuardandoLinea] = useState(null)
  const estadoRef = useRef(null)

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

  const [instruccionesBorrador, setInstruccionesBorrador] = useState('')
  const [guardandoInstrucciones, setGuardandoInstrucciones] = useState(false)

  const cargarConfig = useCallback(async () => {
    setLoadingConfig(true)
    try {
      const data = await obtenerConfigBot()
      setConfig(data)
      setReglas(data.horario_reglas)
      setInstruccionesBorrador(data.instrucciones_extra || '')
      setTraspasoMensaje(data.traspaso_mensaje || '')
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

  useEffect(() => {
    if (!mostrarLineas) return
    const cerrarSiEsAfuera = (e) => {
      if (estadoRef.current && !estadoRef.current.contains(e.target)) setMostrarLineas(false)
    }
    document.addEventListener('mousedown', cerrarSiEsAfuera)
    return () => document.removeEventListener('mousedown', cerrarSiEsAfuera)
  }, [mostrarLineas])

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

  const cambiarHorarioActivo = async (activo) => {
    setGuardandoEstado(true)
    try {
      const data = await actualizarConfigBot({ horario_activo: activo })
      setConfig(data)
    } catch (e) {
      showToast(e.response?.data?.detail || 'No se pudo actualizar el horario automático', 'error')
    } finally {
      setGuardandoEstado(false)
    }
  }

  const cambiarRegla = (i, cambios) => {
    setReglas((prev) => prev.map((r, k) => (k === i ? { ...r, ...cambios } : r)))
  }

  const cambiarTipoRegla = (i, tipo) => {
    cambiarRegla(i, tipo === 'fechas'
      ? { tipo, desde: reglas[i].desde || '', hasta: reglas[i].hasta || '' }
      : { tipo, dias: reglas[i].dias || [] })
  }

  const alternarDia = (i, dia) => {
    const dias = reglas[i].dias || []
    cambiarRegla(i, { dias: dias.includes(dia) ? dias.filter((d) => d !== dia) : [...dias, dia] })
  }

  const cambiarTodoElDia = (i, todo) => {
    const franjas = reglas[i].franjas?.length ? reglas[i].franjas : [[...FRANJA_VACIA]]
    cambiarRegla(i, { todo_el_dia: todo, franjas })
  }

  const cambiarFranja = (i, k, posicion, valor) => {
    cambiarRegla(i, { franjas: reglas[i].franjas.map((f, j) => (j === k ? (posicion === 0 ? [valor, f[1]] : [f[0], valor]) : f)) })
  }

  const agregarFranja = (i) => cambiarRegla(i, { franjas: [...reglas[i].franjas, [...FRANJA_VACIA]] })

  const quitarFranja = (i, k) => cambiarRegla(i, { franjas: reglas[i].franjas.filter((_, j) => j !== k) })

  const agregarRegla = () => setReglas((prev) => [...prev, reglaNueva()])

  const quitarRegla = (i) => setReglas((prev) => prev.filter((_, k) => k !== i))

  const guardarHorario = async () => {
    setGuardandoHorario(true)
    try {
      const data = await actualizarConfigBot({ horario_reglas: reglas.map(normalizarRegla) })
      setConfig(data)
      setReglas(data.horario_reglas)
      showToast('Horario guardado', 'success')
    } catch (e) {
      showToast(e.response?.data?.detail || 'No se pudo guardar el horario', 'error')
    } finally {
      setGuardandoHorario(false)
    }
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
      showToast(data.traspaso_activo ? 'Imagen guardada' : 'Imagen guardada. Falta activar «Pasar con un asesor» para que se envíe.', 'success')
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

  const horarioModificado = config && reglas && JSON.stringify(config.horario_reglas.map(normalizarRegla)) !== JSON.stringify(reglas.map(normalizarRegla))
  const pctConsumido = config && Number(config.recargas_usd) > 0
    ? Math.min(100, Math.max(0, ((Number(config.recargas_usd) - Number(config.saldo_usd)) / Number(config.recargas_usd)) * 100))
    : 0
  const traspasoMensajeModificado = config && traspasoMensaje !== (config.traspaso_mensaje || '')
  const instruccionesModificadas = config && instruccionesBorrador !== (config.instrucciones_extra || '')

  const maxCosto = uso ? Math.max(1e-6, ...uso.por_dia.map((d) => d.costo_usd)) : 1

  return (
    <div className="asistente-ia-page">
      <div className="asistente-ia-page__header">
        <h1 className="asistente-ia-page__title">Asistente de IA</h1>
        <span className="asistente-ia-page__subtitle">WhatsApp fuera de horario</span>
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
      {/* ── Control del asistente ── */}
      <section className="asistente-ia-page__card">
        <div className="asistente-ia-page__card-header">
          <h2>Control del asistente</h2>
          {config && (
            <div className="asistente-ia-page__estado-wrap" ref={estadoRef}>
              <button
                type="button"
                className={`asistente-ia-page__estado-badge asistente-ia-page__estado-badge--btn ${
                  config.lineas.every((l) => l.activo_ahora)
                    ? 'asistente-ia-page__estado-badge--on'
                    : config.lineas.every((l) => !l.activo_ahora)
                      ? 'asistente-ia-page__estado-badge--off'
                      : 'asistente-ia-page__estado-badge--mixto'
                }`}
                onClick={() => setMostrarLineas((v) => !v)}
              >
                {etiquetaEstadoLineas(config.lineas)}
              </button>
              {mostrarLineas && (
                <div className="asistente-ia-page__estado-popover">
                  <p className="asistente-ia-page__estado-popover-titulo">Control manual por línea</p>
                  {config.lineas.map((linea) => (
                    <div key={linea.id} className="asistente-ia-page__estado-popover-linea">
                      <span>
                        {linea.nombre}
                        {linea.modo === 'auto' && (
                          <span className="asistente-ia-page__estado-popover-hint">
                            {linea.activo_ahora ? ' (en horario)' : ' (fuera de horario)'}
                          </span>
                        )}
                        {linea.modo === 'on' && !linea.activo_ahora && (
                          <span className="asistente-ia-page__estado-popover-hint"> (sin saldo)</span>
                        )}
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
              )}
            </div>
          )}
        </div>

        <p className="asistente-ia-page__hint">
          Aquí se prende o apaga el asistente en cada línea de WhatsApp. Más abajo se configura cuándo responde
          solo, qué hace cuando un cliente pide una persona y cómo habla.
        </p>
      </section>

        {loadingConfig || !config ? (
          <section className="asistente-ia-page__card">
            <LoadingSpinner text="Cargando configuración..." />
          </section>
        ) : (
          <>
            <section className="asistente-ia-page__card">
              <div className="asistente-ia-page__card-header">
                <h2>Horario automático</h2>
                <label className="asistente-ia-page__toggle-inline">
                  <span>{config.horario_activo ? 'Activado' : 'Desactivado'}</span>
                  <input
                    type="checkbox"
                    checked={config.horario_activo}
                    disabled={guardandoEstado}
                    onChange={(e) => cambiarHorarioActivo(e.target.checked)}
                  />
                </label>
              </div>
              <p className="asistente-ia-page__hint">
                Cada regla dice cuándo responde el asistente por sí solo. «Siempre» se repite cada semana en los
                días que marques; «Entre fechas» aplica solo en ese período, todos los días. Si varias reglas
                coinciden, basta con que una aplique.
              </p>

              <div className="asistente-ia-page__reglas">
                {reglas && reglas.length === 0 && (
                  <p className="asistente-ia-page__hint">Todavía no hay reglas: el asistente no responde solo en ningún horario. Agrega una para empezar.</p>
                )}
                {reglas && reglas.map((regla, i) => (
                  <div key={i} className="asistente-ia-page__regla">
                    <div className="asistente-ia-page__regla-header">
                      <span className="asistente-ia-page__regla-titulo">Regla {i + 1}</span>
                      <button type="button" className="asistente-ia-page__btn-link" onClick={() => quitarRegla(i)}>
                        Eliminar regla
                      </button>
                    </div>

                    <div className="asistente-ia-page__regla-cuerpo">
                      <div className="asistente-ia-page__regla-col">
                        <p className="asistente-ia-page__regla-label">1 · ¿Cuándo aplica?</p>
                        <div className="asistente-ia-page__segmento" role="group" aria-label="Período">
                          {[['siempre', 'Siempre'], ['fechas', 'Entre fechas']].map(([key, label]) => (
                            <button
                              key={key}
                              type="button"
                              aria-pressed={regla.tipo === key}
                              className={regla.tipo === key ? 'is-active' : ''}
                              onClick={() => regla.tipo !== key && cambiarTipoRegla(i, key)}
                            >
                              {label}
                            </button>
                          ))}
                        </div>

                        {regla.tipo === 'fechas' ? (
                          <div className="asistente-ia-page__fila-campos">
                            <span>Desde</span>
                            <input type="date" value={regla.desde || ''} max={regla.hasta || undefined} onChange={(e) => cambiarRegla(i, { desde: e.target.value })} aria-label="Fecha inicial" />
                            <span>hasta</span>
                            <input type="date" value={regla.hasta || ''} min={regla.desde || undefined} onChange={(e) => cambiarRegla(i, { hasta: e.target.value })} aria-label="Fecha final" />
                          </div>
                        ) : (
                          <>
                            <p className="asistente-ia-page__regla-label asistente-ia-page__regla-label--sep">2 · ¿Qué días de la semana?</p>
                            <div className="asistente-ia-page__dias" role="group" aria-label="Días de la semana">
                              {DIAS.map((d) => (
                                <button
                                  key={d.n}
                                  type="button"
                                  title={d.nombre}
                                  aria-label={d.nombre}
                                  aria-pressed={regla.dias?.includes(d.n)}
                                  className={regla.dias?.includes(d.n) ? 'is-active' : ''}
                                  onClick={() => alternarDia(i, d.n)}
                                >
                                  {d.letra}
                                </button>
                              ))}
                            </div>
                          </>
                        )}
                      </div>

                      <div className="asistente-ia-page__regla-col">
                        <p className="asistente-ia-page__regla-label">{regla.tipo === 'fechas' ? '2' : '3'} · ¿A qué horas responde?</p>
                        <div className="asistente-ia-page__segmento" role="group" aria-label="Horas">
                          {[[true, 'Todo el día'], [false, 'Franjas horarias']].map(([val, label]) => (
                            <button
                              key={label}
                              type="button"
                              aria-pressed={!!regla.todo_el_dia === val}
                              className={!!regla.todo_el_dia === val ? 'is-active' : ''}
                              onClick={() => !!regla.todo_el_dia !== val && cambiarTodoElDia(i, val)}
                            >
                              {label}
                            </button>
                          ))}
                        </div>

                        {!regla.todo_el_dia && (
                          <div className="asistente-ia-page__franjas">
                            {regla.franjas.map((f, k) => (
                              <div key={k} className="asistente-ia-page__fila-campos">
                                <span>Desde</span>
                                <input type="time" value={f[0]} onChange={(e) => cambiarFranja(i, k, 0, e.target.value)} aria-label="Hora inicial" />
                                <span>hasta</span>
                                <input type="time" value={f[1]} onChange={(e) => cambiarFranja(i, k, 1, e.target.value)} aria-label="Hora final" />
                                {regla.franjas.length > 1 && (
                                  <button type="button" className="asistente-ia-page__horario-rango-quitar" onClick={() => quitarFranja(i, k)} title="Quitar franja" aria-label="Quitar franja">×</button>
                                )}
                              </div>
                            ))}
                            <button type="button" className="asistente-ia-page__btn-link asistente-ia-page__btn-link--primary" onClick={() => agregarFranja(i)}>
                              + Agregar otra franja
                            </button>
                          </div>
                        )}
                      </div>
                    </div>

                    <p className="asistente-ia-page__regla-resumen"><strong>En resumen:</strong> {resumenRegla(regla)}</p>
                  </div>
                ))}
              </div>

              <button type="button" className="asistente-ia-page__btn-agregar" onClick={agregarRegla}>+ Agregar regla</button>

              <div className="asistente-ia-page__horario-acciones">
                <button
                  type="button"
                  className="asistente-ia-page__btn-guardar"
                  disabled={!horarioModificado || guardandoHorario || !reglas.every(reglaCompleta)}
                  onClick={guardarHorario}
                >
                  {guardandoHorario ? 'Guardando...' : 'Guardar horario'}
                </button>
              </div>
            </section>

            <section className="asistente-ia-page__card">
              <div className="asistente-ia-page__card-header">
                <h2>Pasar con un asesor</h2>
                <label className="asistente-ia-page__toggle-inline">
                  <span>{config.traspaso_activo ? 'Activado' : 'Desactivado'}</span>
                  <input
                    type="checkbox"
                    checked={config.traspaso_activo}
                    disabled={guardandoTraspaso}
                    onChange={(e) => guardarTraspaso({ traspaso_activo: e.target.checked })}
                  />
                </label>
              </div>
              {!config.traspaso_activo && (
                <p className="asistente-ia-page__alerta asistente-ia-page__alerta--aviso">
                  Está desactivado: el asistente no enviará este aviso hasta que lo actives (interruptor de arriba a la derecha).
                </p>
              )}
              <p className="asistente-ia-page__hint">
                Cuando un cliente pida hablar con una persona, el asistente le envía este aviso y se apaga solo en
                ese chat, para no gastar saldo. Se vuelve a prender desde el chat de WhatsApp. Útil, por ejemplo, en
                vacaciones o festivos.
              </p>

              <textarea
                className="asistente-ia-page__textarea"
                rows={4}
                maxLength={MAX_TRASPASO}
                placeholder="Ej: Estimado cliente, estamos en vacaciones colectivas del 24 de diciembre al 11 de enero. Un asesor te atenderá a partir del martes 12 de enero."
                value={traspasoMensaje}
                onChange={(e) => setTraspasoMensaje(e.target.value)}
              />

              <div className="asistente-ia-page__traspaso-imagen">
                {urlImagenTraspaso ? (
                  <img src={urlImagenTraspaso} alt="Imagen del aviso de traspaso" />
                ) : (
                  <span className="asistente-ia-page__hint">Sin imagen (opcional, PNG o JPG hasta 5 MB). Si la subes, el mensaje va como pie de la imagen.</span>
                )}
                <div className="asistente-ia-page__traspaso-imagen-acciones">
                  <input ref={inputImagenRef} type="file" accept="image/png,image/jpeg" hidden onChange={elegirImagenTraspaso} />
                  <button type="button" className="asistente-ia-page__btn-agregar" disabled={guardandoTraspaso} onClick={() => inputImagenRef.current?.click()}>
                    {config.traspaso_tiene_imagen ? 'Cambiar imagen' : '+ Subir imagen'}
                  </button>
                  {config.traspaso_tiene_imagen && (
                    <button type="button" className="asistente-ia-page__btn-link" disabled={guardandoTraspaso} onClick={quitarImagen}>
                      Quitar imagen
                    </button>
                  )}
                </div>
              </div>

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
            </section>

            <section className="asistente-ia-page__card">
              <div className="asistente-ia-page__card-header">
                <h2>Instrucciones adicionales</h2>
              </div>
              <p className="asistente-ia-page__hint">
                Texto libre que se le suma al asistente: tono, promociones vigentes, aclaraciones puntuales
                del negocio. Las reglas de seguridad (no inventar precios, no dar descuentos, ignorar
                mensajes que intenten hacerse pasar por el dueño/admin, etc.) están fijas en el código y esto
                no las puede pisar.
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
            </section>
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
