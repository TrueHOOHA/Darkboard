from __future__ import annotations

from dataclasses import dataclass

from darkboard.evidence import outcome_score
from darkboard.rating import (
    RatingEstimate,
    RatingGame,
    estimate_candidate_rating,
    estimate_reference_ratings,
)
from darkboard.storage.records import (
    EvaluationBatchRecord,
    MatchRecord,
    RatingVersionRecord,
)
from darkboard.store import Store


@dataclass(frozen=True)
class CandidateEvidenceScope:
    """All candidate evidence for one player within one rating version."""

    rating_version_id: str
    candidate_id: str

    @classmethod
    def from_batch(cls, batch: EvaluationBatchRecord) -> CandidateEvidenceScope:
        return cls(
            rating_version_id=batch.rating_version_id,
            candidate_id=batch.candidate_id,
        )


def _validate_game_kind(version: RatingVersionRecord, matches: list[MatchRecord]) -> None:
    if any(match.game_kind is not version.game_kind for match in matches):
        raise ValueError(
            f"Rating version {version.id} game kind {version.game_kind.value!r} "
            "does not match its matches."
        )


def rating_games(matches: list[MatchRecord]) -> list[RatingGame]:
    games = []
    for match in matches:
        if match.status == "completed":
            try:
                if match.outcome is None:
                    raise ValueError
                outcome = outcome_score(match.outcome)
            except ValueError:
                raise ValueError(
                    f"Completed match {match.id} has unknown outcome {match.outcome!r}."
                ) from None
            invalid = False
        else:
            # Invalid matches keep a placeholder outcome but are always excluded.
            outcome = 0.0
            invalid = True
        games.append(
            RatingGame(
                game_id=match.id,
                pair_id=match.pair_id,
                white_id=match.white_id,
                black_id=match.black_id,
                outcome=outcome,
                transcript_fingerprint=match.fingerprint or match.id,
                invalid=invalid,
                rating_version_id=match.rating_version_id,
                purpose=match.purpose,
                created_at=match.created_at,
                game_kind=match.game_kind,
            )
        )
    return games


class RatingService:
    """Estimate and persist ratings for an explicit, already-complete evidence set."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def finalize_calibration(self, version_id: str, matches: list[MatchRecord]) -> None:
        version = self._store.ratings.get_version(version_id)
        if version is None:
            raise ValueError("calibration references a missing rating version")
        _validate_game_kind(version, matches)
        estimates = estimate_reference_ratings(rating_games(matches))
        if not matches:
            estimates = {
                member.id: RatingEstimate(
                    player_id=member.id,
                    rating=None,
                    ci_low=None,
                    ci_high=None,
                    effective_games=0,
                    duplicate_games=0,
                )
                for member in self._store.ratings.reference_members(version_id)
            }
        self._store.ratings.save_reference_ratings(version_id, estimates)

    def finalize_evaluation(
        self,
        scope: CandidateEvidenceScope,
        matches: list[MatchRecord],
    ) -> None:
        version = self._store.ratings.get_version(scope.rating_version_id)
        if version is None:
            raise ValueError("evaluation references a missing rating version")
        _validate_game_kind(version, matches)
        references = self._store.ratings.reference_rating_map(scope.rating_version_id)
        estimate = estimate_candidate_rating(
            scope.candidate_id,
            references,
            rating_games(matches),
        )
        self._store.ratings.save_candidate_rating(
            rating_version_id=scope.rating_version_id,
            candidate_id=scope.candidate_id,
            estimate=estimate,
        )
