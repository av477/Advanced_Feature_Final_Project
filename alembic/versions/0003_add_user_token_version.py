"""add users.token_version for password changes

Every login token carries the user's ``token_version``. Changing the password
increases it, so tokens issued before the change are rejected and the user
must log in again with the new password.

Existing users start at 0, the same value tokens without a version are read
as, so nobody is logged out by this migration.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-06 14:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the column, filling existing rows with 0."""
    op.add_column(
        'users',
        sa.Column('token_version', sa.Integer(), server_default=sa.text('0'), nullable=False),
    )


def downgrade() -> None:
    """Remove the column."""
    op.drop_column('users', 'token_version')
