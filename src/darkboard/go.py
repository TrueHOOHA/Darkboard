from __future__ import annotations

import re

from darkboard.domain import Outcome, TerminationReason
from darkboard.game_rules import GO_INITIAL_FEN as INITIAL_FEN
from darkboard.game_rules import Adjudication, AppliedMove, InvalidMoveError

_COLUMNS = "abcdefghjklmnopqrst"
_COORDINATE = re.compile(r"[a-hj-t](?:1[0-9]|[1-9])")
_KOMI = 7.5
_DIRECTIONS = ((-1, 0), (1, 0), (0, -1), (0, 1))


def _parse_fen(fen: str) -> tuple[list[list[str]], str]:
    parts = fen.split()
    if len(parts) != 4:
        raise ValueError("go FEN must have four fields")
    placement, turn, first, second = parts
    if turn not in ("b", "w"):
        raise ValueError("go FEN turn must be 'b' or 'w'")
    if (first, second) != ("0", "1"):
        raise ValueError("go FEN counters must be 0 1")
    rows = placement.split("/")
    if len(rows) != 19:
        raise ValueError("go FEN must have nineteen rows")
    board: list[list[str]] = []
    for row in rows:
        if len(row) != 19:
            raise ValueError("go FEN row must have nineteen columns")
        if any(token not in ".BW" for token in row):
            raise ValueError("go FEN contains an invalid point")
        board.append(list(row))
    return board, turn


def _neighbors(row: int, column: int) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    for delta_row, delta_column in _DIRECTIONS:
        nr = row + delta_row
        nc = column + delta_column
        if 0 <= nr < 19 and 0 <= nc < 19:
            result.append((nr, nc))
    return result


class GoPosition:
    """Deterministic Go rules and position history for one match."""

    def __init__(self) -> None:
        self._initialize(INITIAL_FEN)

    @classmethod
    def from_fen(cls, fen: str) -> GoPosition:
        position = cls.__new__(cls)
        position._initialize(fen)
        return position

    def _initialize(self, fen: str) -> None:
        self._board, self._turn = _parse_fen(fen)
        self._plies = 0
        self._consecutive_passes = 0
        self._positions = {self._placement()}
        self._result: Adjudication | None = None
        self._initial_fen = self.fen()

    @property
    def plies(self) -> int:
        return self._plies

    @property
    def initial_fen(self) -> str:
        return self._initial_fen

    @property
    def to_move(self) -> str:
        return "white" if self._turn == "b" else "black"

    @property
    def result(self) -> Adjudication | None:
        return self._result

    def automatic_result(self) -> Adjudication | None:
        return self._result

    def _placement(self) -> str:
        return "/".join("".join(row) for row in self._board)

    def fen(self) -> str:
        return f"{self._placement()} {self._turn} 0 1"

    def _group_and_liberties(
        self, start_row: int, start_column: int
    ) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
        color = self._board[start_row][start_column]
        group: set[tuple[int, int]] = set()
        liberties: set[tuple[int, int]] = set()
        stack = [(start_row, start_column)]
        while stack:
            row, column = stack.pop()
            if (row, column) in group:
                continue
            group.add((row, column))
            for nr, nc in _neighbors(row, column):
                token = self._board[nr][nc]
                if token == ".":
                    liberties.add((nr, nc))
                elif token == color:
                    stack.append((nr, nc))
        return group, liberties

    def _score_current_board(self) -> Adjudication:
        black = 0
        white = 0
        visited = [[False] * 19 for _ in range(19)]
        for row in range(19):
            for column in range(19):
                token = self._board[row][column]
                if token == "B":
                    black += 1
                elif token == "W":
                    white += 1
                elif not visited[row][column]:
                    region: list[tuple[int, int]] = []
                    border: set[str] = set()
                    stack = [(row, column)]
                    visited[row][column] = True
                    while stack:
                        current_row, current_column = stack.pop()
                        region.append((current_row, current_column))
                        for nr, nc in _neighbors(current_row, current_column):
                            neighbor = self._board[nr][nc]
                            if neighbor == ".":
                                if not visited[nr][nc]:
                                    visited[nr][nc] = True
                                    stack.append((nr, nc))
                            else:
                                border.add(neighbor)
                    if border == {"B"}:
                        black += len(region)
                    elif border == {"W"}:
                        white += len(region)
        outcome = Outcome.WHITE_WIN if black > white + _KOMI else Outcome.BLACK_WIN
        return Adjudication(outcome, TerminationReason.SCORING)

    def apply_move(self, command: str) -> AppliedMove:
        if self._result is not None:
            raise InvalidMoveError("game is already over")
        if command == "pass":
            self._consecutive_passes += 1
            self._turn = "w" if self._turn == "b" else "b"
            self._plies += 1
            if self._consecutive_passes >= 2:
                self._result = self._score_current_board()
            return AppliedMove(move_text="pass", notation=None, position=self.fen())
        if _COORDINATE.fullmatch(command) is None:
            raise InvalidMoveError("not coordinate go")
        column = _COLUMNS.index(command[0])
        rank = int(command[1:])
        row = 19 - rank
        if self._board[row][column] != ".":
            raise InvalidMoveError("intersection is occupied")
        stone = "B" if self._turn == "b" else "W"
        opponent = "W" if stone == "B" else "B"
        previous_board = [current[:] for current in self._board]
        self._board[row][column] = stone
        for nr, nc in _neighbors(row, column):
            if self._board[nr][nc] != opponent:
                continue
            group, liberties = self._group_and_liberties(nr, nc)
            if not liberties:
                for gr, gc in group:
                    self._board[gr][gc] = "."
        _, own_liberties = self._group_and_liberties(row, column)
        if not own_liberties:
            self._board = previous_board
            raise InvalidMoveError("suicide is not allowed")
        placement = self._placement()
        if placement in self._positions:
            self._board = previous_board
            raise InvalidMoveError("positional superko violation")
        self._positions.add(placement)
        self._consecutive_passes = 0
        self._turn = "w" if self._turn == "b" else "b"
        self._plies += 1
        return AppliedMove(move_text=command, notation=None, position=self.fen())
