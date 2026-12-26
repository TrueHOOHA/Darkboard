import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from darkboard.domain import (
    GameKind,
    MatchStatus,
    Outcome,
    TerminationReason,
)
from darkboard.game_rules import (
    CHESS_PROTOCOL_VERSION,
    CHESS_SYSTEM_PROMPT,
    GameKindSpec,
    GameRules,
    InvalidMoveError,
    game_spec,
)
from darkboard.players import (
    AIPlayer,
    InfrastructureError,
    Message,
    TruncatedResponseError,
)

SYSTEM_PROMPT = CHESS_SYSTEM_PROMPT
PROTOCOL_VERSION = CHESS_PROTOCOL_VERSION

__all__ = [
    "MatchEvent",
    "MatchResult",
    "MatchService",
    "MatchStatus",
    "Outcome",
    "PROTOCOL_VERSION",
    "SYSTEM_PROMPT",
    "TerminationReason",
]

_INVALID_RESPONSE_MESSAGE = "Invalid response. Reply with one legal coordinate move or resign."


@dataclass(frozen=True)
class MatchEvent:
    sequence: int
    kind: str
    actor: str
    content: str
    role: str | None = None
    move_uci: str | None = None
    san: str | None = None
    fen: str | None = None


@dataclass(frozen=True)
class MatchResult:
    status: MatchStatus
    outcome: Outcome | None
    reason: TerminationReason
    plies: int
    events: tuple[MatchEvent, ...]
    white_dialogue: tuple[Message, ...]
    black_dialogue: tuple[Message, ...]


class MatchService:
    def __init__(
        self,
        *,
        white: AIPlayer,
        black: AIPlayer,
        game_kind: GameKind | str = GameKind.CHESS,
        max_plies: int = 300,
        timeout_seconds: float = 120,
        on_event: Callable[[MatchEvent], None] | None = None,
    ) -> None:
        self._spec: GameKindSpec = game_spec(game_kind)
        self._rules: GameRules = self._spec.rules_factory()
        self._players = {"white": white, "black": black}
        self._messages = {
            "white": [Message("system", self._spec.system_prompt)],
            "black": [Message("system", self._spec.system_prompt)],
        }
        self._introduced_sides: set[str] = set()
        self._max_plies = max_plies
        self._timeout_seconds = timeout_seconds
        self._on_event = on_event
        self._events: list[MatchEvent] = []

    def _record_message(self, actor: str, role: str, content: str) -> None:
        self._messages[actor].append(Message(role, content))
        self._record("message", actor, content, role=role)

    def _record(
        self,
        kind: str,
        actor: str,
        content: str,
        *,
        role: str | None = None,
        move_uci: str | None = None,
        san: str | None = None,
        fen: str | None = None,
    ) -> None:
        event = MatchEvent(
            sequence=len(self._events) + 1,
            kind=kind,
            actor=actor,
            content=content,
            role=role,
            move_uci=move_uci,
            san=san,
            fen=fen,
        )
        self._events.append(event)
        if self._on_event is not None:
            self._on_event(event)

    def _result(
        self,
        outcome: Outcome | None,
        reason: TerminationReason,
        status: MatchStatus = MatchStatus.COMPLETED,
    ) -> MatchResult:
        self._record("status", "referee", f"{status.value}:{reason.value}")
        return MatchResult(
            status=status,
            outcome=outcome,
            reason=reason,
            plies=self._rules.plies,
            events=tuple(self._events),
            white_dialogue=tuple(self._messages["white"]),
            black_dialogue=tuple(self._messages["black"]),
        )

    def _forfeit(self, actor: str, reason: TerminationReason) -> MatchResult:
        outcome = Outcome.BLACK_WIN if actor == "white" else Outcome.WHITE_WIN
        return self._result(outcome, reason)

    async def run(self) -> MatchResult:
        self._record("message", "white", self._spec.system_prompt, role="system")
        self._record("message", "black", self._spec.system_prompt, role="system")
        self._record_message(
            "white",
            "user",
            self._spec.first_user_message("white"),
        )
        self._introduced_sides.add("white")
        while True:
            actor = self._rules.to_move
            opponent = "black" if actor == "white" else "white"
            for attempt in range(2):
                try:
                    response = await asyncio.wait_for(
                        self._players[actor].respond(tuple(self._messages[actor])),
                        timeout=self._timeout_seconds,
                    )
                except TimeoutError:
                    self._record("timeout", actor, "Player response timed out.")
                    return self._forfeit(actor, TerminationReason.TIMEOUT)
                except TruncatedResponseError as error:
                    self._record("truncated_response", actor, str(error))
                    return self._forfeit(actor, TerminationReason.REFUSAL)
                except InfrastructureError as error:
                    self._record("infrastructure_error", "referee", str(error))
                    return self._result(
                        None,
                        TerminationReason.INFRASTRUCTURE,
                        status=MatchStatus.INVALID,
                    )
                self._record_message(actor, "assistant", response)
                command = response.strip()
                if not command:
                    self._record("refusal", actor, "Player returned no formal response.")
                    return self._forfeit(actor, TerminationReason.REFUSAL)
                if command == "resign":
                    self._record("resignation", actor, response)
                    return self._forfeit(actor, TerminationReason.RESIGNATION)
                try:
                    applied = self._rules.apply_move(command)
                    break
                except InvalidMoveError:
                    self._record("invalid_response", actor, response)
                    if attempt == 1:
                        return self._forfeit(actor, TerminationReason.ILLEGAL_MOVES)
                    self._record_message(actor, "user", _INVALID_RESPONSE_MESSAGE)
            self._record(
                "move",
                actor,
                response,
                move_uci=applied.move_text,
                san=applied.notation,
                fen=applied.position,
            )
            automatic = self._rules.automatic_result()
            if automatic is not None:
                return self._result(automatic.outcome, automatic.reason)
            if self._rules.plies >= self._max_plies:
                return self._result(Outcome.DRAW, TerminationReason.MOVE_LIMIT)
            introduce = opponent not in self._introduced_sides
            self._record_message(
                opponent,
                "user",
                self._spec.opponent_move_message(
                    opponent,
                    applied.move_text,
                    introduce=introduce,
                ),
            )
            self._introduced_sides.add(opponent)
