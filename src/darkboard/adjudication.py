from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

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

# Referee event sequences that end a match with each forfeit reason.  They are
# the only evidence for the reason: the move list alone cannot show it.
_FORFEIT_EVIDENCE: dict[TerminationReason, tuple[tuple[str, ...], ...]] = {
    TerminationReason.RESIGNATION: (("resignation",),),
    TerminationReason.ILLEGAL_MOVES: (("invalid_response", "invalid_response"),),
    TerminationReason.TIMEOUT: (("timeout",),),
    TerminationReason.REFUSAL: (("refusal",), ("truncated_response",)),
}
_FORFEIT_EVENT_KINDS = frozenset(
    kind for patterns in _FORFEIT_EVIDENCE.values() for pattern in patterns for kind in pattern
)


class _RecordedEvent(Protocol):
    @property
    def kind(self) -> str: ...

    @property
    def actor(self) -> str: ...

    @property
    def content(self) -> str: ...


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
    """Replay moves and verify that the claimed terminal result matches.

    Natural endings and the move limit are fully decided by the replayed
    position.  A forfeit only shows that the loser was the side to move; its
    reason cannot be verified from moves, see ``verify_recorded_reason``.
    """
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


def verify_recorded_reason(events: Sequence[_RecordedEvent], reason: TerminationReason) -> None:
    """Check that the recorded referee events back the claimed termination reason.

    The terminal status event must name the reason, and a forfeit must be
    preceded by the referee events that end a match with that reason, all
    recorded for the side to move after its last accepted move.  A first
    illegal response earns one retry, so the forfeiting side may have one
    ``invalid_response`` before those events.
    """
    terminal = events[-1] if events else None
    if (
        terminal is None
        or terminal.kind != "status"
        or terminal.content != f"completed:{reason.value}"
    ):
        raise AdjudicationError("terminal status event does not match the termination reason")
    patterns = _FORFEIT_EVIDENCE.get(reason)
    if patterns is None:
        return
    last_move = max(
        (index for index, event in enumerate(events) if event.kind == "move"),
        default=-1,
    )
    # Every Game Kind starts with the first side to move, so the side to move
    # after the accepted moves is the first side when their count is even.
    move_count = sum(1 for event in events if event.kind == "move")
    loser = "white" if move_count % 2 == 0 else "black"
    evidence = [event for event in events[last_move + 1 : -1] if event.kind in _FORFEIT_EVENT_KINDS]
    kinds = tuple(event.kind for event in evidence)
    retried = kinds[:1] == ("invalid_response",) and kinds[1:] in patterns
    if (kinds not in patterns and not retried) or any(event.actor != loser for event in evidence):
        raise AdjudicationError(
            f"recorded events do not show a {reason.value} forfeit by the side to move"
        )
