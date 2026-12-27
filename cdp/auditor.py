"""Statistical Disclosure Control (SDC) query auditor.

Enforces small-cell suppression (< 10) and blocks differencing / tracker attacks
across queries within a session by tracking matched pseudonym sets in memory
(never exposing IDs to callers).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from cdp.config import MIN_CELL_COUNT


class QueryRefusedError(Exception):
    """Raised when a query violates privacy thresholds."""


class SmallCellRefusal(QueryRefusedError):
    """Raised when a query returns fewer than MIN_CELL_COUNT patients."""


class DifferencingAttackRefusal(QueryRefusedError):
    """Raised when comparing a query against prior session queries isolates < 10 patients."""


@dataclass
class SessionAuditor:
    """Tracks prior query result sets in a session to prevent differencing attacks."""

    min_cell_count: int = MIN_CELL_COUNT
    _history: list[frozenset[str]] = field(default_factory=list)

    def check_and_record(self, matched_ids: set[str] | frozenset[str]) -> int:
        """Validate matched_ids against small-cell and differencing rules, then record."""
        current = frozenset(matched_ids)
        count = len(current)

        if count < self.min_cell_count:
            raise SmallCellRefusal(
                "Query refused: matching cohort size is below the minimum threshold "
                f"({self.min_cell_count})."
            )

        for prev in self._history:
            if current == prev:
                continue
            added = len(current - prev)
            removed = len(prev - current)
            overlap = len(current & prev)
            if 0 < added < self.min_cell_count:
                raise DifferencingAttackRefusal(
                    "Query refused: set difference from a prior query isolates fewer than "
                    f"{self.min_cell_count} patients."
                )
            if 0 < removed < self.min_cell_count:
                raise DifferencingAttackRefusal(
                    "Query refused: complement difference from a prior query isolates fewer than "
                    f"{self.min_cell_count} patients."
                )
            if 0 < overlap < self.min_cell_count:
                raise DifferencingAttackRefusal(
                    "Query refused: intersection with a prior query isolates fewer than "
                    f"{self.min_cell_count} patients."
                )

        self._history.append(current)
        return count

    def reset(self) -> None:
        """Clear session query history."""
        self._history.clear()
