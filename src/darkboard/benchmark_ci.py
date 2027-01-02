from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from darkboard.benchmark import BenchmarkCatalog, BenchmarkError, BenchmarkService
from darkboard.store import Store


def _load_catalog(catalog_path: Path | None) -> BenchmarkCatalog:
    if catalog_path is None:
        return BenchmarkCatalog.load_default()
    return BenchmarkCatalog.from_file(catalog_path)


def freeze_benchmark_from_config(
    data_dir: Path,
    config_path: Path,
    *,
    catalog_path: Path | None = None,
) -> dict[str, Any]:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise BenchmarkError("unable to read reference calibration config") from None
    if not isinstance(config, dict):
        raise BenchmarkError("reference calibration config must be an object")
    allowed_keys = {
        "id",
        "game_kind",
        "reference_players",
        "local_player_ids",
        "rating_version_id",
    }
    for key in config:
        if key not in allowed_keys:
            raise BenchmarkError(
                f"reference calibration config contains forbidden or unknown field: {key}"
            )
    version_id = config.get("id")
    game_kind = config.get("game_kind")
    reference_players = config.get("reference_players")
    local_player_ids = config.get("local_player_ids")
    rating_version_id = config.get("rating_version_id")
    if not isinstance(version_id, str) or not version_id.strip():
        raise BenchmarkError("reference calibration config.id must be text")
    if not isinstance(game_kind, str) or not game_kind.strip():
        raise BenchmarkError("reference calibration config.game_kind must be text")
    if not isinstance(reference_players, list):
        raise BenchmarkError("reference calibration config.reference_players must be a list")
    if not isinstance(local_player_ids, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in local_player_ids.items()
    ):
        raise BenchmarkError("reference calibration config.local_player_ids must map ids to ids")
    if not isinstance(rating_version_id, str) or not rating_version_id.strip():
        raise BenchmarkError("reference calibration config.rating_version_id must be text")
    if not data_dir.is_dir():
        raise BenchmarkError("data directory does not exist")
    catalog = _load_catalog(catalog_path)
    if any(version.id == version_id for version in catalog.versions):
        raise BenchmarkError("Public Rating Version already exists; create a new version id")
    store = Store(data_dir)
    try:
        service = BenchmarkService(BenchmarkCatalog([]))
        version = service.freeze_benchmark_from_store(
            store,
            version_id=version_id,
            game_kind=game_kind,
            reference_players=reference_players,
            reference_player_ids=local_player_ids,
            rating_version_id=rating_version_id,
        )
    finally:
        store.close()
    return version.to_dict()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="darkboard.benchmark_ci",
        description="Reference pool freeze tooling for Darkboard benchmark versions.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    freeze = subparsers.add_parser("freeze-benchmark")
    freeze.add_argument("--data-dir", type=Path, required=True)
    freeze.add_argument("--config", type=Path, required=True)
    freeze.add_argument("--output", type=Path, required=True)
    freeze.add_argument("--catalog", type=Path, default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "freeze-benchmark":
            if args.output.exists():
                raise BenchmarkError(
                    "reference calibration output already exists; "
                    "published versions are immutable, use a new version id and output path"
                )
            payload = freeze_benchmark_from_config(
                args.data_dir,
                args.config,
                catalog_path=args.catalog,
            )
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
                newline="\n",
            )
            print(f"wrote {args.output}")
            return 0
    except BenchmarkError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
