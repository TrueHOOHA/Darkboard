from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from typing import TypeVar

from darkboard.domain import DuplicateIdentity, Outcome

T = TypeVar("T")

_OUTCOME_SCORES: dict[Outcome, float] = {
    Outcome.WHITE_WIN: 1.0,
    Outcome.BLACK_WIN: 0.0,
    Outcome.DRAW: 0.5,
}


def outcome_score(outcome: Outcome | str) -> float:
    try:
        parsed = outcome if isinstance(outcome, Outcome) else Outcome(outcome)
    except ValueError:
        raise ValueError("unknown Match Result outcome") from None
    return _OUTCOME_SCORES[parsed]


def _representative_order(record_id: str, created_at: str) -> tuple[str, str]:
    return (created_at, record_id)


def split_duplicates(
    records: Iterable[T],
    *,
    identity: Callable[[T], DuplicateIdentity],
    record_id: Callable[[T], str],
    created_at: Callable[[T], str],
) -> tuple[list[T], list[T]]:
    """Split records into kept representatives and dropped duplicates."""
    grouped: dict[DuplicateIdentity, list[T]] = defaultdict(list)
    for record in records:
        grouped[identity(record)].append(record)
    kept: list[T] = []
    duplicates: list[T] = []
    for group in grouped.values():
        ordered = sorted(
            group,
            key=lambda record: _representative_order(record_id(record), created_at(record)),
        )
        kept.append(ordered[0])
        duplicates.extend(ordered[1:])
    return kept, duplicates


def choose_representative(records: Iterable[tuple[str, str]]) -> tuple[str, list[str]]:
    """Order one duplicate group of (record_id, created_at) pairs."""
    ordered = sorted(
        records,
        key=lambda record: _representative_order(record[0], record[1]),
    )
    if not ordered:
        raise ValueError("cannot choose representative from no duplicate records")
    return ordered[0][0], [record_id for record_id, _ in ordered[1:]]
