"""
Excepción "pasar con un asesor" del asistente: cuando el cliente pide hablar con
una persona, se le envía el aviso configurado (texto y, opcional, una imagen) y el
asistente se apaga en ese chat (bot_chats_desactivados) para no gastar saldo. Se
reactiva desde el chat con el interruptor del bot.

La imagen vive en WHATSAPP_ARCHIVOS_DIR/bot/ (mismo volumen que los archivos del
chat, ver cimasuite/archivos_whatsapp.py); en la base solo se guarda su clave.
"""
import logging
from pathlib import Path
from types import SimpleNamespace
from io import BytesIO

from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations.bot.config import obtener_config
from app.integrations.cimasuite import almacen_chat
from app.integrations.cimasuite.client import WhatsappService
from app.models.bot_chat_desactivado import BotChatDesactivado

logger = logging.getLogger(__name__)

MAX_BYTES_IMAGEN = 5 * 1024 * 1024
MAX_LARGO_MENSAJE = 1000  # tope del pie de foto de una imagen en WhatsApp: 1024
PREFIJO = "bot/"


def _tipo_imagen(contenido: bytes) -> tuple[str, str] | None:
    """(mime, extensión) según la firma del archivo, no según lo que diga el nombre."""
    if contenido.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if contenido.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    return None


def _raiz() -> Path:
    return Path(settings.WHATSAPP_ARCHIVOS_DIR) / "bot"


def guardar_imagen(contenido: bytes) -> str:
    if len(contenido) > MAX_BYTES_IMAGEN:
        raise ValueError("La imagen no puede pesar más de 5 MB")
    tipo = _tipo_imagen(contenido)
    if tipo is None:
        raise ValueError("La imagen debe ser PNG o JPG")
    borrar_imagen()
    _raiz().mkdir(parents=True, exist_ok=True)
    clave = f"{PREFIJO}traspaso{tipo[1]}"
    (Path(settings.WHATSAPP_ARCHIVOS_DIR) / clave).write_bytes(contenido)
    return clave


def borrar_imagen() -> None:
    for archivo in _raiz().glob("traspaso.*") if _raiz().exists() else []:
        archivo.unlink(missing_ok=True)


def leer_imagen(clave: str | None) -> tuple[bytes, str, str] | None:
    """(bytes, mime, nombre) o None si no hay imagen o el archivo se perdió."""
    if not clave or not clave.startswith(PREFIJO) or ".." in clave:
        return None
    ruta = Path(settings.WHATSAPP_ARCHIVOS_DIR) / clave
    if not ruta.is_file():
        return None
    contenido = ruta.read_bytes()
    tipo = _tipo_imagen(contenido)
    return (contenido, tipo[0], ruta.name) if tipo else None


def ejecutar_traspaso(
    db: Session, conversation_id: int, phone_number_id: str, telefono: str, apagar_chat: bool = True
) -> None:
    """Envía el aviso al cliente por su línea y, por defecto, apaga el asistente en
    este chat. El chat se apaga aunque el envío falle: si el cliente ya pidió una
    persona, el asistente no debe seguir contestándole. Con `apagar_chat=False` solo
    se envía el aviso (el asistente sigue respondiendo)."""
    config = obtener_config(db)
    if apagar_chat and db.get(BotChatDesactivado, conversation_id) is None:
        db.add(BotChatDesactivado(conversation_id=conversation_id))
        db.commit()

    mensaje = (config.traspaso_mensaje or "").strip()
    imagen = leer_imagen(config.traspaso_imagen)
    if not mensaje and imagen is None:
        return
    try:
        if imagen is not None:
            contenido, mime, nombre = imagen
            archivo = SimpleNamespace(filename=nombre, file=BytesIO(contenido), content_type=mime)
            respuesta = WhatsappService.enviar_imagen(
                telefono, archivo, None if settings.CHAT_LEER_LOCAL else conversation_id,
                mensaje or None, int(phone_number_id) if settings.CHAT_LEER_LOCAL else None,
            )
            adjunto = imagen
        else:
            respuesta = WhatsappService.enviar_texto(
                telefono, mensaje, None if settings.CHAT_LEER_LOCAL else conversation_id,
                int(phone_number_id) if settings.CHAT_LEER_LOCAL else None,
            )
            adjunto = None
        if settings.CHAT_LEER_LOCAL:
            almacen_chat.guardar_envio(db, conversation_id, respuesta, None, por_bot=True, archivo=adjunto)
    except Exception:
        logger.exception("Bot WA: no se pudo enviar el aviso de traspaso | conversation_id=%s", conversation_id)


def apagar_chat(db: Session, conversation_id: int) -> None:
    if db.get(BotChatDesactivado, conversation_id) is None:
        db.add(BotChatDesactivado(conversation_id=conversation_id))
        db.commit()
