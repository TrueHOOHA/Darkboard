from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from darkboard.domain import GameKind
from darkboard.game_rules import game_spec
from darkboard.storage.records import LeaderboardEntry, PlayerRecord, RatingVersionRecord


@dataclass(frozen=True)
class LeaderboardData:
    players: tuple[PlayerRecord, ...]
    versions: tuple[RatingVersionRecord, ...]
    version_lookup: Mapping[str, RatingVersionRecord]
    entries_by_version: Mapping[str, tuple[LeaderboardEntry, ...]]
    effective_counts: Mapping[str, int]
    reference_ratings: Mapping[str, Mapping[str, float]]
    reference_member_ids: Mapping[str, frozenset[str]]


@dataclass(frozen=True)
class LeaderboardView:
    players: tuple[PlayerRecord, ...]
    game_kinds: tuple[GameKind, ...]
    columns: list[dict[str, Any]]
    rows: list[dict[str, Any]]
    evaluation_versions: list[dict[str, Any]]
    sort: str


def build_leaderboard_view(
    data: LeaderboardData,
    *,
    query_params: Mapping[str, str],
    game_kinds: Sequence[GameKind],
) -> LeaderboardView:
    """Build the leaderboard matrix view model from already-fetched data."""
    versions_by_kind: dict[GameKind, list[RatingVersionRecord]] = {
        kind: [version for version in data.versions if version.game_kind is kind]
        for kind in game_kinds
    }

    def selected_version(kind: GameKind) -> RatingVersionRecord | None:
        requested_id = query_params.get(f"{kind.value}_version")
        if kind is GameKind.CHESS and requested_id is None:
            requested_id = query_params.get("version")
        if requested_id:
            candidate = data.version_lookup.get(requested_id)
            if candidate is not None and candidate.game_kind is kind:
                return candidate
        options = versions_by_kind[kind]
        return options[0] if options else None

    def is_current(version: RatingVersionRecord) -> bool:
        return version.protocol_version == game_spec(version.game_kind).protocol_version

    columns: list[dict[str, Any]] = []
    for kind in game_kinds:
        spec = game_spec(kind)
        version = selected_version(kind)
        entries_list = data.entries_by_version.get(version.id, ()) if version is not None else ()
        columns.append(
            {
                "kind": kind,
                "label": spec.label,
                "version": version,
                "versions": versions_by_kind[kind],
                "entries": {entry.player_id: entry for entry in entries_list},
                "effective_games": (
                    data.effective_counts.get(version.id, 0) if version is not None else 0
                ),
                "calibrating": version is not None and version.status == "calibrating",
                "ready": version is not None and version.status == "ready",
                "retired": version is not None and not is_current(version),
                "param": f"{kind.value}_version",
                "compact_kind": kind.value,
            }
        )

    evaluation_versions: list[dict[str, Any]] = []
    for version in data.versions:
        if version.status != "ready" or not is_current(version):
            continue
        references = data.reference_ratings.get(version.id)
        if not references:
            continue
        member_ids = data.reference_member_ids.get(version.id, frozenset())
        evaluation_versions.append(
            {
                "id": version.id,
                "label": f"{game_spec(version.game_kind).label} · {version.name}",
                "candidates": [
                    {"id": player.id, "name": player.name}
                    for player in data.players
                    if player.id not in member_ids
                ],
            }
        )

    sort_param = query_params.get("sort", "name")
    sort_values = {"name", *(kind.value for kind in game_kinds)}
    sort = sort_param if sort_param in sort_values else "name"
    sort_column = next((column for column in columns if column["compact_kind"] == sort), None)

    def row_sort_key(player: PlayerRecord) -> tuple[int, float, str, str]:
        if sort_column is None:
            return (0, 0.0, player.name.casefold(), player.id)
        entry = sort_column["entries"].get(player.id)
        rating = entry.rating if entry is not None else None
        return (
            1 if rating is None else 0,
            -(rating if rating is not None else 0.0),
            player.name.casefold(),
            player.id,
        )

    rows = []
    for player in sorted(data.players, key=row_sort_key):
        cells = [
            {
                "column": column,
                "entry": column["entries"].get(player.id),
            }
            for column in columns
        ]
        rows.append({"player": player, "cells": cells})

    return LeaderboardView(
        players=data.players,
        game_kinds=tuple(game_kinds),
        columns=columns,
        rows=rows,
        evaluation_versions=evaluation_versions,
        sort=sort,
    )
