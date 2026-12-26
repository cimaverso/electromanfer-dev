"""
Configuración del bot (bot_config, fila única id=1) y la regla que combina
el override manual con el horario automático para decidir si el bot debe
responder ahora mismo. Ver schedule.py para la evaluación del horario y
routes/whatsapp.py para los endpoints que exponen esto al frontend.
"""
from datetime import date, datetime
from sqlalchemy.orm import Session

from app.integrations.bot.schedule import HORARIO_GENERAL_POR_DEFECTO, ZONA_HORARIA, esta_en_horario_config
from app.models.bot_config import BotConfig

# El asistente se apaga cuando el saldo prepago baja de este monto (USD).
SALDO_MINIMO_USD = 1.0
MAX_LARGO_INSTRUCCIONES_EXTRA = 1500
MAX_LARGO_TRASPASO_MENSAJE = 1000  # cabe como pie de foto de WhatsApp (1024)
MAX_LARGO_MENSAJE_CORTO = 500
MAX_LARGO_HORARIO_ATENCION = 500
CUANDO_VALIDOS = ("siempre", "horario", "apagado")
MENSAJE_ASESOR_POR_DEFECTO = "Listo, un asesor te escribe en horario de atención."
MENSAJE_CIERRE_POR_DEFECTO = (
    "Por este medio te ayudo con productos, precios y disponibilidad. "
    "Para cualquier otra consulta, un asesor te escribe en horario de atención."
)


def mensaje_asesor(config: BotConfig) -> str:
    return (config.mensaje_asesor or "").strip() or MENSAJE_ASESOR_POR_DEFECTO


def mensaje_cierre(config: BotConfig) -> str:
    return (config.mensaje_cierre or "").strip() or MENSAJE_CIERRE_POR_DEFECTO


def _config_por_defecto() -> BotConfig:
    return BotConfig(
        id=1,
        lineas_apagadas=[],
        lineas_encendidas=[],
        cuando="horario",
        horario_general=dict(HORARIO_GENERAL_POR_DEFECTO),
        horario_especial=None,
        recargas_usd=0,
        saldo_usd=0,
        instrucciones_extra="",
        traspaso_mensaje="",
        aviso_activo=True,
        ia_activa=False,
        mensaje_asesor=MENSAJE_ASESOR_POR_DEFECTO,
        mensaje_cierre=MENSAJE_CIERRE_POR_DEFECTO,
        horario_atencion="",
    )


def obtener_config(db: Session) -> BotConfig:
    config = db.get(BotConfig, 1)
    if config is None:
        config = _config_por_defecto()
        db.add(config)
        db.commit()
        db.refresh(config)
    # El horario especial vencido se elimina solo y vuelve a mandar el general.
    especial = config.horario_especial
    if especial and especial.get("hasta", "") < datetime.now(ZONA_HORARIA).date().isoformat():
        config.horario_especial = None
        db.commit()
        db.refresh(config)
    return config


MAX_REGLAS_HORARIO = 20


def _validar_hora(valor, contexto: str) -> int:
    try:
        h, m = (int(x) for x in valor.split(":"))
    except (ValueError, AttributeError):
        raise ValueError(f"Hora inválida en {contexto}: {valor}")
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"Hora fuera de rango en {contexto}: {valor}")
    return h * 60 + m


def validar_horario_reglas(reglas: list) -> None:
    if not isinstance(reglas, list):
        raise ValueError("horario_reglas debe ser una lista de reglas")
    if len(reglas) > MAX_REGLAS_HORARIO:
        raise ValueError(f"Máximo {MAX_REGLAS_HORARIO} reglas de horario")
    for n, regla in enumerate(reglas, start=1):
        ctx = f"la regla {n}"
        if not isinstance(regla, dict):
            raise ValueError(f"{ctx.capitalize()} no es válida")
        tipo = regla.get("tipo")
        if tipo == "siempre":
            dias = regla.get("dias")
            if not isinstance(dias, list) or not dias or any(
                not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 6 for d in dias
            ):
                raise ValueError(f"Elige al menos un día de la semana en {ctx}")
        elif tipo == "fechas":
            try:
                desde = date.fromisoformat(regla.get("desde"))
                hasta = date.fromisoformat(regla.get("hasta"))
            except (TypeError, ValueError):
                raise ValueError(f"Fechas inválidas en {ctx}")
            if desde > hasta:
                raise ValueError(f"La fecha final no puede ser anterior a la inicial en {ctx}")
        else:
            raise ValueError(f"Tipo de regla desconocido en {ctx}")

        if not isinstance(regla.get("todo_el_dia"), bool):
            raise ValueError(f"Falta indicar si {ctx} aplica todo el día")
        if regla["todo_el_dia"]:
            continue
        franjas = regla.get("franjas")
        if not isinstance(franjas, list) or not franjas:
            raise ValueError(f"Agrega al menos una franja horaria en {ctx}")
        for franja in franjas:
            if not isinstance(franja, list) or len(franja) != 2:
                raise ValueError(f"Cada franja de {ctx} debe tener [desde, hasta]")
            if _validar_hora(franja[0], ctx) == _validar_hora(franja[1], ctx):
                raise ValueError(f"La franja {franja[0]}-{franja[1]} de {ctx} no tiene duración")


def validar_horario_general(general: dict) -> None:
    if not isinstance(general, dict):
        raise ValueError("El horario general no es válido")
    desde = _validar_hora(general.get("noche_desde"), "el horario general")
    hasta = _validar_hora(general.get("noche_hasta"), "el horario general")
    if desde == hasta:
        raise ValueError("La hora de inicio y la de fin del horario general no pueden ser iguales")
    if not isinstance(general.get("domingo_todo_dia"), bool):
        raise ValueError("Falta indicar si el domingo responde todo el día")


def validar_horario_especial(especial: dict) -> None:
    if not isinstance(especial, dict):
        raise ValueError("El horario especial no es válido")
    regla = {
        "tipo": "fechas", "desde": especial.get("desde"), "hasta": especial.get("hasta"),
        "todo_el_dia": especial.get("todo_el_dia"), "franjas": especial.get("franjas") or [],
    }
    validar_horario_reglas([regla])
    if date.fromisoformat(especial["hasta"]) < datetime.now(ZONA_HORARIA).date():
        raise ValueError("La fecha final del horario especial ya pasó")


def actualizar_config(
    db: Session,
    *,
    cuando: str | None = None,
    horario_general: dict | None = None,
    horario_especial: dict | None = None,
    quitar_horario_especial: bool | None = None,
    instrucciones_extra: str | None = None,
    traspaso_mensaje: str | None = None,
    aviso_activo: bool | None = None,
    ia_activa: bool | None = None,
    mensaje_asesor: str | None = None,
    mensaje_cierre: str | None = None,
    horario_atencion: str | None = None,
    actualizado_por_id: int | None = None,
) -> BotConfig:
    config = obtener_config(db)
    if cuando is not None:
        if cuando not in CUANDO_VALIDOS:
            raise ValueError("cuando debe ser 'siempre', 'horario' o 'apagado'")
        config.cuando = cuando
    if horario_general is not None:
        validar_horario_general(horario_general)
        config.horario_general = {
            "noche_desde": horario_general["noche_desde"],
            "noche_hasta": horario_general["noche_hasta"],
            "domingo_todo_dia": horario_general["domingo_todo_dia"],
        }
    if horario_especial is not None:
        validar_horario_especial(horario_especial)
        config.horario_especial = {
            "desde": horario_especial["desde"],
            "hasta": horario_especial["hasta"],
            "todo_el_dia": horario_especial["todo_el_dia"],
            "franjas": [] if horario_especial["todo_el_dia"] else horario_especial["franjas"],
        }
    if quitar_horario_especial:
        config.horario_especial = None
    if instrucciones_extra is not None:
        if len(instrucciones_extra) > MAX_LARGO_INSTRUCCIONES_EXTRA:
            raise ValueError(
                f"Las instrucciones adicionales no pueden superar los {MAX_LARGO_INSTRUCCIONES_EXTRA} caracteres"
            )
        config.instrucciones_extra = instrucciones_extra.strip()
    if traspaso_mensaje is not None:
        if len(traspaso_mensaje) > MAX_LARGO_TRASPASO_MENSAJE:
            raise ValueError(f"El mensaje de traspaso no puede superar los {MAX_LARGO_TRASPASO_MENSAJE} caracteres")
        config.traspaso_mensaje = traspaso_mensaje.strip()
    for nombre, valor, tope in (
        ("mensaje_asesor", mensaje_asesor, MAX_LARGO_MENSAJE_CORTO),
        ("mensaje_cierre", mensaje_cierre, MAX_LARGO_MENSAJE_CORTO),
        ("horario_atencion", horario_atencion, MAX_LARGO_HORARIO_ATENCION),
    ):
        if valor is None:
            continue
        if len(valor) > tope:
            raise ValueError(f"El texto no puede superar los {tope} caracteres")
        setattr(config, nombre, valor.strip())
    if aviso_activo is not None:
        config.aviso_activo = aviso_activo
    if ia_activa is not None:
        config.ia_activa = ia_activa
    if config.aviso_activo and not config.traspaso_mensaje and not config.traspaso_imagen:
        raise ValueError("Para activar el aviso escribe el mensaje o sube una imagen en «Mensaje de bienvenida»")
    if actualizado_por_id is not None:
        config.actualizado_por_id = actualizado_por_id
    db.commit()
    db.refresh(config)
    return config


MODOS_LINEA = ("auto", "on", "off")


def modo_linea(config: BotConfig, linea_id: str) -> str:
    if linea_id in (config.lineas_apagadas or []):
        return "off"
    if linea_id in (config.lineas_encendidas or []):
        return "on"
    return "auto"


def cambiar_override_linea(
    db: Session, linea_id: str, modo: str, actualizado_por_id: int | None = None
) -> BotConfig:
    """Fija el modo manual del asistente para una línea puntual: "on"
    (encendido sin importar horario), "off" (apagado) o "auto" (sigue el
    horario). Las demás líneas y el resto de la config no cambian."""
    if modo not in MODOS_LINEA:
        raise ValueError("modo debe ser 'auto', 'on' u 'off'")
    config = obtener_config(db)
    apagadas = set(config.lineas_apagadas or []) - {linea_id}
    encendidas = set(config.lineas_encendidas or []) - {linea_id}
    if modo == "off":
        apagadas.add(linea_id)
    elif modo == "on":
        encendidas.add(linea_id)
    config.lineas_apagadas = sorted(apagadas)
    config.lineas_encendidas = sorted(encendidas)
    if actualizado_por_id is not None:
        config.actualizado_por_id = actualizado_por_id
    db.commit()
    db.refresh(config)
    return config


def recargar_saldo(db: Session, monto: float, actualizado_por_id: int | None = None) -> BotConfig:
    if monto <= 0:
        raise ValueError("El monto a recargar debe ser mayor a 0")
    config = obtener_config(db)
    config.saldo_usd = float(config.saldo_usd or 0) + monto
    config.recargas_usd = float(config.recargas_usd or 0) + monto
    if actualizado_por_id is not None:
        config.actualizado_por_id = actualizado_por_id
    db.commit()
    db.refresh(config)
    return config


def descontar_saldo(db: Session, monto: float) -> None:
    """Resta el costo de una respuesta del bot del saldo prepago. No hace
    `commit` -- se llama dentro de la misma transacción que registra el
    uso en bot_uso_ia (ver bot/uso.py:registrar_uso)."""
    if monto <= 0:
        return
    config = obtener_config(db)
    config.saldo_usd = float(config.saldo_usd or 0) - monto


def saldo_agotado(config: BotConfig) -> bool:
    return float(config.saldo_usd or 0) < SALDO_MINIMO_USD


def bot_activo_ahora(db: Session, linea_id: str | None = None, ahora: datetime | None = None) -> bool:
    config = obtener_config(db)
    if saldo_agotado(config):
        return False
    if linea_id is not None:
        modo = modo_linea(config, str(linea_id))
        if modo == "off":
            return False
        if modo == "on":
            return True
    if config.cuando == "apagado":
        return False
    if config.cuando == "siempre":
        return True
    return esta_en_horario_config(config.horario_general, config.horario_especial, ahora)
