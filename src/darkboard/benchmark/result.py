from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from darkboard.benchmark.catalog import BenchmarkCatalog, PublicRatingVersion
from darkboard.benchmark.errors import BenchmarkError, BenchmarkErrorCode
from darkboard.benchmark.validation import (
    _ID_PATTERN,
    _check_keys,
    _parse_game_kind,
    _parse_moves,
    _require_mapping,
    _require_non_negative_int,
    _require_str,
    game_fingerprint,
    verify_replayed_game,
)
from darkboard.domain import MatchPurpose
from darkboard.evidence import outcome_score
from darkboard.rating import RatingEstimate, RatingGame, estimate_candidate_rating

RESULT_SCHEMA_VERSION = 2
_RESULT_KEYS = frozenset(
    {
        "schema_version",
        "display_name",
        "model_label",
        "game_kind",
        "public_rating_version",
        "protocol_version",
        "games",
    }
)
_RESULT_GAME_KEYS = frozenset(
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
class BenchmarkGame:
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
class ValidatedResult:
    relative_path: str
    model_slug: str
    candidate_id: str
    display_name: str
    model_label: str
    benchmark: PublicRatingVersion
    games: tuple[BenchmarkGame, ...]
    estimate: RatingEstimate


@dataclass(frozen=True)
class ExportedResult:
    relative_path: str
    filename: str
    payload: dict[str, Any]
    result: ValidatedResult


def parse_result_path(relative_path: str) -> tuple[str, str]:
    normalized = relative_path.replace("\\", "/")
    parts = normalized.split("/")
    if len(parts) != 3 or parts[0] != "results":
        raise BenchmarkError(
            "result path must be results/<public-rating-version-id>/<model-slug>.json"
        )
    version_id, filename = parts[1], parts[2]
    if _ID_PATTERN.fullmatch(version_id) is None:
        raise BenchmarkError("result path has an invalid Public Rating Version directory")
    if not filename.endswith(".json"):
        raise BenchmarkError(
            "result path must be results/<public-rating-version-id>/<model-slug>.json"
        )
    slug = filename[:-5]
    if _ID_PATTERN.fullmatch(slug) is None:
        raise BenchmarkError("result path has an invalid model slug")
    return version_id, slug


def _slugify_model_label(model_label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", model_label.casefold()).strip("-")
    if not slug:
        raise BenchmarkError(
            "model_label cannot produce a model slug", BenchmarkErrorCode.MODEL_LABEL_INVALID
        )
    return slug[:60].rstrip("-") or "model"


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise BenchmarkError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def load_json_mapping(path: Path) -> Mapping[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
        payload = json.loads(text, object_pairs_hook=_reject_duplicate_json_keys)
    except (OSError, json.JSONDecodeError):
        raise BenchmarkError("unable to read result JSON") from None
    return _require_mapping(payload, "result")


def validate_result(
    catalog: BenchmarkCatalog,
    payload: Mapping[str, Any],
    *,
    relative_path: str,
) -> ValidatedResult:
    version_id, slug = parse_result_path(relative_path)
    data = _require_mapping(payload, "result")
    _check_keys(data, _RESULT_KEYS, "result")
    schema_version = data.get("schema_version")
    if isinstance(schema_version, bool) or schema_version != RESULT_SCHEMA_VERSION:
        raise BenchmarkError("unsupported result schema_version", BenchmarkErrorCode.SCHEMA_VERSION)
    display_name = _require_str(data, "display_name", label="result", max_length=80)
    model_label = _require_str(data, "model_label", label="result", max_length=120)
    raw_kind = data.get("game_kind")
    game_kind = _parse_game_kind(raw_kind, "result.game_kind")
    raw_version = data.get("public_rating_version")
    if not isinstance(raw_version, str):
        raise BenchmarkError("result.public_rating_version must be text")
    if raw_version != version_id:
        raise BenchmarkError("result.public_rating_version must match the result path")
    benchmark = catalog.get(raw_version)
    if benchmark.game_kind is not game_kind:
        raise BenchmarkError(
            "result.game_kind does not match the Public Rating Version",
            BenchmarkErrorCode.GAME_KIND_MISMATCH,
        )
    protocol_version = _require_str(data, "protocol_version", label="result", max_length=120)
    if protocol_version != benchmark.protocol_version:
        raise BenchmarkError(
            "result.protocol_version does not match the Public Rating Version",
            BenchmarkErrorCode.PROTOCOL_MISMATCH,
        )
    raw_games = data.get("games")
    if not isinstance(raw_games, list) or not raw_games:
        raise BenchmarkError(
            "result.games must be a non-empty list",
            BenchmarkErrorCode.NO_BENCHMARK_GAMES,
        )
    games = tuple(_validate_game(game, benchmark) for game in raw_games)
    _validate_game_pairs(games, benchmark)
    candidate_id = f"{benchmark.id}/{slug}"
    rating_games = _result_rating_games(benchmark, candidate_id, games)
    estimate = estimate_candidate_rating(
        candidate_id,
        benchmark.frozen_reference_ratings,
        rating_games,
    )
    return ValidatedResult(
        relative_path=relative_path.replace("\\", "/"),
        model_slug=slug,
        candidate_id=candidate_id,
        display_name=display_name.strip(),
        model_label=model_label.strip(),
        benchmark=benchmark,
        games=games,
        estimate=estimate,
    )


def validate_results(catalog: BenchmarkCatalog, repo_root: Path) -> list[ValidatedResult]:
    results_root = repo_root / "results"
    if not results_root.exists():
        return []
    validated: list[ValidatedResult] = []
    for path in sorted(results_root.rglob("*")):
        if not path.is_file() or path.name == ".gitkeep":
            continue
        relative_path = path.relative_to(repo_root).as_posix()
        parse_result_path(relative_path)
        payload = load_json_mapping(path)
        validated.append(validate_result(catalog, payload, relative_path=relative_path))
    return validated


def _validate_game(raw: Any, benchmark: PublicRatingVersion) -> BenchmarkGame:
    data = _require_mapping(raw, "result game")
    _check_keys(data, _RESULT_GAME_KEYS, "result game")
    pair_id = _require_str(data, "pair_id", label="result game", max_length=200)
    candidate_side = data.get("candidate_side")
    if candidate_side not in {"white", "black"}:
        raise BenchmarkError("result game.candidate_side must be white or black")
    reference_id = _require_str(data, "reference_id", label="result game", max_length=80)
    if reference_id not in benchmark.reference_ids:
        raise BenchmarkError(
            "result game references unknown reference player",
            BenchmarkErrorCode.REFERENCE_BINDING,
        )
    outcome = _require_str(data, "outcome", label="result game", max_length=40)
    reason = _require_str(data, "reason", label="result game", max_length=60)
    plies = _require_non_negative_int(data.get("plies"), "result game.plies")
    moves = _parse_moves(data.get("moves"), "result game")
    verify_replayed_game(
        benchmark.game_kind,
        moves,
        outcome=outcome,
        reason=reason,
        plies=plies,
    )
    fingerprint = _require_str(data, "fingerprint", label="result game", max_length=64)
    expected = game_fingerprint(moves, outcome=outcome, reason=reason, plies=plies)
    if fingerprint != expected:
        raise BenchmarkError("result game.fingerprint does not match moves")
    return BenchmarkGame(
        pair_id=pair_id,
        candidate_side=str(candidate_side),
        reference_id=reference_id,
        outcome=outcome,
        reason=reason,
        plies=plies,
        moves=moves,
        fingerprint=fingerprint,
    )


def _validate_game_pairs(games: Sequence[BenchmarkGame], benchmark: PublicRatingVersion) -> None:
    grouped: dict[str, list[BenchmarkGame]] = defaultdict(list)
    for game in games:
        grouped[game.pair_id].append(game)
    for pair_id, pair_games in grouped.items():
        if len(pair_games) != 2:
            raise BenchmarkError(f"result pair {pair_id!r} must contain two games")
        sides = {game.candidate_side for game in pair_games}
        if sides != {"white", "black"}:
            raise BenchmarkError(f"result pair {pair_id!r} must swap candidate colours")
        references = {game.reference_id for game in pair_games}
        if len(references) != 1:
            raise BenchmarkError(f"result pair {pair_id!r} must face one reference player")
    covered = {game.reference_id for game in games}
    missing = set(benchmark.reference_ids) - covered
    if missing:
        raise BenchmarkError(
            "result must cover every reference player with a Paired Match",
            BenchmarkErrorCode.MISSING_REFERENCE_COVERAGE,
        )


def _result_rating_games(
    benchmark: PublicRatingVersion,
    candidate_id: str,
    games: Sequence[BenchmarkGame],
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
                outcome=outcome_score(game.outcome),
                transcript_fingerprint=game.fingerprint,
                invalid=False,
                rating_version_id=benchmark.id,
                purpose=MatchPurpose.CANDIDATE,
                created_at="",
                game_kind=benchmark.game_kind,
            )
        )
    return rating_games
