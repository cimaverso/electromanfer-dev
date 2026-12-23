"""traspaso a un asesor (aviso + imagen) en bot_config

Revision ID: c3a8f5d1e790
Revises: b7d2e9a4c581
Create Date: 2026-12-23 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c3a8f5d1e790'
down_revision: Union[str, Sequence[str], None] = 'b7d2e9a4c581'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('bot_config', sa.Column('traspaso_activo', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('bot_config', sa.Column('traspaso_mensaje', sa.Text(), server_default='', nullable=False))
    op.add_column('bot_config', sa.Column('traspaso_imagen', sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column('bot_config', 'traspaso_imagen')
    op.drop_column('bot_config', 'traspaso_mensaje')
    op.drop_column('bot_config', 'traspaso_activo')
