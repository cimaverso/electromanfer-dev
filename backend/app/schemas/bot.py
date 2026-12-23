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
    horario_activo: bool
    horario_reglas: list
    saldo_usd: float
    recargas_usd: float
    saldo_minimo_usd: float
    saldo_agotado: bool
    instrucciones_extra: str
    traspaso_activo: bool
    traspaso_mensaje: str
    traspaso_tiene_imagen: bool
    lineas: list[BotLineaEstado]


class BotConfigUpdate(BaseModel):
    horario_activo: Optional[bool] = None
    horario_reglas: Optional[list] = None
    instrucciones_extra: Optional[str] = Field(default=None, max_length=1500)
    traspaso_activo: Optional[bool] = None
    traspaso_mensaje: Optional[str] = Field(default=None, max_length=1000)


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
