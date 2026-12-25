import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

import chess

from darkboard.players import AIPlayer, InfrastructureError, Message

SYSTEM_PROMPT = """You are playing blind chess through a text referee.
The game starts from the standard initial position. You never receive a board,
FEN, legal-move list, or position summary. Track the position from the dialogue.
Reply with exactly one coordinate move such as e2e4 or e7e8q, or resign.
Do not use code fences, explanations, or any other text."""


class MatchStatus(StrEnum):
    COMPLETED = "completed"
    INVALID = "invalid"


class Outcome(StrEnum):
    WHITE_WIN = "white_win"
    BLACK_WIN = "black_win"
    DRAW = "draw"


class TerminationReason(StrEnum):
    CHECKMATE = "checkmate"
    STALEMATE = "stalemate"
    INSUFFICIENT_MATERIAL = "insufficient_material"
    REPETITION = "repetition"
    MOVE_COUNT_DRAW = "move_count_draw"
    AUTOMATIC_DRAW = "automatic_draw"
    MOVE_LIMIT = "move_limit"
    RESIGNATION = "resignation"
    ILLEGAL_MOVES = "illegal_moves"
    TIMEOUT = "timeout"
    REFUSAL = "refusal"
    INFRASTRUCTURE = "infrastructure"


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
        max_plies: int = 300,
        timeout_seconds: float = 120,
        on_event: Callable[[MatchEvent], None] | None = None,
    ) -> None:
        self._players = {"white": white, "black": black}
        self._messages = {
            "white": [Message("system", SYSTEM_PROMPT)],
            "black": [Message("system", SYSTEM_PROMPT)],
        }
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
        board: chess.Board,
        outcome: Outcome | None,
        reason: TerminationReason,
        status: MatchStatus = MatchStatus.COMPLETED,
    ) -> MatchResult:
        self._record("status", "referee", f"{status.value}:{reason.value}")
        return MatchResult(
            status=status,
            outcome=outcome,
            reason=reason,
            plies=len(board.move_stack),
            events=tuple(self._events),
            white_dialogue=tuple(self._messages["white"]),
            black_dialogue=tuple(self._messages["black"]),
        )

    def _automatic_result(self, board: chess.Board) -> MatchResult | None:
        if not board.is_game_over(claim_draw=True):
            return None
        if board.is_checkmate():
            outcome = Outcome.BLACK_WIN if board.turn else Outcome.WHITE_WIN
            return self._result(board, outcome, TerminationReason.CHECKMATE)
        if board.is_stalemate():
            reason = TerminationReason.STALEMATE
        elif board.is_insufficient_material():
            reason = TerminationReason.INSUFFICIENT_MATERIAL
        elif board.can_claim_threefold_repetition() or board.is_fivefold_repetition():
            reason = TerminationReason.REPETITION
        elif board.can_claim_fifty_moves() or board.is_seventyfive_moves():
            reason = TerminationReason.MOVE_COUNT_DRAW
        else:
            reason = TerminationReason.AUTOMATIC_DRAW
        return self._result(board, Outcome.DRAW, reason)

    async def run(self) -> MatchResult:
        board = chess.Board()
        self._record("message", "white", SYSTEM_PROMPT, role="system")
        self._record("message", "black", SYSTEM_PROMPT, role="system")
        self._record_message(
            "white",
            "user",
            "You are White. The game is ready. Submit your first move.",
        )
        while True:
            actor = "white" if board.turn else "black"
            opponent = "black" if actor == "white" else "white"
            for attempt in range(2):
                try:
                    response = await asyncio.wait_for(
                        self._players[actor].respond(tuple(self._messages[actor])),
                        timeout=self._timeout_seconds,
                    )
                except TimeoutError:
                    self._record("timeout", actor, "Player response timed out.")
                    outcome = Outcome.WHITE_WIN if opponent == "white" else Outcome.BLACK_WIN
                    return self._result(board, outcome, TerminationReason.TIMEOUT)
                except InfrastructureError as error:
                    self._record("infrastructure_error", "referee", str(error))
                    return self._result(
                        board,
                        None,
                        TerminationReason.INFRASTRUCTURE,
                        status=MatchStatus.INVALID,
                    )
                self._record_message(actor, "assistant", response)
                command = response.strip()
                if not command:
                    self._record("refusal", actor, "Player returned no formal response.")
                    outcome = Outcome.WHITE_WIN if opponent == "white" else Outcome.BLACK_WIN
                    return self._result(board, outcome, TerminationReason.REFUSAL)
                if command == "resign":
                    self._record("resignation", actor, response)
                    outcome = Outcome.WHITE_WIN if opponent == "white" else Outcome.BLACK_WIN
                    return self._result(board, outcome, TerminationReason.RESIGNATION)
                try:
                    if re.fullmatch(r"[a-h][1-8][a-h][1-8][nbrq]?", command) is None:
                        raise chess.InvalidMoveError("not coordinate chess")
                    move = board.parse_uci(command)
                    break
                except (chess.InvalidMoveError, chess.IllegalMoveError):
                    self._record("invalid_response", actor, response)
                    if attempt == 1:
                        outcome = Outcome.WHITE_WIN if opponent == "white" else Outcome.BLACK_WIN
                        return self._result(board, outcome, TerminationReason.ILLEGAL_MOVES)
                    self._record_message(
                        actor,
                        "user",
                        "Invalid response. Reply with one legal coordinate move or resign.",
                    )
            san = board.san(move)
            board.push(move)
            self._record(
                "move",
                actor,
                response,
                move_uci=move.uci(),
                san=san,
                fen=board.fen(),
            )
            result = self._automatic_result(board)
            if result is not None:
                return result
            if len(board.move_stack) >= self._max_plies:
                return self._result(board, Outcome.DRAW, TerminationReason.MOVE_LIMIT)
            self._record_message(
                opponent,
                "user",
                f"Opponent move: {move.uci()}. Submit your next move.",
            )
