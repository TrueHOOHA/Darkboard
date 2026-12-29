import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_benchmark import (
    CHESS_BLACK_MATE,
    CHESS_WHITE_MATE,
    go_result,
    record_pair,
    reference_fixture,
    reference_players,
    valid_result,
    write_result,
)

from darkboard.benchmark import BenchmarkCatalog, BenchmarkService
from darkboard.benchmark_ci import main
from darkboard.domain import GameKind
from darkboard.storage.records import MatchOrigin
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


def test_cli_builds_static_site_from_repository_results(tmp_path) -> None:
    repo = tmp_path / "repo"
    write_result(repo, "results/chess-open-v1/model-one.json", valid_result())
    output = tmp_path / "site"

    result = run_cli(
        "build-site",
        "--repo-root",
        str(repo),
        "--output",
        str(output),
        "--catalog",
        str(CATALOG),
    )

    assert result.returncode == 0, result.stderr
    assert (output / "index.html").is_file()
    data = json.loads((output / "leaderboard.json").read_text(encoding="utf-8"))
    chess_versions = next(kind for kind in data["game_kinds"] if kind["kind"] == "chess")[
        "versions"
    ]
    row = chess_versions[0]["candidates"][0]
    assert row["candidate_id"] == "chess-open-v1/model-one"
    assert row["model_slug"] == "model-one"
    assert "owner" not in row
    assert "github_username" not in row
    html = (output / "index.html").read_text(encoding="utf-8")
    assert "Model One" in html
    assert "GitHub" not in html


def test_cli_builds_site_when_results_directory_is_missing(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "site"

    result = run_cli(
        "build-site",
        "--repo-root",
        str(repo),
        "--output",
        str(output),
        "--catalog",
        str(CATALOG),
    )

    assert result.returncode == 0, result.stderr
    assert (output / "index.html").is_file()
    data = json.loads((output / "leaderboard.json").read_text(encoding="utf-8"))
    assert data["game_kinds"]
    for kind in data["game_kinds"]:
        for version in kind["versions"]:
            assert version["candidates"] == []
    html = (output / "index.html").read_text(encoding="utf-8")
    assert "该版本暂无 Benchmark Result。" in html


def test_cli_builds_go_leaderboard_from_result(tmp_path) -> None:
    repo = tmp_path / "repo"
    write_result(repo, "results/go-open-v1/go-one.json", go_result())

    output = tmp_path / "site"
    result = run_cli(
        "build-site",
        "--repo-root",
        str(repo),
        "--output",
        str(output),
        "--catalog",
        str(CATALOG),
    )
    assert result.returncode == 0, result.stderr
    data = json.loads((output / "leaderboard.json").read_text(encoding="utf-8"))
    go = next(kind for kind in data["game_kinds"] if kind["kind"] == "go")
    version = next(item for item in go["versions"] if item["id"] == "go-open-v1")
    assert version["protocol_version"] == "darkboard-blind-go-v1"
    assert len(version["reference_anchors"]) == 2
    assert version["candidates"][0]["candidate_id"] == "go-open-v1/go-one"
    assert version["candidates"][0]["effective_games"] == 4
    assert "owner" not in version["candidates"][0]
    html = (output / "index.html").read_text(encoding="utf-8")
    assert "Go One" in html
    assert "go-open-v1" in html
    assert "围棋" in html

    tampered = go_result()
    tampered["games"][0]["outcome"] = "white_win"
    write_result(repo, "results/go-open-v1/go-one.json", tampered)
    result = run_cli(
        "build-site",
        "--repo-root",
        str(repo),
        "--output",
        str(output),
        "--catalog",
        str(CATALOG),
    )
    assert result.returncode == 1
    assert "outcome" in result.stderr or "reason" in result.stderr


def test_cli_validate_subcommand_no_longer_exists(tmp_path) -> None:
    result = run_cli("validate", "--repo-root", str(tmp_path))

    assert result.returncode != 0
    assert "invalid choice" in result.stderr
    assert "Traceback" not in result.stderr


def test_github_workflows_call_the_shared_benchmark_entry_point() -> None:
    workflows = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    pages_workflow = (workflows / "benchmark-pages.yml").read_text(encoding="utf-8")
    assert "python -m darkboard.benchmark_ci build-site" in pages_workflow
    assert "results/**" in pages_workflow
    assert not (workflows / "community-pr.yml").exists()


def test_cli_publish_result_writes_result_and_build_site_lists_it(
    tmp_path, monkeypatch, capsys
) -> None:
    data_dir = tmp_path / "var"
    store = Store(data_dir)
    try:
        ref_a, ref_b = reference_fixture(store)
        candidate = store.players.create(
            name="Candidate",
            provider="mock",
            model="private-candidate-model",
            base_url="http://secret-local-endpoint:9999/v1",
            temperature=0.0,
            max_tokens=2048,
            script="secret-script-response",
        )
        catalog = BenchmarkCatalog.from_file(CATALOG)
        service = BenchmarkService(catalog)
        bindings = {"ref-a": ref_a.id, "ref-b": ref_b.id}
        local_version = service.ensure_local_reference_version(
            store,
            public_rating_version_id="chess-open-v1",
            reference_player_ids=bindings,
        )
        origin = MatchOrigin.candidate(local_version.id, "batch-chess", game_kind=GameKind.CHESS)
        record_pair(
            store,
            pair_id="pair-a",
            candidate_id=candidate.id,
            reference_id=ref_a.id,
            candidate_white_moves=CHESS_WHITE_MATE,
            candidate_white_outcome="white_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_BLACK_MATE,
            candidate_black_outcome="black_win",
            candidate_black_reason="checkmate",
            origin=origin,
        )
        record_pair(
            store,
            pair_id="pair-b",
            candidate_id=candidate.id,
            reference_id=ref_b.id,
            candidate_white_moves=CHESS_BLACK_MATE,
            candidate_white_outcome="black_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_WHITE_MATE,
            candidate_black_outcome="white_win",
            candidate_black_reason="checkmate",
            origin=origin,
        )
    finally:
        store.close()

    monkeypatch.setattr(
        BenchmarkCatalog,
        "load_default",
        classmethod(lambda cls: BenchmarkCatalog.from_file(CATALOG)),
    )
    repo = tmp_path / "repo"
    reference_args = [
        "--reference",
        f"ref-a={ref_a.id}",
        "--reference",
        f"ref-b={ref_b.id}",
    ]
    command = [
        "publish-result",
        "--repo-root",
        str(repo),
        "--data-dir",
        str(data_dir),
        "--version",
        "chess-open-v1",
        "--candidate",
        candidate.id,
        "--display-name",
        "Alice Model",
        "--model-label",
        "Model One",
        *reference_args,
    ]
    assert main(command) == 0
    output = capsys.readouterr().out
    target = repo / "results" / "chess-open-v1" / "model-one.json"
    assert f"wrote {target}" in output
    assert target.is_file()
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 2
    assert payload["display_name"] == "Alice Model"
    assert payload["model_label"] == "Model One"
    assert payload["game_kind"] == "chess"
    assert payload["public_rating_version"] == "chess-open-v1"
    assert "github_username" not in payload
    assert len(payload["games"]) == 4

    # Overwriting an existing result file is allowed.
    assert main(command) == 0
    capsys.readouterr()

    site = tmp_path / "site"
    result = run_cli(
        "build-site",
        "--repo-root",
        str(repo),
        "--output",
        str(site),
        "--catalog",
        str(CATALOG),
    )
    assert result.returncode == 0, result.stderr
    data = json.loads((site / "leaderboard.json").read_text(encoding="utf-8"))
    chess = next(kind for kind in data["game_kinds"] if kind["kind"] == "chess")
    version = next(item for item in chess["versions"] if item["id"] == "chess-open-v1")
    row = version["candidates"][0]
    assert row["candidate_id"] == "chess-open-v1/model-one"
    assert row["model_slug"] == "model-one"
    assert row["display_name"] == "Alice Model"
    assert row["model_label"] == "Model One"
    assert "owner" not in row
    assert "github_username" not in row
    html = (site / "index.html").read_text(encoding="utf-8")
    assert "Alice Model" in html
    assert "Model One" in html
    assert "GitHub" not in html


def test_cli_publish_result_rejects_invalid_reference_spec(tmp_path) -> None:
    result = run_cli(
        "publish-result",
        "--data-dir",
        str(tmp_path / "var"),
        "--version",
        "chess-open-v1",
        "--candidate",
        "candidate",
        "--display-name",
        "Alice Model",
        "--model-label",
        "Model One",
        "--reference",
        "ref-a",
    )

    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "reference" in result.stderr


def test_cli_freezes_benchmark_from_local_calibration_store(tmp_path) -> None:
    data_dir = tmp_path / "var"
    store = Store(data_dir)
    try:
        ref_a, ref_b = reference_fixture(store)
        record_pair(
            store,
            pair_id="cal-p1",
            candidate_id=ref_a.id,
            reference_id=ref_b.id,
            candidate_white_moves=CHESS_WHITE_MATE,
            candidate_white_outcome="white_win",
            candidate_white_reason="checkmate",
            candidate_black_moves=CHESS_BLACK_MATE,
            candidate_black_outcome="black_win",
            candidate_black_reason="checkmate",
        )
    finally:
        store.close()
    config = tmp_path / "refs.json"
    base_config = {
        "id": "chess-open-v1",
        "game_kind": "chess",
        "reference_players": reference_players(),
        "local_player_ids": {"ref-a": ref_a.id, "ref-b": ref_b.id},
    }
    config.write_text(json.dumps(base_config), encoding="utf-8")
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


def test_cli_rejects_malformed_game_kind_cleanly(tmp_path) -> None:
    repo = tmp_path / "repo"
    payload = valid_result()
    payload["game_kind"] = "weiqi"
    write_result(repo, "results/chess-open-v1/model-one.json", payload)

    result = run_cli(
        "build-site",
        "--repo-root",
        str(repo),
        "--output",
        str(tmp_path / "site"),
        "--catalog",
        str(CATALOG),
    )

    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "Game Kind" in result.stderr
