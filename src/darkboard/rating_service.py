from darkboard.match import Outcome
from darkboard.rating import RatingGame, estimate_candidate_rating, estimate_reference_ratings
from darkboard.store import MatchRecord, Store


def rating_games(matches: list[MatchRecord]) -> list[RatingGame]:
    games = []
    for match in matches:
        outcome = (
            {
                Outcome.WHITE_WIN.value: 1.0,
                Outcome.BLACK_WIN.value: 0.0,
                Outcome.DRAW.value: 0.5,
            }.get(match.outcome, 0.0)
            if match.outcome is not None
            else 0.0
        )
        games.append(
            RatingGame(
                game_id=match.id,
                pair_id=match.pair_id,
                white_id=match.white_id,
                black_id=match.black_id,
                outcome=outcome,
                transcript_fingerprint=match.fingerprint or match.id,
                invalid=match.status != "completed" or match.outcome is None,
            )
        )
    return games


class RatingService:
    def __init__(self, store: Store) -> None:
        self._store = store

    def finalize_calibration(self, version_id: str) -> None:
        version = self._store.get_rating_version(version_id)
        if version is None or version.status != "calibrating":
            return
        matches = self._store.matches_for_version(version_id, "calibration")
        if not matches or any(match.status == "running" for match in matches):
            return
        estimates = estimate_reference_ratings(rating_games(matches))
        self._store.save_reference_ratings(version_id, estimates)

    def finalize_evaluation(self, batch_id: str) -> None:
        batch = self._store.get_evaluation_batch(batch_id)
        if batch is None or batch.status != "running":
            return
        batch_matches = self._store.matches_for_batch(batch_id)
        if not batch_matches or any(match.status == "running" for match in batch_matches):
            return
        references = self._store.reference_rating_map(batch.rating_version_id)
        matches = self._store.matches_for_candidate(
            batch.rating_version_id, batch.candidate_id
        )
        estimate = estimate_candidate_rating(
            batch.candidate_id,
            references,
            rating_games(matches),
        )
        self._store.save_candidate_rating(batch_id, estimate)
