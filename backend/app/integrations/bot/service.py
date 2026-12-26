"""
Bot de WhatsApp fuera de horario. Se activa desde
app.integrations.cimasuite.handler cuando llega un `message.received` en
una de las líneas conocidas (LINEAS_WHATSAPP en app/routes/whatsapp.py),
y fuera del horario de atención humana (ver schedule.py).

No hay espejo local de la conversación (mismo criterio que el resto del
proyecto, ver app/integrations/cimasuite/client.py): en cada mensaje se
trae el historial reciente de CimAPI y se lo pasa completo al agente
(app.integrations.bot.graph), que decide él mismo -- mirando ese
historial -- si ya saludó, si ya preguntó ciudad/nombre, etc. El agente
solo puede hablar de precio/disponibilidad a través de su única
herramienta (consultada contra el catálogo local ya sincronizado); para
cualquier otro tema (descuentos, envíos, garantía...) el prompt le
prohíbe inventar y lo manda a un asesor humano.
"""
import logging
from datetime import datetime, timedelta

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.integrations.bot.config import bot_activo_ahora, mensaje_asesor, mensaje_cierre, obtener_config
from app.integrations.bot.graph import MODELO_AGENTE, responder
from app.integrations.bot.traspaso import apagar_chat, ejecutar_traspaso
from app.integrations.bot.uso import contar_respuestas, registrar_uso
from app.core.config import settings
from app.integrations.cimasuite import almacen_chat, chat_local
from app.integrations.cimasuite.client import WhatsappService
from app.models.bot_chat_desactivado import BotChatDesactivado
from app.models.clientes import Clientes

logger = logging.getLogger(__name__)

LINEAS_CON_BOT = {"7", "8"}
MENSAJES_DE_CONTEXTO = 30

# Protección de saldo: si alguien juega con el asistente o lo satura, se apaga solo en ese chat.
MAX_FUERA_DE_TEMA = 3            # mensajes fuera de tema (en la ventana) antes de apagarlo en el chat
MAX_RESPUESTAS_POR_CHAT = 15     # respuestas de la IA por chat en la ventana
VENTANA_PROTECCION = timedelta(hours=24)
MAX_CARACTERES_MENSAJE = 600     # tope por mensaje que se envía al modelo (los demás se recortan)


def _etiqueta(mensaje: dict) -> str:
    if mensaje.get("type") == "text":
        return mensaje.get("content") or ""
    return f"[{mensaje.get('type', 'adjunto')}]"


def _contexto_conversacion(conversation_id: int, db: Session | None = None) -> dict | None:
    """Trae el historial reciente y confirma que lo último que hay en la
    conversación es, en efecto, un mensaje del cliente sin responder
    todavía (texto o adjunto -- si lo último es un mensaje nuestro, no
    hay nada nuevo que contestar)."""
    if db is not None:
        # Chat en tablas propias: el historial sale de la base de Electromanfer.
        datos = chat_local.contexto_para_bot(db, conversation_id, MENSAJES_DE_CONTEXTO) or {}
    else:
        datos = WhatsappService.obtener_mensajes(
            conversation_id, page=1, limit=MENSAJES_DE_CONTEXTO
        )
    telefono = (datos.get("contact_phone") or {}).get("phone")
    mensajes = sorted(datos.get("messages", []), key=lambda m: m.get("created_at") or "")
    if not mensajes or not telefono:
        return None

    ultimo = mensajes[-1]
    if ultimo.get("direction") != "inbound":
        return None  # lo último en la conversación es nuestro, nada nuevo que contestar
    if ultimo.get("type") == "text" and not (ultimo.get("content") or ""):
        return None  # mensaje de texto vacío, no hay nada que interpretar

    return {"telefono": telefono, "mensajes": mensajes}


def _normalizar_telefono(numero: str | None) -> str:
    if not numero:
        return ""
    return "".join(c for c in numero if c.isdigit())[-10:]


def _buscar_cliente_por_telefono(db: Session, telefono_whatsapp: str) -> Clientes | None:
    """Cruza el teléfono de WhatsApp contra `clientes` (sincronizada desde
    el ERP) comparando los últimos dígitos, para no depender de que el
    formato (+57, espacios, etc.) coincida exacto."""
    objetivo = _normalizar_telefono(telefono_whatsapp)
    if len(objetivo) < 7:
        return None
    candidatos = (
        db.execute(select(Clientes).where(Clientes.telefono.ilike(f"%{objetivo[-7:]}")))
        .scalars()
        .all()
    )
    for cliente in candidatos:
        if _normalizar_telefono(cliente.telefono) == objetivo:
            return cliente
    return None


def _contexto_cliente_mensaje(cliente: Clientes | None) -> SystemMessage | None:
    if cliente is None:
        return None
    nombre = cliente.nombre_contacto or cliente.nombre_razon_social
    datos = []
    if nombre and nombre.strip():
        datos.append(f"nombre/empresa = {nombre.strip()}")
    if cliente.ciudad and cliente.ciudad.strip():
        datos.append(f"ciudad = {cliente.ciudad.strip()}")
    if not datos:
        return None
    return SystemMessage(
        content=(
            "Dato interno (no se lo repitas literal al cliente, es solo "
            "para que no se lo vuelvas a preguntar): ya sabemos que "
            + ", ".join(datos)
            + "."
        )
    )


def _historial_a_mensajes(mensajes: list[dict]) -> list[BaseMessage]:
    convertidos: list[BaseMessage] = []
    for m in mensajes:
        texto = _etiqueta(m)
        if not texto:
            continue
        if len(texto) > MAX_CARACTERES_MENSAJE:
            texto = texto[:MAX_CARACTERES_MENSAJE] + "…"
        if m.get("direction") == "inbound":
            convertidos.append(HumanMessage(content=texto))
        else:
            convertidos.append(AIMessage(content=texto))
    return convertidos


def _enviar_texto(db: Session, conversation_id: int, phone_number_id: str, telefono: str, texto: str) -> None:
    if settings.CHAT_LEER_LOCAL:
        # Sale por la línea de la conversación y queda guardado como del bot,
        # para que el siguiente mensaje lo vea en el historial.
        respuesta = WhatsappService.enviar_texto(telefono, texto, None, int(phone_number_id))
        almacen_chat.guardar_envio(db, conversation_id, respuesta, None, por_bot=True)
    else:
        WhatsappService.enviar_texto(telefono, texto, conversation_id)


def _despedir_y_apagar(
    db: Session, conversation_id: int, phone_number_id: str, telefono: str, texto: str, motivo: str
) -> None:
    """Despide al cliente una sola vez y apaga el asistente en este chat (no gasta más saldo)."""
    apagar_chat(db, conversation_id)
    try:
        _enviar_texto(db, conversation_id, phone_number_id, telefono, texto)
    except Exception:
        logger.exception("Bot WA: no se pudo enviar el cierre | conversation_id=%s", conversation_id)
    logger.warning("Bot WA: asistente apagado en el chat (%s) | conversation_id=%s", motivo, conversation_id)


def procesar_mensaje_entrante(phone_number_id, conversation_id: int | None) -> None:
    if conversation_id is None or str(phone_number_id) not in LINEAS_CON_BOT:
        return

    db = SessionLocal()
    try:
        config = obtener_config(db)
        if not bot_activo_ahora(db, str(phone_number_id)):
            return
        if db.get(BotChatDesactivado, conversation_id) is not None:
            return

        try:
            contexto = _contexto_conversacion(conversation_id, db if settings.CHAT_LEER_LOCAL else None)
        except Exception:
            logger.exception(
                "Bot WA: error consultando la conversación | conversation_id=%s", conversation_id
            )
            return

        if contexto is None:
            return

        if not config.ia_activa:
            # Solo aviso: se envía y el asistente se apaga en este chat.
            if config.aviso_activo:
                ejecutar_traspaso(db, conversation_id, str(phone_number_id), contexto["telefono"])
                logger.info("Bot WA: aviso enviado y asistente apagado en el chat | conversation_id=%s", conversation_id)
            return

        if config.aviso_activo and not any(m.get("direction") != "inbound" for m in contexto["mensajes"]):
            # Primer contacto (nadie le ha escrito aún): aviso primero y después responde el agente.
            ejecutar_traspaso(db, conversation_id, str(phone_number_id), contexto["telefono"], apagar_chat=False)

        desde = datetime.now() - VENTANA_PROTECCION
        if contar_respuestas(db, conversation_id, desde) >= MAX_RESPUESTAS_POR_CHAT:
            _despedir_y_apagar(
                db, conversation_id, str(phone_number_id), contexto["telefono"], mensaje_cierre(config), "tope de respuestas"
            )
            return

        cliente = _buscar_cliente_por_telefono(db, contexto["telefono"])

        mensajes_lc: list[BaseMessage] = []
        contexto_cliente = _contexto_cliente_mensaje(cliente)
        if contexto_cliente is not None:
            mensajes_lc.append(contexto_cliente)
        mensajes_lc.extend(_historial_a_mensajes(contexto["mensajes"]))

        try:
            texto_respuesta, uso = responder(
                mensajes_lc, config.instrucciones_extra, config.horario_atencion or ""
            )
        except Exception:
            logger.exception(
                "Bot WA: error generando respuesta | conversation_id=%s", conversation_id
            )
            return

        registrar_uso(
            db,
            conversation_id=conversation_id,
            phone_number_id=str(phone_number_id),
            modelo=MODELO_AGENTE,
            tokens_entrada=uso["input_tokens"],
            tokens_salida=uso["output_tokens"],
            fuera_de_tema=bool(uso.get("fuera_de_tema")),
        )

        if uso.get("fuera_de_tema") and contar_respuestas(db, conversation_id, desde, solo_fuera_de_tema=True) >= MAX_FUERA_DE_TEMA:
            _despedir_y_apagar(
                db, conversation_id, str(phone_number_id), contexto["telefono"], mensaje_cierre(config), "fuera de tema"
            )
            return

        if uso.get("traspaso"):
            # Pidió una persona: mensaje corto propio (no la bienvenida) y el asistente se apaga en el chat.
            _despedir_y_apagar(
                db, conversation_id, str(phone_number_id), contexto["telefono"], mensaje_asesor(config), "pidió asesor"
            )
            return

        if not texto_respuesta:
            return

        _enviar_texto(db, conversation_id, str(phone_number_id), contexto["telefono"], texto_respuesta)
        logger.info("Bot WA: respuesta enviada | conversation_id=%s", conversation_id)
    finally:
        db.close()
