"""Closed domain vocabulary shared by storage, rating and orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, Self

__all__ = [
    "DuplicateIdentity",
    "GameKind",
    "MatchPurpose",
    "MatchStatus",
    "Outcome",
    "TerminationReason",
]


class GameKind(StrEnum):
    """Closed set of game kinds supported by the current implementation."""

    CHESS = "chess"
    XIANGQI = "xiangqi"

    @property
    def label(self) -> str:
        if self is GameKind.CHESS:
            return "国际象棋"
        return "中国象棋"

    @property
    def first_side_label(self) -> str:
        return "白方" if self is GameKind.CHESS else "红方"

    @property
    def second_side_label(self) -> str:
        return "黑方"

    @property
    def first_side_name(self) -> str:
        return "White" if self is GameKind.CHESS else "Red"

    @property
    def second_side_name(self) -> str:
        return "Black"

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

    @classmethod
    def parse(cls, value: GameKind | str) -> GameKind:
        if isinstance(value, cls):
            return value
        try:
            return cls(value)
        except ValueError:
            raise ValueError(f"unsupported game kind: {value!r}") from None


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
    PERPETUAL_CHECK = "perpetual_check"
    MOVE_COUNT_DRAW = "move_count_draw"
    AUTOMATIC_DRAW = "automatic_draw"
    MOVE_LIMIT = "move_limit"
    RESIGNATION = "resignation"
    ILLEGAL_MOVES = "illegal_moves"
    TIMEOUT = "timeout"
    REFUSAL = "refusal"
    INFRASTRUCTURE = "infrastructure"


class MatchPurpose(StrEnum):
    FREE = "free"
    CALIBRATION = "calibration"
    CANDIDATE = "candidate"

    @classmethod
    def parse(cls, value: MatchPurpose | str) -> MatchPurpose:
        if isinstance(value, cls):
            return value
        try:
            return cls(value)
        except ValueError:
            raise ValueError(f"unknown match purpose: {value!r}") from None


class _DuplicateSource(Protocol):
    @property
    def rating_version_id(self) -> str | None: ...

    @property
    def purpose(self) -> MatchPurpose: ...

    @property
    def game_kind(self) -> GameKind: ...

    @property
    def white_id(self) -> str: ...

    @property
    def black_id(self) -> str: ...


@dataclass(frozen=True)
class DuplicateIdentity:
    """Shared duplicate-match identity used by SQL and Elo estimation."""

    rating_version_id: str | None
    purpose: MatchPurpose
    game_kind: GameKind
    white_id: str
    black_id: str
    fingerprint: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "purpose", MatchPurpose.parse(self.purpose))
        object.__setattr__(self, "game_kind", GameKind.parse(self.game_kind))

    @classmethod
    def of(cls, source: _DuplicateSource, fingerprint: str) -> Self:
        return cls(
            rating_version_id=source.rating_version_id,
            purpose=source.purpose,
            game_kind=source.game_kind,
            white_id=source.white_id,
            black_id=source.black_id,
            fingerprint=fingerprint,
        )

    def sql_parameters(self) -> tuple[str | None, str, str, str, str, str]:
        return (
            self.rating_version_id,
            self.purpose.value,
            self.game_kind.value,
            self.white_id,
            self.black_id,
            self.fingerprint,
        )
