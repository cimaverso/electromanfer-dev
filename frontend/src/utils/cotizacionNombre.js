// Nombre visible de una cotización: "NOMBRE CLIENTE COT-2026-0735".
// El consecutivo guardado no cambia (Siasoft, buzón y guías lo usan como llave).

export const nombreClienteCot = (cot) =>
  (cot?.clientes?.nombre_razon_social || cot?.cliente || '').trim().toUpperCase()

export const etiquetaCotizacion = (cot) =>
  [nombreClienteCot(cot), cot?.consecutivo].filter(Boolean).join(' ')

// Para nombres de archivo: quita caracteres no permitidos en Windows/macOS.
export const nombreArchivoCotizacion = (cot) =>
  `${etiquetaCotizacion(cot).replace(/[\\/:*?"<>|]+/g, '').replace(/\s+/g, ' ').trim()}.pdf`
