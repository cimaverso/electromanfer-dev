"""Programación del asistente de IA: reglas "siempre" / "entre fechas" (puras, sin base de datos)."""
from datetime import datetime

import pytest

from app.integrations.bot.config import validar_horario_reglas
from app.integrations.bot.schedule import ZONA_HORARIA, esta_en_horario


def en(y, m, d, h=0, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=ZONA_HORARIA)


# 2026-12-21 es lunes
NOCHE_LUN_SAB = {"tipo": "siempre", "dias": [0, 1, 2, 3, 4, 5], "todo_el_dia": False, "franjas": [["18:00", "06:00"]]}
DOMINGO = {"tipo": "siempre", "dias": [6], "todo_el_dia": True, "franjas": []}
NAVIDAD = {"tipo": "fechas", "desde": "2026-12-24", "hasta": "2027-01-06", "todo_el_dia": True, "franjas": []}


def test_noche_cruza_medianoche_y_domingo_completo():
    reglas = [NOCHE_LUN_SAB, DOMINGO]
    assert not esta_en_horario(reglas, en(2026, 12, 21, 12))      # lunes mediodía
    assert esta_en_horario(reglas, en(2026, 12, 21, 18, 0))       # lunes 18:00
    assert esta_en_horario(reglas, en(2026, 12, 22, 5, 59))       # martes madrugada (viene del lunes)
    assert not esta_en_horario(reglas, en(2026, 12, 22, 7))
    assert not esta_en_horario(reglas, en(2026, 12, 21, 3))       # lunes madrugada: viene del domingo, que es todo el día pero termina a las 24
    assert esta_en_horario(reglas, en(2026, 12, 27, 10))          # domingo
    assert esta_en_horario(reglas, en(2026, 12, 27, 3))           # domingo madrugada (viene del sábado 18:00)


def test_entre_fechas_inclusivo_ignora_dias_de_la_semana():
    assert esta_en_horario([NAVIDAD], en(2026, 12, 24, 0, 0))
    assert esta_en_horario([NAVIDAD], en(2027, 1, 6, 23, 30))
    assert not esta_en_horario([NAVIDAD], en(2026, 12, 23, 23, 59))
    assert not esta_en_horario([NAVIDAD], en(2027, 1, 7, 0, 0))


def test_franjas_dentro_del_mismo_dia():
    regla = {"tipo": "siempre", "dias": [2], "todo_el_dia": False, "franjas": [["12:00", "14:00"], ["20:00", "22:00"]]}
    assert esta_en_horario([regla], en(2026, 12, 23, 13))   # miércoles
    assert esta_en_horario([regla], en(2026, 12, 23, 21))
    assert not esta_en_horario([regla], en(2026, 12, 23, 15))
    assert not esta_en_horario([regla], en(2026, 12, 24, 13))


def test_sin_reglas_nunca_responde():
    assert not esta_en_horario([], en(2026, 12, 21, 12))


def test_validacion_acepta_reglas_buenas():
    validar_horario_reglas([NOCHE_LUN_SAB, DOMINGO, NAVIDAD])


@pytest.mark.parametrize("regla", [
    {"tipo": "siempre", "dias": [], "todo_el_dia": True, "franjas": []},
    {"tipo": "siempre", "dias": [7], "todo_el_dia": True, "franjas": []},
    {"tipo": "fechas", "desde": "2027-01-06", "hasta": "2026-12-24", "todo_el_dia": True, "franjas": []},
    {"tipo": "fechas", "desde": "mañana", "hasta": "2026-12-24", "todo_el_dia": True, "franjas": []},
    {"tipo": "siempre", "dias": [1], "todo_el_dia": False, "franjas": []},
    {"tipo": "siempre", "dias": [1], "todo_el_dia": False, "franjas": [["10:00", "10:00"]]},
    {"tipo": "siempre", "dias": [1], "todo_el_dia": False, "franjas": [["25:00", "10:00"]]},
    {"tipo": "otra", "dias": [1], "todo_el_dia": True},
])
def test_validacion_rechaza_reglas_malas(regla):
    with pytest.raises(ValueError):
        validar_horario_reglas([regla])
