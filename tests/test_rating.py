from __future__ import annotations

import math
import random
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from darkboard.rating import (  # noqa: E402
    MIN_CONFIDENCE_PAIR_GROUPS,
    RatingEstimate,
    RatingGame,
    estimate_candidate_rating,
    estimate_reference_ratings,
)


def game(
    game_id: str,
    pair_id: str,
    white: str,
    black: str,
    outcome: float,
    fingerprint: str | None = None,
    invalid: bool = False,
    *,
    rating_version_id: str | None = None,
    purpose: str = "free",
    created_at: str = "",
    game_kind: str = "chess",
) -> RatingGame:
    return RatingGame(
        game_id=game_id,
        pair_id=pair_id,
        white_id=white,
        black_id=black,
        outcome=outcome,
        transcript_fingerprint=fingerprint if fingerprint is not None else f"fp-{game_id}",
        invalid=invalid,
        rating_version_id=rating_version_id,
        purpose=purpose,
        created_at=created_at,
        game_kind=game_kind,
    )


def test_reference_even_result_anchors_mean_and_is_order_independent():
    games = [
        game("g1", "p1", "a", "b", 1.0),
        game("g2", "p2", "b", "a", 1.0),
    ]

    result = estimate_reference_ratings(games, bootstrap_samples=50, seed=7)

    assert set(result) == {"a", "b"}
    for player_id in ("a", "b"):
        estimate = result[player_id]
        assert isinstance(estimate, RatingEstimate)
        assert estimate.player_id == player_id
        assert estimate.rating == pytest.approx(1500.0, abs=1e-9)
        assert estimate.effective_games == 2
        assert estimate.duplicate_games == 0
        # Two pair groups are below the minimum for a confidence interval.
        assert estimate.ci_low is None and estimate.ci_high is None

    reordered = estimate_reference_ratings(list(reversed(games)), bootstrap_samples=50, seed=7)
    assert reordered == result


def test_reference_scores_follow_elo_expectation_including_draws():
    # 120 games between a and b, alternating colours:
    # a wins 90 and draws 30 => score 105 / 120 = 0.875.
    games = []
    for index in range(90):
        if index % 2 == 0:
            games.append(game(f"w{index}", f"pw{index}", "a", "b", 1.0))
        else:
            games.append(game(f"w{index}", f"pw{index}", "b", "a", 0.0))
    for index in range(30):
        if index % 2 == 0:
            games.append(game(f"d{index}", f"pd{index}", "a", "b", 0.5))
        else:
            games.append(game(f"d{index}", f"pd{index}", "b", "a", 0.5))

    result = estimate_reference_ratings(games, anchor=1000.0, bootstrap_samples=10, seed=3)

    expected_gap = 400.0 * math.log10(0.875 / 0.125)
    gap = result["a"].rating - result["b"].rating
    assert gap == pytest.approx(expected_gap, abs=3.5)
    assert (result["a"].rating + result["b"].rating) / 2 == pytest.approx(1000.0, abs=1e-9)
    assert result["a"].rating == pytest.approx(1000.0 + gap / 2.0, abs=1e-9)
    assert result["a"].effective_games == 120
    assert result["b"].effective_games == 120
    assert result["a"].duplicate_games == 0


def test_invalid_games_are_excluded_and_never_create_ratings():
    valid_only = [game("g1", "p1", "a", "b", 1.0)]
    baseline = estimate_reference_ratings(valid_only, bootstrap_samples=20, seed=4)

    mixed = [
        game("g1", "p1", "a", "b", 1.0),
        game("g2", "p2", "a", "b", 0.0, invalid=True),
        game("g3", "p3", "c", "a", 1.0, invalid=True),
    ]
    result = estimate_reference_ratings(mixed, bootstrap_samples=20, seed=4)

    assert set(result) == {"a", "b", "c"}
    assert result["a"] == baseline["a"]
    assert result["b"] == baseline["b"]
    assert result["c"] == RatingEstimate(
        player_id="c",
        rating=None,
        ci_low=None,
        ci_high=None,
        effective_games=0,
        duplicate_games=0,
    )

    all_invalid = estimate_reference_ratings(
        [game("g9", "p9", "x", "y", 1.0, invalid=True)], bootstrap_samples=20, seed=4
    )
    assert set(all_invalid) == {"x", "y"}
    for player_id in ("x", "y"):
        assert all_invalid[player_id].rating is None
        assert all_invalid[player_id].ci_low is None
        assert all_invalid[player_id].ci_high is None
        assert all_invalid[player_id].effective_games == 0
        assert all_invalid[player_id].duplicate_games == 0

    assert estimate_reference_ratings([], bootstrap_samples=20, seed=4) == {}


def test_duplicate_transcripts_are_counted_once_for_ordered_pairs():
    unique = [
        game("g1", "p1", "a", "b", 1.0, "fp-x"),
        game("g2", "p2", "b", "a", 0.5, "fp-y"),
        game("g3", "p3", "a", "c", 0.0, "fp-z"),
        game("g4", "p4", "c", "a", 1.0, "fp-w"),
        game("g5", "p5", "b", "c", 0.5, "fp-v"),
        game("g6", "p6", "c", "b", 0.0, "fp-u"),
        # Same transcript fingerprint but colour-swapped: a distinct record.
        game("g7", "p7", "b", "a", 0.0, "fp-x"),
    ]
    noisy = list(unique) + [
        # Two redundant copies of g1 (same ordered pair and fingerprint).
        game("g1-copy1", "p1", "a", "b", 1.0, "fp-x"),
        game("g1-copy2", "p1b", "a", "b", 1.0, "fp-x"),
        # An invalid copy is not counted as either evidence or duplicate.
        game("g2-invalid-copy", "p2", "b", "a", 0.5, "fp-y", invalid=True),
    ]

    baseline = estimate_reference_ratings(unique, bootstrap_samples=40, seed=11)
    result = estimate_reference_ratings(noisy, bootstrap_samples=40, seed=11)

    for player_id in ("a", "b", "c"):
        assert result[player_id].rating == baseline[player_id].rating
        assert result[player_id].ci_low == baseline[player_id].ci_low
        assert result[player_id].ci_high == baseline[player_id].ci_high
        assert result[player_id].effective_games == baseline[player_id].effective_games
        assert baseline[player_id].duplicate_games == 0

    assert result["a"].effective_games == 5
    assert result["b"].effective_games == 5
    assert result["c"].effective_games == 4
    assert result["a"].duplicate_games == 2
    assert result["b"].duplicate_games == 2
    assert result["c"].duplicate_games == 0


def test_all_win_and_all_loss_have_finite_regularized_estimates():
    wins = []
    losses = []
    for index in range(10):
        if index % 2 == 0:
            wins.append(game(f"w{index}", f"pw{index // 2}", "a", "b", 1.0))
            losses.append(game(f"l{index}", f"pl{index // 2}", "a", "b", 0.0))
        else:
            wins.append(game(f"w{index}", f"pw{index // 2}", "b", "a", 0.0))
            losses.append(game(f"l{index}", f"pl{index // 2}", "b", "a", 1.0))

    win_result = estimate_reference_ratings(wins, bootstrap_samples=30, seed=5)
    loss_result = estimate_reference_ratings(losses, bootstrap_samples=30, seed=5)

    winner, loser = win_result["a"], win_result["b"]
    for estimate in (winner, loser):
        assert estimate.rating is not None
        assert math.isfinite(estimate.rating)
        assert 0.0 < estimate.rating < 3000.0
        assert estimate.ci_low is not None and estimate.ci_high is not None
        assert math.isfinite(estimate.ci_low) and math.isfinite(estimate.ci_high)
        assert estimate.ci_low <= estimate.rating <= estimate.ci_high
        assert estimate.effective_games == 10
    assert winner.rating > 1500.0 > loser.rating
    assert (winner.rating + loser.rating) / 2.0 == pytest.approx(1500.0, abs=1e-9)

    # All-loss is the mirror image of all-win.
    assert loss_result["b"].rating == pytest.approx(winner.rating, abs=1e-9)
    assert loss_result["a"].rating == pytest.approx(loser.rating, abs=1e-9)

    # Even a single decisive game must not diverge.
    single = estimate_reference_ratings(
        [game("s1", "sp1", "a", "b", 1.0)], bootstrap_samples=10, seed=5
    )
    assert math.isfinite(single["a"].rating)
    assert single["a"].rating > 1500.0 > single["b"].rating


def test_disconnected_components_stay_finite_and_pooled_at_anchor():
    games = [
        game("g1", "p1", "a", "b", 1.0),
        game("g2", "p2", "a", "b", 1.0),
        game("g3", "p3", "c", "d", 1.0),
        game("g4", "p4", "d", "c", 0.0),
    ]

    result = estimate_reference_ratings(games, anchor=1500.0, bootstrap_samples=30, seed=6)

    ratings = [result[pid].rating for pid in ("a", "b", "c", "d")]
    assert all(math.isfinite(value) for value in ratings)
    assert sum(ratings) / 4.0 == pytest.approx(1500.0, abs=1e-9)
    assert result["a"].rating == pytest.approx(result["c"].rating, abs=1e-9)
    assert result["b"].rating == pytest.approx(result["d"].rating, abs=1e-9)
    assert result["a"].rating > 1500.0 > result["b"].rating


def test_bootstrap_resamples_whole_pairs_deterministically():
    # Six paired matches: a sweeps the odd pairs, b sweeps the even pairs.
    # The full sample is even.
    games = []
    for index in range(6):
        pair_id = f"p{index + 1}"
        winner, loser = ("a", "b") if index % 2 == 0 else ("b", "a")
        games.append(game(f"g{index}w", pair_id, winner, loser, 1.0))
        games.append(game(f"g{index}l", pair_id, loser, winner, 0.0))

    first = estimate_reference_ratings(games, bootstrap_samples=400, seed=42)
    again = estimate_reference_ratings(games, bootstrap_samples=400, seed=42)
    reordered = estimate_reference_ratings(list(reversed(games)), bootstrap_samples=400, seed=42)

    assert first == again
    assert first == reordered
    a_est, b_est = first["a"], first["b"]
    assert a_est.rating == pytest.approx(1500.0, abs=1e-9)
    assert b_est.rating == pytest.approx(1500.0, abs=1e-9)
    # Resampling pairs keeps whole 2-0 sweeps together, so the interval is
    # wide around the anchor instead of collapsing toward independent games.
    assert a_est.ci_low is not None and a_est.ci_high is not None
    assert a_est.ci_low < 1400.0
    assert a_est.ci_high > 1600.0
    assert a_est.ci_low <= a_est.rating <= a_est.ci_high
    assert (a_est.ci_high - a_est.ci_low) > 250.0
    assert b_est.ci_low == pytest.approx(3000.0 - a_est.ci_high, abs=1e-9)
    assert b_est.ci_high == pytest.approx(3000.0 - a_est.ci_low, abs=1e-9)

    no_bootstrap = estimate_reference_ratings(games, bootstrap_samples=0, seed=42)
    assert no_bootstrap["a"].rating == pytest.approx(1500.0, abs=1e-9)
    assert no_bootstrap["a"].ci_low is None
    assert no_bootstrap["a"].ci_high is None

    single_resample = estimate_reference_ratings(games, bootstrap_samples=1, seed=42)
    single_estimate = single_resample["a"]
    assert single_estimate.ci_low <= single_estimate.rating <= single_estimate.ci_high


def test_candidate_rating_is_estimated_relative_to_frozen_references():
    reference_ratings = {"opp": 1800.0, "idle": 1200.0}
    reference_snapshot = dict(reference_ratings)
    games = []
    # 100 usable games vs opp (rated 1800): 70 wins, 10 draws, 20 losses
    # => score 0.75, Elo implication ~ +190.85 from opp.
    outcomes = [1.0] * 70 + [0.5] * 10 + [0.0] * 20
    for index, candidate_outcome in enumerate(outcomes):
        pair_id = f"p{index // 2}"
        if index % 2 == 0:
            games.append(game(f"g{index}", pair_id, "cand", "opp", candidate_outcome))
        else:
            games.append(game(f"g{index}", pair_id, "opp", "cand", 1.0 - candidate_outcome))
    games.extend(
        [
            # Ignored: invalid.
            game("inv", "pinv", "cand", "opp", 1.0, invalid=True),
            # Ignored: opponent is not in the frozen reference ratings.
            game("unknown", "punk", "cand", "stranger", 1.0),
            # Ignored: candidate is not playing.
            game("other", "pother", "opp", "idle", 0.0),
        ]
    )

    estimate = estimate_candidate_rating(
        "cand", reference_ratings, games, bootstrap_samples=40, seed=9
    )

    assert reference_ratings == reference_snapshot
    assert isinstance(estimate, RatingEstimate)
    assert estimate.player_id == "cand"
    expected = 1800.0 + 400.0 * math.log10(0.75 / 0.25)
    assert estimate.rating == pytest.approx(expected, abs=4.0)
    assert estimate.effective_games == 100
    assert estimate.duplicate_games == 0
    assert estimate.ci_low is not None and estimate.ci_high is not None
    assert estimate.ci_low < estimate.rating < estimate.ci_high
    assert (estimate.ci_high - estimate.ci_low) < 300.0

    # A constant shift of all frozen reference ratings shifts the candidate.
    shifted = {player_id: value + 100.0 for player_id, value in reference_ratings.items()}
    shifted_estimate = estimate_candidate_rating(
        "cand", shifted, games, bootstrap_samples=40, seed=9
    )
    assert shifted_estimate.rating == pytest.approx(estimate.rating + 100.0, abs=1e-6)
    assert shifted_estimate.ci_low == pytest.approx(estimate.ci_low + 100.0, abs=1e-6)
    assert shifted_estimate.ci_high == pytest.approx(estimate.ci_high + 100.0, abs=1e-6)


def test_candidate_deduplicates_usable_games_and_handles_no_evidence():
    references = {"r": 1500.0, "s": 1700.0}
    unique = [
        game("g1", "p1", "cand", "r", 1.0, "fp1"),
        game("g2", "p1", "r", "cand", 0.5, "fp2"),
        game("g3", "p2", "s", "cand", 0.0, "fp3"),
        game("g4", "p3", "cand", "s", 0.0, "fp4"),
        game("g5", "p3", "s", "cand", 1.0, "fp5"),
        # Ignored games: non-candidate, unknown opponent, invalid.
        game("ig1", "pg1", "r", "s", 1.0, "fpx"),
        game("ig2", "pg1", "r", "s", 1.0, "fpx"),
        game("ig3", "pg2", "cand", "stranger", 1.0, "fpy"),
        game("ig4", "pg3", "cand", "r", 1.0, "fpz", invalid=True),
    ]
    noisy = list(unique) + [
        game("g1-copy1", "p1", "cand", "r", 1.0, "fp1"),
        game("g1-copy2", "p4", "cand", "r", 1.0, "fp1"),
        game("g1-invalid-copy", "p1", "cand", "r", 1.0, "fp1", invalid=True),
        game("g3-copy", "p2", "s", "cand", 0.0, "fp3"),
        game("g4-copy", "p3", "cand", "s", 0.0, "fp4"),
    ]

    baseline = estimate_candidate_rating("cand", references, unique, bootstrap_samples=40, seed=17)
    result = estimate_candidate_rating("cand", references, noisy, bootstrap_samples=40, seed=17)
    reversed_result = estimate_candidate_rating(
        "cand", references, list(reversed(noisy)), bootstrap_samples=40, seed=17
    )

    assert result.rating == baseline.rating
    assert result.ci_low == baseline.ci_low
    assert result.ci_high == baseline.ci_high
    assert result.effective_games == 5
    assert baseline.duplicate_games == 0
    assert result.duplicate_games == 4
    assert reversed_result == result

    cases = [
        ([], references),
        ([game("i1", "pi1", "cand", "r", 1.0, invalid=True)], references),
        ([game("u1", "pu1", "cand", "stranger", 1.0)], references),
        ([game("r1", "pr1", "cand", "r", 1.0)], {}),
    ]
    for games, refs in cases:
        empty = estimate_candidate_rating("cand", refs, games, bootstrap_samples=30, seed=17)
        assert empty == RatingEstimate(
            player_id="cand",
            rating=None,
            ci_low=None,
            ci_high=None,
            effective_games=0,
            duplicate_games=0,
        )


def test_candidate_all_win_all_loss_and_pair_bootstrap_are_finite_and_deterministic():
    references = {"opp": 1800.0}
    wins = []
    losses = []
    for index in range(10):
        pair_id = f"p{index // 2}"
        if index % 2 == 0:
            wins.append(game(f"gw{index}", pair_id, "cand", "opp", 1.0))
            losses.append(game(f"gl{index}", pair_id, "cand", "opp", 0.0))
        else:
            wins.append(game(f"gw{index}", pair_id, "opp", "cand", 0.0))
            losses.append(game(f"gl{index}", pair_id, "opp", "cand", 1.0))

    win_estimate = estimate_candidate_rating(
        "cand", references, wins, bootstrap_samples=40, seed=13
    )
    loss_estimate = estimate_candidate_rating(
        "cand", references, losses, bootstrap_samples=40, seed=13
    )

    for estimate in (win_estimate, loss_estimate):
        assert estimate.rating is not None and math.isfinite(estimate.rating)
        assert 0.0 < estimate.rating < 3500.0
        assert estimate.ci_low is not None and estimate.ci_high is not None
        assert math.isfinite(estimate.ci_low) and math.isfinite(estimate.ci_high)
        assert estimate.ci_low <= estimate.rating <= estimate.ci_high
        assert estimate.effective_games == 10
    assert win_estimate.rating > 1800.0 > loss_estimate.rating
    assert win_estimate.rating == pytest.approx(3600.0 - loss_estimate.rating, abs=1e-6)

    # Six paired matches: the candidate sweeps the odd pairs, the opponent
    # sweeps the even pairs, so the full sample is even.
    paired = []
    for index in range(6):
        pair_id = f"p{index + 1}"
        winner, loser = ("cand", "opp") if index % 2 == 0 else ("opp", "cand")
        paired.append(game(f"q{index}w", pair_id, winner, loser, 1.0))
        paired.append(game(f"q{index}l", pair_id, loser, winner, 0.0))
    paired_estimate = estimate_candidate_rating(
        "cand", references, paired, bootstrap_samples=400, seed=13
    )
    assert paired_estimate.rating == pytest.approx(1800.0, abs=1e-9)
    assert paired_estimate.ci_low is not None and paired_estimate.ci_high is not None
    assert paired_estimate.ci_low <= paired_estimate.rating <= paired_estimate.ci_high
    assert paired_estimate.ci_low < 1700.0
    assert paired_estimate.ci_high > 1900.0
    assert (paired_estimate.ci_high - paired_estimate.ci_low) > 300.0
    assert paired_estimate == estimate_candidate_rating(
        "cand", references, list(reversed(paired)), bootstrap_samples=400, seed=13
    )

    no_bootstrap = estimate_candidate_rating(
        "cand", references, paired, bootstrap_samples=0, seed=13
    )
    assert no_bootstrap.rating == pytest.approx(1800.0, abs=1e-9)
    assert no_bootstrap.ci_low is None and no_bootstrap.ci_high is None


def test_reference_interval_uses_each_players_own_pair_groups():
    games = []
    for index in range(MIN_CONFIDENCE_PAIR_GROUPS):
        pair_id = f"ab{index}"
        winner, loser = ("a", "b") if index % 2 == 0 else ("b", "a")
        games.append(game(f"{pair_id}w", pair_id, winner, loser, 1.0))
        games.append(game(f"{pair_id}l", pair_id, loser, winner, 0.0))
    # One more pairing that only c plays: the pool has six groups, c has one.
    games.append(game("ac-w", "ac", "a", "c", 1.0))
    games.append(game("ac-b", "ac", "c", "a", 0.0))

    result = estimate_reference_ratings(games, seed=0)

    assert result["a"].ci_low is not None and result["a"].ci_high is not None
    assert result["b"].ci_low is not None and result["b"].ci_high is not None
    assert result["c"].rating is not None
    assert result["c"].ci_low is None and result["c"].ci_high is None


def test_confidence_interval_is_omitted_below_the_pair_group_minimum():
    references = {"ref1": 1500.0, "ref2": 1500.0}

    def candidate_games(pairs_per_reference: int, *, balanced: bool = True) -> list[RatingGame]:
        games = []
        for reference in ("ref1", "ref2"):
            for index in range(pairs_per_reference):
                pair_id = f"{reference}-p{index}"
                white_outcome = 0.0 if balanced or index % 2 == 0 else 1.0
                games.append(game(f"{pair_id}-w", pair_id, "cand", reference, white_outcome))
                games.append(game(f"{pair_id}-b", pair_id, reference, "cand", 1.0 - white_outcome))
        return games

    # One or two pairs per reference leave two or four groups: with equal
    # anchors and symmetric results every resample gives the same rating.
    for pairs_per_reference in (1, 2):
        estimate = estimate_candidate_rating(
            "cand", references, candidate_games(pairs_per_reference), seed=0
        )
        assert estimate.rating is not None
        assert estimate.ci_low is None and estimate.ci_high is None

    enough = (MIN_CONFIDENCE_PAIR_GROUPS + 1) // 2
    estimate = estimate_candidate_rating(
        "cand", references, candidate_games(enough, balanced=False), seed=0
    )
    assert estimate.rating is not None
    assert estimate.ci_low is not None and estimate.ci_high is not None
    assert estimate.ci_low < estimate.rating < estimate.ci_high

    reference_games = []
    for index in range(MIN_CONFIDENCE_PAIR_GROUPS):
        pair_id = f"rp{index}"
        winner, loser = ("a", "b") if index % 2 == 0 else ("b", "a")
        reference_games.append(game(f"{pair_id}w", pair_id, winner, loser, 1.0))
        reference_games.append(game(f"{pair_id}l", pair_id, loser, winner, 0.0))
    reference_estimate = estimate_reference_ratings(reference_games, seed=0)
    assert reference_estimate["a"].ci_low is not None
    assert reference_estimate["b"].ci_high is not None

    thin = estimate_reference_ratings(reference_games[:2], seed=0)
    assert thin["a"].rating is not None
    assert thin["a"].ci_low is None and thin["a"].ci_high is None


def test_mixed_four_player_pool_is_order_independent_and_pooled_at_anchor():
    # Two rounds of the same six pairings give every player six pair groups.
    pair_results = [
        ("a", "b", 1.0, 0.5),
        ("a", "c", 0.0, 1.0),
        ("b", "c", 0.5, 0.5),
        ("a", "d", 1.0, 0.0),
        ("b", "d", 0.0, 1.0),
        ("c", "d", 1.0, 0.0),
    ]
    games = []
    for round_index in range(2):
        for pair_index, (white, black, white_outcome, black_outcome) in enumerate(pair_results):
            pair_id = f"p{round_index * len(pair_results) + pair_index + 1}"
            games.append(game(f"{pair_id}-w", pair_id, white, black, white_outcome))
            games.append(game(f"{pair_id}-b", pair_id, black, white, black_outcome))
    games.extend(
        [
            # Duplicate of the first game: same ordered colours and transcript fingerprint.
            game("p1-copy", "p1", "a", "b", 1.0, "fp-p1-w"),
            game("inv", "pi", "a", "b", 0.0, invalid=True),
        ]
    )

    result = estimate_reference_ratings(games, anchor=1500.0, bootstrap_samples=50, seed=21)
    shuffled = list(games)
    random.Random(99).shuffle(shuffled)
    again = estimate_reference_ratings(shuffled, anchor=1500.0, bootstrap_samples=50, seed=21)

    assert again == result
    assert set(result) == {"a", "b", "c", "d"}
    mean_rating = sum(estimate.rating for estimate in result.values()) / 4.0
    assert mean_rating == pytest.approx(1500.0, abs=1e-9)
    for player_id, estimate in result.items():
        assert estimate.player_id == player_id
        assert estimate.effective_games == 12
        assert estimate.duplicate_games == (1 if player_id in {"a", "b"} else 0)
        assert math.isfinite(estimate.rating)
        assert estimate.ci_low is not None and estimate.ci_high is not None
        assert math.isfinite(estimate.ci_low) and math.isfinite(estimate.ci_high)
        assert estimate.ci_low < estimate.rating < estimate.ci_high


def test_duplicates_are_scoped_to_rating_namespace_purpose_and_created_order():
    same_transcript = "shared-fingerprint"
    cross_version = estimate_reference_ratings(
        [
            game("g1", "p1", "a", "b", 1.0, same_transcript, rating_version_id="v1"),
            game("g2", "p2", "a", "b", 1.0, same_transcript, rating_version_id="v2"),
            game(
                "g3",
                "p3",
                "a",
                "b",
                1.0,
                same_transcript,
                rating_version_id="v1",
                purpose="candidate",
            ),
            game(
                "g4",
                "p4",
                "a",
                "b",
                1.0,
                same_transcript,
                rating_version_id=None,
                purpose="free",
            ),
        ],
        bootstrap_samples=10,
        seed=2,
    )
    assert cross_version["a"].effective_games == 4
    assert cross_version["b"].effective_games == 4
    assert cross_version["a"].duplicate_games == 0
    assert cross_version["b"].duplicate_games == 0

    # The earliest created_at record represents the duplicate group even when
    # another copy has a lexicographically smaller game and pair id.
    ordered = estimate_reference_ratings(
        [
            game(
                "a-late",
                "a-pair",
                "a",
                "b",
                0.0,
                "same",
                rating_version_id="v1",
                purpose="calibration",
                created_at="2026-02-01T00:00:00+00:00",
            ),
            game(
                "z-early",
                "z-pair",
                "a",
                "b",
                1.0,
                "same",
                rating_version_id="v1",
                purpose="calibration",
                created_at="2026-01-01T00:00:00+00:00",
            ),
        ],
        bootstrap_samples=10,
        seed=2,
    )
    assert ordered["a"].effective_games == 1
    assert ordered["b"].effective_games == 1
    assert ordered["a"].duplicate_games == 1
    assert ordered["b"].duplicate_games == 1
    assert ordered["a"].rating is not None and ordered["b"].rating is not None
    assert ordered["a"].rating > 1500.0 > ordered["b"].rating


def test_elo_estimators_reject_mixed_game_kinds_even_when_invalid():
    foreign_reference = game("g2", "p2", "a", "b", 0.5, invalid=True, game_kind="xiangqi")
    with pytest.raises(ValueError):
        estimate_reference_ratings(
            [game("g1", "p1", "a", "b", 1.0), foreign_reference],
            bootstrap_samples=10,
            seed=2,
        )

    foreign_candidate = game("c2", "cp2", "cand", "opp", 0.5, invalid=True, game_kind="xiangqi")
    with pytest.raises(ValueError):
        estimate_candidate_rating(
            "cand",
            {"opp": 1500.0},
            [game("c1", "cp1", "cand", "opp", 1.0), foreign_candidate],
            bootstrap_samples=10,
            seed=2,
        )


def test_candidate_dedupes_with_the_same_namespace_and_created_order():
    references = {"opp": 1500.0}
    same_transcript = "candidate-shared"
    namespaced = estimate_candidate_rating(
        "cand",
        references,
        [
            game(
                "c1",
                "p1",
                "cand",
                "opp",
                0.0,
                same_transcript,
                rating_version_id="v1",
                purpose="candidate",
                created_at="2026-01-01T00:00:00+00:00",
            ),
            game(
                "a2",
                "a-pair",
                "cand",
                "opp",
                1.0,
                same_transcript,
                rating_version_id="v1",
                purpose="candidate",
                created_at="2026-02-01T00:00:00+00:00",
            ),
        ],
        bootstrap_samples=10,
        seed=2,
    )
    assert namespaced.effective_games == 1
    assert namespaced.duplicate_games == 1
    assert namespaced.rating is not None
    assert namespaced.rating < 1500.0

    cross_version = estimate_candidate_rating(
        "cand",
        references,
        [
            game(
                "g1",
                "p1",
                "cand",
                "opp",
                1.0,
                same_transcript,
                rating_version_id="v1",
                purpose="candidate",
            ),
            game(
                "g2",
                "p2",
                "cand",
                "opp",
                1.0,
                same_transcript,
                rating_version_id="v2",
                purpose="candidate",
            ),
        ],
        bootstrap_samples=10,
        seed=2,
    )
    assert cross_version.effective_games == 2
    assert cross_version.duplicate_games == 0
