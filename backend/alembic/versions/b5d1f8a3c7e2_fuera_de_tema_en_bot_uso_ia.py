"""marca de mensajes fuera de tema en bot_uso_ia

Revision ID: b5d1f8a3c7e2
Revises: a9e4c7b2d1f6
Create Date: 2026-12-26 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b5d1f8a3c7e2'
down_revision: Union[str, Sequence[str], None] = 'a9e4c7b2d1f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('bot_uso_ia', sa.Column('fuera_de_tema', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_index('ix_bot_uso_ia_conversation_created', 'bot_uso_ia', ['conversation_id', 'created_at'])


def downgrade() -> None:
    op.drop_index('ix_bot_uso_ia_conversation_created', table_name='bot_uso_ia')
    op.drop_column('bot_uso_ia', 'fuera_de_tema')
