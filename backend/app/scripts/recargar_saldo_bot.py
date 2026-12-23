"""Acredita saldo prepago al asistente de IA de WhatsApp (lo hace Cimaverso al recibir el pago).

    uv run python -m app.scripts.recargar_saldo_bot 5
    uv run python -m app.scripts.recargar_saldo_bot --ver

El monto es en USD. El asistente se apaga solo cuando el saldo baja de SALDO_MINIMO_USD
(ver app/integrations/bot/config.py) y vuelve a funcionar con la recarga si cae en horario.
"""
import argparse
import importlib
import pkgutil

import app.models as _paquete_modelos
from app.core.db import SessionLocal
from app.integrations.bot.config import SALDO_MINIMO_USD, obtener_config, recargar_saldo

for _m in pkgutil.iter_modules(_paquete_modelos.__path__):
    importlib.import_module(f"app.models.{_m.name}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("monto", type=float, nargs="?", help="USD a acreditar (ej. 5)")
    p.add_argument("--ver", action="store_true", help="solo muestra el saldo")
    args = p.parse_args()
    if args.monto is None and not args.ver:
        p.error("indica el monto a recargar o usa --ver")

    with SessionLocal() as db:
        if args.monto is not None:
            config = recargar_saldo(db, args.monto)
            print(f"Recargado ${args.monto:.2f}.")
        else:
            config = obtener_config(db)
        saldo = float(config.saldo_usd or 0)
        estado = "ACTIVO" if saldo >= SALDO_MINIMO_USD else "APAGADO por saldo"
        print(f"Saldo: ${saldo:.2f} | recargado en total: ${float(config.recargas_usd or 0):.2f} | mínimo: ${SALDO_MINIMO_USD:.2f} | {estado}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
