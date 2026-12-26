# app/schemas/bot.py
from typing import Literal, Optional
from datetime import date
from pydantic import BaseModel, Field


class BotLineaEstado(BaseModel):
    id: int
    nombre: str
    modo: Literal["auto", "on", "off"]
    activo_ahora: bool


class BotConfigResponse(BaseModel):
    cuando: Literal["siempre", "horario", "apagado"]
    horario_general: dict
    horario_especial: Optional[dict] = None
    saldo_usd: float
    recargas_usd: float
    saldo_minimo_usd: float
    saldo_agotado: bool
    instrucciones_extra: str
    traspaso_mensaje: str
    traspaso_tiene_imagen: bool
    aviso_activo: bool
    ia_activa: bool
    mensaje_asesor: str
    mensaje_cierre: str
    horario_atencion: str
    lineas: list[BotLineaEstado]


class BotConfigUpdate(BaseModel):
    cuando: Optional[Literal["siempre", "horario", "apagado"]] = None
    horario_general: Optional[dict] = None
    horario_especial: Optional[dict] = None
    quitar_horario_especial: Optional[bool] = None
    instrucciones_extra: Optional[str] = Field(default=None, max_length=1500)
    traspaso_mensaje: Optional[str] = Field(default=None, max_length=1000)
    aviso_activo: Optional[bool] = None
    ia_activa: Optional[bool] = None
    mensaje_asesor: Optional[str] = Field(default=None, max_length=500)
    mensaje_cierre: Optional[str] = Field(default=None, max_length=500)
    horario_atencion: Optional[str] = Field(default=None, max_length=500)


class BotLineaOverrideRequest(BaseModel):
    modo: Literal["auto", "on", "off"]


class BotPruebaMensaje(BaseModel):
    rol: Literal["cliente", "asistente"]
    texto: str = Field(min_length=1, max_length=1000)


class BotPruebaRequest(BaseModel):
    mensajes: list[BotPruebaMensaje] = Field(min_length=1, max_length=30)


class BotPruebaResponse(BaseModel):
    respuesta: str
    traspaso: bool = False
    costo_usd: float
    saldo_usd: float


class BotChatFlagRequest(BaseModel):
    desactivado: bool


class BotUsoDia(BaseModel):
    fecha: str
    tokens_entrada: int
    tokens_salida: int
    costo_usd: float


class BotUsoResponse(BaseModel):
    total_tokens_entrada: int
    total_tokens_salida: int
    total_usd: float
    por_dia: list[BotUsoDia]
