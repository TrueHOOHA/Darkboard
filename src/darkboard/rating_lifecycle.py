from __future__ import annotations

from darkboard.domain import MatchPurpose
from darkboard.rating_service import CandidateEvidenceScope, RatingService
from darkboard.storage.records import EvaluationBatchRecord, MatchRecord
from darkboard.store import Store


class RatingLifecycle:
    """Single owner for detecting complete evidence sets and settling ratings."""

    def __init__(self, store: Store) -> None:
        self._store = store
        self._ratings = RatingService(store)

    def match_settled(self, record: MatchRecord) -> None:
        if record.rating_version_id is None:
            return
        if record.purpose is MatchPurpose.CALIBRATION:
            self._settle_calibration(record.rating_version_id)
        elif record.purpose is MatchPurpose.CANDIDATE and record.batch_id is not None:
            batch = self._store.ratings.get_batch(record.batch_id)
            if batch is not None:
                self._settle_batch(batch)

    def recover_pending(self) -> None:
        for version in self._store.ratings.list_versions():
            if version.status == "calibrating":
                self._settle_calibration(version.id)
        for batch in self._store.ratings.list_running_batches():
            self._settle_batch(batch)

    def _settle_calibration(self, version_id: str) -> None:
        version = self._store.ratings.get_version(version_id)
        if version is None or version.status != "calibrating":
            return
        matches = self._store.matches.for_version(version_id, MatchPurpose.CALIBRATION)
        if any(match.status == "running" for match in matches):
            return
        self._ratings.finalize_calibration(version_id, matches)

    def _settle_batch(self, batch: EvaluationBatchRecord) -> None:
        if batch.status != "running":
            return
        batch_matches = self._store.matches.for_batch(batch.id)
        if any(match.status == "running" for match in batch_matches):
            return
        scope = CandidateEvidenceScope.from_batch(batch)
        matches = self._store.matches.for_candidate(scope.rating_version_id, scope.candidate_id)
        self._ratings.finalize_evaluation(scope, matches)
        self._store.ratings.complete_batch(batch.id)
