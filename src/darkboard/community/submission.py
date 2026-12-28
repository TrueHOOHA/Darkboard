from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from darkboard.community.catalog import PublicRatingVersion
from darkboard.community.errors import CommunityError, CommunityErrorCode
from darkboard.community.validation import (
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

SUBMISSION_SCHEMA_VERSION = 1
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


def validate_submission(
    catalog: Any,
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
    benchmark = catalog.get(raw_version)
    if benchmark.game_kind is not game_kind:
        raise CommunityError(
            "submission.game_kind does not match the Public Rating Version",
            CommunityErrorCode.GAME_KIND_MISMATCH,
        )
    protocol_version = _require_str(data, "protocol_version", label="submission", max_length=120)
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
    games = tuple(_validate_game(game, benchmark) for game in raw_games)
    _validate_game_pairs(games, benchmark)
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


def validate_repository(catalog: Any, repo_root: Path) -> list[ValidatedSubmission]:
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
        validated.append(validate_submission(catalog, payload, relative_path=relative_path))
    return validated


def validate_pr_changes(
    catalog: Any,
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
    return validate_repository(catalog, repo_root)


def _validate_game(raw: Any, benchmark: PublicRatingVersion) -> CommunityGame:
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


def _validate_game_pairs(games: Sequence[CommunityGame], benchmark: PublicRatingVersion) -> None:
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
