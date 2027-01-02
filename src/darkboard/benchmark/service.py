from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from darkboard.benchmark import local
from darkboard.benchmark.catalog import BenchmarkCatalog, PublicRatingVersion
from darkboard.domain import GameKind
from darkboard.storage.records import RatingVersionRecord
from darkboard.store import Store


class BenchmarkService:
    """Application seam for running and freezing Public Rating Versions."""

    def __init__(self, catalog: BenchmarkCatalog) -> None:
        self._catalog = catalog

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

    def freeze_benchmark_from_store(
        self,
        store: Store,
        *,
        version_id: str,
        game_kind: GameKind | str,
        reference_players: Sequence[Mapping[str, Any]],
        reference_player_ids: Mapping[str, str],
        rating_version_id: str,
    ) -> PublicRatingVersion:
        return local.freeze_benchmark_from_store(
            store,
            version_id=version_id,
            game_kind=game_kind,
            reference_players=reference_players,
            reference_player_ids=reference_player_ids,
            rating_version_id=rating_version_id,
        )
