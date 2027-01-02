import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_benchmark import calibrated_version, reference_fixture, reference_players

from darkboard.store import Store

CATALOG = Path(__file__).parent / "fixtures" / "benchmarks.json"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "darkboard.benchmark_ci", *args],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        check=False,
    )


def write_config(
    path: Path,
    ref_a_id: str,
    ref_b_id: str,
    rating_version_id: object,
    **overrides: object,
) -> dict[str, object]:
    config: dict[str, object] = {
        "id": "chess-open-v1",
        "game_kind": "chess",
        "reference_players": reference_players(),
        "local_player_ids": {"ref-a": ref_a_id, "ref-b": ref_b_id},
        "rating_version_id": rating_version_id,
    }
    config.update(overrides)
    path.write_text(json.dumps(config), encoding="utf-8")
    return config


def calibrated_store(tmp_path: Path) -> tuple[Path, str, str, str]:
    data_dir = tmp_path / "var"
    store = Store(data_dir)
    try:
        ref_a, ref_b = reference_fixture(store)
        rating_version_id = calibrated_version(store, ref_a, ref_b)
    finally:
        store.close()
    return data_dir, ref_a.id, ref_b.id, rating_version_id


def test_cli_freezes_benchmark_from_local_calibration_store(tmp_path) -> None:
    data_dir, ref_a_id, ref_b_id, rating_version_id = calibrated_store(tmp_path)
    config = tmp_path / "refs.json"
    base_config = write_config(config, ref_a_id, ref_b_id, rating_version_id)
    output = tmp_path / "version.json"
    result = run_cli(
        "freeze-benchmark",
        "--data-dir",
        str(data_dir),
        "--config",
        str(config),
        "--output",
        str(output),
    )
    assert result.returncode == 0, result.stderr
    version = json.loads(output.read_text(encoding="utf-8"))
    assert version["id"] == "chess-open-v1"
    assert version["archived"] is False
    assert version["protocol_version"] == "darkboard-blind-chess-v2"
    assert sum(version["frozen_reference_ratings"].values()) / 2 == pytest.approx(1500.0)

    # Published output/version id is immutable: rerunning over it fails.
    result = run_cli(
        "freeze-benchmark",
        "--data-dir",
        str(data_dir),
        "--config",
        str(config),
        "--output",
        str(output),
    )
    assert result.returncode == 1
    assert "immutable" in result.stderr or "exists" in result.stderr

    # Endpoint/key fields are rejected at config top level without echoing values.
    secret = "sk-config-secret"
    leaky = dict(base_config)
    leaky["base_url"] = secret
    config.write_text(json.dumps(leaky), encoding="utf-8")
    result = run_cli(
        "freeze-benchmark",
        "--data-dir",
        str(data_dir),
        "--config",
        str(config),
        "--output",
        str(tmp_path / "new-version.json"),
    )
    assert result.returncode == 1
    assert "base_url" in result.stderr
    assert secret not in result.stderr
    assert secret not in result.stdout


def test_cli_freeze_requires_the_calibration_rating_version(tmp_path) -> None:
    data_dir, ref_a_id, ref_b_id, rating_version_id = calibrated_store(tmp_path)
    config = tmp_path / "refs.json"
    output = tmp_path / "version.json"
    command = (
        "freeze-benchmark",
        "--data-dir",
        str(data_dir),
        "--config",
        str(config),
        "--output",
        str(output),
    )

    write_config(config, ref_a_id, ref_b_id, None)
    result = run_cli(*command)
    assert result.returncode == 1
    assert "rating_version_id" in result.stderr
    assert "Traceback" not in result.stderr

    write_config(config, ref_a_id, ref_b_id, "no-such-version")
    result = run_cli(*command)
    assert result.returncode == 1
    assert "calibration rating version does not exist" in result.stderr
    assert not output.exists()


def test_cli_freeze_checks_the_version_id_against_the_selected_catalog(tmp_path) -> None:
    data_dir, ref_a_id, ref_b_id, rating_version_id = calibrated_store(tmp_path)
    config = tmp_path / "refs.json"
    write_config(config, ref_a_id, ref_b_id, rating_version_id)
    output = tmp_path / "version.json"

    conflict = run_cli(
        "freeze-benchmark",
        "--data-dir",
        str(data_dir),
        "--config",
        str(config),
        "--output",
        str(output),
        "--catalog",
        str(CATALOG),
    )
    assert conflict.returncode == 1
    assert "already exists" in conflict.stderr
    assert not output.exists()

    accepted = run_cli(
        "freeze-benchmark",
        "--data-dir",
        str(data_dir),
        "--config",
        str(config),
        "--output",
        str(output),
    )
    assert accepted.returncode == 0, accepted.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["id"] == "chess-open-v1"


def test_cli_freeze_rejects_a_missing_data_directory(tmp_path) -> None:
    missing = tmp_path / "missing"
    config = tmp_path / "refs.json"
    write_config(config, "local-a", "local-b", "version-id")

    result = run_cli(
        "freeze-benchmark",
        "--data-dir",
        str(missing),
        "--config",
        str(config),
        "--output",
        str(tmp_path / "version.json"),
    )

    assert result.returncode == 1
    assert "data directory does not exist" in result.stderr
    assert not missing.exists()


def test_cli_rejects_malformed_game_kind_cleanly(tmp_path) -> None:
    data_dir, ref_a_id, ref_b_id, rating_version_id = calibrated_store(tmp_path)
    config = tmp_path / "refs.json"
    write_config(config, ref_a_id, ref_b_id, rating_version_id, game_kind="weiqi")

    result = run_cli(
        "freeze-benchmark",
        "--data-dir",
        str(data_dir),
        "--config",
        str(config),
        "--output",
        str(tmp_path / "version.json"),
    )

    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "Game Kind" in result.stderr


def test_cli_freeze_rejects_a_config_that_is_not_utf8(tmp_path) -> None:
    data_dir, _, _, _ = calibrated_store(tmp_path)
    config = tmp_path / "refs.json"
    config.write_bytes(b"\xff\xfe{}")

    result = run_cli(
        "freeze-benchmark",
        "--data-dir",
        str(data_dir),
        "--config",
        str(config),
        "--output",
        str(tmp_path / "version.json"),
    )

    assert result.returncode == 1
    assert "unable to read reference calibration config" in result.stderr
    assert "Traceback" not in result.stderr


def test_console_entry_passes_the_catalog_environment_variable(
    tmp_path, monkeypatch, capsys
) -> None:
    import darkboard.__main__ as entry

    real_create_app = entry.create_app
    captured: dict[str, object] = {}

    def fake_create_app(*, data_dir: object, benchmark_catalog: object = None) -> object:
        captured["data_dir"] = data_dir
        captured["benchmark_catalog"] = benchmark_catalog
        return object()

    monkeypatch.setattr(entry, "create_app", fake_create_app)
    monkeypatch.setattr(entry.uvicorn, "run", lambda *args, **kwargs: None)
    monkeypatch.setenv("DARKBOARD_NO_BROWSER", "1")
    monkeypatch.delenv("DARKBOARD_BENCHMARK_CATALOG", raising=False)
    entry.main()
    assert captured["benchmark_catalog"] is None

    monkeypatch.setenv("DARKBOARD_BENCHMARK_CATALOG", str(CATALOG))
    entry.main()
    assert captured["benchmark_catalog"] == CATALOG

    monkeypatch.setattr(entry, "create_app", real_create_app)
    monkeypatch.setenv("DARKBOARD_BENCHMARK_CATALOG", str(tmp_path / "missing.json"))
    with pytest.raises(SystemExit) as exit_info:
        entry.main()
    assert exit_info.value.code == 1
    captured_err = capsys.readouterr().err
    assert "DARKBOARD_BENCHMARK_CATALOG" in captured_err
    assert str(tmp_path / "missing.json") in captured_err
    assert "Traceback" not in captured_err


def test_removed_result_subcommands_are_rejected(tmp_path) -> None:
    for command in ("build-site", "publish-result"):
        result = run_cli(command, "--repo-root", str(tmp_path))

        assert result.returncode != 0
        assert "invalid choice" in result.stderr
        assert "Traceback" not in result.stderr
