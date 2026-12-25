from darkboard.domain import MatchPurpose
from darkboard.match import Outcome
from darkboard.rating import (
    RatingEstimate,
    RatingGame,
    estimate_candidate_rating,
    estimate_reference_ratings,
)
from darkboard.storage.records import MatchRecord, RatingVersionRecord
from darkboard.store import Store

_OUTCOME_SCORES = {
    Outcome.WHITE_WIN.value: 1.0,
    Outcome.BLACK_WIN.value: 0.0,
    Outcome.DRAW.value: 0.5,
}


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
            score = _OUTCOME_SCORES.get(match.outcome) if match.outcome is not None else None
            if score is None:
                raise ValueError(
                    f"Completed match {match.id} has unknown outcome {match.outcome!r}."
                )
            outcome = score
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
    def __init__(self, store: Store) -> None:
        self._store = store

    def finalize_calibration(self, version_id: str) -> None:
        version = self._store.ratings.get_version(version_id)
        if version is None or version.status != "calibrating":
            return
        matches = self._store.matches.for_version(version_id, MatchPurpose.CALIBRATION)
        _validate_game_kind(version, matches)
        if any(match.status == "running" for match in matches):
            return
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

    def finalize_evaluation(self, batch_id: str) -> None:
        batch = self._store.ratings.get_batch(batch_id)
        if batch is None or batch.status != "running":
            return
        version = self._store.ratings.get_version(batch.rating_version_id)
        if version is None:
            raise ValueError("evaluation batch references a missing rating version")
        batch_matches = self._store.matches.for_batch(batch_id)
        matches = self._store.matches.for_candidate(batch.rating_version_id, batch.candidate_id)
        _validate_game_kind(version, [*batch_matches, *matches])
        if any(match.status == "running" for match in batch_matches):
            return
        references = self._store.ratings.reference_rating_map(batch.rating_version_id)
        estimate = estimate_candidate_rating(
            batch.candidate_id,
            references,
            rating_games(matches),
        )
        self._store.ratings.save_candidate_rating(batch_id, estimate)

    def finalize_pending(self) -> None:
        for version in self._store.ratings.list_versions():
            if version.status == "calibrating":
                self.finalize_calibration(version.id)
        for batch in self._store.ratings.list_running_batches():
            self.finalize_evaluation(batch.id)
