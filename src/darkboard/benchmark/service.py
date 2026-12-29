from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from darkboard.benchmark import leaderboard, local, result
from darkboard.benchmark.catalog import BenchmarkCatalog, PublicRatingVersion
from darkboard.benchmark.leaderboard import GeneratedSite
from darkboard.benchmark.result import ExportedResult, ValidatedResult
from darkboard.domain import GameKind
from darkboard.storage.records import RatingVersionRecord
from darkboard.store import Store


class BenchmarkService:
    """Application seam for benchmark result export, validation and leaderboard."""

    def __init__(self, catalog: BenchmarkCatalog) -> None:
        self._catalog = catalog

    def validate_result(
        self,
        payload: Mapping[str, Any],
        *,
        relative_path: str,
    ) -> ValidatedResult:
        return result.validate_result(
            self._catalog,
            payload,
            relative_path=relative_path,
        )

    def ensure_local_reference_version(
        self,
        store: Store,
        *,
        public_rating_version_id: str,
        reference_player_ids: Mapping[str, str],
    ) -> RatingVersionRecord:
        return local.ensure_local_reference_version(
            self._catalog,
            store,
            public_rating_version_id=public_rating_version_id,
            reference_player_ids=reference_player_ids,
        )

    def export_result(
        self,
        store: Store,
        *,
        public_rating_version_id: str,
        candidate_player_id: str,
        reference_player_ids: Mapping[str, str],
        display_name: str,
        model_label: str,
    ) -> ExportedResult:
        return local.export_result(
            self._catalog,
            store,
            public_rating_version_id=public_rating_version_id,
            candidate_player_id=candidate_player_id,
            reference_player_ids=reference_player_ids,
            display_name=display_name,
            model_label=model_label,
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
        return local.freeze_benchmark_from_store(
            store,
            version_id=version_id,
            game_kind=game_kind,
            reference_players=reference_players,
            reference_player_ids=reference_player_ids,
        )

    def validate_results(self, repo_root: Path) -> list[ValidatedResult]:
        return result.validate_results(self._catalog, repo_root)

    def build_leaderboard(self, results: Iterable[ValidatedResult]) -> dict[str, Any]:
        return leaderboard.build_leaderboard(self._catalog, results)

    def generate_site(self, repo_root: Path, output_dir: Path) -> GeneratedSite:
        return leaderboard.generate_site(self._catalog, repo_root, output_dir)
