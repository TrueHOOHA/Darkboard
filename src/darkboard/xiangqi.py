from __future__ import annotations

from dataclasses import dataclass

from darkboard.domain import GameKind, Outcome, TerminationReason
from darkboard.game_rules import (
    XIANGQI_PROTOCOL_VERSION,
    XIANGQI_SYSTEM_PROMPT,
    Adjudication,
    AppliedMove,
    InvalidMoveError,
)

INITIAL_FEN = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1"
_FILES = "abcdefghi"
_RANKS = "0123456789"
_INITIAL_ROWS = (
    "rnbakabnr",
    "9",
    "1c5c1",
    "p1p1p1p1p",
    "9",
    "9",
    "P1P1P1P1P",
    "1C5C1",
    "9",
    "RNBAKABNR",
)


@dataclass(frozen=True)
class _MoveRecord:
    actor: str
    gave_check: bool


def _inside(rank: int, file: int) -> bool:
    return 0 <= rank <= 9 and 0 <= file <= 8


def _in_palace(red: bool, rank: int, file: int) -> bool:
    if not 3 <= file <= 5:
        return False
    return 0 <= rank <= 2 if red else 7 <= rank <= 9


def _on_own_side(red: bool, rank: int) -> bool:
    return rank <= 4 if red else rank >= 5


class XiangqiPosition:
    """Deterministic Chinese chess rules and position history for one match."""

    def __init__(self) -> None:
        self._board = ["."] * 90
        for row_index, row in enumerate(_INITIAL_ROWS):
            rank = 9 - row_index
            file = 0
            for token in row:
                if token.isdigit():
                    file += int(token)
                else:
                    self._board[rank * 9 + file] = token
                    file += 1
        self._turn = "w"
        self._halfmove = 0
        self._fullmove = 1
        self._history: list[_MoveRecord] = []
        self._keys = [self._position_key()]
        self._result: Adjudication | None = None

    @property
    def plies(self) -> int:
        return len(self._history)

    @property
    def to_move(self) -> str:
        return "white" if self._turn == "w" else "black"

    @property
    def result(self) -> Adjudication | None:
        return self._result

    def _position_key(self) -> str:
        return f"{self._placement()} {self._turn}"

    def _placement(self) -> str:
        rows: list[str] = []
        for rank in range(9, -1, -1):
            empty = 0
            row: list[str] = []
            for file in range(9):
                piece = self._board[rank * 9 + file]
                if piece == ".":
                    empty += 1
                    continue
                if empty:
                    row.append(str(empty))
                    empty = 0
                row.append(piece)
            if empty:
                row.append(str(empty))
            rows.append("".join(row))
        return "/".join(rows)

    def fen(self) -> str:
        turn = "w" if self._turn == "w" else "b"
        return f"{self._placement()} {turn} - - {self._halfmove} {self._fullmove}"

    def _count_between(
        self, sr: int, sc: int, tr: int, tc: int
    ) -> int:
        if sr == tr:
            step_c = 1 if tc > sc else -1
            return sum(
                self._board[sr * 9 + c] != "."
                for c in range(sc + step_c, tc, step_c)
            )
        if sc == tc:
            step_r = 1 if tr > sr else -1
            return sum(
                self._board[r * 9 + sc] != "."
                for r in range(sr + step_r, tr, step_r)
            )
        return -1

    def _piece_attacks(
        self, sr: int, sc: int, tr: int, tc: int, *, by_red: bool
    ) -> bool:
        piece = self._board[sr * 9 + sc]
        if piece == "." or piece.isupper() != by_red:
            return False
        kind = piece.upper()
        dr = tr - sr
        dc = tc - sc
        if kind == "K":
            if abs(dr) + abs(dc) == 1 and _in_palace(by_red, tr, tc):
                return True
            return dc == 0 and dr != 0 and self._count_between(sr, sc, tr, tc) == 0
        if kind == "A":
            return abs(dr) == 1 and abs(dc) == 1 and _in_palace(by_red, tr, tc)
        if kind == "B":
            if abs(dr) != 2 or abs(dc) != 2 or not _on_own_side(by_red, tr):
                return False
            eye = self._board[((sr + tr) // 2) * 9 + (sc + tc) // 2]
            return eye == "."
        if kind == "N":
            if not (
                (abs(dr) == 2 and abs(dc) == 1)
                or (abs(dr) == 1 and abs(dc) == 2)
            ):
                return False
            if abs(dr) == 2:
                leg_r, leg_c = sr + dr // 2, sc
            else:
                leg_r, leg_c = sr, sc + dc // 2
            return self._board[leg_r * 9 + leg_c] == "."
        if kind == "R":
            return (
                (dr == 0 or dc == 0)
                and (dr != 0 or dc != 0)
                and self._count_between(sr, sc, tr, tc) == 0
            )
        if kind == "C":
            return (
                (dr == 0 or dc == 0)
                and (dr != 0 or dc != 0)
                and self._count_between(sr, sc, tr, tc) == 1
            )
        if kind == "P":
            if by_red:
                if dr == 1 and dc == 0:
                    return True
                return sr >= 5 and dr == 0 and abs(dc) == 1
            if dr == -1 and dc == 0:
                return True
            return sr <= 4 and dr == 0 and abs(dc) == 1
        return False

    def _in_check(self, board: list[str], side: str) -> bool:
        king = "K" if side == "w" else "k"
        try:
            sq = board.index(king)
        except ValueError:
            return False
        kr, kc = divmod(sq, 9)
        for sr in range(10):
            for sc in range(9):
                piece = board[sr * 9 + sc]
                if piece == ".":
                    continue
                if piece.isupper() != (side == "b"):
                    continue
                if self._piece_attacks_with_board(
                    board, sr, sc, kr, kc, by_red=(side == "b")
                ):
                    return True
        return False

    def _piece_attacks_with_board(
        self,
        board: list[str],
        sr: int,
        sc: int,
        tr: int,
        tc: int,
        *,
        by_red: bool,
    ) -> bool:
        current = self._board
        self._board = board
        try:
            return self._piece_attacks(sr, sc, tr, tc, by_red=by_red)
        finally:
            self._board = current

    def _pseudo_targets(
        self, board: list[str], sr: int, sc: int
    ) -> list[tuple[int, int]]:
        piece = board[sr * 9 + sc]
        if piece == ".":
            return []
        red = piece.isupper()
        kind = piece.upper()
        targets: list[tuple[int, int]] = []

        def add(rank: int, file: int) -> bool:
            if not _inside(rank, file):
                return False
            target = board[rank * 9 + file]
            if target == ".":
                targets.append((rank, file))
                return True
            if target.isupper() != red and target.upper() != "K":
                targets.append((rank, file))
            return False

        if kind == "K":
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = sr + dr, sc + dc
                if _in_palace(red, nr, nc):
                    add(nr, nc)
        elif kind == "A":
            for dr, dc in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
                nr, nc = sr + dr, sc + dc
                if _in_palace(red, nr, nc):
                    add(nr, nc)
        elif kind == "B":
            for dr, dc in ((-2, -2), (-2, 2), (2, -2), (2, 2)):
                nr, nc = sr + dr, sc + dc
                if not _inside(nr, nc) or not _on_own_side(red, nr):
                    continue
                eye = board[(sr + dr // 2) * 9 + (sc + dc // 2)]
                if eye == ".":
                    add(nr, nc)
        elif kind == "N":
            for dr, dc, lr, lc in (
                (-2, -1, -1, 0),
                (-2, 1, -1, 0),
                (-1, -2, 0, -1),
                (-1, 2, 0, 1),
                (1, -2, 0, -1),
                (1, 2, 0, 1),
                (2, -1, 1, 0),
                (2, 1, 1, 0),
            ):
                nr, nc = sr + dr, sc + dc
                if not _inside(nr, nc):
                    continue
                if board[(sr + lr) * 9 + (sc + lc)] == ".":
                    add(nr, nc)
        elif kind == "R":
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = sr + dr, sc + dc
                while _inside(nr, nc):
                    if add(nr, nc):
                        nr += dr
                        nc += dc
                        continue
                    break
        elif kind == "C":
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nr, nc = sr + dr, sc + dc
                screens = 0
                while _inside(nr, nc):
                    target = board[nr * 9 + nc]
                    if screens == 0:
                        if target == ".":
                            targets.append((nr, nc))
                        else:
                            screens = 1
                    elif target != ".":
                        if target.isupper() != red and target.upper() != "K":
                            targets.append((nr, nc))
                        break
                    nr += dr
                    nc += dc
        elif kind == "P":
            dr = 1 if red else -1
            add(sr + dr, sc)
            crossed = sr >= 5 if red else sr <= 4
            if crossed:
                add(sr, sc - 1)
                add(sr, sc + 1)
        return targets

    def _legal_targets(
        self, board: list[str], sr: int, sc: int
    ) -> list[tuple[int, int]]:
        piece = board[sr * 9 + sc]
        if piece == ".":
            return []
        side = "w" if piece.isupper() else "b"
        legal: list[tuple[int, int]] = []
        for tr, tc in self._pseudo_targets(board, sr, sc):
            target_index = tr * 9 + tc
            source_index = sr * 9 + sc
            captured = board[target_index]
            board[target_index] = piece
            board[source_index] = "."
            if not self._in_check(board, side):
                legal.append((tr, tc))
            board[source_index] = piece
            board[target_index] = captured
        return legal

    def _has_legal_move(self, board: list[str], side: str) -> bool:
        want_red = side == "w"
        for sq, piece in enumerate(board):
            if piece == "." or piece.isupper() != want_red:
                continue
            sr, sc = divmod(sq, 9)
            if self._legal_targets(board, sr, sc):
                return True
        return False

    def _determine_result(self, mover: str) -> Adjudication | None:
        next_side = self._turn
        in_check = self._in_check(self._board, next_side)
        if not self._has_legal_move(self._board, next_side):
            outcome = Outcome.WHITE_WIN if mover == "w" else Outcome.BLACK_WIN
            reason = (
                TerminationReason.CHECKMATE
                if in_check
                else TerminationReason.STALEMATE
            )
            return Adjudication(outcome, reason)

        key = self._keys[-1]
        occurrences = [i for i, seen in enumerate(self._keys) if seen == key]
        if len(occurrences) >= 3:
            previous_index = occurrences[-2]
            cycle = self._history[previous_index:]
            white_moves = [move for move in cycle if move.actor == "white"]
            black_moves = [move for move in cycle if move.actor == "black"]
            white_perpetual = bool(white_moves) and all(
                move.gave_check for move in white_moves
            )
            black_perpetual = bool(black_moves) and all(
                move.gave_check for move in black_moves
            )
            if white_perpetual != black_perpetual:
                outcome = (
                    Outcome.BLACK_WIN if white_perpetual else Outcome.WHITE_WIN
                )
                return Adjudication(outcome, TerminationReason.PERPETUAL_CHECK)
            return Adjudication(Outcome.DRAW, TerminationReason.REPETITION)
        return None

    def apply_move(self, command: str) -> AppliedMove:
        if (
            len(command) != 4
            or command[0] not in _FILES
            or command[1] not in _RANKS
            or command[2] not in _FILES
            or command[3] not in _RANKS
        ):
            raise InvalidMoveError("not coordinate xiangqi")
        sr = int(command[1])
        sc = _FILES.index(command[0])
        tr = int(command[3])
        tc = _FILES.index(command[2])
        source = sr * 9 + sc
        target = tr * 9 + tc
        piece = self._board[source]
        if piece == ".":
            raise InvalidMoveError("no piece on source square")
        side = "w" if piece.isupper() else "b"
        if side != self._turn:
            raise InvalidMoveError("piece does not belong to the side to move")
        if (tr, tc) not in self._legal_targets(self._board, sr, sc):
            raise InvalidMoveError("illegal move")

        captured = self._board[target]
        self._board[target] = piece
        self._board[source] = "."
        mover = self._turn
        self._turn = "b" if mover == "w" else "w"
        if piece.upper() == "P" or captured != ".":
            self._halfmove = 0
        else:
            self._halfmove += 1
        if mover == "b":
            self._fullmove += 1
        gave_check = self._in_check(self._board, self._turn)
        self._history.append(
            _MoveRecord(
                actor="white" if mover == "w" else "black",
                gave_check=gave_check,
            )
        )
        self._keys.append(self._position_key())
        self._result = self._determine_result(mover)
        return AppliedMove(move_text=command, notation=None, position=self.fen())


class XiangqiRules:
    game_kind = GameKind.XIANGQI
    protocol_version = XIANGQI_PROTOCOL_VERSION
    system_prompt = XIANGQI_SYSTEM_PROMPT

    def __init__(self) -> None:
        self._position = XiangqiPosition()

    @property
    def plies(self) -> int:
        return self._position.plies

    @property
    def to_move(self) -> str:
        return self._position.to_move

    def first_user_message(self, actor: str) -> str:
        return "You are Red. Red moves first. Submit your first move."

    def opponent_move_message(
        self, actor: str, move_text: str, *, include_identity: bool
    ) -> str:
        if include_identity and actor == "black":
            return f"You are Black. Opponent move: {move_text}. Submit your next move."
        return f"Opponent move: {move_text}. Submit your next move."

    def apply_move(self, command: str) -> AppliedMove:
        return self._position.apply_move(command)

    def automatic_result(self) -> Adjudication | None:
        return self._position.result
