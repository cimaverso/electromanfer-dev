"""Imagen del aviso de traspaso a un asesor: validación y guardado (sin base de datos)."""
import pytest

from app.core.config import settings
from app.integrations.bot import traspaso

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
JPG = b"\xff\xd8\xff\xe0" + b"0" * 20


@pytest.fixture
def carpeta(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_ARCHIVOS_DIR", str(tmp_path))
    return tmp_path


def test_guarda_lee_y_reemplaza_la_imagen(carpeta):
    clave = traspaso.guardar_imagen(PNG)
    assert clave == "bot/traspaso.png"
    assert traspaso.leer_imagen(clave)[1] == "image/png"

    clave = traspaso.guardar_imagen(JPG)  # reemplaza, no deja la anterior
    assert clave == "bot/traspaso.jpg"
    assert not (carpeta / "bot" / "traspaso.png").exists()

    traspaso.borrar_imagen()
    assert traspaso.leer_imagen(clave) is None


def test_rechaza_lo_que_no_es_png_o_jpg_o_es_muy_grande(carpeta):
    with pytest.raises(ValueError):
        traspaso.guardar_imagen(b"<html>no soy una imagen</html>")
    with pytest.raises(ValueError):
        traspaso.guardar_imagen(PNG + b"0" * traspaso.MAX_BYTES_IMAGEN)


def test_no_lee_rutas_fuera_de_la_carpeta(carpeta):
    assert traspaso.leer_imagen("../secreto.png") is None
    assert traspaso.leer_imagen("whatsapp/1/x.png") is None
    assert traspaso.leer_imagen(None) is None
