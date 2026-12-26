"""cuando responde (siempre/horario/apagado), mensajes de asesor y cierre, horario de atencion

Revision ID: c6f3a9d2e814
Revises: b5d1f8a3c7e2
Create Date: 2026-12-26 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c6f3a9d2e814'
down_revision: Union[str, Sequence[str], None] = 'b5d1f8a3c7e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MENSAJE_ASESOR = "Listo, un asesor te escribe en horario de atención."
MENSAJE_CIERRE = (
    "Por este medio te ayudo con productos, precios y disponibilidad. "
    "Para cualquier otra consulta, un asesor te escribe en horario de atención."
)


def upgrade() -> None:
    op.add_column('bot_config', sa.Column('cuando', sa.String(10), server_default='horario', nullable=False))
    op.add_column('bot_config', sa.Column('mensaje_asesor', sa.Text(), server_default=MENSAJE_ASESOR, nullable=False))
    op.add_column('bot_config', sa.Column('mensaje_cierre', sa.Text(), server_default=MENSAJE_CIERRE, nullable=False))
    op.add_column('bot_config', sa.Column('horario_atencion', sa.Text(), server_default='', nullable=False))
    # El interruptor del horario automático pasa a ser la opción «Según horario» / «Apagado».
    op.execute("UPDATE bot_config SET cuando = CASE WHEN horario_activo THEN 'horario' ELSE 'apagado' END")
    op.drop_column('bot_config', 'horario_activo')
    op.drop_column('bot_config', 'traspaso_activo')


def downgrade() -> None:
    op.add_column('bot_config', sa.Column('traspaso_activo', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('bot_config', sa.Column('horario_activo', sa.Boolean(), server_default=sa.true(), nullable=False))
    op.execute("UPDATE bot_config SET horario_activo = (cuando <> 'apagado')")
    op.drop_column('bot_config', 'horario_atencion')
    op.drop_column('bot_config', 'mensaje_cierre')
    op.drop_column('bot_config', 'mensaje_asesor')
    op.drop_column('bot_config', 'cuando')
