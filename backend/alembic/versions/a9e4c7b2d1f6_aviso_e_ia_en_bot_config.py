"""aviso e IA independientes del asistente en bot_config

Revision ID: a9e4c7b2d1f6
Revises: c3a8f5d1e790
Create Date: 2026-12-26 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a9e4c7b2d1f6'
down_revision: Union[str, Sequence[str], None] = 'c3a8f5d1e790'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('bot_config', sa.Column('aviso_activo', sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column('bot_config', sa.Column('ia_activa', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column('bot_config', 'ia_activa')
    op.drop_column('bot_config', 'aviso_activo')
