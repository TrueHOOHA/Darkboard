from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from typing import Any, Self

from darkboard.match import PROTOCOL_VERSION
from darkboard.rating import DEFAULT_GAME_KIND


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
    purpose: str
    batch_id: str | None
    game_kind: str = DEFAULT_GAME_KIND


@dataclass(frozen=True)
class RatingVersionRecord:
    id: str
    name: str
    status: str
    created_at: str
    finalized_at: str | None
    game_kind: str = DEFAULT_GAME_KIND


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
    purpose: str
    batch_id: str | None
    game_kind: str = DEFAULT_GAME_KIND

    def __post_init__(self) -> None:
        if not self.game_kind or not self.game_kind.strip():
            raise ValueError("game_kind must be a non-empty string")
        if self.purpose == "free":
            if self.rating_version_id is not None or self.batch_id is not None:
                raise ValueError("free matches cannot belong to a rating version or batch")
        elif self.purpose == "calibration":
            if not self.rating_version_id:
                raise ValueError("calibration matches require a rating version")
            if self.batch_id is not None:
                raise ValueError("calibration matches cannot belong to an evaluation batch")
        elif self.purpose == "candidate":
            if not self.rating_version_id:
                raise ValueError("candidate matches require a rating version")
            if not self.batch_id:
                raise ValueError("candidate matches require an evaluation batch")
        else:
            raise ValueError(f"unknown match purpose: {self.purpose!r}")

    @classmethod
    def free(cls, game_kind: str = DEFAULT_GAME_KIND) -> Self:
        return cls(
            rating_version_id=None,
            purpose="free",
            batch_id=None,
            game_kind=game_kind,
        )

    @classmethod
    def calibration(cls, rating_version_id: str, game_kind: str = DEFAULT_GAME_KIND) -> Self:
        return cls(
            rating_version_id=rating_version_id,
            purpose="calibration",
            batch_id=None,
            game_kind=game_kind,
        )

    @classmethod
    def candidate(
        cls,
        rating_version_id: str,
        batch_id: str,
        game_kind: str = DEFAULT_GAME_KIND,
    ) -> Self:
        return cls(
            rating_version_id=rating_version_id,
            purpose="candidate",
            batch_id=batch_id,
            game_kind=game_kind,
        )


def player_from_row(row: sqlite3.Row) -> PlayerRecord:
    return PlayerRecord(**dict(row))


def match_from_row(row: sqlite3.Row) -> MatchRecord:
    values = dict(row)
    return MatchRecord(**{field: values[field] for field in MatchRecord.__dataclass_fields__})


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
        "protocol_version": PROTOCOL_VERSION,
        "game_kind": match.game_kind,
        "match_id": match.id,
        "pair_id": match.pair_id,
        "rating_version_id": match.rating_version_id,
        "purpose": match.purpose,
        "batch_id": match.batch_id,
        "created_at": match.created_at,
        "white": player_config_snapshot(white),
        "black": player_config_snapshot(black),
    }


def public_player(player: PlayerRecord) -> dict[str, Any]:
    return asdict(player)


def public_match(match: MatchRecord) -> dict[str, Any]:
    return asdict(match)
