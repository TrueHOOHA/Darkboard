from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

from darkboard.adjudication import verify_recorded_reason
from darkboard.benchmark.catalog import (
    BenchmarkCatalog,
    PublicRatingVersion,
    PublicReferencePlayer,
    build_benchmark_version,
)
from darkboard.benchmark.errors import BenchmarkError, BenchmarkErrorCode
from darkboard.benchmark.validation import _parse_game_kind
from darkboard.domain import GameKind, MatchPurpose, TerminationReason
from darkboard.game_rules import game_spec
from darkboard.rating import RatingEstimate
from darkboard.storage.records import MatchRecord, RatingVersionRecord
from darkboard.store import Store

BENCHMARK_VERSION_PREFIX = "benchmark:"


def check_local_reference_config(
    local_player: Any,
    reference: PublicReferencePlayer,
    reference_id: str,
) -> None:
    if (
        local_player.model != reference.model
        or local_player.temperature != reference.temperature
        or local_player.max_tokens != reference.max_tokens
    ):
        raise BenchmarkError(
            f"local AI Player for reference {reference_id} "
            "does not match the public reference configuration",
            BenchmarkErrorCode.REFERENCE_CONFIG_MISMATCH,
        )


def validate_reference_bindings(
    store: Store,
    benchmark: PublicRatingVersion,
    reference_player_ids: Mapping[str, str],
) -> dict[str, str]:
    if set(reference_player_ids) != set(benchmark.reference_ids):
        raise BenchmarkError(
            "reference_player_ids must bind every public reference player",
            BenchmarkErrorCode.REFERENCE_BINDING,
        )
    local_ids = list(reference_player_ids.values())
    if len(set(local_ids)) != len(local_ids):
        raise BenchmarkError(
            "each public reference must bind a distinct local AI Player",
            BenchmarkErrorCode.REFERENCE_BINDING,
        )
    local_to_reference: dict[str, str] = {}
    for reference_id, local_id in reference_player_ids.items():
        reference = benchmark.reference_player(reference_id)
        local_player = store.players.get(local_id)
        if local_player is None:
            raise BenchmarkError(
                f"local AI Player for reference {reference_id} does not exist",
                BenchmarkErrorCode.REFERENCE_BINDING,
            )
        check_local_reference_config(local_player, reference, reference_id)
        local_to_reference[local_id] = reference_id
    return local_to_reference


def local_version_name(version_id: str, reference_player_ids: Mapping[str, str]) -> str:
    payload = json.dumps(
        sorted(reference_player_ids.items()),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(payload.encode()).hexdigest()[:12]
    return f"{BENCHMARK_VERSION_PREFIX}{version_id}:{digest}"


def ensure_local_reference_version(
    catalog: BenchmarkCatalog,
    store: Store,
    *,
    public_rating_version_id: str,
    reference_player_ids: Mapping[str, str],
) -> RatingVersionRecord:
    benchmark = catalog.require_published(public_rating_version_id)
    local_to_reference = validate_reference_bindings(store, benchmark, reference_player_ids)
    name = local_version_name(benchmark.id, reference_player_ids)
    for existing in store.ratings.list_versions():
        if existing.name == name:
            if existing.game_kind is not benchmark.game_kind:
                raise BenchmarkError(
                    "local benchmark rating version has a different Game Kind",
                    BenchmarkErrorCode.GAME_KIND_MISMATCH,
                )
            members = {member.id for member in store.ratings.reference_members(existing.id)}
            if members != set(local_to_reference):
                raise BenchmarkError(
                    "local benchmark rating version has different reference bindings",
                    BenchmarkErrorCode.REFERENCE_BINDING,
                )
            return existing
    version = store.ratings.create_version(
        name=name,
        player_ids=[reference_player_ids[reference_id] for reference_id in benchmark.reference_ids],
        game_kind=benchmark.game_kind,
    )
    estimates = {
        reference_player_ids[reference_id]: RatingEstimate(
            player_id=reference_player_ids[reference_id],
            rating=float(benchmark.frozen_reference_ratings[reference_id]),
            ci_low=None,
            ci_high=None,
            effective_games=0,
            duplicate_games=0,
        )
        for reference_id in benchmark.reference_ids
    }
    store.ratings.save_reference_ratings(version.id, estimates)
    refreshed = store.ratings.get_version(version.id)
    if refreshed is None:
        raise BenchmarkError("local benchmark rating version was not saved")
    return refreshed


def _require_local_ratings_match(
    store: Store,
    rating_version_id: str,
    reference_player_ids: Mapping[str, str],
    version: PublicRatingVersion,
) -> None:
    local_ratings = store.ratings.reference_rating_map(rating_version_id)
    for reference_id, frozen in version.frozen_reference_ratings.items():
        local_rating = local_ratings.get(reference_player_ids[reference_id])
        if local_rating is None or not math.isclose(
            local_rating, frozen, rel_tol=0.0, abs_tol=1e-6
        ):
            raise BenchmarkError(
                "frozen reference ratings do not match the local calibration ratings; "
                "every calibration Paired Match of the rating version must be complete"
            )


def _require_current_protocol(store: Store, match: MatchRecord, kind: GameKind) -> None:
    """A frozen version is labelled with the current protocol, so its games must use it."""
    path = store.matches.transcript_file(match.id)
    if path is None:
        raise BenchmarkError(f"calibration match {match.id} has no transcript")
    try:
        with path.open(encoding="utf-8") as transcript:
            header = json.loads(transcript.readline())
    except (OSError, ValueError):
        raise BenchmarkError(
            f"calibration match {match.id} has an unreadable transcript header"
        ) from None
    if (
        not isinstance(header, dict)
        or header.get("protocol_version") != game_spec(kind).protocol_version
    ):
        raise BenchmarkError(
            f"calibration match {match.id} was not played under the current protocol version"
        )


def freeze_benchmark_from_store(
    store: Store,
    *,
    version_id: str,
    game_kind: GameKind | str,
    reference_players: Sequence[Mapping[str, Any]],
    reference_player_ids: Mapping[str, str],
    rating_version_id: str,
) -> PublicRatingVersion:
    """Freeze one Public Rating Version from the official calibration of a rating version.

    Only completed calibration Paired Matches of ``rating_version_id`` are
    used, and every game's recorded referee events must back its result.
    """
    kind = _parse_game_kind(game_kind)
    parsed_players = tuple(
        PublicReferencePlayer.from_mapping(player) for player in reference_players
    )
    reference_ids = tuple(player.id for player in parsed_players)
    if len(reference_ids) != 2 or len(set(reference_ids)) != 2:
        raise BenchmarkError("Public Reference Pool requires exactly two reference players")
    if set(reference_player_ids) != set(reference_ids):
        raise BenchmarkError(
            "reference_player_ids must bind every public reference player",
            BenchmarkErrorCode.REFERENCE_BINDING,
        )
    if len(set(reference_player_ids.values())) != len(reference_ids):
        raise BenchmarkError(
            "each public reference must bind a distinct local AI Player",
            BenchmarkErrorCode.REFERENCE_BINDING,
        )
    local_to_reference: dict[str, str] = {}
    for reference in parsed_players:
        local_id = reference_player_ids[reference.id]
        local_player = store.players.get(local_id)
        if local_player is None:
            raise BenchmarkError(
                f"local AI Player for reference {reference.id} does not exist",
                BenchmarkErrorCode.REFERENCE_BINDING,
            )
        check_local_reference_config(local_player, reference, reference.id)
        local_to_reference[local_id] = reference.id

    calibration = store.ratings.get_version(rating_version_id)
    if calibration is None:
        raise BenchmarkError("calibration rating version does not exist")
    if calibration.game_kind is not kind:
        raise BenchmarkError(
            "calibration rating version has a different Game Kind",
            BenchmarkErrorCode.GAME_KIND_MISMATCH,
        )
    if calibration.status != "ready":
        raise BenchmarkError("calibration rating version is not finalized")
    members = {member.id for member in store.ratings.reference_members(rating_version_id)}
    if members != set(local_to_reference):
        raise BenchmarkError(
            "calibration rating version members do not match the bound reference players",
            BenchmarkErrorCode.REFERENCE_BINDING,
        )

    calibration_games: list[dict[str, Any]] = []
    first_local = reference_player_ids[reference_ids[0]]
    second_local = reference_player_ids[reference_ids[1]]
    expected_orientations = {
        (first_local, second_local),
        (second_local, first_local),
    }
    for pair in store.matches.completed_pairs(
        game_kind=kind,
        rating_version_id=rating_version_id,
        purpose=MatchPurpose.CALIBRATION,
        player_ids=list(local_to_reference),
    ):
        orientations = {(game.match.white_id, game.match.black_id) for game in pair.games}
        if orientations != expected_orientations:
            continue
        for pair_game in sorted(pair.games, key=lambda item: item.match.white_id):
            match = pair_game.match
            if match.outcome is None or match.reason is None:
                continue
            try:
                verify_recorded_reason(
                    store.matches.list_events(match.id),
                    TerminationReason(match.reason),
                )
            except ValueError as error:
                raise BenchmarkError(
                    f"calibration match {match.id} events do not back its result: {error}"
                ) from None
            _require_current_protocol(store, match, kind)
            moves = list(pair_game.moves)
            calibration_games.append(
                {
                    "pair_id": pair.pair_id,
                    "white_id": local_to_reference[match.white_id],
                    "black_id": local_to_reference[match.black_id],
                    "outcome": match.outcome,
                    "reason": match.reason,
                    "plies": len(moves),
                    "moves": moves,
                }
            )
    if not calibration_games:
        raise BenchmarkError(
            "no completed calibration Paired Matches found",
            BenchmarkErrorCode.NO_BENCHMARK_GAMES,
        )
    version = build_benchmark_version(
        id=version_id,
        game_kind=kind,
        reference_players=reference_players,
        calibration_games=calibration_games,
    )
    _require_local_ratings_match(store, rating_version_id, reference_player_ids, version)
    return version
