import axiosClient from './axiosClient'

// ─────────────────────────────────────────────────────────────────────────────
// Control del asistente de IA de WhatsApp (encendido manual, horario
// automático, chats con el bot desactivado) y créditos gastados en Anthropic.
// Todo esto es local a Electromanfer (no viene de CimAPI). Solo lo puede
// usar GERENCIA/ADMINISTRADOR -- el backend devuelve 403 a un VENDEDOR.
// ─────────────────────────────────────────────────────────────────────────────

// → { cuando: 'siempre'|'horario'|'apagado', horario_general {noche_desde, noche_hasta, domingo_todo_dia},
//     horario_especial (null o {desde, hasta, todo_el_dia, franjas}: uno solo, se elimina al vencer), saldo_usd, recargas_usd,
//     saldo_minimo_usd, saldo_agotado, instrucciones_extra,
//     aviso_activo, ia_activa (modos: solo agente / bienvenida + agente / solo bienvenida),
//     traspaso_mensaje + traspaso_tiene_imagen (= mensaje de bienvenida),
//     mensaje_asesor, mensaje_cierre, horario_atencion,
//     lineas: [{ id, nombre, modo: 'auto'|'on'|'off', activo_ahora }] }
export async function obtenerConfigBot() {
  const { data } = await axiosClient.get('/whatsapp/bot/config')
  return data
}

// cambios: { cuando?, horario_general?, horario_especial?, quitar_horario_especial?, instrucciones_extra?, aviso_activo?, ia_activa?, traspaso_mensaje?,
//            mensaje_asesor?, mensaje_cierre?, horario_atencion? } (parcial)
export async function actualizarConfigBot(cambios) {
  const { data } = await axiosClient.put('/whatsapp/bot/config', cambios)
  return data
}

// Fija el modo del asistente para una línea puntual de WhatsApp:
// 'on' (encendido aunque esté fuera de horario), 'off' (apagado) o
// 'auto' (sigue el horario automático). El saldo bajo el mínimo apaga todo igual.
// Las recargas de saldo ya no se hacen desde la app (script del backend).
export async function cambiarOverrideLineaBot(lineaId, modo) {
  const { data } = await axiosClient.patch(`/whatsapp/bot/lineas/${lineaId}/override`, { modo })
  return data
}

// Mensaje de bienvenida: imagen (PNG/JPG, hasta 5 MB) que se envía con el aviso.
export async function subirImagenTraspaso(archivo) {
  const body = new FormData()
  body.append('file', archivo)
  const { data } = await axiosClient.post('/whatsapp/bot/traspaso/imagen', body)
  return data
}

export async function quitarImagenTraspaso() {
  const { data } = await axiosClient.delete('/whatsapp/bot/traspaso/imagen')
  return data
}

// → Blob de la imagen (para mostrarla con URL.createObjectURL)
export async function obtenerImagenTraspaso() {
  const { data } = await axiosClient.get('/whatsapp/bot/traspaso/imagen', { responseType: 'blob' })
  return data
}

// Chat de prueba: manda el historial [{ rol: 'cliente'|'asistente', texto }] y el
// último debe ser del cliente. No envía nada por WhatsApp, pero SÍ gasta saldo.
// → { respuesta, traspaso, costo_usd, saldo_usd } -- traspaso=true: el asistente pasó el chat a una persona
export async function probarBot(mensajes) {
  const { data } = await axiosClient.post('/whatsapp/bot/probar', { mensajes })
  return data
}

// → { total_tokens_entrada, total_tokens_salida, total_usd, por_dia: [{fecha, tokens_entrada, tokens_salida, costo_usd}] }
export async function obtenerUsoBot(desde, hasta) {
  const params = {}
  if (desde) params.desde = desde
  if (hasta) params.hasta = hasta
  const { data } = await axiosClient.get('/whatsapp/bot/uso', { params })
  return data
}

// Activa/desactiva el asistente en un chat puntual.
export async function toggleBotChat(conversationId, desactivado) {
  const { data } = await axiosClient.patch(`/whatsapp/conversaciones/${conversationId}/bot`, { desactivado })
  return data
}
