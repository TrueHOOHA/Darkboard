from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

from darkboard.community.errors import CommunityError, CommunityErrorCode
from darkboard.domain import GameKind, Outcome, TerminationReason
from darkboard.game_rules import InvalidMoveError, game_spec

_OUTCOME_SCORES: dict[str, float] = {
    Outcome.WHITE_WIN.value: 1.0,
    Outcome.BLACK_WIN.value: 0.0,
    Outcome.DRAW.value: 0.5,
}


_NATURAL_REASONS = frozenset(
    {
        TerminationReason.CHECKMATE,
        TerminationReason.STALEMATE,
        TerminationReason.INSUFFICIENT_MATERIAL,
        TerminationReason.REPETITION,
        TerminationReason.PERPETUAL_CHECK,
        TerminationReason.MOVE_COUNT_DRAW,
        TerminationReason.AUTOMATIC_DRAW,
        TerminationReason.SCORING,
    }
)
_FORFEIT_REASONS = frozenset(
    {
        TerminationReason.RESIGNATION,
        TerminationReason.ILLEGAL_MOVES,
        TerminationReason.TIMEOUT,
        TerminationReason.REFUSAL,
    }
)
_ALLOWED_COMPLETED_REASONS = frozenset(
    {*_NATURAL_REASONS, *_FORFEIT_REASONS, TerminationReason.MOVE_LIMIT}
)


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
        raise CommunityError(f"{label} must be an object")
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
        raise CommunityError(f"{label}.{key} must be text")
    if not allow_empty and not value.strip():
        raise CommunityError(f"{label}.{key} must not be empty")
    if len(value) > max_length:
        raise CommunityError(f"{label}.{key} is too long")
    return value


def _require_non_negative_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CommunityError(f"{label} must be a non-negative integer")
    return int(value)


def _require_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CommunityError(f"{label} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise CommunityError(f"{label} must be finite")
    return result


def _parse_game_kind(value: Any, label: str = "game_kind") -> GameKind:
    if not isinstance(value, str):
        raise CommunityError(f"{label} must be text")
    try:
        return GameKind.parse(value)
    except ValueError:
        raise CommunityError(
            "unsupported Game Kind", CommunityErrorCode.GAME_KIND_MISMATCH
        ) from None


def _check_keys(mapping: Mapping[str, Any], allowed: frozenset[str], label: str) -> None:
    for key in mapping:
        if not isinstance(key, str) or key not in allowed:
            raise CommunityError(
                f"{label} contains forbidden or unknown field: {key}",
                CommunityErrorCode.FORBIDDEN_FIELD,
                subject=key,
            )


def game_fingerprint(
    moves: Sequence[str],
    *,
    outcome: str,
    reason: str,
    plies: int,
) -> str:
    """Deterministic fingerprint for one sanitized community game."""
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
        raise CommunityError("plies does not match move count")
    if plies > max_plies:
        raise CommunityError("plies exceeds move limit")
    try:
        outcome_value = Outcome(outcome)
    except ValueError:
        raise CommunityError("unknown Match Result outcome") from None
    try:
        reason_value = TerminationReason(reason)
    except ValueError:
        raise CommunityError("unknown termination reason") from None
    if reason_value not in _ALLOWED_COMPLETED_REASONS:
        raise CommunityError("termination reason is not a completed Match Result")

    rules = game_spec(kind).rules_factory()
    for index, move in enumerate(moves):
        if not isinstance(move, str):
            raise CommunityError(f"move at ply {index + 1} must be text")
        try:
            rules.apply_move(move)
        except InvalidMoveError:
            raise CommunityError(f"illegal move at ply {index + 1}") from None
        automatic = rules.automatic_result()
        if automatic is not None and index < len(moves) - 1:
            raise CommunityError("game continues after automatic result")

    automatic = rules.automatic_result()
    if reason_value is TerminationReason.MOVE_LIMIT:
        if automatic is not None or plies < max_plies or outcome_value is not Outcome.DRAW:
            raise CommunityError("move limit result does not match replayed position")
        return
    if reason_value in _NATURAL_REASONS:
        if (
            automatic is None
            or automatic.reason is not reason_value
            or automatic.outcome is not outcome_value
        ):
            raise CommunityError("outcome and reason do not match replayed position")
        return
    if automatic is not None:
        raise CommunityError("forfeit recorded after game already ended")
    if plies >= max_plies:
        raise CommunityError("forfeit recorded after move limit")
    expected_winner = Outcome.BLACK_WIN if rules.to_move == "white" else Outcome.WHITE_WIN
    if outcome_value is not expected_winner:
        raise CommunityError("forfeit winner does not match side to move")


def _parse_moves(value: Any, label: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise CommunityError(f"{label}.moves must be a list")
    moves: list[str] = []
    for move in value:
        if not isinstance(move, str):
            raise CommunityError(f"{label}.moves must contain text")
        moves.append(move)
    return tuple(moves)
