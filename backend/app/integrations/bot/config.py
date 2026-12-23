"""
Configuración del bot (bot_config, fila única id=1) y la regla que combina
el override manual con el horario automático para decidir si el bot debe
responder ahora mismo. Ver schedule.py para la evaluación del horario y
routes/whatsapp.py para los endpoints que exponen esto al frontend.
"""
from datetime import date, datetime
from sqlalchemy.orm import Session

from app.integrations.bot.schedule import esta_en_horario
from app.models.bot_config import BotConfig

# El asistente se apaga cuando el saldo prepago baja de este monto (USD).
SALDO_MINIMO_USD = 1.0
MAX_LARGO_INSTRUCCIONES_EXTRA = 1500
MAX_LARGO_TRASPASO_MENSAJE = 1000  # cabe como pie de foto de WhatsApp (1024)


def _config_por_defecto() -> BotConfig:
    return BotConfig(
        id=1,
        lineas_apagadas=[],
        lineas_encendidas=[],
        horario_activo=True,
        horario_reglas=[],
        recargas_usd=0,
        saldo_usd=0,
        instrucciones_extra="",
        traspaso_activo=False,
        traspaso_mensaje="",
    )


def obtener_config(db: Session) -> BotConfig:
    config = db.get(BotConfig, 1)
    if config is None:
        config = _config_por_defecto()
        db.add(config)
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


def actualizar_config(
    db: Session,
    *,
    horario_activo: bool | None = None,
    horario_reglas: list | None = None,
    instrucciones_extra: str | None = None,
    traspaso_activo: bool | None = None,
    traspaso_mensaje: str | None = None,
    actualizado_por_id: int | None = None,
) -> BotConfig:
    config = obtener_config(db)
    if horario_activo is not None:
        config.horario_activo = horario_activo
    if horario_reglas is not None:
        validar_horario_reglas(horario_reglas)
        config.horario_reglas = horario_reglas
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
    if traspaso_activo is not None:
        config.traspaso_activo = traspaso_activo
    if config.traspaso_activo and not config.traspaso_mensaje and not config.traspaso_imagen:
        raise ValueError("Para activar el traspaso escribe el mensaje o sube una imagen")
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
    if not config.horario_activo:
        return False
    return esta_en_horario(config.horario_reglas, ahora)
