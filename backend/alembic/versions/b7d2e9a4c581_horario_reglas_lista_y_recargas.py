"""horario_reglas pasa de dict por día a lista de reglas; agrega recargas_usd a bot_config

Revision ID: b7d2e9a4c581
Revises: a9e4c7b2d150
Create Date: 2026-12-23 14:00:00.000000

"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7d2e9a4c581'
down_revision: Union[str, Sequence[str], None] = 'a9e4c7b2d150'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _a_lista(reglas: dict) -> list:
    """{"0": [["00:00","06:00"],["18:00","24:00"]], ...} -> reglas "siempre" por día.
    Los tramos del formato viejo no cruzan la medianoche, así que se copian tal cual
    (el 24:00 pasa a 23:59, que es el máximo del campo de hora)."""
    lista = []
    for dia in sorted(reglas or {}):
        tramos = reglas[dia] or []
        if not tramos:
            continue
        if tramos == [["00:00", "24:00"]]:
            lista.append({"tipo": "siempre", "dias": [int(dia)], "todo_el_dia": True, "franjas": []})
            continue
        franjas = [[d, "23:59" if h == "24:00" else h] for d, h in tramos if d != h]
        if franjas:
            lista.append({"tipo": "siempre", "dias": [int(dia)], "todo_el_dia": False, "franjas": franjas})
    return lista


def _a_dict(reglas: list) -> dict:
    out = {str(i): [] for i in range(7)}
    for r in reglas or []:
        if r.get("tipo") != "siempre":
            continue
        tramos = [["00:00", "24:00"]] if r.get("todo_el_dia") else r.get("franjas") or []
        for dia in r.get("dias", []):
            out[str(dia)] += tramos
    return out


def upgrade() -> None:
    op.add_column('bot_config', sa.Column('recargas_usd', sa.Numeric(10, 4), server_default='0', nullable=False))
    bind = op.get_bind()
    fila = bind.execute(sa.text("SELECT id, horario_reglas, saldo_usd FROM bot_config")).fetchall()
    consumido = bind.execute(sa.text("SELECT COALESCE(SUM(costo_usd), 0) FROM bot_uso_ia")).scalar()
    for id_, reglas, saldo in fila:
        if isinstance(reglas, str):
            reglas = json.loads(reglas)
        nuevas = _a_lista(reglas) if isinstance(reglas, dict) else []
        bind.execute(
            sa.text("UPDATE bot_config SET horario_reglas = CAST(:r AS JSON), recargas_usd = :rec WHERE id = :id"),
            {"r": json.dumps(nuevas), "rec": float(saldo or 0) + float(consumido or 0), "id": id_},
        )


def downgrade() -> None:
    bind = op.get_bind()
    for id_, reglas in bind.execute(sa.text("SELECT id, horario_reglas FROM bot_config")).fetchall():
        if isinstance(reglas, str):
            reglas = json.loads(reglas)
        bind.execute(
            sa.text("UPDATE bot_config SET horario_reglas = CAST(:r AS JSON) WHERE id = :id"),
            {"r": json.dumps(_a_dict(reglas if isinstance(reglas, list) else [])), "id": id_},
        )
    op.drop_column('bot_config', 'recargas_usd')
