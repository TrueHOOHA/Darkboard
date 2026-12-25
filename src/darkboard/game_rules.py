from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

import chess

from darkboard.domain import GameKind, Outcome, TerminationReason

CHESS_SYSTEM_PROMPT = """You are playing blind chess through a text referee.
The game starts from the standard initial position. You never receive a board,
FEN, legal-move list, or position summary. Track the position from the dialogue.
Reply with exactly one coordinate move such as e2e4 or e7e8q, or resign.
Do not use code fences, explanations, or any other text."""

CHESS_PROTOCOL_VERSION = "darkboard-blind-chess-v1"

XIANGQI_SYSTEM_PROMPT = """You are playing blind xiangqi (Chinese chess) through a text referee.
The game starts from the standard initial position. Red moves first. You never receive a board,
FEN, legal-move list, or position summary. Track the position from the dialogue.
Reply with exactly one coordinate move such as h2e2 or b0c2, or resign.
Do not use code fences, explanations, or any other text."""

XIANGQI_PROTOCOL_VERSION = "darkboard-blind-xiangqi-v1"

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
    game_kind: GameKind
    protocol_version: str
    system_prompt: str

    @property
    def plies(self) -> int: ...

    @property
    def to_move(self) -> str: ...

    @property
    def initial_fen(self) -> str: ...

    def first_user_message(self, actor: str) -> str: ...

    def opponent_move_message(self, actor: str, move_text: str, *, introduce: bool) -> str: ...

    def apply_move(self, command: str) -> AppliedMove: ...

    def automatic_result(self) -> Adjudication | None: ...


class ChessRules:
    game_kind = GameKind.CHESS
    protocol_version = CHESS_PROTOCOL_VERSION
    system_prompt = CHESS_SYSTEM_PROMPT

    def __init__(self) -> None:
        self._board = chess.Board()
        self._initial_fen = self._board.fen()

    @property
    def plies(self) -> int:
        return len(self._board.move_stack)

    @property
    def to_move(self) -> str:
        return "white" if self._board.turn else "black"

    @property
    def initial_fen(self) -> str:
        return self._initial_fen

    def first_user_message(self, actor: str) -> str:
        side = self.game_kind.side_name(actor)
        return f"You are {side}. The game is ready. Submit your first move."

    def opponent_move_message(self, actor: str, move_text: str, *, introduce: bool) -> str:
        return f"Opponent move: {move_text}. Submit your next move."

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


def create_rules(game_kind: GameKind | str) -> GameRules:
    kind = GameKind.parse(game_kind)
    if kind is GameKind.CHESS:
        return ChessRules()
    from darkboard.xiangqi import XiangqiRules

    return XiangqiRules()


def protocol_version_for(game_kind: GameKind | str) -> str:
    return create_rules(game_kind).protocol_version
