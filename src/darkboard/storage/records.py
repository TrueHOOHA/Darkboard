from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from typing import Any, Self

from darkboard.domain import GameKind, MatchPurpose
from darkboard.game_rules import game_spec


@dataclass(frozen=True)
class PlayerRecord:
    id: str
    name: str
    provider: str
    model: str
    base_url: str
    temperature: float | None
    max_tokens: int
    script: str
    created_at: str


@dataclass(frozen=True)
class MatchRecord:
    id: str
    pair_id: str
    white_id: str
    black_id: str
    white_name: str
    black_name: str
    status: str
    outcome: str | None
    reason: str | None
    plies: int
    created_at: str
    finished_at: str | None
    fingerprint: str | None
    duplicate_of: str | None
    rating_version_id: str | None
    purpose: MatchPurpose
    batch_id: str | None
    game_kind: GameKind = GameKind.CHESS

    def __post_init__(self) -> None:
        object.__setattr__(self, "purpose", MatchPurpose.parse(self.purpose))
        object.__setattr__(self, "game_kind", GameKind.parse(self.game_kind))


@dataclass(frozen=True)
class CompletedPairGame:
    match: MatchRecord
    moves: tuple[str, ...]


@dataclass(frozen=True)
class CompletedPair:
    pair_id: str
    games: tuple[CompletedPairGame, ...]


@dataclass(frozen=True)
class RatingVersionRecord:
    id: str
    name: str
    status: str
    created_at: str
    finalized_at: str | None
    game_kind: GameKind = GameKind.CHESS
    # Protocol the version was created under; None for versions created before
    # the protocol version was recorded.
    protocol_version: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "game_kind", GameKind.parse(self.game_kind))


@dataclass(frozen=True)
class EvaluationBatchRecord:
    id: str
    rating_version_id: str
    candidate_id: str
    status: str
    created_at: str
    completed_at: str | None


@dataclass(frozen=True)
class LeaderboardEntry:
    player_id: str
    name: str
    kind: str
    rating: float | None
    ci_low: float | None
    ci_high: float | None
    effective_games: int
    duplicate_games: int


@dataclass(frozen=True)
class MatchOrigin:
    """Validated rating/version/batch namespace of a match."""

    rating_version_id: str | None
    purpose: MatchPurpose
    batch_id: str | None
    game_kind: GameKind = GameKind.CHESS

    def __post_init__(self) -> None:
        purpose = MatchPurpose.parse(self.purpose)
        game_kind = GameKind.parse(self.game_kind)
        object.__setattr__(self, "purpose", purpose)
        object.__setattr__(self, "game_kind", game_kind)
        if purpose is MatchPurpose.FREE:
            if self.rating_version_id is not None or self.batch_id is not None:
                raise ValueError("free matches cannot belong to a rating version or batch")
        elif purpose is MatchPurpose.CALIBRATION:
            if not self.rating_version_id:
                raise ValueError("calibration matches require a rating version")
            if self.batch_id is not None:
                raise ValueError("calibration matches cannot belong to an evaluation batch")
        elif purpose is MatchPurpose.CANDIDATE:
            if not self.rating_version_id:
                raise ValueError("candidate matches require a rating version")
            if not self.batch_id:
                raise ValueError("candidate matches require an evaluation batch")
        else:
            raise ValueError(f"unknown match purpose: {self.purpose!r}")

    @classmethod
    def free(cls, game_kind: GameKind | str = GameKind.CHESS) -> Self:
        return cls(
            rating_version_id=None,
            purpose=MatchPurpose.FREE,
            batch_id=None,
            game_kind=GameKind.parse(game_kind),
        )

    @classmethod
    def calibration(
        cls, rating_version_id: str, game_kind: GameKind | str = GameKind.CHESS
    ) -> Self:
        return cls(
            rating_version_id=rating_version_id,
            purpose=MatchPurpose.CALIBRATION,
            batch_id=None,
            game_kind=GameKind.parse(game_kind),
        )

    @classmethod
    def candidate(
        cls,
        rating_version_id: str,
        batch_id: str,
        game_kind: GameKind | str = GameKind.CHESS,
    ) -> Self:
        return cls(
            rating_version_id=rating_version_id,
            purpose=MatchPurpose.CANDIDATE,
            batch_id=batch_id,
            game_kind=GameKind.parse(game_kind),
        )


def player_from_row(row: sqlite3.Row) -> PlayerRecord:
    return PlayerRecord(**dict(row))


def match_from_row(row: sqlite3.Row) -> MatchRecord:
    values = dict(row)
    return MatchRecord(**{field: values[field] for field in MatchRecord.__dataclass_fields__})


def rating_version_from_row(row: sqlite3.Row) -> RatingVersionRecord:
    return RatingVersionRecord(**dict(row))


def player_config_snapshot(player: PlayerRecord) -> dict[str, Any]:
    return {
        "id": player.id,
        "name": player.name,
        "provider": player.provider,
        "model": player.model,
        "base_url": player.base_url,
        "temperature": player.temperature,
        "max_tokens": player.max_tokens,
        "script": player.script,
    }


def build_match_metadata(
    match: MatchRecord, white: PlayerRecord, black: PlayerRecord
) -> dict[str, Any]:
    return {
        "kind": "metadata",
        "protocol_version": game_spec(match.game_kind).protocol_version,
        "game_kind": match.game_kind.value,
        "match_id": match.id,
        "pair_id": match.pair_id,
        "rating_version_id": match.rating_version_id,
        "purpose": match.purpose.value,
        "batch_id": match.batch_id,
        "created_at": match.created_at,
        "white": player_config_snapshot(white),
        "black": player_config_snapshot(black),
    }


def public_player(player: PlayerRecord) -> dict[str, Any]:
    return asdict(player)


def public_match(match: MatchRecord) -> dict[str, Any]:
    return asdict(match)
