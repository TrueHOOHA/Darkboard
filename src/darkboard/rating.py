"""Batch Elo rating estimation for Darkboard.

Model
-----
Each player has an Elo rating ``r_i``.  For a game where white ``i`` plays
black ``j`` with target score ``y`` (win 1, draw 0.5, loss 0), the expected
score is the logistic Elo expectation

    E = 1 / (1 + 10 ** ((r_j - r_i) / 400))

and the log-likelihood contribution is ``y log E + (1 - y) log(1 - E)``.
All games are fitted jointly as a batch; no game order or K-factor is used.

A very weak Gaussian prior centred on the anchor (standard deviation 800 Elo,
i.e. ridge strength ``1 / 800**2``) is added to the mean log-likelihood.  It
is negligible for well-connected pools with many games, but it makes every
estimate finite (all-win / all-loss records have no finite unregularised
MLE) and pins disconnected components to the anchor.  For the reference pool
the unconstrained penalised optimum automatically has mean rating equal to
``anchor``; estimates are recentred to make that exact.  For a candidate the
same prior is centred on the mean frozen rating of its considered opponents,
so the estimate is finite and translation-equivariant with the reference
ratings.

Duplicates and invalid games
----------------------------
Games flagged ``invalid`` are discarded before anything else.  Remaining
records with the same ``DuplicateIdentity`` (rating version, purpose, game
kind, ordered players and transcript fingerprint) are one piece of evidence;
the representative with the smallest ``(created_at, game_id)`` is kept and
every other record is reported as a duplicate (``duplicate_games`` counts
dropped records per participating player).  ``rating_version_id=None`` is
its own namespace for free matches.  Participants whose games are all invalid
or unusable still appear in the result with ``rating=None`` and
``effective_games=0``.  A batch must contain a single game kind; mixing game
kinds is rejected with ``ValueError`` instead of jointly fitting them.

Confidence intervals
--------------------
Uncertainty is estimated by a deterministic percentile bootstrap with 95%
coverage, resampling whole ``pair_id`` groups with replacement so games of
one paired match are never treated as independent evidence.  The point
estimate is always included in the reported interval.  With only a few
groups the resample has almost no distinct outcomes and the interval
degenerates (one group always resamples to itself), so no interval is
reported for a player with fewer than ``MIN_CONFIDENCE_PAIR_GROUPS`` groups.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from darkboard.domain import DuplicateIdentity, GameKind, MatchPurpose
from darkboard.evidence import split_duplicates

__all__ = [
    "MIN_CONFIDENCE_PAIR_GROUPS",
    "RatingEstimate",
    "RatingGame",
    "estimate_candidate_rating",
    "estimate_reference_ratings",
]

_ELO_SCALE = 400.0
_LN10 = math.log(10.0)
_K = _LN10 / _ELO_SCALE
_PRIOR_SD = 800.0
_RIDGE = 1.0 / (_PRIOR_SD * _PRIOR_SD)
_CONFIDENCE = 0.95
_MAX_NEWTON_ITERATIONS = 200
_GRADIENT_TOLERANCE = 1e-10

# A percentile bootstrap over whole pair groups needs enough groups to have
# distinct resamples; below this count the interval is not reported at all.
MIN_CONFIDENCE_PAIR_GROUPS = 5


@dataclass
class RatingGame:
    """One recorded game result from white's point of view."""

    game_id: str
    pair_id: str
    white_id: str
    black_id: str
    outcome: float
    transcript_fingerprint: str
    invalid: bool = False
    rating_version_id: str | None = None
    purpose: MatchPurpose = MatchPurpose.FREE
    created_at: str = ""
    game_kind: GameKind = GameKind.CHESS

    def __post_init__(self) -> None:
        self.purpose = MatchPurpose.parse(self.purpose)
        self.game_kind = GameKind.parse(self.game_kind)


@dataclass
class RatingEstimate:
    """Point estimate, 95% interval and evidence counts for one player."""

    player_id: str
    rating: float | None
    ci_low: float | None
    ci_high: float | None
    effective_games: int
    duplicate_games: int


def _game_sort_key(game: RatingGame) -> tuple[str, str, str, str, str, float]:
    return (
        game.pair_id,
        game.white_id,
        game.black_id,
        game.game_id,
        game.transcript_fingerprint,
        float(game.outcome),
    )


def _require_single_game_kind(games: Iterable[RatingGame]) -> None:
    kinds = {GameKind.parse(game.game_kind) for game in games}
    if len(kinds) > 1:
        raise ValueError("cannot mix different game kinds in one rating estimate")


def _dedupe(games: Iterable[RatingGame]) -> tuple[list[RatingGame], list[RatingGame]]:
    return split_duplicates(
        games,
        identity=lambda game: DuplicateIdentity.of(game, game.transcript_fingerprint),
        record_id=lambda game: game.game_id,
        created_at=lambda game: game.created_at,
    )


def _sigmoid(z: float) -> float:
    if z >= 0.0:
        return 1.0 / (1.0 + math.exp(-z))
    exp_z = math.exp(z)
    return exp_z / (1.0 + exp_z)


def _softplus(z: float) -> float:
    if z > 0.0:
        return z + math.log1p(math.exp(-z))
    return math.log1p(math.exp(z))


def _reference_objective(x: list[float], observations: list[tuple[int, int, float]]) -> float:
    total = 0.5 * _RIDGE * sum(value * value for value in x)
    for white_idx, black_idx, outcome in observations:
        z = _K * (x[white_idx] - x[black_idx])
        total += (1.0 - outcome) * _softplus(z) + outcome * _softplus(-z)
    return total


def _solve_spd(matrix: list[list[float]], rhs: list[float]) -> list[float]:
    """Solve a symmetric positive-definite system via Cholesky."""
    n = len(rhs)
    lower = [[0.0] * n for _ in range(n)]
    for i in range(n):
        row_i = lower[i]
        for j in range(i + 1):
            row_j = lower[j]
            value = matrix[i][j]
            for k in range(j):
                value -= row_i[k] * row_j[k]
            if i == j:
                # The ridge term keeps the matrix strictly positive definite.
                row_i[j] = math.sqrt(max(value, 1e-18))
            else:
                row_i[j] = value / row_j[j]

    y = [0.0] * n
    for i in range(n):
        row_i = lower[i]
        value = rhs[i]
        for k in range(i):
            value -= row_i[k] * y[k]
        y[i] = value / row_i[i]

    solution = [0.0] * n
    for i in range(n - 1, -1, -1):
        value = y[i]
        for k in range(i + 1, n):
            value -= lower[k][i] * solution[k]
        solution[i] = value / lower[i][i]
    return solution


def _fit_reference_offsets(
    observations: list[tuple[int, int, float]],
    count: int,
    initial_offsets: Mapping[int, float] | None = None,
) -> list[float]:
    """Fit centred offsets x_i (r_i = anchor + x_i) for ``count`` players."""
    if count == 0:
        return []
    if initial_offsets:
        x = [float(initial_offsets.get(i, 0.0)) for i in range(count)]
        mean_x = sum(x) / count
        x = [value - mean_x for value in x]
    else:
        x = [0.0] * count

    objective = _reference_objective(x, observations)
    for _ in range(_MAX_NEWTON_ITERATIONS):
        gradient = [_RIDGE * value for value in x]
        hessian = [[0.0] * count for _ in range(count)]
        for i in range(count):
            hessian[i][i] = _RIDGE

        for white_idx, black_idx, outcome in observations:
            z = _K * (x[white_idx] - x[black_idx])
            expected = _sigmoid(z)
            residual = expected - outcome
            gradient[white_idx] += _K * residual
            gradient[black_idx] -= _K * residual
            weight = _K * _K * expected * (1.0 - expected)
            hessian[white_idx][white_idx] += weight
            hessian[black_idx][black_idx] += weight
            if white_idx != black_idx:
                hessian[white_idx][black_idx] -= weight
                hessian[black_idx][white_idx] -= weight

        if max(abs(value) for value in gradient) < _GRADIENT_TOLERANCE:
            break

        step = _solve_spd(hessian, [-value for value in gradient])
        slope = sum(g * s for g, s in zip(gradient, step, strict=True))
        if not math.isfinite(slope) or slope >= 0.0:
            break

        alpha = 1.0
        accepted = False
        while alpha > 1e-12:
            candidate = [x[i] + alpha * step[i] for i in range(count)]
            mean_candidate = sum(candidate) / count
            candidate = [value - mean_candidate for value in candidate]
            candidate_objective = _reference_objective(candidate, observations)
            if candidate_objective <= objective + 1e-4 * alpha * slope + 1e-15:
                accepted = True
                break
            alpha *= 0.5
        if not accepted:
            break

        displacement = max(abs(x[i] - candidate[i]) for i in range(count))
        x = candidate
        objective = candidate_objective
        if displacement < 1e-12:
            break

    mean_x = sum(x) / count
    return [value - mean_x for value in x]


def _quantile(sorted_values: list[float], probability: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = probability * (len(sorted_values) - 1)
    lower_idx = int(math.floor(position))
    upper_idx = int(math.ceil(position))
    fraction = position - lower_idx
    return sorted_values[lower_idx] * (1.0 - fraction) + sorted_values[upper_idx] * fraction


def _confidence_interval(
    point: float | None,
    samples: list[float],
    bootstrap_samples: int,
    pair_groups: int,
) -> tuple[float | None, float | None]:
    if point is None or bootstrap_samples <= 0 or pair_groups < MIN_CONFIDENCE_PAIR_GROUPS:
        return None, None
    if not samples:
        return point, point
    ordered = sorted(samples)
    alpha = (1.0 - _CONFIDENCE) / 2.0
    low = _quantile(ordered, alpha)
    high = _quantile(ordered, 1.0 - alpha)
    # A percentile interval can omit the full-sample estimate in tiny or
    # heavily skewed samples; keep the reported interval coherent.
    low = min(low, point)
    high = max(high, point)
    return low, high


def _group_by_pair(games: list[RatingGame]) -> list[tuple[str, list[RatingGame]]]:
    grouped: dict[str, list[RatingGame]] = defaultdict(list)
    for game in games:
        grouped[game.pair_id].append(game)
    return [(pair_id, sorted(grouped[pair_id], key=_game_sort_key)) for pair_id in sorted(grouped)]


def _resample_counts(group_count: int, rng: random.Random) -> list[int]:
    counts = [0] * group_count
    for _ in range(group_count):
        counts[rng.randrange(group_count)] += 1
    return counts


def _validate_bootstrap_samples(bootstrap_samples: int) -> None:
    if not isinstance(bootstrap_samples, int) or isinstance(bootstrap_samples, bool):
        raise TypeError("bootstrap_samples must be an integer")
    if bootstrap_samples < 0:
        raise ValueError("bootstrap_samples must be non-negative")


def _reference_bootstrap_samples(
    kept_games: list[RatingGame],
    active_players: list[str],
    full_offsets: Mapping[str, float],
    bootstrap_samples: int,
    seed: int,
) -> dict[str, list[float]]:
    samples: dict[str, list[float]] = {player_id: [] for player_id in active_players}
    if bootstrap_samples <= 0 or not kept_games:
        return samples

    groups = _group_by_pair(kept_games)
    group_count = len(groups)
    rng = random.Random(seed)
    offsets_by_id = dict(full_offsets)

    for _ in range(bootstrap_samples):
        counts = _resample_counts(group_count, rng)
        present: set[str] = set()
        weighted_games: list[tuple[RatingGame, int]] = []
        for group_idx, count in enumerate(counts):
            if count == 0:
                continue
            for game in groups[group_idx][1]:
                present.add(game.white_id)
                present.add(game.black_id)
                weighted_games.append((game, count))

        players = sorted(present)
        index = {player_id: i for i, player_id in enumerate(players)}
        observations: list[tuple[int, int, float]] = []
        for game, count in weighted_games:
            observation = (index[game.white_id], index[game.black_id], float(game.outcome))
            observations.extend([observation] * count)

        initial = {i: offsets_by_id[player_id] for i, player_id in enumerate(players)}
        offsets = _fit_reference_offsets(observations, len(players), initial)
        for i, player_id in enumerate(players):
            samples[player_id].append(offsets[i])

    return samples


def estimate_reference_ratings(
    games: Iterable[RatingGame],
    *,
    anchor: float = 1500.0,
    bootstrap_samples: int = 200,
    seed: int = 0,
) -> dict[str, RatingEstimate]:
    """Jointly estimate ratings for a reference pool from batch results.

    All players appearing in ``games`` receive an estimate.  Their ratings
    have mean ``anchor`` and are independent of input order.  Invalid games
    are ignored; duplicate transcripts count once, with dropped records
    reported in ``duplicate_games``.  Players without any valid game get
    ``rating=None`` and zero effective games.  A player with fewer than
    ``MIN_CONFIDENCE_PAIR_GROUPS`` pair groups gets no confidence interval.
    """
    _validate_bootstrap_samples(bootstrap_samples)
    anchor = float(anchor)
    game_list = list(games)
    _require_single_game_kind(game_list)

    participants: set[str] = set()
    for game in game_list:
        participants.add(game.white_id)
        participants.add(game.black_id)

    valid_games = [game for game in game_list if not game.invalid]
    kept_games, duplicates = _dedupe(valid_games)

    effective_counts: dict[str, int] = defaultdict(int)
    for game in kept_games:
        for player_id in {game.white_id, game.black_id}:
            effective_counts[player_id] += 1

    duplicate_counts: dict[str, int] = defaultdict(int)
    for game in duplicates:
        for player_id in {game.white_id, game.black_id}:
            duplicate_counts[player_id] += 1

    active_players = sorted(pid for pid in participants if effective_counts[pid] > 0)
    inactive_players = sorted(pid for pid in participants if effective_counts[pid] == 0)

    results: dict[str, RatingEstimate] = {}
    for player_id in inactive_players:
        results[player_id] = RatingEstimate(
            player_id=player_id,
            rating=None,
            ci_low=None,
            ci_high=None,
            effective_games=0,
            duplicate_games=duplicate_counts[player_id],
        )

    if not active_players:
        return {player_id: results[player_id] for player_id in sorted(results)}

    kept_sorted = sorted(kept_games, key=_game_sort_key)
    index = {player_id: i for i, player_id in enumerate(active_players)}
    observations = [
        (index[game.white_id], index[game.black_id], float(game.outcome)) for game in kept_sorted
    ]

    offsets = _fit_reference_offsets(observations, len(active_players))
    full_offsets = {player_id: offsets[i] for i, player_id in enumerate(active_players)}

    bootstrap_values = _reference_bootstrap_samples(
        kept_sorted,
        active_players,
        full_offsets,
        bootstrap_samples,
        seed,
    )

    pair_groups: dict[str, set[str]] = defaultdict(set)
    for game in kept_sorted:
        pair_groups[game.white_id].add(game.pair_id)
        pair_groups[game.black_id].add(game.pair_id)

    for player_id in active_players:
        rating = anchor + full_offsets[player_id]
        bootstrap_ratings = [anchor + value for value in bootstrap_values[player_id]]
        ci_low, ci_high = _confidence_interval(
            rating,
            bootstrap_ratings,
            bootstrap_samples,
            len(pair_groups[player_id]),
        )
        results[player_id] = RatingEstimate(
            player_id=player_id,
            rating=rating,
            ci_low=ci_low,
            ci_high=ci_high,
            effective_games=effective_counts[player_id],
            duplicate_games=duplicate_counts[player_id],
        )

    return {player_id: results[player_id] for player_id in sorted(results)}


def _candidate_objective(
    offset: float,
    observations: list[tuple[float, float]],
) -> float:
    total = 0.5 * _RIDGE * offset * offset
    for gap, outcome in observations:
        z = _K * (offset - gap)
        total += (1.0 - outcome) * _softplus(z) + outcome * _softplus(-z)
    return total


def _fit_candidate_offset(observations: list[tuple[float, float]]) -> float:
    offset = 0.0
    objective = _candidate_objective(offset, observations)
    for _ in range(_MAX_NEWTON_ITERATIONS):
        gradient = _RIDGE * offset
        hessian = _RIDGE
        for gap, outcome in observations:
            z = _K * (offset - gap)
            expected = _sigmoid(z)
            gradient += _K * (expected - outcome)
            hessian += _K * _K * expected * (1.0 - expected)

        if abs(gradient) < _GRADIENT_TOLERANCE:
            break

        step = -gradient / hessian
        slope = gradient * step
        if not math.isfinite(slope) or slope >= 0.0:
            break

        alpha = 1.0
        accepted = False
        while alpha > 1e-12:
            candidate = offset + alpha * step
            candidate_objective = _candidate_objective(candidate, observations)
            if candidate_objective <= objective + 1e-4 * alpha * slope + 1e-15:
                accepted = True
                break
            alpha *= 0.5
        if not accepted:
            break
        offset = candidate
        objective = candidate_objective
        if abs(alpha * step) < 1e-12:
            break
    return offset


def estimate_candidate_rating(
    candidate_id: str,
    reference_ratings: Mapping[str, float],
    games: Iterable[RatingGame],
    *,
    bootstrap_samples: int = 200,
    seed: int = 0,
) -> RatingEstimate:
    """Estimate one candidate rating against frozen reference ratings.

    Reference ratings are treated as constants.  Only valid games involving
    ``candidate_id`` whose opponent has a finite entry in
    ``reference_ratings`` are used; all other games are ignored.  The same
    deduplication rule as for reference pools applies.  The weak Gaussian
    prior for the candidate is centred on the mean frozen rating of its
    considered opponents, which keeps the estimate translation-equivariant
    and finite even for an all-win or all-loss record.  The 95% interval
    resamples whole ``pair_id`` groups deterministically and is omitted when
    fewer than ``MIN_CONFIDENCE_PAIR_GROUPS`` groups are available.
    """
    _validate_bootstrap_samples(bootstrap_samples)
    game_list = list(games)
    _require_single_game_kind(game_list)
    frozen: dict[str, float] = {}
    for player_id, value in reference_ratings.items():
        if value is None:
            continue
        numeric = float(value)
        if math.isfinite(numeric):
            frozen[player_id] = numeric

    considered: list[tuple[RatingGame, str, float]] = []
    for game in game_list:
        if game.invalid:
            continue
        if game.white_id == candidate_id:
            opponent = game.black_id
            outcome = float(game.outcome)
        elif game.black_id == candidate_id:
            opponent = game.white_id
            outcome = 1.0 - float(game.outcome)
        else:
            continue
        if opponent not in frozen:
            continue
        considered.append((game, opponent, outcome))

    kept_items, duplicate_items = split_duplicates(
        considered,
        identity=lambda item: DuplicateIdentity.of(item[0], item[0].transcript_fingerprint),
        record_id=lambda item: item[0].game_id,
        created_at=lambda item: item[0].created_at,
    )
    duplicate_games = len(duplicate_items)

    kept_items.sort(key=lambda item: _game_sort_key(item[0]))
    effective_games = len(kept_items)
    if effective_games == 0:
        return RatingEstimate(
            player_id=candidate_id,
            rating=None,
            ci_low=None,
            ci_high=None,
            effective_games=0,
            duplicate_games=duplicate_games,
        )

    center = sum(frozen[opponent] for _, opponent, _ in kept_items) / effective_games
    observations = [(frozen[opponent] - center, outcome) for _, opponent, outcome in kept_items]
    rating = center + _fit_candidate_offset(observations)

    by_pair: dict[str, list[tuple[RatingGame, str, float]]] = defaultdict(list)
    for item in kept_items:
        by_pair[item[0].pair_id].append(item)
    groups = [by_pair[pair_id] for pair_id in sorted(by_pair)]
    group_count = len(groups)

    bootstrap_ratings: list[float] = []
    if bootstrap_samples > 0:
        rng = random.Random(seed)
        for _ in range(bootstrap_samples):
            counts = _resample_counts(group_count, rng)
            total_games = 0
            opponent_sum = 0.0
            weighted_items: list[tuple[str, float, int]] = []
            for group_idx, count in enumerate(counts):
                if count == 0:
                    continue
                for _, opponent, outcome in groups[group_idx]:
                    total_games += count
                    opponent_sum += count * frozen[opponent]
                    weighted_items.append((opponent, outcome, count))
            boot_center = opponent_sum / total_games
            boot_observations: list[tuple[float, float]] = []
            for opponent, outcome, count in weighted_items:
                observation = (frozen[opponent] - boot_center, outcome)
                boot_observations.extend([observation] * count)
            boot_offset = _fit_candidate_offset(boot_observations)
            bootstrap_ratings.append(boot_center + boot_offset)

    ci_low, ci_high = _confidence_interval(
        rating,
        bootstrap_ratings,
        bootstrap_samples,
        group_count,
    )
    return RatingEstimate(
        player_id=candidate_id,
        rating=rating,
        ci_low=ci_low,
        ci_high=ci_high,
        effective_games=effective_games,
        duplicate_games=duplicate_games,
    )
