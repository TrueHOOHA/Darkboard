from __future__ import annotations

import hashlib
import json
import math
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from darkboard.domain import GameKind, MatchPurpose, Outcome, TerminationReason
from darkboard.game_rules import InvalidMoveError, game_spec
from darkboard.rating import (
    RatingEstimate,
    RatingGame,
    estimate_candidate_rating,
    estimate_reference_ratings,
)
from darkboard.storage.records import RatingVersionRecord
from darkboard.store import Store

BENCHMARK_SCHEMA_VERSION = 1
SUBMISSION_SCHEMA_VERSION = 1
DEFAULT_ANCHOR = 1500.0
COMMUNITY_VERSION_PREFIX = "community:"

_OUTCOME_SCORES: dict[str, float] = {
    Outcome.WHITE_WIN.value: 1.0,
    Outcome.BLACK_WIN.value: 0.0,
    Outcome.DRAW.value: 0.5,
}
_NATURAL_REASONS = frozenset(
    {
        TerminationReason.CHECKMATE,
        TerminationReason.STALEMATE,
        TerminationReason.INSUFFICIENT_MATERIAL,
        TerminationReason.REPETITION,
        TerminationReason.PERPETUAL_CHECK,
        TerminationReason.MOVE_COUNT_DRAW,
        TerminationReason.AUTOMATIC_DRAW,
        TerminationReason.SCORING,
    }
)
_FORFEIT_REASONS = frozenset(
    {
        TerminationReason.RESIGNATION,
        TerminationReason.ILLEGAL_MOVES,
        TerminationReason.TIMEOUT,
        TerminationReason.REFUSAL,
    }
)
_ALLOWED_COMPLETED_REASONS = frozenset(
    {*_NATURAL_REASONS, *_FORFEIT_REASONS, TerminationReason.MOVE_LIMIT}
)
_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
_REFERENCE_KEYS = frozenset(
    {"id", "display_name", "model", "quantization", "temperature", "max_tokens"}
)
_CALIBRATION_KEYS = frozenset(
    {
        "pair_id",
        "white_id",
        "black_id",
        "outcome",
        "reason",
        "plies",
        "moves",
        "fingerprint",
    }
)


class CommunityErrorCode(StrEnum):
    """Closed reason catalogue for community failures."""

    INVALID_DATA = "invalid_data"
    FORBIDDEN_FIELD = "forbidden_field"
    REFERENCE_CONFIG_MISMATCH = "reference_config_mismatch"
    MISSING_REFERENCE_COVERAGE = "missing_reference_coverage"
    NO_COMMUNITY_MATCHES = "no_community_matches"
    UNKNOWN_VERSION = "unknown_version"
    PROTOCOL_MISMATCH = "protocol_mismatch"
    GAME_KIND_MISMATCH = "game_kind_mismatch"
    SUBMISSION_OWNERSHIP = "submission_ownership"
    DISPLAY_NAME_INVALID = "display_name_invalid"
    MODEL_LABEL_INVALID = "model_label_invalid"
    CANDIDATE_INVALID = "candidate_invalid"
    REFERENCE_BINDING = "reference_binding"
    SCHEMA_VERSION = "schema_version"


class CommunityError(ValueError):
    """A Public Reference Pool, Community Submission, or leaderboard problem."""

    def __init__(
        self,
        message: str,
        code: CommunityErrorCode = CommunityErrorCode.INVALID_DATA,
        *,
        subject: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.subject = subject


def _require_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise CommunityError(f"{label} must be an object")
    return value


def _require_str(
    mapping: Mapping[str, Any],
    key: str,
    *,
    label: str,
    allow_empty: bool = False,
    max_length: int = 300,
) -> str:
    value = mapping.get(key)
    if not isinstance(value, str):
        raise CommunityError(f"{label}.{key} must be text")
    if not allow_empty and not value.strip():
        raise CommunityError(f"{label}.{key} must not be empty")
    if len(value) > max_length:
        raise CommunityError(f"{label}.{key} is too long")
    return value


def _require_non_negative_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise CommunityError(f"{label} must be a non-negative integer")
    return int(value)


def _require_number(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CommunityError(f"{label} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise CommunityError(f"{label} must be finite")
    return result


def _parse_game_kind(value: Any, label: str = "game_kind") -> GameKind:
    if not isinstance(value, str):
        raise CommunityError(f"{label} must be text")
    try:
        return GameKind.parse(value)
    except ValueError:
        raise CommunityError(
            "unsupported Game Kind", CommunityErrorCode.GAME_KIND_MISMATCH
        ) from None


def _check_keys(mapping: Mapping[str, Any], allowed: frozenset[str], label: str) -> None:
    for key in mapping:
        if not isinstance(key, str) or key not in allowed:
            raise CommunityError(
                f"{label} contains forbidden or unknown field: {key}",
                CommunityErrorCode.FORBIDDEN_FIELD,
                subject=key,
            )


def game_fingerprint(
    moves: Sequence[str],
    *,
    outcome: str,
    reason: str,
    plies: int,
) -> str:
    """Deterministic fingerprint for one sanitized community game."""
    payload = {
        "moves": list(moves),
        "outcome": outcome,
        "reason": reason,
        "plies": plies,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def verify_replayed_game(
    game_kind: GameKind | str,
    moves: Sequence[str],
    *,
    outcome: str,
    reason: str,
    plies: int,
) -> None:
    """Replay one game through the Game Kind rules and verify its result."""
    kind = _parse_game_kind(game_kind)
    max_plies = game_spec(kind).max_plies
    _require_non_negative_int(plies, "plies")
    if plies != len(moves):
        raise CommunityError("plies does not match move count")
    if plies > max_plies:
        raise CommunityError("plies exceeds move limit")
    try:
        outcome_value = Outcome(outcome)
    except ValueError:
        raise CommunityError("unknown Match Result outcome") from None
    try:
        reason_value = TerminationReason(reason)
    except ValueError:
        raise CommunityError("unknown termination reason") from None
    if reason_value not in _ALLOWED_COMPLETED_REASONS:
        raise CommunityError("termination reason is not a completed Match Result")

    rules = game_spec(kind).rules_factory()
    for index, move in enumerate(moves):
        if not isinstance(move, str):
            raise CommunityError(f"move at ply {index + 1} must be text")
        try:
            rules.apply_move(move)
        except InvalidMoveError:
            raise CommunityError(f"illegal move at ply {index + 1}") from None
        automatic = rules.automatic_result()
        if automatic is not None and index < len(moves) - 1:
            raise CommunityError("game continues after automatic result")

    automatic = rules.automatic_result()
    if reason_value is TerminationReason.MOVE_LIMIT:
        if automatic is not None or plies < max_plies or outcome_value is not Outcome.DRAW:
            raise CommunityError("move limit result does not match replayed position")
        return
    if reason_value in _NATURAL_REASONS:
        if (
            automatic is None
            or automatic.reason is not reason_value
            or automatic.outcome is not outcome_value
        ):
            raise CommunityError("outcome and reason do not match replayed position")
        return
    if automatic is not None:
        raise CommunityError("forfeit recorded after game already ended")
    if plies >= max_plies:
        raise CommunityError("forfeit recorded after move limit")
    expected_winner = Outcome.BLACK_WIN if rules.to_move == "white" else Outcome.WHITE_WIN
    if outcome_value is not expected_winner:
        raise CommunityError("forfeit winner does not match side to move")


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
            raise CommunityError("reference player.id has an invalid format")
        display_name = _require_str(data, "display_name", label="reference player", max_length=80)
        model = _require_str(data, "model", label="reference player", max_length=200)
        quantization = _require_str(data, "quantization", label="reference player", max_length=80)
        temperature = _require_number(data.get("temperature"), "reference player.temperature")
        if temperature != 0.0:
            raise CommunityError("reference player.temperature must be 0")
        max_tokens = _require_non_negative_int(
            data.get("max_tokens"), "reference player.max_tokens"
        )
        if max_tokens != 2048:
            raise CommunityError("reference player.max_tokens must be 2048")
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


def _parse_moves(value: Any, label: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise CommunityError(f"{label}.moves must be a list")
    moves: list[str] = []
    for move in value:
        if not isinstance(move, str):
            raise CommunityError(f"{label}.moves must contain text")
        moves.append(move)
    return tuple(moves)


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
        raise CommunityError("calibration game references unknown reference player")
    if white_id == black_id:
        raise CommunityError("calibration game must use two different reference players")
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
            raise CommunityError("calibration game.fingerprint does not match moves")
    elif require_fingerprint:
        raise CommunityError("calibration game.fingerprint is required")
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
        raise CommunityError("Public Reference Pool requires calibration games")
    grouped: dict[str, list[CalibrationGame]] = defaultdict(list)
    for game in games:
        grouped[game.pair_id].append(game)
    first, second = reference_ids
    expected_orientations = {(first, second), (second, first)}
    for pair_id, pair_games in grouped.items():
        if len(pair_games) != 2:
            raise CommunityError(
                f"calibration pair {pair_id!r} must contain two colour-swapped games"
            )
        orientations = {(game.white_id, game.black_id) for game in pair_games}
        if orientations != expected_orientations:
            raise CommunityError(f"calibration pair {pair_id!r} must swap reference colours")


@dataclass(frozen=True)
class PublicRatingVersion:
    id: str
    game_kind: GameKind
    protocol_version: str
    reference_players: tuple[PublicReferencePlayer, ...]
    calibration_games: tuple[CalibrationGame, ...]
    frozen_reference_ratings: Mapping[str, float]

    @property
    def reference_ids(self) -> tuple[str, ...]:
        return tuple(player.id for player in self.reference_players)

    def reference_player(self, reference_id: str) -> PublicReferencePlayer:
        for player in self.reference_players:
            if player.id == reference_id:
                return player
        raise CommunityError(f"unknown reference player: {reference_id}")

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
                outcome=_OUTCOME_SCORES[game.outcome],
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
            raise CommunityError("calibration games reference unknown reference player")
        if estimate.rating is None:
            raise CommunityError("reference player has no valid calibration rating")
        ratings[player_id] = float(estimate.rating)
    if set(ratings) != set(version.reference_ids):
        raise CommunityError("reference ratings must cover every reference player")
    return ratings


def verify_public_benchmark_version(version: PublicRatingVersion) -> None:
    if _ID_PATTERN.fullmatch(version.id) is None:
        raise CommunityError("Public Rating Version id has an invalid format")
    spec = game_spec(version.game_kind)
    if version.protocol_version != spec.protocol_version:
        raise CommunityError(
            "protocol_version does not match the Game Kind protocol",
            CommunityErrorCode.PROTOCOL_MISMATCH,
        )
    reference_ids = version.reference_ids
    if len(reference_ids) != 2 or len(set(reference_ids)) != 2:
        raise CommunityError("Public Reference Pool requires exactly two reference players")
    _validate_calibration_pairs(version.calibration_games, (reference_ids[0], reference_ids[1]))
    computed = _compute_reference_ratings(version)
    frozen = {key: float(value) for key, value in version.frozen_reference_ratings.items()}
    if set(frozen) != set(reference_ids):
        raise CommunityError("frozen reference ratings must cover every reference player")
    for key in reference_ids:
        if not math.isfinite(frozen[key]):
            raise CommunityError("frozen reference rating must be finite")
        if not math.isclose(frozen[key], computed[key], rel_tol=0.0, abs_tol=1e-6):
            raise CommunityError("frozen reference ratings do not match calibration games")
    if not math.isclose(
        sum(frozen.values()) / len(frozen), DEFAULT_ANCHOR, rel_tol=0.0, abs_tol=1e-6
    ):
        raise CommunityError("frozen reference ratings must average 1500")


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
        raise CommunityError("Public Reference Pool requires exactly two reference players")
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
        raise CommunityError("benchmark version.reference_players must be a list")
    players = tuple(PublicReferencePlayer.from_mapping(item) for item in raw_players)
    reference_ids = tuple(player.id for player in players)
    if len(reference_ids) != 2 or len(set(reference_ids)) != 2:
        raise CommunityError("Public Reference Pool requires exactly two reference players")
    raw_games = data.get("calibration_games")
    if not isinstance(raw_games, list):
        raise CommunityError("benchmark version.calibration_games must be a list")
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
            raise CommunityError("frozen reference rating key must be text")
        if key not in reference_id_set:
            raise CommunityError("frozen reference rating references unknown player")
        frozen[key] = _require_number(value, f"frozen_reference_ratings.{key}")
    version = PublicRatingVersion(
        id=version_id,
        game_kind=kind,
        protocol_version=protocol_version,
        reference_players=players,
        calibration_games=games,
        frozen_reference_ratings=frozen,
    )
    verify_public_benchmark_version(version)
    return version


class CommunityCatalog:
    """Read-only collection of published Public Rating Versions."""

    def __init__(self, versions: Iterable[PublicRatingVersion]) -> None:
        version_list = list(versions)
        seen: set[str] = set()
        for version in version_list:
            verify_public_benchmark_version(version)
            if version.id in seen:
                raise CommunityError(f"duplicate Public Rating Version: {version.id}")
            seen.add(version.id)
        self._versions = tuple(version_list)

    @property
    def versions(self) -> tuple[PublicRatingVersion, ...]:
        return self._versions

    def get(self, version_id: str) -> PublicRatingVersion:
        for version in self._versions:
            if version.id == version_id:
                return version
        raise CommunityError(
            f"unknown Public Rating Version: {version_id}", CommunityErrorCode.UNKNOWN_VERSION
        )

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> CommunityCatalog:
        data = _require_mapping(payload, "benchmark catalog")
        _check_keys(
            data,
            frozenset({"schema_version", "versions"}),
            "benchmark catalog",
        )
        if data.get("schema_version") != BENCHMARK_SCHEMA_VERSION:
            raise CommunityError("unsupported benchmark catalog schema_version")
        raw_versions = data.get("versions")
        if not isinstance(raw_versions, list):
            raise CommunityError("benchmark catalog.versions must be a list")
        return cls(_parse_benchmark_version(item) for item in raw_versions)

    @classmethod
    def from_file(cls, path: Path) -> CommunityCatalog:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise CommunityError("unable to read benchmark catalog") from None
        return cls.from_dict(_require_mapping(payload, "benchmark catalog"))

    @classmethod
    def load_default(cls) -> CommunityCatalog:
        default_path = Path(__file__).parent / "community_data" / "benchmarks.json"
        return cls.from_file(default_path)


_GITHUB_USER_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_SUBMISSION_KEYS = frozenset(
    {
        "schema_version",
        "display_name",
        "github_username",
        "model_label",
        "game_kind",
        "public_rating_version",
        "protocol_version",
        "games",
    }
)
_SUBMISSION_GAME_KEYS = frozenset(
    {
        "pair_id",
        "candidate_side",
        "reference_id",
        "outcome",
        "reason",
        "plies",
        "moves",
        "fingerprint",
    }
)


@dataclass(frozen=True)
class CommunityGame:
    pair_id: str
    candidate_side: str
    reference_id: str
    outcome: str
    reason: str
    plies: int
    moves: tuple[str, ...]
    fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "pair_id": self.pair_id,
            "candidate_side": self.candidate_side,
            "reference_id": self.reference_id,
            "outcome": self.outcome,
            "reason": self.reason,
            "plies": self.plies,
            "moves": list(self.moves),
            "fingerprint": self.fingerprint,
        }


@dataclass(frozen=True)
class ValidatedSubmission:
    relative_path: str
    owner: str
    model_slug: str
    candidate_id: str
    display_name: str
    model_label: str
    benchmark: PublicRatingVersion
    games: tuple[CommunityGame, ...]
    estimate: RatingEstimate


@dataclass(frozen=True)
class ExportedSubmission:
    relative_path: str
    filename: str
    submission: dict[str, Any]
    validated: ValidatedSubmission


@dataclass(frozen=True)
class GeneratedSite:
    index_path: Path
    json_path: Path


def parse_submission_path(relative_path: str) -> tuple[str, str]:
    normalized = relative_path.replace("\\", "/")
    parts = normalized.split("/")
    if len(parts) != 3 or parts[0] != "submissions":
        raise CommunityError(
            "submission path must be submissions/<github-username>/<model-slug>.json",
            CommunityErrorCode.SUBMISSION_OWNERSHIP,
        )
    owner, filename = parts[1], parts[2]
    if _GITHUB_USER_PATTERN.fullmatch(owner) is None:
        raise CommunityError(
            "submission path has an invalid GitHub username directory",
            CommunityErrorCode.SUBMISSION_OWNERSHIP,
        )
    if not filename.endswith(".json"):
        raise CommunityError(
            "submission path must be submissions/<github-username>/<model-slug>.json",
            CommunityErrorCode.SUBMISSION_OWNERSHIP,
        )
    slug = filename[:-5]
    if _ID_PATTERN.fullmatch(slug) is None:
        raise CommunityError(
            "submission path has an invalid model slug", CommunityErrorCode.SUBMISSION_OWNERSHIP
        )
    return owner, slug


def _slugify_model_label(model_label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", model_label.casefold()).strip("-")
    if not slug:
        raise CommunityError(
            "model_label cannot produce a model slug", CommunityErrorCode.MODEL_LABEL_INVALID
        )
    return slug[:60].rstrip("-") or "model"


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise CommunityError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def load_json_mapping(path: Path) -> Mapping[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
        payload = json.loads(text, object_pairs_hook=_reject_duplicate_json_keys)
    except (OSError, json.JSONDecodeError):
        raise CommunityError("unable to read submission JSON") from None
    return _require_mapping(payload, "submission")


class CommunityService:
    """Single application seam for community export, validation and leaderboard."""

    def __init__(self, catalog: CommunityCatalog) -> None:
        self._catalog = catalog

    def validate_submission(
        self,
        payload: Mapping[str, Any],
        *,
        relative_path: str,
        expected_owner: str | None = None,
    ) -> ValidatedSubmission:
        owner, slug = parse_submission_path(relative_path)
        if expected_owner is not None and owner.casefold() != expected_owner.casefold():
            raise CommunityError(
                "submission path does not belong to the PR author",
                CommunityErrorCode.SUBMISSION_OWNERSHIP,
            )
        data = _require_mapping(payload, "submission")
        _check_keys(data, _SUBMISSION_KEYS, "submission")
        schema_version = data.get("schema_version")
        if isinstance(schema_version, bool) or schema_version != SUBMISSION_SCHEMA_VERSION:
            raise CommunityError(
                "unsupported submission schema_version", CommunityErrorCode.SCHEMA_VERSION
            )
        display_name = _require_str(data, "display_name", label="submission", max_length=80)
        github_username = data.get("github_username")
        if github_username is not None:
            if (
                not isinstance(github_username, str)
                or _GITHUB_USER_PATTERN.fullmatch(github_username) is None
            ):
                raise CommunityError(
                    "submission.github_username has an invalid format",
                    CommunityErrorCode.SUBMISSION_OWNERSHIP,
                )
            if github_username.casefold() != owner.casefold():
                raise CommunityError(
                    "submission.github_username must match the GitHub directory owner",
                    CommunityErrorCode.SUBMISSION_OWNERSHIP,
                )
        model_label = _require_str(data, "model_label", label="submission", max_length=120)
        raw_kind = data.get("game_kind")
        game_kind = _parse_game_kind(raw_kind, "submission.game_kind")
        raw_version = data.get("public_rating_version")
        if not isinstance(raw_version, str):
            raise CommunityError("submission.public_rating_version must be text")
        benchmark = self._catalog.get(raw_version)
        if benchmark.game_kind is not game_kind:
            raise CommunityError(
                "submission.game_kind does not match the Public Rating Version",
                CommunityErrorCode.GAME_KIND_MISMATCH,
            )
        protocol_version = _require_str(
            data, "protocol_version", label="submission", max_length=120
        )
        if protocol_version != benchmark.protocol_version:
            raise CommunityError(
                "submission.protocol_version does not match the Public Rating Version",
                CommunityErrorCode.PROTOCOL_MISMATCH,
            )
        raw_games = data.get("games")
        if not isinstance(raw_games, list) or not raw_games:
            raise CommunityError(
                "submission.games must be a non-empty list",
                CommunityErrorCode.NO_COMMUNITY_MATCHES,
            )
        games = tuple(self._validate_game(game, benchmark) for game in raw_games)
        self._validate_game_pairs(games, benchmark)
        candidate_id = f"{owner}/{slug}"
        rating_games = _submission_rating_games(benchmark, candidate_id, games)
        estimate = estimate_candidate_rating(
            candidate_id,
            benchmark.frozen_reference_ratings,
            rating_games,
        )
        return ValidatedSubmission(
            relative_path=relative_path.replace("\\", "/"),
            owner=owner,
            model_slug=slug,
            candidate_id=candidate_id,
            display_name=display_name.strip(),
            model_label=model_label.strip(),
            benchmark=benchmark,
            games=games,
            estimate=estimate,
        )

    @staticmethod
    def _check_local_reference_config(
        local_player: Any,
        reference: PublicReferencePlayer,
        reference_id: str,
    ) -> None:
        if (
            local_player.model != reference.model
            or local_player.temperature != reference.temperature
            or local_player.max_tokens != reference.max_tokens
        ):
            raise CommunityError(
                f"local AI Player for reference {reference_id} "
                "does not match the public reference configuration",
                CommunityErrorCode.REFERENCE_CONFIG_MISMATCH,
            )

    def _validate_reference_bindings(
        self,
        store: Store,
        benchmark: PublicRatingVersion,
        reference_player_ids: Mapping[str, str],
    ) -> dict[str, str]:
        if set(reference_player_ids) != set(benchmark.reference_ids):
            raise CommunityError(
                "reference_player_ids must bind every public reference player",
                CommunityErrorCode.REFERENCE_BINDING,
            )
        local_ids = list(reference_player_ids.values())
        if len(set(local_ids)) != len(local_ids):
            raise CommunityError(
                "each public reference must bind a distinct local AI Player",
                CommunityErrorCode.REFERENCE_BINDING,
            )
        local_to_reference: dict[str, str] = {}
        for reference_id, local_id in reference_player_ids.items():
            reference = benchmark.reference_player(reference_id)
            local_player = store.players.get(local_id)
            if local_player is None:
                raise CommunityError(
                    f"local AI Player for reference {reference_id} does not exist",
                    CommunityErrorCode.REFERENCE_BINDING,
                )
            self._check_local_reference_config(local_player, reference, reference_id)
            local_to_reference[local_id] = reference_id
        return local_to_reference

    @staticmethod
    def _local_version_name(version_id: str, reference_player_ids: Mapping[str, str]) -> str:
        payload = json.dumps(
            sorted(reference_player_ids.items()),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        digest = hashlib.sha256(payload.encode()).hexdigest()[:12]
        return f"{COMMUNITY_VERSION_PREFIX}{version_id}:{digest}"

    def ensure_local_reference_version(
        self,
        store: Store,
        *,
        public_rating_version_id: str,
        reference_player_ids: Mapping[str, str],
    ) -> RatingVersionRecord:
        benchmark = self._catalog.get(public_rating_version_id)
        local_to_reference = self._validate_reference_bindings(
            store, benchmark, reference_player_ids
        )
        name = self._local_version_name(benchmark.id, reference_player_ids)
        for existing in store.ratings.list_versions():
            if existing.name == name:
                if existing.game_kind is not benchmark.game_kind:
                    raise CommunityError(
                        "local community rating version has a different Game Kind",
                        CommunityErrorCode.GAME_KIND_MISMATCH,
                    )
                members = {member.id for member in store.ratings.reference_members(existing.id)}
                if members != set(local_to_reference):
                    raise CommunityError(
                        "local community rating version has different reference bindings",
                        CommunityErrorCode.REFERENCE_BINDING,
                    )
                return existing
        version = store.ratings.create_version(
            name=name,
            player_ids=[
                reference_player_ids[reference_id] for reference_id in benchmark.reference_ids
            ],
            game_kind=benchmark.game_kind,
        )
        estimates = {
            reference_player_ids[reference_id]: RatingEstimate(
                player_id=reference_player_ids[reference_id],
                rating=float(benchmark.frozen_reference_ratings[reference_id]),
                ci_low=None,
                ci_high=None,
                effective_games=0,
                duplicate_games=0,
            )
            for reference_id in benchmark.reference_ids
        }
        store.ratings.save_reference_ratings(version.id, estimates)
        refreshed = store.ratings.get_version(version.id)
        if refreshed is None:
            raise CommunityError("local community rating version was not saved")
        return refreshed

    def export_submission(
        self,
        store: Store,
        *,
        public_rating_version_id: str,
        candidate_player_id: str,
        reference_player_ids: Mapping[str, str],
        display_name: str,
        model_label: str,
        github_username: str,
    ) -> ExportedSubmission:
        benchmark = self._catalog.get(public_rating_version_id)
        display = display_name.strip()
        label = model_label.strip()
        if not display:
            raise CommunityError(
                "display_name must not be empty", CommunityErrorCode.DISPLAY_NAME_INVALID
            )
        if not label:
            raise CommunityError(
                "model_label must not be empty", CommunityErrorCode.MODEL_LABEL_INVALID
            )
        if _GITHUB_USER_PATTERN.fullmatch(github_username) is None:
            raise CommunityError(
                "github_username has an invalid format", CommunityErrorCode.SUBMISSION_OWNERSHIP
            )
        local_to_reference = self._validate_reference_bindings(
            store, benchmark, reference_player_ids
        )
        if candidate_player_id in local_to_reference:
            raise CommunityError(
                "candidate AI Player cannot also be a reference AI Player",
                CommunityErrorCode.CANDIDATE_INVALID,
            )
        candidate = store.players.get(candidate_player_id)
        if candidate is None:
            raise CommunityError(
                "candidate AI Player does not exist", CommunityErrorCode.CANDIDATE_INVALID
            )

        local_version_name = self._local_version_name(benchmark.id, reference_player_ids)
        local_version_id: str | None = None
        for version in store.ratings.list_versions():
            if version.name == local_version_name:
                if version.game_kind is benchmark.game_kind:
                    local_version_id = version.id
                break

        pair_groups: dict[str, list[tuple[Any, str, str]]] = defaultdict(list)
        if local_version_id is not None:
            for match in store.matches.list_all():
                if match.game_kind is not benchmark.game_kind:
                    continue
                if (
                    match.rating_version_id != local_version_id
                    or match.purpose is not MatchPurpose.CALIBRATION
                ):
                    continue
                if match.white_id == candidate_player_id and match.black_id in local_to_reference:
                    pair_groups[match.pair_id].append(
                        (match, "white", local_to_reference[match.black_id])
                    )
                elif match.black_id == candidate_player_id and match.white_id in local_to_reference:
                    pair_groups[match.pair_id].append(
                        (match, "black", local_to_reference[match.white_id])
                    )

        games: list[dict[str, Any]] = []
        for pair_id in sorted(pair_groups):
            items = pair_groups[pair_id]
            if len(items) != 2:
                continue
            if any(match.status != "completed" for match, _, _ in items):
                continue
            if {side for _, side, _ in items} != {"white", "black"}:
                continue
            references = {reference_id for _, _, reference_id in items}
            if len(references) != 1:
                continue
            for match, side, reference_id in sorted(items, key=lambda item: item[1]):
                if match.outcome is None or match.reason is None:
                    continue
                moves = _matched_moves(store, match.id)
                fingerprint = game_fingerprint(
                    moves,
                    outcome=match.outcome,
                    reason=match.reason,
                    plies=len(moves),
                )
                games.append(
                    {
                        "pair_id": pair_id,
                        "candidate_side": side,
                        "reference_id": reference_id,
                        "outcome": match.outcome,
                        "reason": match.reason,
                        "plies": len(moves),
                        "moves": list(moves),
                        "fingerprint": fingerprint,
                    }
                )

        slug = _slugify_model_label(label)
        filename = f"{slug}.json"
        relative_path = f"submissions/{github_username}/{filename}"
        submission: dict[str, Any] = {
            "schema_version": SUBMISSION_SCHEMA_VERSION,
            "display_name": display,
            "github_username": github_username,
            "model_label": label,
            "game_kind": benchmark.game_kind.value,
            "public_rating_version": benchmark.id,
            "protocol_version": benchmark.protocol_version,
            "games": games,
        }
        validated = self.validate_submission(submission, relative_path=relative_path)
        return ExportedSubmission(
            relative_path=relative_path,
            filename=filename,
            submission=submission,
            validated=validated,
        )

    def freeze_benchmark_from_store(
        self,
        store: Store,
        *,
        version_id: str,
        game_kind: GameKind | str,
        reference_players: Sequence[Mapping[str, Any]],
        reference_player_ids: Mapping[str, str],
    ) -> PublicRatingVersion:
        kind = _parse_game_kind(game_kind)
        parsed_players = tuple(
            PublicReferencePlayer.from_mapping(player) for player in reference_players
        )
        reference_ids = tuple(player.id for player in parsed_players)
        if len(reference_ids) != 2 or len(set(reference_ids)) != 2:
            raise CommunityError("Public Reference Pool requires exactly two reference players")
        if set(reference_player_ids) != set(reference_ids):
            raise CommunityError(
                "reference_player_ids must bind every public reference player",
                CommunityErrorCode.REFERENCE_BINDING,
            )
        local_to_reference: dict[str, str] = {}
        for reference in parsed_players:
            local_id = reference_player_ids[reference.id]
            local_player = store.players.get(local_id)
            if local_player is None:
                raise CommunityError(
                    f"local AI Player for reference {reference.id} does not exist",
                    CommunityErrorCode.REFERENCE_BINDING,
                )
            self._check_local_reference_config(local_player, reference, reference.id)
            local_to_reference[local_id] = reference.id

        pair_groups: dict[str, list[Any]] = defaultdict(list)
        for match in store.matches.list_all():
            if match.game_kind is not kind:
                continue
            if (
                match.white_id in local_to_reference
                and match.black_id in local_to_reference
                and match.white_id != match.black_id
            ):
                pair_groups[match.pair_id].append(match)

        calibration_games: list[dict[str, Any]] = []
        for pair_id in sorted(pair_groups):
            matches = pair_groups[pair_id]
            if len(matches) != 2:
                continue
            if any(match.status != "completed" for match in matches):
                continue
            first_local = reference_player_ids[reference_ids[0]]
            second_local = reference_player_ids[reference_ids[1]]
            expected_orientations = {
                (first_local, second_local),
                (second_local, first_local),
            }
            if {(match.white_id, match.black_id) for match in matches} != expected_orientations:
                continue
            for match in sorted(matches, key=lambda item: item.white_id):
                if match.outcome is None or match.reason is None:
                    continue
                moves = list(_matched_moves(store, match.id))
                calibration_games.append(
                    {
                        "pair_id": pair_id,
                        "white_id": local_to_reference[match.white_id],
                        "black_id": local_to_reference[match.black_id],
                        "outcome": match.outcome,
                        "reason": match.reason,
                        "plies": len(moves),
                        "moves": moves,
                    }
                )
        if not calibration_games:
            raise CommunityError(
                "no completed calibration Paired Matches found",
                CommunityErrorCode.NO_COMMUNITY_MATCHES,
            )
        return build_benchmark_version(
            id=version_id,
            game_kind=kind,
            reference_players=reference_players,
            calibration_games=calibration_games,
        )

    def validate_repository(self, repo_root: Path) -> list[ValidatedSubmission]:
        submissions_root = repo_root / "submissions"
        if not submissions_root.exists():
            return []
        validated: list[ValidatedSubmission] = []
        for path in sorted(submissions_root.rglob("*")):
            if not path.is_file():
                continue
            relative_path = path.relative_to(repo_root).as_posix()
            if path.name == ".gitkeep":
                continue
            parse_submission_path(relative_path)
            payload = load_json_mapping(path)
            validated.append(self.validate_submission(payload, relative_path=relative_path))
        return validated

    def validate_pr_changes(
        self,
        repo_root: Path,
        *,
        changed_paths: Sequence[str],
        pr_author: str,
    ) -> list[ValidatedSubmission]:
        if _GITHUB_USER_PATTERN.fullmatch(pr_author) is None:
            raise CommunityError(
                "PR author has an invalid GitHub username", CommunityErrorCode.SUBMISSION_OWNERSHIP
            )
        for raw_path in changed_paths:
            relative_path = raw_path.replace("\\", "/").strip()
            if not relative_path:
                continue
            owner, _ = parse_submission_path(relative_path)
            if owner.casefold() != pr_author.casefold():
                raise CommunityError(
                    "PR author can only change their own submission directory",
                    CommunityErrorCode.SUBMISSION_OWNERSHIP,
                )
            if not (repo_root / relative_path).is_file():
                raise CommunityError(
                    "changed submission file is missing or deleted",
                    CommunityErrorCode.SUBMISSION_OWNERSHIP,
                )
        return self.validate_repository(repo_root)

    def build_leaderboard(self, submissions: Iterable[ValidatedSubmission]) -> dict[str, Any]:
        grouped: dict[str, list[ValidatedSubmission]] = defaultdict(list)
        catalog_ids = {version.id for version in self._catalog.versions}
        for submission in submissions:
            if submission.benchmark.id not in catalog_ids:
                raise CommunityError(
                    "submission belongs to an unknown Public Rating Version",
                    CommunityErrorCode.UNKNOWN_VERSION,
                )
            grouped[submission.benchmark.id].append(submission)

        kinds: list[dict[str, Any]] = []
        for kind in GameKind:
            versions: list[dict[str, Any]] = []
            for version in self._catalog.versions:
                if version.game_kind is not kind:
                    continue
                anchors = [
                    {
                        "id": player.id,
                        "display_name": player.display_name,
                        "model": player.model,
                        "quantization": player.quantization,
                        "temperature": player.temperature,
                        "max_tokens": player.max_tokens,
                        "rating": float(version.frozen_reference_ratings[player.id]),
                    }
                    for player in version.reference_players
                ]
                candidates: list[dict[str, Any]] = []
                for submission in grouped.get(version.id, []):
                    estimate = submission.estimate
                    candidates.append(
                        {
                            "owner": submission.owner,
                            "model_slug": submission.model_slug,
                            "candidate_id": submission.candidate_id,
                            "display_name": submission.display_name,
                            "github_username": submission.owner,
                            "model_label": submission.model_label,
                            "rating": estimate.rating,
                            "ci_low": estimate.ci_low,
                            "ci_high": estimate.ci_high,
                            "effective_games": estimate.effective_games,
                            "duplicate_games": estimate.duplicate_games,
                        }
                    )
                candidates.sort(
                    key=lambda row: (
                        row["rating"] is None,
                        -(row["rating"] or 0.0),
                        str(row["display_name"]).casefold(),
                        str(row["candidate_id"]).casefold(),
                    )
                )
                versions.append(
                    {
                        "id": version.id,
                        "protocol_version": version.protocol_version,
                        "reference_anchors": anchors,
                        "candidates": candidates,
                    }
                )
            if versions:
                kinds.append(
                    {
                        "kind": kind.value,
                        "label": game_spec(kind).label,
                        "versions": versions,
                    }
                )
        return {"schema_version": 1, "game_kinds": kinds}

    def generate_site(self, repo_root: Path, output_dir: Path) -> GeneratedSite:
        validated = self.validate_repository(repo_root)
        leaderboard = self.build_leaderboard(validated)
        output_dir.mkdir(parents=True, exist_ok=True)
        json_path = output_dir / "leaderboard.json"
        index_path = output_dir / "index.html"
        json_path.write_text(
            json.dumps(leaderboard, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        index_path.write_text(render_leaderboard_html(leaderboard), encoding="utf-8")
        return GeneratedSite(index_path=index_path, json_path=json_path)

    def _validate_game(self, raw: Any, benchmark: PublicRatingVersion) -> CommunityGame:
        data = _require_mapping(raw, "submission game")
        _check_keys(data, _SUBMISSION_GAME_KEYS, "submission game")
        pair_id = _require_str(data, "pair_id", label="submission game", max_length=200)
        candidate_side = data.get("candidate_side")
        if candidate_side not in {"white", "black"}:
            raise CommunityError("submission game.candidate_side must be white or black")
        reference_id = _require_str(data, "reference_id", label="submission game", max_length=80)
        if reference_id not in benchmark.reference_ids:
            raise CommunityError(
                "submission game references unknown reference player",
                CommunityErrorCode.REFERENCE_BINDING,
            )
        outcome = _require_str(data, "outcome", label="submission game", max_length=40)
        reason = _require_str(data, "reason", label="submission game", max_length=60)
        plies = _require_non_negative_int(data.get("plies"), "submission game.plies")
        moves = _parse_moves(data.get("moves"), "submission game")
        verify_replayed_game(
            benchmark.game_kind,
            moves,
            outcome=outcome,
            reason=reason,
            plies=plies,
        )
        fingerprint = _require_str(data, "fingerprint", label="submission game", max_length=64)
        expected = game_fingerprint(moves, outcome=outcome, reason=reason, plies=plies)
        if fingerprint != expected:
            raise CommunityError("submission game.fingerprint does not match moves")
        return CommunityGame(
            pair_id=pair_id,
            candidate_side=str(candidate_side),
            reference_id=reference_id,
            outcome=outcome,
            reason=reason,
            plies=plies,
            moves=moves,
            fingerprint=fingerprint,
        )

    @staticmethod
    def _validate_game_pairs(
        games: Sequence[CommunityGame], benchmark: PublicRatingVersion
    ) -> None:
        grouped: dict[str, list[CommunityGame]] = defaultdict(list)
        for game in games:
            grouped[game.pair_id].append(game)
        for pair_id, pair_games in grouped.items():
            if len(pair_games) != 2:
                raise CommunityError(f"submission pair {pair_id!r} must contain two games")
            sides = {game.candidate_side for game in pair_games}
            if sides != {"white", "black"}:
                raise CommunityError(f"submission pair {pair_id!r} must swap candidate colours")
            references = {game.reference_id for game in pair_games}
            if len(references) != 1:
                raise CommunityError(f"submission pair {pair_id!r} must face one reference player")
        covered = {game.reference_id for game in games}
        missing = set(benchmark.reference_ids) - covered
        if missing:
            raise CommunityError(
                "submission must cover every reference player with a Paired Match",
                CommunityErrorCode.MISSING_REFERENCE_COVERAGE,
            )


def render_leaderboard_html(leaderboard: Mapping[str, Any]) -> str:
    environment = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        autoescape=select_autoescape(["html"]),
    )
    template = environment.get_template("community_leaderboard.html")
    return template.render(leaderboard=leaderboard)


def _matched_moves(store: Store, match_id: str) -> tuple[str, ...]:
    events = store.matches.list_events(match_id)
    return tuple(
        event.move_uci for event in events if event.kind == "move" and event.move_uci is not None
    )


def _submission_rating_games(
    benchmark: PublicRatingVersion,
    candidate_id: str,
    games: Sequence[CommunityGame],
) -> list[RatingGame]:
    rating_games: list[RatingGame] = []
    for game in games:
        if game.candidate_side == "white":
            white_id, black_id = candidate_id, game.reference_id
        else:
            white_id, black_id = game.reference_id, candidate_id
        rating_games.append(
            RatingGame(
                game_id=(f"{candidate_id}:{game.pair_id}:{game.candidate_side}:{game.fingerprint}"),
                pair_id=game.pair_id,
                white_id=white_id,
                black_id=black_id,
                outcome=_OUTCOME_SCORES[game.outcome],
                transcript_fingerprint=game.fingerprint,
                invalid=False,
                rating_version_id=benchmark.id,
                purpose=MatchPurpose.CANDIDATE,
                created_at="",
                game_kind=benchmark.game_kind,
            )
        )
    return rating_games
