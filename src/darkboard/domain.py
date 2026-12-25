"""Closed domain vocabulary shared by storage, rating and orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, Self

__all__ = ["DuplicateIdentity", "GameKind", "MatchPurpose"]


class GameKind(StrEnum):
    """Closed set of game kinds supported by the current implementation."""

    CHESS = "chess"

    @property
    def label(self) -> str:
        return "国际象棋"

    @classmethod
    def parse(cls, value: GameKind | str) -> GameKind:
        if isinstance(value, cls):
            return value
        try:
            return cls(value)
        except ValueError:
            raise ValueError(f"unsupported game kind: {value!r}") from None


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
