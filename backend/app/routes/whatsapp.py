import logging
from datetime import date, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations.cimasuite import almacen_chat, archivos_whatsapp, chat_local
from app.integrations.cimasuite.client import WhatsappService
from app.integrations.bot.config import (
    actualizar_config,
    bot_activo_ahora,
    cambiar_override_linea,
    mensaje_asesor,
    mensaje_cierre,
    modo_linea,
    obtener_config,
    saldo_agotado,
    SALDO_MINIMO_USD,
)
from langchain_core.messages import AIMessage, HumanMessage

from app.integrations.bot.graph import MODELO_AGENTE, responder
from app.integrations.bot.traspaso import MAX_BYTES_IMAGEN, borrar_imagen, guardar_imagen, leer_imagen
from app.integrations.bot.uso import _costo_usd, registrar_uso, resumen_uso
from app.integrations.cimasuite.schemas import (
    ConectarNumeroRequest,
    ConectarNumeroResponse,
    ConversacionesResponse,
    MensajesResponse,
    EnviarTextoRequest,
    ActualizarFlagsRequest,
    CrearPlantillaRequest,
    EnviarPlantillaRequest,
)
from app.schemas.auth import TokenData
from app.schemas.bot import (
    BotChatFlagRequest,
    BotConfigResponse,
    BotConfigUpdate,
    BotLineaOverrideRequest,
    BotPruebaRequest,
    BotPruebaResponse,
    BotUsoResponse,
)
from app.core.security import require_auth
from app.core.db import get_db
from app.models.asesor_lineas import AsesorLinea
from app.models.bot_chat_desactivado import BotChatDesactivado
from app.models.bot_uso_ia import BotUsoIA
from app.enums import RoleEnum

# Líneas de WhatsApp disponibles para el selector de GERENCIA/ADMINISTRADOR
# (Harvey y Cimaverso Tech). Los vendedores no usan esta lista: ellos ya
# tienen su línea fija en `asesor_lineas`.
#
# `id` = el id INTERNO de `phone_numbers` en CimAPI (el mismo que espera
# el filtro `phone_number_id` de CimAPI) -- NO el whatsapp_phone_number_id
# (el string largo tipo "724029521785193").
#
# Cuando conectes la línea de Wilson, solo agrega una entrada aquí.
LINEAS_WHATSAPP = [
    {"id": 7, "nombre": "Ferretería 2"},
    {"id": 8, "nombre": "Ferretería 1"},
]

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/whatsapp", tags=["WhatsApp"])


def _requerir_gerencia_o_admin(token: TokenData) -> None:
    """Control del asistente de IA y sus créditos: mismo criterio que el
    selector de líneas, solo GERENCIA/ADMINISTRADOR."""
    if token.role == RoleEnum.VENDEDOR.value:
        raise HTTPException(status_code=403, detail="No tienes acceso al asistente de IA")


def _config_a_response(db: Session, config) -> BotConfigResponse:
    lineas = [
        {
            "id": linea["id"],
            "nombre": linea["nombre"],
            "modo": modo_linea(config, str(linea["id"])),
            "activo_ahora": bot_activo_ahora(db, str(linea["id"])),
        }
        for linea in LINEAS_WHATSAPP
    ]
    return BotConfigResponse(
        cuando=config.cuando,
        horario_general=config.horario_general,
        horario_especial=config.horario_especial,
        saldo_usd=float(config.saldo_usd or 0),
        recargas_usd=float(config.recargas_usd or 0),
        saldo_minimo_usd=SALDO_MINIMO_USD,
        saldo_agotado=saldo_agotado(config),
        instrucciones_extra=config.instrucciones_extra or "",
        traspaso_mensaje=config.traspaso_mensaje or "",
        traspaso_tiene_imagen=leer_imagen(config.traspaso_imagen) is not None,
        aviso_activo=config.aviso_activo,
        ia_activa=config.ia_activa,
        mensaje_asesor=mensaje_asesor(config),
        mensaje_cierre=mensaje_cierre(config),
        horario_atencion=config.horario_atencion or "",
        lineas=lineas,
    )


def _phone_number_id_para(token: TokenData, db: Session, linea_id: Optional[int] = None) -> Optional[str]:
    """
    VENDEDOR -> devuelve su phone_number_id asignado (o 403 si no tiene línea).
        Ignora `linea_id` si lo mandan: un vendedor no elige, ya tiene su línea fija.
    GERENCIA / ADMINISTRADOR -> filtra por `linea_id` si lo mandan (selector de
        línea en el frontend); sin `linea_id`, None = sin filtro (todas mezcladas,
        comportamiento previo, por si algo más del backend sigue llamando esto
        sin pasar línea).
    """
    if token.role == RoleEnum.VENDEDOR.value:
        asignacion = (
            db.query(AsesorLinea)
            .filter(AsesorLinea.usuario_id == token.user_id)
            .first()
        )
        if not asignacion:
            raise HTTPException(
                status_code=403,
                detail="No tienes una línea de WhatsApp asignada",
            )
        return asignacion.phone_number_id

    if linea_id is None:
        return None

    linea = next((l for l in LINEAS_WHATSAPP if l["id"] == linea_id), None)
    if not linea:
        raise HTTPException(status_code=400, detail="Línea de WhatsApp no válida")
    return str(linea["id"])


def _linea_para_plantillas(token: TokenData, db: Session, linea_id: Optional[int]) -> int:
    """Las plantillas viven a nivel de línea: siempre se necesita una concreta."""
    phone_number_id = _phone_number_id_para(token, db, linea_id)
    if phone_number_id is None:
        raise HTTPException(status_code=400, detail="Selecciona una línea de WhatsApp")
    return int(phone_number_id)


# ─── Chat en tablas propias (CHAT_LEER_LOCAL) ────────────────────────────────

def _nombres_lineas() -> dict[int, str]:
    return {l["id"]: l["nombre"] for l in LINEAS_WHATSAPP}


def _exigir_linea_del_usuario(token: TokenData, db: Session, linea: int) -> None:
    """Un vendedor solo trabaja con su línea; gerencia y administrador, con cualquiera."""
    if token.role == RoleEnum.VENDEDOR.value:
        propia = _phone_number_id_para(token, db, None)
        if str(linea) != str(propia):
            raise HTTPException(status_code=403, detail="Esta conversación es de otra línea")


def _conversacion_o_404(token: TokenData, db: Session, conversation_id: int | None) -> tuple[str, int]:
    """(teléfono, línea) de la conversación local, validando que el usuario pueda usarla."""
    datos = chat_local.datos_de_envio(db, conversation_id) if conversation_id is not None else None
    if datos is None:
        raise HTTPException(status_code=404, detail="Conversación no encontrada")
    _exigir_linea_del_usuario(token, db, datos[1])
    return datos


def _enviar_local(db: Session, token: TokenData, conversation_id: int | None, enviar, archivo=None):
    """Envía por cimapi desde la línea de la conversación y guarda lo enviado."""
    telefono, linea = _conversacion_o_404(token, db, conversation_id)
    resultado = enviar(telefono, linea)
    almacen_chat.guardar_envio(db, conversation_id, resultado, token.user_id, archivo=archivo)
    return resultado


def _adjunto(file: UploadFile) -> tuple[bytes, str, str]:
    contenido = file.file.read()
    file.file.seek(0)
    return contenido, file.content_type or "application/octet-stream", file.filename or "archivo"


@router.post("/onboarding/connect", response_model=ConectarNumeroResponse)
def conectar_numero(
    body: ConectarNumeroRequest,
    _: TokenData = Depends(require_auth),
):
    return WhatsappService.conectar_numero(body.code, body.display_name)


@router.get("/conversaciones", response_model=ConversacionesResponse)
def listar_conversaciones(
    page: int = 1,
    limit: int = 20,
    linea_id: Optional[int] = None,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    phone_number_id = _phone_number_id_para(token, db, linea_id)
    if settings.CHAT_LEER_LOCAL:
        resultado = chat_local.listar_conversaciones(db, page, limit, phone_number_id, _nombres_lineas())
    else:
        resultado = WhatsappService.listar_conversaciones(page, limit, phone_number_id)

    ids = [c["id"] for c in resultado.get("data", []) if "id" in c]
    desactivados = set()
    if ids:
        desactivados = {
            fila.conversation_id
            for fila in db.query(BotChatDesactivado.conversation_id)
            .filter(BotChatDesactivado.conversation_id.in_(ids))
            .all()
        }
    for conversacion in resultado.get("data", []):
        conversacion["bot_desactivado"] = conversacion.get("id") in desactivados

    return resultado


@router.get("/buscar")
def buscar(
    q: str = Query(..., min_length=2, max_length=100),
    limit: int = Query(20, ge=1, le=25),
    linea_id: Optional[int] = None,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    """Búsqueda híbrida (contactos + texto de mensajes) acotada a la línea del usuario."""
    phone_number_id = _phone_number_id_para(token, db, linea_id)
    if settings.CHAT_LEER_LOCAL:
        return chat_local.buscar(db, q, limit, phone_number_id)
    return WhatsappService.buscar(q, limit, phone_number_id)


@router.get("/lineas")
def listar_lineas(token: TokenData = Depends(require_auth)):
    """
    Líneas de WhatsApp disponibles para el selector -- solo GERENCIA/ADMINISTRADOR.
    Los vendedores no lo necesitan: ya tienen su línea fija.
    """
    if token.role == RoleEnum.VENDEDOR.value:
        raise HTTPException(status_code=403, detail="No tienes acceso al selector de líneas")
    return {"lineas": LINEAS_WHATSAPP}


@router.get("/bot/estado")
def estado_bot(db: Session = Depends(get_db), _: TokenData = Depends(require_auth)):
    """Si el bot de saludo/consultas fuera de horario está activo ahora mismo
    en AL MENOS UNA línea (el horario y el saldo son compartidos; el apagado
    manual es por línea, ver integrations/bot/config.py). `saldo_agotado`
    avisa que el asistente está apagado porque el saldo prepago bajó del mínimo."""
    config = obtener_config(db)
    activo = any(bot_activo_ahora(db, str(linea["id"])) for linea in LINEAS_WHATSAPP)
    return {"activo": activo, "saldo_agotado": saldo_agotado(config)}


@router.get("/bot/config", response_model=BotConfigResponse)
def obtener_config_bot(db: Session = Depends(get_db), token: TokenData = Depends(require_auth)):
    _requerir_gerencia_o_admin(token)
    return _config_a_response(db, obtener_config(db))


@router.put("/bot/config", response_model=BotConfigResponse)
def actualizar_config_bot(
    body: BotConfigUpdate,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    _requerir_gerencia_o_admin(token)
    try:
        config = actualizar_config(
            db,
            cuando=body.cuando,
            horario_general=body.horario_general,
            horario_especial=body.horario_especial,
            quitar_horario_especial=body.quitar_horario_especial,
            instrucciones_extra=body.instrucciones_extra,
            traspaso_mensaje=body.traspaso_mensaje,
            aviso_activo=body.aviso_activo,
            ia_activa=body.ia_activa,
            mensaje_asesor=body.mensaje_asesor,
            mensaje_cierre=body.mensaje_cierre,
            horario_atencion=body.horario_atencion,
            actualizado_por_id=token.user_id,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    return _config_a_response(db, config)


@router.patch("/bot/lineas/{linea_id}/override", response_model=BotConfigResponse)
def cambiar_override_linea_bot(
    linea_id: int,
    body: BotLineaOverrideRequest,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    """Prende/apaga el asistente manualmente para una línea puntual (badge
    "Control del asistente" en la pantalla de Asistente de IA)."""
    _requerir_gerencia_o_admin(token)
    linea = next((l for l in LINEAS_WHATSAPP if l["id"] == linea_id), None)
    if not linea:
        raise HTTPException(status_code=400, detail="Línea de WhatsApp no válida")
    config = cambiar_override_linea(db, str(linea_id), body.modo, actualizado_por_id=token.user_id)
    return _config_a_response(db, config)


@router.post("/bot/traspaso/imagen", response_model=BotConfigResponse)
def subir_imagen_traspaso(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    """Imagen (PNG o JPG, hasta 5 MB) que el asistente envía junto con el aviso
    cuando pasa un chat con un asesor."""
    _requerir_gerencia_o_admin(token)
    contenido = file.file.read(MAX_BYTES_IMAGEN + 1)
    try:
        clave = guardar_imagen(contenido)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    config = obtener_config(db)
    config.traspaso_imagen = clave
    config.actualizado_por_id = token.user_id
    db.commit()
    db.refresh(config)
    return _config_a_response(db, config)


@router.delete("/bot/traspaso/imagen", response_model=BotConfigResponse)
def quitar_imagen_traspaso(db: Session = Depends(get_db), token: TokenData = Depends(require_auth)):
    _requerir_gerencia_o_admin(token)
    borrar_imagen()
    config = obtener_config(db)
    config.traspaso_imagen = None
    if config.aviso_activo and not config.traspaso_mensaje:
        config.aviso_activo = False  # sin mensaje ni imagen no hay nada que enviar
    db.commit()
    db.refresh(config)
    return _config_a_response(db, config)


@router.get("/bot/traspaso/imagen")
def ver_imagen_traspaso(db: Session = Depends(get_db), token: TokenData = Depends(require_auth)):
    _requerir_gerencia_o_admin(token)
    imagen = leer_imagen(obtener_config(db).traspaso_imagen)
    if imagen is None:
        raise HTTPException(status_code=404, detail="No hay imagen configurada")
    contenido, mime, _ = imagen
    return Response(content=contenido, media_type=mime)


@router.post("/bot/probar", response_model=BotPruebaResponse)
def probar_bot(
    body: BotPruebaRequest,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    """Chat de prueba del asistente desde la pantalla de Asistente de IA. Usa el
    mismo agente e instrucciones que las conversaciones reales, pero no envía nada
    por WhatsApp ni mira horario ni apagado por línea. Sí gasta saldo (se registra
    en bot_uso_ia con phone_number_id='prueba'), así que se bloquea sin saldo."""
    _requerir_gerencia_o_admin(token)
    config = obtener_config(db)
    if saldo_agotado(config):
        raise HTTPException(
            status_code=400,
            detail=f"El saldo bajó de ${SALDO_MINIMO_USD:.2f}: el asistente está apagado hasta que se recargue.",
        )
    if body.mensajes[-1].rol != "cliente":
        raise HTTPException(status_code=400, detail="El último mensaje debe ser del cliente")

    historial = [
        HumanMessage(content=m.texto) if m.rol == "cliente" else AIMessage(content=m.texto)
        for m in body.mensajes
    ]
    try:
        texto, uso = responder(historial, config.instrucciones_extra, config.horario_atencion or "")
    except Exception:
        logger.exception("Bot WA: error en el chat de prueba")
        raise HTTPException(status_code=502, detail="El asistente no pudo responder. Intenta de nuevo.")

    registrar_uso(
        db,
        conversation_id=0,
        phone_number_id="prueba",
        modelo=MODELO_AGENTE,
        tokens_entrada=uso["input_tokens"],
        tokens_salida=uso["output_tokens"],
    )
    db.refresh(config)
    traspaso = bool(uso.get("traspaso"))
    return BotPruebaResponse(
        respuesta=mensaje_asesor(config) if traspaso else (texto or "(El asistente no generó respuesta)"),
        traspaso=traspaso,
        costo_usd=_costo_usd(MODELO_AGENTE, uso["input_tokens"], uso["output_tokens"]),
        saldo_usd=float(config.saldo_usd or 0),
    )


@router.get("/bot/uso", response_model=BotUsoResponse)
def obtener_uso_bot(
    desde: Optional[date] = None,
    hasta: Optional[date] = None,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    _requerir_gerencia_o_admin(token)
    hasta = hasta or date.today()
    desde = desde or (hasta - timedelta(days=29))
    return resumen_uso(db, desde, hasta)


@router.patch("/conversaciones/{conversation_id}/bot")
def actualizar_bot_chat(
    conversation_id: int,
    body: BotChatFlagRequest,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    _requerir_gerencia_o_admin(token)
    fila = db.get(BotChatDesactivado, conversation_id)
    if body.desactivado and fila is None:
        db.add(BotChatDesactivado(conversation_id=conversation_id, desactivado_por_id=token.user_id))
        db.commit()
    elif not body.desactivado and fila is not None:
        db.delete(fila)
        # Al reactivarlo a mano el conteo de «fuera de tema» empieza de cero.
        db.query(BotUsoIA).filter(BotUsoIA.conversation_id == conversation_id).update({"fuera_de_tema": False})
        db.commit()
    return {"conversation_id": conversation_id, "bot_desactivado": body.desactivado}


@router.get("/conversaciones/{conversation_id}/mensajes", response_model=MensajesResponse)
def obtener_mensajes(
    conversation_id: int,
    page: int = 1,
    limit: int = 50,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        _conversacion_o_404(token, db, conversation_id)
        resultado = chat_local.obtener_mensajes(db, conversation_id, page, limit)
    else:
        resultado = WhatsappService.obtener_mensajes(conversation_id, page, limit)
    resultado["bot_desactivado"] = db.get(BotChatDesactivado, conversation_id) is not None
    return resultado


@router.post("/mensajes/texto")
def enviar_texto(
    body: EnviarTextoRequest,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        return _enviar_local(
            db, token, body.conversation_id,
            lambda telefono, linea: WhatsappService.enviar_texto(telefono, body.message, None, linea),
        )
    return WhatsappService.enviar_texto(body.to, body.message, body.conversation_id)


@router.post("/mensajes/imagen")
def enviar_imagen(
    to: str = Form(...),
    conversation_id: Optional[int] = Form(None),
    caption: Optional[str] = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        adjunto = _adjunto(file)
        return _enviar_local(
            db, token, conversation_id,
            lambda telefono, linea: WhatsappService.enviar_imagen(telefono, file, None, caption, phone_number_id=linea),
            archivo=adjunto,
        )
    return WhatsappService.enviar_imagen(to, file, conversation_id, caption)


@router.post("/mensajes/documento")
def enviar_documento(
    to: str = Form(...),
    conversation_id: Optional[int] = Form(None),
    caption: Optional[str] = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        adjunto = _adjunto(file)
        return _enviar_local(
            db, token, conversation_id,
            lambda telefono, linea: WhatsappService.enviar_documento(telefono, file, None, caption, phone_number_id=linea),
            archivo=adjunto,
        )
    return WhatsappService.enviar_documento(to, file, conversation_id, caption)


@router.post("/mensajes/video")
def enviar_video(
    to: str = Form(...),
    conversation_id: Optional[int] = Form(None),
    caption: Optional[str] = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        adjunto = _adjunto(file)
        return _enviar_local(
            db, token, conversation_id,
            lambda telefono, linea: WhatsappService.enviar_video(telefono, file, None, caption, phone_number_id=linea),
            archivo=adjunto,
        )
    return WhatsappService.enviar_video(to, file, conversation_id, caption)


@router.post("/mensajes/audio")
def enviar_audio(
    to: str = Form(...),
    conversation_id: Optional[int] = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        adjunto = _adjunto(file)
        return _enviar_local(
            db, token, conversation_id,
            lambda telefono, linea: WhatsappService.enviar_audio(telefono, file, None, phone_number_id=linea),
            archivo=adjunto,
        )
    return WhatsappService.enviar_audio(to, file, conversation_id)


@router.get("/media/{media_id}")
def obtener_media(
    media_id: str,
    db: Session = Depends(get_db),
    _: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        mensaje = chat_local.mensaje_de_media(db, media_id)
        if mensaje is not None and mensaje.media_clave:
            guardado = archivos_whatsapp.leer(mensaje.media_clave)
            if guardado is not None:
                return Response(content=guardado[0], media_type=mensaje.media_mime or guardado[1])
        contenido_bytes, content_type = WhatsappService.descargar_media(media_id)
        if mensaje is not None:
            # Aún no estaba copiado: aprovecha esta descarga para guardarlo.
            try:
                almacen_chat.guardar_archivo(db, mensaje.id, contenido_bytes, content_type)
                db.commit()
            except Exception:
                db.rollback()
        return Response(content=contenido_bytes, media_type=content_type)
    contenido_bytes, content_type = WhatsappService.descargar_media(media_id)
    return Response(content=contenido_bytes, media_type=content_type)


@router.patch("/conversaciones/{conversation_id}")
def actualizar_flags(
    conversation_id: int,
    body: ActualizarFlagsRequest,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        _conversacion_o_404(token, db, conversation_id)
        return chat_local.actualizar_flags(db, conversation_id, body.model_dump())
    return WhatsappService.actualizar_flags(conversation_id, body.model_dump())


@router.delete("/conversaciones/{conversation_id}/mensajes")
def vaciar_conversacion(
    conversation_id: int,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        _conversacion_o_404(token, db, conversation_id)
        chat_local.vaciar(db, conversation_id)
        return {"status": "ok"}
    return WhatsappService.vaciar_conversacion(conversation_id)


@router.delete("/conversaciones/{conversation_id}")
def eliminar_conversacion(
    conversation_id: int,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        _conversacion_o_404(token, db, conversation_id)
        chat_local.eliminar(db, conversation_id)
        return {"status": "ok"}
    return WhatsappService.eliminar_conversacion(conversation_id)


# ─── Plantillas ──────────────────────────────────────────────────────────────

@router.get("/plantillas")
def listar_plantillas(
    linea_id: Optional[int] = None,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    return WhatsappService.listar_plantillas(_linea_para_plantillas(token, db, linea_id))


@router.post("/plantillas", status_code=201)
def crear_plantilla(
    body: CrearPlantillaRequest,
    linea_id: Optional[int] = None,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    return WhatsappService.crear_plantilla(
        _linea_para_plantillas(token, db, linea_id), body.model_dump()
    )


@router.post("/plantillas/sincronizar")
def sincronizar_plantillas(
    linea_id: Optional[int] = None,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    return WhatsappService.sincronizar_plantillas(_linea_para_plantillas(token, db, linea_id))


@router.post("/mensajes/plantilla")
def enviar_plantilla(
    body: EnviarPlantillaRequest,
    db: Session = Depends(get_db),
    token: TokenData = Depends(require_auth),
):
    if settings.CHAT_LEER_LOCAL:
        datos = body.model_dump()
        datos.pop("to", None)
        datos.pop("conversation_id", None)
        return _enviar_local(
            db, token, body.conversation_id,
            lambda telefono, linea: WhatsappService.enviar_plantilla(
                to=telefono, conversation_id=None, phone_number_id=linea, **datos
            ),
        )
    return WhatsappService.enviar_plantilla(**body.model_dump())
