from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import chess

from darkboard.domain import GameKind, Outcome, TerminationReason

CHESS_SYSTEM_PROMPT = """You are playing blind chess through a text referee.
The game starts from the standard initial position. White moves first. You never receive a board,
FEN, legal-move list, or position summary. Track the position from the dialogue.
Reply with exactly one coordinate move such as e2e4, or e7e8q for a promotion, or resign.
Do not use code fences, explanations, or any other text."""

CHESS_PROTOCOL_VERSION = "darkboard-blind-chess-v2"
CHESS_INITIAL_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

XIANGQI_SYSTEM_PROMPT = """You are playing blind xiangqi (Chinese chess) through a text referee.
The game starts from the standard initial position. Red moves first. You never receive a board,
FEN, legal-move list, or position summary. Track the position from the dialogue.
Moves use ICCS coordinates: columns a to i from left to right seen from Red's side, and rows
0 to 9 from Red's back rank (0) to Black's back rank (9).
Reply with exactly one coordinate move such as h2e2 or b0c2, or resign.
Do not use code fences, explanations, or any other text."""

XIANGQI_PROTOCOL_VERSION = "darkboard-blind-xiangqi-v2"
XIANGQI_INITIAL_FEN = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1"

GO_SYSTEM_PROMPT = """You are playing blind Go (weiqi) through a text referee.
The game starts from the standard 19x19 empty board. Black moves first. You never receive a board,
FEN, legal-move list, or position summary. Track the position from the dialogue.
A coordinate names one intersection: a column letter from a to t (the letter i is skipped),
left to right seen from Black's side, and a row number from 1 to 19, counted from Black's
side at the bottom (1) to White's side at the top (19).
Reply with exactly one move such as d4 or q16, or pass, or resign.
Do not use code fences, explanations, or any other text."""

GO_PROTOCOL_VERSION = "darkboard-blind-go-v2"
GO_INITIAL_FEN = "/".join(["." * 19] * 19) + " b 0 1"

_DEFAULT_INVALID_RESPONSE_MESSAGE = (
    "Invalid response. Reply with one legal coordinate move or resign."
)
_GO_INVALID_RESPONSE_MESSAGE = (
    "Invalid response. Reply with one legal coordinate move, pass, or resign."
)

_CHESS_COORDINATE = re.compile(r"[a-h][1-8][a-h][1-8][nbrq]?")


class InvalidMoveError(Exception):
    """A player's formal text is not a legal coordinate move for the game."""


@dataclass(frozen=True)
class AppliedMove:
    move_text: str
    notation: str | None
    position: str


@dataclass(frozen=True)
class Adjudication:
    outcome: Outcome
    reason: TerminationReason


class GameRules(Protocol):
    """Stateful rules engine for one in-progress match."""

    @property
    def plies(self) -> int: ...

    @property
    def to_move(self) -> str: ...

    def apply_move(self, command: str) -> AppliedMove: ...

    def automatic_result(self) -> Adjudication | None: ...


@dataclass(frozen=True)
class GameKindSpec:
    """Static contract for one Game Kind: presentation, protocol, messages and rules factory."""

    kind: GameKind
    label: str
    first_side_label: str
    second_side_label: str
    first_side_name: str
    second_side_name: str
    protocol_version: str
    system_prompt: str
    initial_fen: str
    initial_notice: str
    introduce_second_mover: bool
    rules_factory: Callable[[], GameRules]
    max_plies: int
    invalid_response_message: str
    board_rows: int
    board_columns: int

    def side_label(self, actor: str) -> str:
        if actor == "white":
            return self.first_side_label
        if actor == "black":
            return self.second_side_label
        raise ValueError(f"unknown side actor: {actor!r}")

    def side_name(self, actor: str) -> str:
        if actor == "white":
            return self.first_side_name
        if actor == "black":
            return self.second_side_name
        raise ValueError(f"unknown side actor: {actor!r}")

    def outcome_label(self, outcome: Outcome | str | None) -> str:
        value = outcome.value if isinstance(outcome, Outcome) else outcome
        if value == Outcome.WHITE_WIN.value:
            return f"{self.first_side_label}胜"
        if value == Outcome.BLACK_WIN.value:
            return f"{self.second_side_label}胜"
        if value == Outcome.DRAW.value:
            return "和棋"
        return "—"

    def first_user_message(self, actor: str) -> str:
        return f"You are {self.side_name(actor)}. {self.initial_notice} Submit your first move."

    def opponent_move_message(self, actor: str, move_text: str, *, introduce: bool) -> str:
        if self.introduce_second_mover and introduce and actor == "black":
            return (
                f"You are {self.side_name(actor)}. "
                f"Opponent move: {move_text}. Submit your next move."
            )
        return f"Opponent move: {move_text}. Submit your next move."


class ChessRules:
    """Stateful international chess rules backed by python-chess."""

    def __init__(self) -> None:
        self._board = chess.Board()

    @property
    def plies(self) -> int:
        return len(self._board.move_stack)

    @property
    def to_move(self) -> str:
        return "white" if self._board.turn else "black"

    def apply_move(self, command: str) -> AppliedMove:
        try:
            if _CHESS_COORDINATE.fullmatch(command) is None:
                raise chess.InvalidMoveError("not coordinate chess")
            move = self._board.parse_uci(command)
        except (chess.InvalidMoveError, chess.IllegalMoveError) as error:
            raise InvalidMoveError(str(error)) from None
        san = self._board.san(move)
        self._board.push(move)
        return AppliedMove(
            move_text=move.uci(),
            notation=san,
            position=self._board.fen(),
        )

    def automatic_result(self) -> Adjudication | None:
        board = self._board
        if not board.is_game_over(claim_draw=True):
            return None
        if board.is_checkmate():
            outcome = Outcome.BLACK_WIN if board.turn else Outcome.WHITE_WIN
            return Adjudication(outcome, TerminationReason.CHECKMATE)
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
        return Adjudication(Outcome.DRAW, reason)


def _create_xiangqi_rules() -> GameRules:
    from darkboard.xiangqi import XiangqiPosition

    return XiangqiPosition()


def _create_go_rules() -> GameRules:
    from darkboard.go import GoPosition

    return GoPosition()


CHESS_SPEC = GameKindSpec(
    kind=GameKind.CHESS,
    label="国际象棋",
    first_side_label="白方",
    second_side_label="黑方",
    first_side_name="White",
    second_side_name="Black",
    protocol_version=CHESS_PROTOCOL_VERSION,
    system_prompt=CHESS_SYSTEM_PROMPT,
    initial_fen=CHESS_INITIAL_FEN,
    initial_notice="White moves first.",
    introduce_second_mover=True,
    rules_factory=ChessRules,
    max_plies=300,
    invalid_response_message=_DEFAULT_INVALID_RESPONSE_MESSAGE,
    board_rows=8,
    board_columns=8,
)

XIANGQI_SPEC = GameKindSpec(
    kind=GameKind.XIANGQI,
    label="中国象棋",
    first_side_label="红方",
    second_side_label="黑方",
    first_side_name="Red",
    second_side_name="Black",
    protocol_version=XIANGQI_PROTOCOL_VERSION,
    system_prompt=XIANGQI_SYSTEM_PROMPT,
    initial_fen=XIANGQI_INITIAL_FEN,
    initial_notice="Red moves first.",
    introduce_second_mover=True,
    rules_factory=_create_xiangqi_rules,
    max_plies=300,
    invalid_response_message=_DEFAULT_INVALID_RESPONSE_MESSAGE,
    board_rows=10,
    board_columns=9,
)

GO_SPEC = GameKindSpec(
    kind=GameKind.GO,
    label="围棋",
    first_side_label="黑方",
    second_side_label="白方",
    first_side_name="Black",
    second_side_name="White",
    protocol_version=GO_PROTOCOL_VERSION,
    system_prompt=GO_SYSTEM_PROMPT,
    initial_fen=GO_INITIAL_FEN,
    initial_notice="Black moves first.",
    introduce_second_mover=True,
    rules_factory=_create_go_rules,
    max_plies=600,
    invalid_response_message=_GO_INVALID_RESPONSE_MESSAGE,
    board_rows=19,
    board_columns=19,
)

GAME_SPECS: dict[GameKind, GameKindSpec] = {
    GameKind.CHESS: CHESS_SPEC,
    GameKind.XIANGQI: XIANGQI_SPEC,
    GameKind.GO: GO_SPEC,
}


def game_spec(value: GameKind | str) -> GameKindSpec:
    return GAME_SPECS[GameKind.parse(value)]


def create_rules(value: GameKind | str) -> GameRules:
    return game_spec(value).rules_factory()
