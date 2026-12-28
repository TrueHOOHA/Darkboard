from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from darkboard.community import leaderboard, local, submission
from darkboard.community.catalog import CommunityCatalog, PublicRatingVersion
from darkboard.community.leaderboard import GeneratedSite
from darkboard.community.submission import ExportedSubmission, ValidatedSubmission
from darkboard.domain import GameKind
from darkboard.storage.records import RatingVersionRecord
from darkboard.store import Store


class CommunityService:
    """Application seam for community export, validation and leaderboard."""

    def __init__(self, catalog: CommunityCatalog) -> None:
        self._catalog = catalog

    def validate_submission(
        self,
        payload: Mapping[str, Any],
        *,
        relative_path: str,
        expected_owner: str | None = None,
    ) -> ValidatedSubmission:
        return submission.validate_submission(
            self._catalog,
            payload,
            relative_path=relative_path,
            expected_owner=expected_owner,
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
        return local.export_submission(
            self._catalog,
            store,
            public_rating_version_id=public_rating_version_id,
            candidate_player_id=candidate_player_id,
            reference_player_ids=reference_player_ids,
            display_name=display_name,
            model_label=model_label,
            github_username=github_username,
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

    def validate_repository(self, repo_root: Path) -> list[ValidatedSubmission]:
        return submission.validate_repository(self._catalog, repo_root)

    def validate_pr_changes(
        self,
        repo_root: Path,
        *,
        changed_paths: Sequence[str],
        pr_author: str,
    ) -> list[ValidatedSubmission]:
        return submission.validate_pr_changes(
            self._catalog,
            repo_root,
            changed_paths=changed_paths,
            pr_author=pr_author,
        )

    def build_leaderboard(self, submissions: Iterable[ValidatedSubmission]) -> dict[str, Any]:
        return leaderboard.build_leaderboard(self._catalog, submissions)

    def generate_site(self, repo_root: Path, output_dir: Path) -> GeneratedSite:
        return leaderboard.generate_site(self._catalog, repo_root, output_dir)
