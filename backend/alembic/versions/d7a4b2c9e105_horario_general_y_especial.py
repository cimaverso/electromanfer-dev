"""horario general semanal + un solo horario especial por fechas en bot_config

Revision ID: d7a4b2c9e105
Revises: c6f3a9d2e814
Create Date: 2026-12-26 20:00:00.000000

"""
from datetime import date
from typing import Sequence, Union
import json

from alembic import op
import sqlalchemy as sa


revision: str = 'd7a4b2c9e105'
down_revision: Union[str, Sequence[str], None] = 'c6f3a9d2e814'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

GENERAL = {"noche_desde": "18:00", "noche_hasta": "06:00", "domingo_todo_dia": True}


def upgrade() -> None:
    op.add_column('bot_config', sa.Column('horario_general', sa.JSON(), nullable=True))
    op.add_column('bot_config', sa.Column('horario_especial', sa.JSON(), nullable=True))
    conn = op.get_bind()
    fila = conn.execute(sa.text("SELECT horario_reglas FROM bot_config WHERE id = 1")).first()
    especial = None
    if fila and fila[0]:
        reglas = fila[0] if isinstance(fila[0], list) else json.loads(fila[0])
        hoy = date.today().isoformat()
        # La primera regla "entre fechas" que aún no haya vencido pasa a ser el horario especial.
        for r in reglas:
            if r.get("tipo") == "fechas" and r.get("hasta", "") >= hoy:
                especial = {k: r[k] for k in ("desde", "hasta", "todo_el_dia", "franjas")}
                break
    conn.execute(
        sa.text("UPDATE bot_config SET horario_general = CAST(:g AS JSON), horario_especial = CAST(:e AS JSON)"),
        {"g": json.dumps(GENERAL), "e": json.dumps(especial) if especial else None},
    )
    op.alter_column('bot_config', 'horario_general', nullable=False)
    op.drop_column('bot_config', 'horario_reglas')


def downgrade() -> None:
    op.add_column('bot_config', sa.Column('horario_reglas', sa.JSON(), nullable=False, server_default='[]'))
    op.drop_column('bot_config', 'horario_especial')
    op.drop_column('bot_config', 'horario_general')
