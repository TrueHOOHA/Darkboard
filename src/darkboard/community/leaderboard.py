from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from darkboard.community.catalog import CommunityCatalog
from darkboard.community.errors import CommunityError, CommunityErrorCode
from darkboard.community.submission import ValidatedSubmission, validate_repository
from darkboard.domain import GameKind
from darkboard.game_rules import game_spec


@dataclass(frozen=True)
class GeneratedSite:
    index_path: Path
    json_path: Path


def build_leaderboard(
    catalog: CommunityCatalog,
    submissions: Iterable[ValidatedSubmission],
) -> dict[str, Any]:
    grouped: dict[str, list[ValidatedSubmission]] = defaultdict(list)
    catalog_ids = {version.id for version in catalog.versions}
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
        for version in catalog.versions:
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


def generate_site(
    catalog: CommunityCatalog,
    repo_root: Path,
    output_dir: Path,
) -> GeneratedSite:
    validated = validate_repository(catalog, repo_root)
    leaderboard = build_leaderboard(catalog, validated)
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "leaderboard.json"
    index_path = output_dir / "index.html"
    json_path.write_text(
        json.dumps(leaderboard, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    index_path.write_text(render_leaderboard_html(leaderboard), encoding="utf-8")
    return GeneratedSite(index_path=index_path, json_path=json_path)


def render_leaderboard_html(leaderboard: Mapping[str, Any]) -> str:
    environment = Environment(
        loader=FileSystemLoader(Path(__file__).resolve().parent.parent / "templates"),
        autoescape=select_autoescape(["html"]),
    )
    template = environment.get_template("community_leaderboard.html")
    return template.render(leaderboard=leaderboard)
