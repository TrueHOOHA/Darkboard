from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from darkboard.community import (
    CommunityCatalog,
    CommunityError,
    CommunityService,
    GeneratedSite,
    ValidatedSubmission,
)
from darkboard.store import Store


def _load_catalog(catalog_path: Path | None) -> CommunityCatalog:
    if catalog_path is None:
        return CommunityCatalog.load_default()
    return CommunityCatalog.from_file(catalog_path)


def validate_pr(
    repo_root: Path,
    *,
    changed_paths: Sequence[str],
    author: str,
    catalog_path: Path | None = None,
) -> list[ValidatedSubmission]:
    service = CommunityService(_load_catalog(catalog_path))
    return service.validate_pr_changes(
        repo_root,
        changed_paths=changed_paths,
        pr_author=author,
    )


def build_site(
    repo_root: Path,
    output_dir: Path,
    *,
    catalog_path: Path | None = None,
) -> GeneratedSite:
    service = CommunityService(_load_catalog(catalog_path))
    return service.generate_site(repo_root, output_dir)


def _read_changed_paths(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise CommunityError("unable to read changed files list") from None
    return [line.strip() for line in text.splitlines() if line.strip()]


def freeze_benchmark_from_config(
    data_dir: Path,
    config_path: Path,
) -> dict[str, Any]:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise CommunityError("unable to read reference calibration config") from None
    if not isinstance(config, dict):
        raise CommunityError("reference calibration config must be an object")
    allowed_keys = {"id", "game_kind", "reference_players", "local_player_ids"}
    for key in config:
        if key not in allowed_keys:
            raise CommunityError(
                f"reference calibration config contains forbidden or unknown field: {key}"
            )
    version_id = config.get("id")
    game_kind = config.get("game_kind")
    reference_players = config.get("reference_players")
    local_player_ids = config.get("local_player_ids")
    if not isinstance(version_id, str) or not version_id.strip():
        raise CommunityError("reference calibration config.id must be text")
    if not isinstance(game_kind, str) or not game_kind.strip():
        raise CommunityError("reference calibration config.game_kind must be text")
    if not isinstance(reference_players, list):
        raise CommunityError("reference calibration config.reference_players must be a list")
    if not isinstance(local_player_ids, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in local_player_ids.items()
    ):
        raise CommunityError("reference calibration config.local_player_ids must map ids to ids")
    if any(version.id == version_id for version in CommunityCatalog.load_default().versions):
        raise CommunityError("Public Rating Version already exists; create a new version id")
    store = Store(data_dir)
    try:
        service = CommunityService(CommunityCatalog([]))
        version = service.freeze_benchmark_from_store(
            store,
            version_id=version_id,
            game_kind=game_kind,
            reference_players=reference_players,
            reference_player_ids=local_player_ids,
        )
    finally:
        store.close()
    return version.to_dict()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="darkboard.community_ci",
        description="Community Submission validation and leaderboard site tooling.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate")
    validate.add_argument("--repo-root", type=Path, default=Path("."))
    validate.add_argument("--author", required=True)
    validate.add_argument("--changed-files", type=Path, required=True)
    validate.add_argument("--catalog", type=Path, default=None)

    site = subparsers.add_parser("build-site")
    site.add_argument("--repo-root", type=Path, default=Path("."))
    site.add_argument("--output", type=Path, required=True)
    site.add_argument("--catalog", type=Path, default=None)

    freeze = subparsers.add_parser("freeze-benchmark")
    freeze.add_argument("--data-dir", type=Path, required=True)
    freeze.add_argument("--config", type=Path, required=True)
    freeze.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "validate":
            changed_paths = _read_changed_paths(args.changed_files)
            validated = validate_pr(
                args.repo_root,
                changed_paths=changed_paths,
                author=args.author,
                catalog_path=args.catalog,
            )
            for submission in validated:
                assert submission.estimate.rating is not None
                print(
                    f"validated {submission.candidate_id} "
                    f"elo={submission.estimate.rating:.1f} "
                    f"effective_games={submission.estimate.effective_games} "
                    f"duplicate_games={submission.estimate.duplicate_games}"
                )
            return 0
        if args.command == "build-site":
            generated = build_site(
                args.repo_root,
                args.output,
                catalog_path=args.catalog,
            )
            print(f"wrote {generated.index_path}")
            print(f"wrote {generated.json_path}")
            return 0
        if args.command == "freeze-benchmark":
            if args.output.exists():
                raise CommunityError(
                    "reference calibration output already exists; "
                    "published versions are immutable, use a new version id and output path"
                )
            payload = freeze_benchmark_from_config(args.data_dir, args.config)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            print(f"wrote {args.output}")
            return 0
    except CommunityError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
