"""add Power and Modulus calculation types

The final project's advanced feature adds two calculation types. The database
guards which types may be stored, and that b is never zero for a division, with
CHECK constraints. This migration widens both:

* ``ck_calculations_type``: also allow 'Power' and 'Modulus'.
* ``ck_calculations_no_zero_divisor``: b can't be zero for 'Modulus' either.

PostgreSQL can't change a CHECK constraint in place, so each one is dropped and
created again (inside the migration's transaction, so there is no moment
without a guard).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06 12:00:00

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_TYPES = "type IN ('Add', 'Sub', 'Multiply', 'Divide')"
NEW_TYPES = "type IN ('Add', 'Sub', 'Multiply', 'Divide', 'Power', 'Modulus')"
OLD_NO_ZERO = "NOT (type = 'Divide' AND b = 0)"
NEW_NO_ZERO = "NOT (type IN ('Divide', 'Modulus') AND b = 0)"


def _replace_checks(types_check: str, no_zero_check: str) -> None:
    op.drop_constraint('ck_calculations_type', 'calculations', type_='check')
    op.drop_constraint('ck_calculations_no_zero_divisor', 'calculations', type_='check')
    op.create_check_constraint('ck_calculations_type', 'calculations', types_check)
    op.create_check_constraint('ck_calculations_no_zero_divisor', 'calculations', no_zero_check)


def upgrade() -> None:
    """Allow the Power and Modulus types."""
    _replace_checks(NEW_TYPES, NEW_NO_ZERO)


def downgrade() -> None:
    """Go back to the four original types.

    The old schema can't hold Power or Modulus rows, so they are deleted
    first; otherwise re-creating the old CHECK constraint would fail.
    """
    op.execute("DELETE FROM calculations WHERE type IN ('Power', 'Modulus')")
    _replace_checks(OLD_TYPES, OLD_NO_ZERO)
