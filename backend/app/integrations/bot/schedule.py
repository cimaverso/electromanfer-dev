"""
Evalúa si, según la programación configurada (bot_config.horario_reglas, ver
app/integrations/bot/config.py), la hora actual (America/Bogota) cae dentro
de alguna regla en la que el bot debe estar activo.

`reglas` es una lista; basta con que UNA regla aplique. Cada regla es:

    {"tipo": "siempre", "dias": [0..6], "todo_el_dia": bool, "franjas": [["HH:MM","HH:MM"], ...]}
    {"tipo": "fechas", "desde": "YYYY-MM-DD", "hasta": "YYYY-MM-DD", "todo_el_dia": bool, "franjas": [...]}

- "siempre" se repite cada semana en los días marcados (0 = lunes ... 6 = domingo).
- "fechas" aplica todos los días entre las dos fechas, inclusive.
- Una franja con "desde" mayor que "hasta" (ej. 18:00-06:00) cruza la
  medianoche: empieza el día que cumple la regla y termina a la mañana
  siguiente. El día en que la regla "empieza" es el que debe cumplirla.
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

ZONA_HORARIA = ZoneInfo("America/Bogota")


def minutos(valor: str) -> int:
    horas, mins = valor.split(":")
    return int(horas) * 60 + int(mins)


def _dia_cumple(regla: dict, dia: date) -> bool:
    if regla.get("tipo") == "fechas":
        return date.fromisoformat(regla["desde"]) <= dia <= date.fromisoformat(regla["hasta"])
    return dia.weekday() in (regla.get("dias") or [])


def _regla_aplica(regla: dict, ahora: datetime) -> bool:
    hoy = ahora.date()
    ahora_min = ahora.hour * 60 + ahora.minute
    if regla.get("todo_el_dia"):
        return _dia_cumple(regla, hoy)

    for desde, hasta in regla.get("franjas") or []:
        d, h = minutos(desde), minutos(hasta)
        if d <= h:
            if _dia_cumple(regla, hoy) and d <= ahora_min <= h:
                return True
        else:  # cruza la medianoche
            if _dia_cumple(regla, hoy) and ahora_min >= d:
                return True
            if _dia_cumple(regla, hoy - timedelta(days=1)) and ahora_min <= h:
                return True
    return False


HORARIO_GENERAL_POR_DEFECTO = {"noche_desde": "18:00", "noche_hasta": "06:00", "domingo_todo_dia": True}


def reglas_generales(general: dict | None) -> list[dict]:
    """Reglas semanales del horario general: de lunes a sábado desde `noche_desde` hasta la
    mañana siguiente (`noche_hasta`) y, si `domingo_todo_dia`, el domingo completo y hasta
    `noche_hasta` del lunes. Sin domingo completo, la franja nocturna vale los siete días."""
    g = {**HORARIO_GENERAL_POR_DEFECTO, **(general or {})}
    desde, hasta = g["noche_desde"], g["noche_hasta"]
    if not g["domingo_todo_dia"]:
        return [{"tipo": "siempre", "dias": [0, 1, 2, 3, 4, 5, 6], "todo_el_dia": False, "franjas": [[desde, hasta]]}]
    reglas = [
        {"tipo": "siempre", "dias": [0, 1, 2, 3, 4, 5], "todo_el_dia": False, "franjas": [[desde, hasta]]},
        {"tipo": "siempre", "dias": [6], "todo_el_dia": True, "franjas": []},
    ]
    if minutos(desde) > minutos(hasta):  # la noche cruza la medianoche: el domingo sigue hasta el lunes temprano
        reglas.append({"tipo": "siempre", "dias": [0], "todo_el_dia": False, "franjas": [["00:00", hasta]]})
    return reglas


def regla_especial(especial: dict) -> dict:
    return {
        "tipo": "fechas", "desde": especial["desde"], "hasta": especial["hasta"],
        "todo_el_dia": especial["todo_el_dia"], "franjas": especial.get("franjas") or [],
    }


def esta_en_horario_config(general: dict | None, especial: dict | None, ahora: datetime | None = None) -> bool:
    """Horario general + (opcional) un horario especial por fechas. Mientras hoy esté entre las
    fechas del especial, SOLO manda el especial; fuera de esas fechas manda el general."""
    if ahora is None:
        ahora = datetime.now(ZONA_HORARIA)
    elif ahora.tzinfo is None:
        ahora = ahora.replace(tzinfo=ZONA_HORARIA)
    else:
        ahora = ahora.astimezone(ZONA_HORARIA)
    if especial:
        regla = regla_especial(especial)
        if _dia_cumple(regla, ahora.date()):
            return _regla_aplica(regla, ahora)
    return esta_en_horario(reglas_generales(general), ahora)


def esta_en_horario(reglas: list, ahora: datetime | None = None) -> bool:
    if ahora is None:
        ahora = datetime.now(ZONA_HORARIA)
    elif ahora.tzinfo is None:
        ahora = ahora.replace(tzinfo=ZONA_HORARIA)
    else:
        ahora = ahora.astimezone(ZONA_HORARIA)

    if not isinstance(reglas, list):
        return False
    return any(_regla_aplica(regla, ahora) for regla in reglas)
