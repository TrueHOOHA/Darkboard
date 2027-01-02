from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from darkboard.benchmark.errors import BenchmarkError, BenchmarkErrorCode
from darkboard.benchmark.validation import (
    _CALIBRATION_KEYS,
    _ID_PATTERN,
    _REFERENCE_KEYS,
    _check_keys,
    _parse_game_kind,
    _parse_moves,
    _require_mapping,
    _require_non_negative_int,
    _require_number,
    _require_str,
    game_fingerprint,
    verify_replayed_game,
)
from darkboard.domain import GameKind, MatchPurpose
from darkboard.evidence import outcome_score
from darkboard.game_rules import game_spec
from darkboard.rating import RatingGame, estimate_reference_ratings

BENCHMARK_SCHEMA_VERSION = 2


DEFAULT_ANCHOR = 1500.0


@dataclass(frozen=True)
class PublicReferencePlayer:
    id: str
    display_name: str
    model: str
    quantization: str
    temperature: float
    max_tokens: int

    @classmethod
    def from_mapping(cls, payload: Mapping[str, Any]) -> PublicReferencePlayer:
        data = _require_mapping(payload, "reference player")
        _check_keys(data, _REFERENCE_KEYS, "reference player")
        player_id = _require_str(data, "id", label="reference player", max_length=80)
        if _ID_PATTERN.fullmatch(player_id) is None:
            raise BenchmarkError("reference player.id has an invalid format")
        display_name = _require_str(data, "display_name", label="reference player", max_length=80)
        model = _require_str(data, "model", label="reference player", max_length=200)
        quantization = _require_str(data, "quantization", label="reference player", max_length=80)
        temperature = _require_number(data.get("temperature"), "reference player.temperature")
        if temperature != 0.0:
            raise BenchmarkError("reference player.temperature must be 0")
        max_tokens = _require_non_negative_int(
            data.get("max_tokens"), "reference player.max_tokens"
        )
        if max_tokens != 2048:
            raise BenchmarkError("reference player.max_tokens must be 2048")
        return cls(
            id=player_id,
            display_name=display_name,
            model=model,
            quantization=quantization,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "display_name": self.display_name,
            "model": self.model,
            "quantization": self.quantization,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }


@dataclass(frozen=True)
class CalibrationGame:
    pair_id: str
    white_id: str
    black_id: str
    outcome: str
    reason: str
    plies: int
    moves: tuple[str, ...]
    fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "pair_id": self.pair_id,
            "white_id": self.white_id,
            "black_id": self.black_id,
            "outcome": self.outcome,
            "reason": self.reason,
            "plies": self.plies,
            "moves": list(self.moves),
            "fingerprint": self.fingerprint,
        }


def _parse_calibration_game(
    payload: Mapping[str, Any],
    *,
    game_kind: GameKind,
    reference_ids: frozenset[str],
    require_fingerprint: bool,
) -> CalibrationGame:
    data = _require_mapping(payload, "calibration game")
    allowed = _CALIBRATION_KEYS if require_fingerprint else _CALIBRATION_KEYS - {"fingerprint"}
    _check_keys(data, allowed, "calibration game")
    pair_id = _require_str(data, "pair_id", label="calibration game", max_length=200)
    white_id = _require_str(data, "white_id", label="calibration game", max_length=80)
    black_id = _require_str(data, "black_id", label="calibration game", max_length=80)
    if white_id not in reference_ids or black_id not in reference_ids:
        raise BenchmarkError("calibration game references unknown reference player")
    if white_id == black_id:
        raise BenchmarkError("calibration game must use two different reference players")
    outcome = _require_str(data, "outcome", label="calibration game", max_length=40)
    reason = _require_str(data, "reason", label="calibration game", max_length=60)
    plies = _require_non_negative_int(data.get("plies"), "calibration game.plies")
    moves = _parse_moves(data.get("moves"), "calibration game")
    verify_replayed_game(
        game_kind,
        moves,
        outcome=outcome,
        reason=reason,
        plies=plies,
    )
    fingerprint = game_fingerprint(moves, outcome=outcome, reason=reason, plies=plies)
    if "fingerprint" in data:
        supplied = _require_str(data, "fingerprint", label="calibration game", max_length=64)
        if supplied != fingerprint:
            raise BenchmarkError("calibration game.fingerprint does not match moves")
    elif require_fingerprint:
        raise BenchmarkError("calibration game.fingerprint is required")
    return CalibrationGame(
        pair_id=pair_id,
        white_id=white_id,
        black_id=black_id,
        outcome=outcome,
        reason=reason,
        plies=plies,
        moves=moves,
        fingerprint=fingerprint,
    )


def _validate_calibration_pairs(
    games: Sequence[CalibrationGame], reference_ids: tuple[str, str]
) -> None:
    if not games:
        raise BenchmarkError("Public Reference Pool requires calibration games")
    grouped: dict[str, list[CalibrationGame]] = defaultdict(list)
    for game in games:
        grouped[game.pair_id].append(game)
    first, second = reference_ids
    expected_orientations = {(first, second), (second, first)}
    for pair_id, pair_games in grouped.items():
        if len(pair_games) != 2:
            raise BenchmarkError(
                f"calibration pair {pair_id!r} must contain two colour-swapped games"
            )
        orientations = {(game.white_id, game.black_id) for game in pair_games}
        if orientations != expected_orientations:
            raise BenchmarkError(f"calibration pair {pair_id!r} must swap reference colours")


@dataclass(frozen=True)
class PublicRatingVersion:
    id: str
    game_kind: GameKind
    protocol_version: str
    reference_players: tuple[PublicReferencePlayer, ...]
    calibration_games: tuple[CalibrationGame, ...]
    frozen_reference_ratings: Mapping[str, float]
    archived: bool = False

    @property
    def reference_ids(self) -> tuple[str, ...]:
        return tuple(player.id for player in self.reference_players)

    def reference_player(self, reference_id: str) -> PublicReferencePlayer:
        for player in self.reference_players:
            if player.id == reference_id:
                return player
        raise BenchmarkError(f"unknown reference player: {reference_id}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "game_kind": self.game_kind.value,
            "protocol_version": self.protocol_version,
            "reference_players": [player.to_dict() for player in self.reference_players],
            "calibration_games": [game.to_dict() for game in self.calibration_games],
            "frozen_reference_ratings": {
                key: self.frozen_reference_ratings[key]
                for key in sorted(self.frozen_reference_ratings)
            },
            "archived": self.archived,
        }


def _calibration_rating_games(
    version: PublicRatingVersion,
) -> list[RatingGame]:
    games: list[RatingGame] = []
    for index, game in enumerate(version.calibration_games):
        games.append(
            RatingGame(
                game_id=f"{version.id}:calibration:{index}",
                pair_id=game.pair_id,
                white_id=game.white_id,
                black_id=game.black_id,
                outcome=outcome_score(game.outcome),
                transcript_fingerprint=game.fingerprint,
                invalid=False,
                rating_version_id=version.id,
                purpose=MatchPurpose.CALIBRATION,
                created_at="",
                game_kind=version.game_kind,
            )
        )
    return games


def _compute_reference_ratings(version: PublicRatingVersion) -> dict[str, float]:
    estimates = estimate_reference_ratings(_calibration_rating_games(version))
    ratings: dict[str, float] = {}
    for player_id, estimate in estimates.items():
        if player_id not in version.reference_ids:
            raise BenchmarkError("calibration games reference unknown reference player")
        if estimate.rating is None:
            raise BenchmarkError("reference player has no valid calibration rating")
        ratings[player_id] = float(estimate.rating)
    if set(ratings) != set(version.reference_ids):
        raise BenchmarkError("reference ratings must cover every reference player")
    return ratings


def verify_public_benchmark_version(version: PublicRatingVersion) -> None:
    if _ID_PATTERN.fullmatch(version.id) is None:
        raise BenchmarkError("Public Rating Version id has an invalid format")
    spec = game_spec(version.game_kind)
    # Archived versions are audit-only and keep the protocol version they were
    # frozen under, which may have been retired by later prompt or rule changes.
    # It must still be a protocol of the same Game Kind.
    protocol_family = f"darkboard-blind-{version.game_kind.value}-v"
    if version.archived:
        if not version.protocol_version.startswith(protocol_family):
            raise BenchmarkError(
                "archived protocol_version does not belong to the Game Kind",
                BenchmarkErrorCode.PROTOCOL_MISMATCH,
            )
    elif version.protocol_version != spec.protocol_version:
        raise BenchmarkError(
            "protocol_version does not match the Game Kind protocol",
            BenchmarkErrorCode.PROTOCOL_MISMATCH,
        )
    reference_ids = version.reference_ids
    if len(reference_ids) != 2 or len(set(reference_ids)) != 2:
        raise BenchmarkError("Public Reference Pool requires exactly two reference players")
    _validate_calibration_pairs(version.calibration_games, (reference_ids[0], reference_ids[1]))
    computed = _compute_reference_ratings(version)
    frozen = {key: float(value) for key, value in version.frozen_reference_ratings.items()}
    if set(frozen) != set(reference_ids):
        raise BenchmarkError("frozen reference ratings must cover every reference player")
    for key in reference_ids:
        if not math.isfinite(frozen[key]):
            raise BenchmarkError("frozen reference rating must be finite")
        if not math.isclose(frozen[key], computed[key], rel_tol=0.0, abs_tol=1e-6):
            raise BenchmarkError("frozen reference ratings do not match calibration games")
    if not math.isclose(
        sum(frozen.values()) / len(frozen), DEFAULT_ANCHOR, rel_tol=0.0, abs_tol=1e-6
    ):
        raise BenchmarkError("frozen reference ratings must average 1500")
    if not version.archived:
        for player in version.reference_players:
            if player.quantization.strip().casefold() == "unspecified":
                raise BenchmarkError(
                    f"reference player {player.id} quantization must be specified",
                    BenchmarkErrorCode.UNREPRODUCIBLE_REFERENCE,
                )
            final_segment = player.model.rsplit("/", 1)[-1]
            if final_segment.casefold().endswith("latest"):
                raise BenchmarkError(
                    f"reference player {player.id} model must not use a latest alias",
                    BenchmarkErrorCode.UNREPRODUCIBLE_REFERENCE,
                )


def build_benchmark_version(
    *,
    id: str,
    game_kind: GameKind | str,
    reference_players: Sequence[Mapping[str, Any]],
    calibration_games: Sequence[Mapping[str, Any]],
) -> PublicRatingVersion:
    """Freeze reference ratings from official calibration games."""
    kind = _parse_game_kind(game_kind)
    players = tuple(PublicReferencePlayer.from_mapping(player) for player in reference_players)
    reference_ids = tuple(player.id for player in players)
    if len(reference_ids) != 2 or len(set(reference_ids)) != 2:
        raise BenchmarkError("Public Reference Pool requires exactly two reference players")
    parsed_games = tuple(
        _parse_calibration_game(
            game,
            game_kind=kind,
            reference_ids=frozenset(reference_ids),
            require_fingerprint=False,
        )
        for game in calibration_games
    )
    spec = game_spec(kind)
    provisional = PublicRatingVersion(
        id=id,
        game_kind=kind,
        protocol_version=spec.protocol_version,
        reference_players=players,
        calibration_games=parsed_games,
        frozen_reference_ratings={},
    )
    frozen = _compute_reference_ratings(provisional)
    version = PublicRatingVersion(
        id=id,
        game_kind=kind,
        protocol_version=spec.protocol_version,
        reference_players=players,
        calibration_games=parsed_games,
        frozen_reference_ratings=frozen,
    )
    verify_public_benchmark_version(version)
    return version


def _parse_benchmark_version(payload: Mapping[str, Any]) -> PublicRatingVersion:
    data = _require_mapping(payload, "benchmark version")
    _check_keys(
        data,
        frozenset(
            {
                "id",
                "game_kind",
                "protocol_version",
                "reference_players",
                "calibration_games",
                "frozen_reference_ratings",
                "archived",
            }
        ),
        "benchmark version",
    )
    version_id = _require_str(data, "id", label="benchmark version", max_length=80)
    raw_kind = data.get("game_kind")
    kind = _parse_game_kind(raw_kind, "benchmark version.game_kind")
    protocol_version = _require_str(
        data, "protocol_version", label="benchmark version", max_length=120
    )
    raw_players = data.get("reference_players")
    if not isinstance(raw_players, list):
        raise BenchmarkError("benchmark version.reference_players must be a list")
    players = tuple(PublicReferencePlayer.from_mapping(item) for item in raw_players)
    reference_ids = tuple(player.id for player in players)
    if len(reference_ids) != 2 or len(set(reference_ids)) != 2:
        raise BenchmarkError("Public Reference Pool requires exactly two reference players")
    raw_games = data.get("calibration_games")
    if not isinstance(raw_games, list):
        raise BenchmarkError("benchmark version.calibration_games must be a list")
    reference_id_set = frozenset(reference_ids)
    games = tuple(
        _parse_calibration_game(
            game,
            game_kind=kind,
            reference_ids=reference_id_set,
            require_fingerprint=True,
        )
        for game in raw_games
    )
    raw_ratings = _require_mapping(data.get("frozen_reference_ratings"), "frozen_reference_ratings")
    frozen: dict[str, float] = {}
    for key, value in raw_ratings.items():
        if not isinstance(key, str):
            raise BenchmarkError("frozen reference rating key must be text")
        if key not in reference_id_set:
            raise BenchmarkError("frozen reference rating references unknown player")
        frozen[key] = _require_number(value, f"frozen_reference_ratings.{key}")
    archived = data.get("archived", False)
    if not isinstance(archived, bool):
        raise BenchmarkError("benchmark version.archived must be a boolean")
    version = PublicRatingVersion(
        id=version_id,
        game_kind=kind,
        protocol_version=protocol_version,
        reference_players=players,
        calibration_games=games,
        frozen_reference_ratings=frozen,
        archived=archived,
    )
    verify_public_benchmark_version(version)
    return version


class BenchmarkCatalog:
    """Read-only collection of Public Rating Versions."""

    def __init__(self, versions: Iterable[PublicRatingVersion]) -> None:
        version_list = list(versions)
        seen: set[str] = set()
        for version in version_list:
            verify_public_benchmark_version(version)
            if version.id in seen:
                raise BenchmarkError(f"duplicate Public Rating Version: {version.id}")
            seen.add(version.id)
        self._versions = tuple(version_list)

    @property
    def versions(self) -> tuple[PublicRatingVersion, ...]:
        return self._versions

    @property
    def published(self) -> tuple[PublicRatingVersion, ...]:
        return tuple(version for version in self._versions if not version.archived)

    def get(self, version_id: str) -> PublicRatingVersion:
        for version in self._versions:
            if version.id == version_id:
                return version
        raise BenchmarkError(
            f"unknown Public Rating Version: {version_id}", BenchmarkErrorCode.UNKNOWN_VERSION
        )

    def require_published(self, version_id: str) -> PublicRatingVersion:
        version = self.get(version_id)
        if version.archived:
            raise BenchmarkError(
                f"Public Rating Version is archived: {version_id}",
                BenchmarkErrorCode.ARCHIVED_VERSION,
            )
        return version

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> BenchmarkCatalog:
        data = _require_mapping(payload, "benchmark catalog")
        _check_keys(
            data,
            frozenset({"schema_version", "versions"}),
            "benchmark catalog",
        )
        if data.get("schema_version") != BENCHMARK_SCHEMA_VERSION:
            raise BenchmarkError("unsupported benchmark catalog schema_version")
        raw_versions = data.get("versions")
        if not isinstance(raw_versions, list):
            raise BenchmarkError("benchmark catalog.versions must be a list")
        return cls(_parse_benchmark_version(item) for item in raw_versions)

    @classmethod
    def from_file(cls, path: Path) -> BenchmarkCatalog:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise BenchmarkError(f"unable to read benchmark catalog: {path}") from None
        return cls.from_dict(_require_mapping(payload, "benchmark catalog"))

    @classmethod
    def load_default(cls) -> BenchmarkCatalog:
        default_path = Path(__file__).resolve().parent.parent / "benchmark_data" / "benchmarks.json"
        return cls.from_file(default_path)
