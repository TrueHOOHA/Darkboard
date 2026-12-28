from __future__ import annotations

from collections.abc import Sequence

from darkboard.domain import Outcome, TerminationReason
from darkboard.game_rules import Adjudication, GameRules, InvalidMoveError

NATURAL_REASONS = frozenset(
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
FORFEIT_REASONS = frozenset(
    {
        TerminationReason.RESIGNATION,
        TerminationReason.ILLEGAL_MOVES,
        TerminationReason.TIMEOUT,
        TerminationReason.REFUSAL,
    }
)
ALLOWED_COMPLETED_REASONS = frozenset(
    {*NATURAL_REASONS, *FORFEIT_REASONS, TerminationReason.MOVE_LIMIT}
)


class AdjudicationError(ValueError):
    """A claimed terminal result does not match the replayed game state."""


def adjudicate_after_move(rules: GameRules, *, max_plies: int) -> Adjudication | None:
    """Return the terminal adjudication after one accepted move, if any."""
    automatic = rules.automatic_result()
    if automatic is not None:
        return automatic
    if rules.plies >= max_plies:
        return Adjudication(Outcome.DRAW, TerminationReason.MOVE_LIMIT)
    return None


def adjudicate_replay(
    rules: GameRules,
    moves: Sequence[str],
    *,
    outcome: Outcome,
    reason: TerminationReason,
    max_plies: int,
) -> None:
    """Replay moves and verify that the claimed terminal result matches."""
    if reason not in ALLOWED_COMPLETED_REASONS:
        raise AdjudicationError("termination reason is not a completed Match Result")
    if len(moves) > max_plies:
        raise AdjudicationError("plies exceeds move limit")
    for index, move in enumerate(moves):
        if not isinstance(move, str):
            raise AdjudicationError(f"move at ply {index + 1} must be text")
        try:
            rules.apply_move(move)
        except InvalidMoveError:
            raise AdjudicationError(f"illegal move at ply {index + 1}") from None
        automatic = rules.automatic_result()
        if automatic is not None and index < len(moves) - 1:
            raise AdjudicationError("game continues after automatic result")

    automatic = rules.automatic_result()
    if reason is TerminationReason.MOVE_LIMIT:
        if automatic is not None or len(moves) < max_plies or outcome is not Outcome.DRAW:
            raise AdjudicationError("move limit result does not match replayed position")
        return
    if reason in NATURAL_REASONS:
        if automatic is None or automatic.reason is not reason or automatic.outcome is not outcome:
            raise AdjudicationError("outcome and reason do not match replayed position")
        return
    if automatic is not None:
        raise AdjudicationError("forfeit recorded after game already ended")
    if len(moves) >= max_plies:
        raise AdjudicationError("forfeit recorded after move limit")
    expected_winner = Outcome.BLACK_WIN if rules.to_move == "white" else Outcome.WHITE_WIN
    if outcome is not expected_winner:
        raise AdjudicationError("forfeit winner does not match side to move")
