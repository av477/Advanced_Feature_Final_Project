"""Usage report for a user's calculations (final project: Report/History).

The work is split in two so each half can be tested on its own:

* ``calculation_stats`` runs ONE SQL query that groups the user's rows by
  type and returns the count, sums and dates per type.
* ``summarize`` is plain Python: it turns those per-type rows into the report
  (totals, averages, most-used type, ...). It needs no database, so the unit
  tests cover every rule with hand-made rows.
"""

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import Numeric, cast, func, select
from sqlalchemy.orm import Session

from app.calculations.types import CalculationType
from app.models import Calculation
from app.schemas import CalculationStats


class TypeSummary(NamedTuple):
    """One row of the GROUP BY query: the totals for one calculation type."""

    type: str
    count: int
    sum_a: Decimal | float
    sum_b: Decimal | float
    sum_result: Decimal | float
    first_at: datetime
    last_at: datetime


def _average(total: Decimal | float, count: int) -> float:
    # Sums come back as exact Decimals; dividing first keeps the result in
    # float range even when the sum itself would overflow a float.
    return float(Decimal(total) / count)


def summarize(rows: Iterable[TypeSummary]) -> CalculationStats:
    """Build the report from per-type totals."""
    rows = list(rows)
    total = sum(row.count for row in rows)
    counts = {member.value: 0 for member in CalculationType}
    for row in rows:
        counts[row.type] = row.count

    if total == 0:
        return CalculationStats(
            total=0,
            by_type=counts,
            most_used_type=None,
            average_a=None,
            average_b=None,
            average_result=None,
            first_calculation_at=None,
            last_calculation_at=None,
        )

    # max() keeps the first of equal values, and ``counts`` is in the enum's
    # order, so a tie goes to the type listed first (Add before Sub, ...).
    most_used = max(counts, key=counts.get)
    return CalculationStats(
        total=total,
        by_type=counts,
        most_used_type=CalculationType(most_used),
        average_a=_average(sum(Decimal(r.sum_a) for r in rows), total),
        average_b=_average(sum(Decimal(r.sum_b) for r in rows), total),
        average_result=_average(sum(Decimal(r.sum_result) for r in rows), total),
        first_calculation_at=min(row.first_at for row in rows),
        last_calculation_at=max(row.last_at for row in rows),
    )


def calculation_stats(db: Session, user_id: UUID) -> CalculationStats:
    """The report for one user, computed by PostgreSQL in a single query.

    The sums are taken as NUMERIC, not float, so adding up very large values
    (each can be up to ~1e308) can't overflow.
    """
    query = (
        select(
            Calculation.type,
            func.count(Calculation.id),
            func.sum(cast(Calculation.a, Numeric)),
            func.sum(cast(Calculation.b, Numeric)),
            func.sum(cast(Calculation.result, Numeric)),
            func.min(Calculation.created_at),
            func.max(Calculation.created_at),
        )
        .where(Calculation.user_id == user_id)
        .group_by(Calculation.type)
    )
    return summarize(TypeSummary(*row) for row in db.execute(query))
