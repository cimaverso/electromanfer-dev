"""Análisis de lo que escribe el cliente para buscar productos (puro, sin base de datos)."""
from app.integrations.bot.graph import palabras_de_busqueda


def test_quita_palabras_vacias_plurales_y_tildes():
    assert palabras_de_busqueda("Hola, ¿tienen Martillos de bola de 16 oz?") == ["hola", "martillo", "bola", "16", "oz"]


def test_conserva_la_enie_y_quita_tildes():
    assert palabras_de_busqueda("cono señalización") == ["cono", "señalizacion"]


def test_medidas_con_fraccion_y_sin_repetidas():
    assert palabras_de_busqueda("llave 1/2 llave") == ["llave", "1/2"]


def test_vacio():
    assert palabras_de_busqueda("   ¿¿ ?? ") == []
