from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from darkboard.adjudication import AdjudicationError, adjudicate_replay
from darkboard.benchmark.errors import BenchmarkError, BenchmarkErrorCode
from darkboard.domain import GameKind, Outcome, TerminationReason
from darkboard.game_rules import game_spec

_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
_REFERENCE_KEYS = frozenset(
    {"id", "display_name", "model", "quantization", "temperature", "max_tokens"}
)
_CALIBRATION_KEYS = frozenset(
    {
        "pair_id",
        "white_id",
        "black_id",
        "outcome",
        "reason",
        "plies",
        "moves",
        "fingerprint",
    }
)


def _require_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise BenchmarkError(f"{label} must be an object")
    return value


def _require_str(
    mapping: Mapping[str, Any],
    key: str,
    *,
    label: str,
    allow_empty: bool = False,
    max_length: int = 300,
) -> str:
    value = mapping.get(key)
    if not isinstance(value, str):
        raise BenchmarkError(f"{label}.{key} must be text")
    if not allow_empty and not value.strip():
        raise BenchmarkError(f"{label}.{key} must not be empty")
    if len(value) > max_length:
        raise BenchmarkError(f"{label}.{key} is too long")
    return value


def _require_non_negative_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BenchmarkError(f"{label} must be a non-negative integer")
    return int(value)


def _require_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BenchmarkError(f"{label} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise BenchmarkError(f"{label} must be finite")
    return result


def _parse_game_kind(value: Any, label: str = "game_kind") -> GameKind:
    if not isinstance(value, str):
        raise BenchmarkError(f"{label} must be text")
    try:
        return GameKind.parse(value)
    except ValueError:
        raise BenchmarkError(
            "unsupported Game Kind", BenchmarkErrorCode.GAME_KIND_MISMATCH
        ) from None


def _check_keys(mapping: Mapping[str, Any], allowed: frozenset[str], label: str) -> None:
    for key in mapping:
        if not isinstance(key, str) or key not in allowed:
            raise BenchmarkError(
                f"{label} contains forbidden or unknown field: {key}",
                BenchmarkErrorCode.FORBIDDEN_FIELD,
                subject=key,
            )


def game_fingerprint(
    moves: Sequence[str],
    *,
    outcome: str,
    reason: str,
    plies: int,
) -> str:
    """Deterministic fingerprint for one sanitized benchmark game."""
    payload = {
        "moves": list(moves),
        "outcome": outcome,
        "reason": reason,
        "plies": plies,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def verify_replayed_game(
    game_kind: GameKind | str,
    moves: Sequence[str],
    *,
    outcome: str,
    reason: str,
    plies: int,
) -> None:
    """Replay one game through the Game Kind rules and verify its result."""
    kind = _parse_game_kind(game_kind)
    max_plies = game_spec(kind).max_plies
    _require_non_negative_int(plies, "plies")
    if plies != len(moves):
        raise BenchmarkError("plies does not match move count")
    if plies > max_plies:
        raise BenchmarkError("plies exceeds move limit")
    try:
        outcome_value = Outcome(outcome)
    except ValueError:
        raise BenchmarkError("unknown Match Result outcome") from None
    try:
        reason_value = TerminationReason(reason)
    except ValueError:
        raise BenchmarkError("unknown termination reason") from None

    rules = game_spec(kind).rules_factory()
    try:
        adjudicate_replay(
            rules,
            moves,
            outcome=outcome_value,
            reason=reason_value,
            max_plies=max_plies,
        )
    except AdjudicationError as error:
        raise BenchmarkError(str(error)) from None


def _parse_moves(value: Any, label: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise BenchmarkError(f"{label}.moves must be a list")
    moves: list[str] = []
    for move in value:
        if not isinstance(move, str):
            raise BenchmarkError(f"{label}.moves must contain text")
        moves.append(move)
    return tuple(moves)
