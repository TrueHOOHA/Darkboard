from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from darkboard.benchmark import (
    BenchmarkCatalog,
    BenchmarkError,
    BenchmarkService,
    GeneratedSite,
)
from darkboard.store import Store


def _load_catalog(catalog_path: Path | None) -> BenchmarkCatalog:
    if catalog_path is None:
        return BenchmarkCatalog.load_default()
    return BenchmarkCatalog.from_file(catalog_path)


def build_site(
    repo_root: Path,
    output_dir: Path,
    *,
    catalog_path: Path | None = None,
) -> GeneratedSite:
    service = BenchmarkService(_load_catalog(catalog_path))
    return service.generate_site(repo_root, output_dir)


def _parse_reference_bindings(values: Sequence[str]) -> dict[str, str]:
    bindings: dict[str, str] = {}
    for raw in values:
        if raw.count("=") != 1:
            raise BenchmarkError("invalid --reference value; expected REFERENCE_ID=LOCAL_PLAYER_ID")
        reference_id, local_id = raw.split("=", 1)
        if (
            not reference_id
            or not local_id
            or reference_id != reference_id.strip()
            or (local_id != local_id.strip())
        ):
            raise BenchmarkError("invalid --reference value; expected REFERENCE_ID=LOCAL_PLAYER_ID")
        if reference_id in bindings:
            raise BenchmarkError(f"duplicate --reference for {reference_id}")
        bindings[reference_id] = local_id
    return bindings


def publish_result(
    repo_root: Path,
    *,
    data_dir: Path,
    version_id: str,
    candidate_id: str,
    display_name: str,
    model_label: str,
    reference_player_ids: Mapping[str, str],
) -> Path:
    store = Store(data_dir)
    try:
        service = BenchmarkService(_load_catalog(None))
        exported = service.export_result(
            store,
            public_rating_version_id=version_id,
            candidate_player_id=candidate_id,
            reference_player_ids=reference_player_ids,
            display_name=display_name,
            model_label=model_label,
        )
    finally:
        store.close()
    target = repo_root / exported.relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(exported.payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return target


def freeze_benchmark_from_config(
    data_dir: Path,
    config_path: Path,
) -> dict[str, Any]:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise BenchmarkError("unable to read reference calibration config") from None
    if not isinstance(config, dict):
        raise BenchmarkError("reference calibration config must be an object")
    allowed_keys = {"id", "game_kind", "reference_players", "local_player_ids"}
    for key in config:
        if key not in allowed_keys:
            raise BenchmarkError(
                f"reference calibration config contains forbidden or unknown field: {key}"
            )
    version_id = config.get("id")
    game_kind = config.get("game_kind")
    reference_players = config.get("reference_players")
    local_player_ids = config.get("local_player_ids")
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
    if any(version.id == version_id for version in BenchmarkCatalog.load_default().versions):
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
        )
    finally:
        store.close()
    return version.to_dict()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="darkboard.benchmark_ci",
        description="Benchmark result validation, site, and reference freeze tooling.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    site = subparsers.add_parser("build-site")
    site.add_argument("--repo-root", type=Path, default=Path("."))
    site.add_argument("--output", type=Path, required=True)
    site.add_argument("--catalog", type=Path, default=None)

    publish = subparsers.add_parser("publish-result")
    publish.add_argument("--repo-root", type=Path, default=Path("."))
    publish.add_argument("--data-dir", type=Path, required=True)
    publish.add_argument("--version", required=True)
    publish.add_argument("--candidate", required=True)
    publish.add_argument("--display-name", required=True)
    publish.add_argument("--model-label", required=True)
    publish.add_argument(
        "--reference",
        action="append",
        required=True,
        metavar="REFERENCE_ID=LOCAL_PLAYER_ID",
    )

    freeze = subparsers.add_parser("freeze-benchmark")
    freeze.add_argument("--data-dir", type=Path, required=True)
    freeze.add_argument("--config", type=Path, required=True)
    freeze.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "build-site":
            generated = build_site(
                args.repo_root,
                args.output,
                catalog_path=args.catalog,
            )
            print(f"wrote {generated.index_path}")
            print(f"wrote {generated.json_path}")
            return 0
        if args.command == "publish-result":
            target = publish_result(
                args.repo_root,
                data_dir=args.data_dir,
                version_id=args.version,
                candidate_id=args.candidate,
                display_name=args.display_name,
                model_label=args.model_label,
                reference_player_ids=_parse_reference_bindings(args.reference),
            )
            print(f"wrote {target}")
            return 0
        if args.command == "freeze-benchmark":
            if args.output.exists():
                raise BenchmarkError(
                    "reference calibration output already exists; "
                    "published versions are immutable, use a new version id and output path"
                )
            payload = freeze_benchmark_from_config(args.data_dir, args.config)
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
