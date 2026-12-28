from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any

from darkboard.community.catalog import (
    CommunityCatalog,
    PublicRatingVersion,
    PublicReferencePlayer,
    build_benchmark_version,
)
from darkboard.community.errors import CommunityError, CommunityErrorCode
from darkboard.community.submission import (
    _GITHUB_USER_PATTERN,
    SUBMISSION_SCHEMA_VERSION,
    ExportedSubmission,
    _slugify_model_label,
    validate_submission,
)
from darkboard.community.validation import (
    _parse_game_kind,
    game_fingerprint,
)
from darkboard.domain import GameKind, MatchPurpose
from darkboard.rating import RatingEstimate
from darkboard.storage.records import RatingVersionRecord
from darkboard.store import Store

COMMUNITY_VERSION_PREFIX = "community:"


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
        raise CommunityError(
            f"local AI Player for reference {reference_id} "
            "does not match the public reference configuration",
            CommunityErrorCode.REFERENCE_CONFIG_MISMATCH,
        )


def validate_reference_bindings(
    store: Store,
    benchmark: PublicRatingVersion,
    reference_player_ids: Mapping[str, str],
) -> dict[str, str]:
    if set(reference_player_ids) != set(benchmark.reference_ids):
        raise CommunityError(
            "reference_player_ids must bind every public reference player",
            CommunityErrorCode.REFERENCE_BINDING,
        )
    local_ids = list(reference_player_ids.values())
    if len(set(local_ids)) != len(local_ids):
        raise CommunityError(
            "each public reference must bind a distinct local AI Player",
            CommunityErrorCode.REFERENCE_BINDING,
        )
    local_to_reference: dict[str, str] = {}
    for reference_id, local_id in reference_player_ids.items():
        reference = benchmark.reference_player(reference_id)
        local_player = store.players.get(local_id)
        if local_player is None:
            raise CommunityError(
                f"local AI Player for reference {reference_id} does not exist",
                CommunityErrorCode.REFERENCE_BINDING,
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
    return f"{COMMUNITY_VERSION_PREFIX}{version_id}:{digest}"


def ensure_local_reference_version(
    catalog: CommunityCatalog,
    store: Store,
    *,
    public_rating_version_id: str,
    reference_player_ids: Mapping[str, str],
) -> RatingVersionRecord:
    benchmark = catalog.get(public_rating_version_id)
    local_to_reference = validate_reference_bindings(store, benchmark, reference_player_ids)
    name = local_version_name(benchmark.id, reference_player_ids)
    for existing in store.ratings.list_versions():
        if existing.name == name:
            if existing.game_kind is not benchmark.game_kind:
                raise CommunityError(
                    "local community rating version has a different Game Kind",
                    CommunityErrorCode.GAME_KIND_MISMATCH,
                )
            members = {member.id for member in store.ratings.reference_members(existing.id)}
            if members != set(local_to_reference):
                raise CommunityError(
                    "local community rating version has different reference bindings",
                    CommunityErrorCode.REFERENCE_BINDING,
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
        raise CommunityError("local community rating version was not saved")
    return refreshed


def export_submission(
    catalog: CommunityCatalog,
    store: Store,
    *,
    public_rating_version_id: str,
    candidate_player_id: str,
    reference_player_ids: Mapping[str, str],
    display_name: str,
    model_label: str,
    github_username: str,
) -> ExportedSubmission:
    benchmark = catalog.get(public_rating_version_id)
    display = display_name.strip()
    label = model_label.strip()
    if not display:
        raise CommunityError(
            "display_name must not be empty", CommunityErrorCode.DISPLAY_NAME_INVALID
        )
    if not label:
        raise CommunityError(
            "model_label must not be empty", CommunityErrorCode.MODEL_LABEL_INVALID
        )
    if _GITHUB_USER_PATTERN.fullmatch(github_username) is None:
        raise CommunityError(
            "github_username has an invalid format", CommunityErrorCode.SUBMISSION_OWNERSHIP
        )
    local_to_reference = validate_reference_bindings(store, benchmark, reference_player_ids)
    if candidate_player_id in local_to_reference:
        raise CommunityError(
            "candidate AI Player cannot also be a reference AI Player",
            CommunityErrorCode.CANDIDATE_INVALID,
        )
    candidate = store.players.get(candidate_player_id)
    if candidate is None:
        raise CommunityError(
            "candidate AI Player does not exist", CommunityErrorCode.CANDIDATE_INVALID
        )

    local_name = local_version_name(benchmark.id, reference_player_ids)
    local_version_id: str | None = None
    for version in store.ratings.list_versions():
        if version.name == local_name:
            if version.game_kind is benchmark.game_kind:
                local_version_id = version.id
            break

    games: list[dict[str, Any]] = []
    if local_version_id is not None:
        pair_options = [
            candidate_player_id,
            *local_to_reference,
        ]
        for pair in store.matches.completed_pairs(
            game_kind=benchmark.game_kind,
            rating_version_id=local_version_id,
            purpose=MatchPurpose.CALIBRATION,
            player_ids=pair_options,
        ):
            participants = {game.match.white_id for game in pair.games} | {
                game.match.black_id for game in pair.games
            }
            if candidate_player_id not in participants:
                continue
            other = participants - {candidate_player_id}
            if len(other) != 1:
                continue
            reference_local_id = next(iter(other))
            if reference_local_id not in local_to_reference:
                continue
            reference_id = local_to_reference[reference_local_id]
            entries: list[dict[str, Any]] = []
            for pair_game in pair.games:
                match = pair_game.match
                if match.outcome is None or match.reason is None:
                    continue
                side = "white" if match.white_id == candidate_player_id else "black"
                moves = pair_game.moves
                entries.append(
                    {
                        "pair_id": pair.pair_id,
                        "candidate_side": side,
                        "reference_id": reference_id,
                        "outcome": match.outcome,
                        "reason": match.reason,
                        "plies": len(moves),
                        "moves": list(moves),
                        "fingerprint": game_fingerprint(
                            moves,
                            outcome=match.outcome,
                            reason=match.reason,
                            plies=len(moves),
                        ),
                    }
                )
            for entry in sorted(entries, key=lambda item: item["candidate_side"]):
                games.append(entry)

    slug = _slugify_model_label(label)
    filename = f"{slug}.json"
    relative_path = f"submissions/{github_username}/{filename}"
    submission: dict[str, Any] = {
        "schema_version": SUBMISSION_SCHEMA_VERSION,
        "display_name": display,
        "github_username": github_username,
        "model_label": label,
        "game_kind": benchmark.game_kind.value,
        "public_rating_version": benchmark.id,
        "protocol_version": benchmark.protocol_version,
        "games": games,
    }
    validated = validate_submission(catalog, submission, relative_path=relative_path)
    return ExportedSubmission(
        relative_path=relative_path,
        filename=filename,
        submission=submission,
        validated=validated,
    )


def freeze_benchmark_from_store(
    store: Store,
    *,
    version_id: str,
    game_kind: GameKind | str,
    reference_players: Sequence[Mapping[str, Any]],
    reference_player_ids: Mapping[str, str],
) -> PublicRatingVersion:
    kind = _parse_game_kind(game_kind)
    parsed_players = tuple(
        PublicReferencePlayer.from_mapping(player) for player in reference_players
    )
    reference_ids = tuple(player.id for player in parsed_players)
    if len(reference_ids) != 2 or len(set(reference_ids)) != 2:
        raise CommunityError("Public Reference Pool requires exactly two reference players")
    if set(reference_player_ids) != set(reference_ids):
        raise CommunityError(
            "reference_player_ids must bind every public reference player",
            CommunityErrorCode.REFERENCE_BINDING,
        )
    local_to_reference: dict[str, str] = {}
    for reference in parsed_players:
        local_id = reference_player_ids[reference.id]
        local_player = store.players.get(local_id)
        if local_player is None:
            raise CommunityError(
                f"local AI Player for reference {reference.id} does not exist",
                CommunityErrorCode.REFERENCE_BINDING,
            )
        check_local_reference_config(local_player, reference, reference.id)
        local_to_reference[local_id] = reference.id

    calibration_games: list[dict[str, Any]] = []
    first_local = reference_player_ids[reference_ids[0]]
    second_local = reference_player_ids[reference_ids[1]]
    expected_orientations = {
        (first_local, second_local),
        (second_local, first_local),
    }
    for pair in store.matches.completed_pairs(
        game_kind=kind,
        player_ids=list(local_to_reference),
    ):
        orientations = {(game.match.white_id, game.match.black_id) for game in pair.games}
        if orientations != expected_orientations:
            continue
        for pair_game in sorted(pair.games, key=lambda item: item.match.white_id):
            match = pair_game.match
            if match.outcome is None or match.reason is None:
                continue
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
        raise CommunityError(
            "no completed calibration Paired Matches found",
            CommunityErrorCode.NO_COMMUNITY_MATCHES,
        )
    return build_benchmark_version(
        id=version_id,
        game_kind=kind,
        reference_players=reference_players,
        calibration_games=calibration_games,
    )
