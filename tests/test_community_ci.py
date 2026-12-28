import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_community import go_submission, valid_submission, write_submission

CATALOG = Path(__file__).parent / "fixtures" / "benchmarks.json"


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "darkboard.community_ci", *args],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        check=False,
    )


def test_cli_validates_changed_submission_for_pr_author(tmp_path) -> None:
    repo = tmp_path / "repo"
    write_submission(repo, "submissions/Alice/model-one.json", valid_submission())
    changed = tmp_path / "changed.txt"
    changed.write_text("submissions/Alice/model-one.json\n", encoding="utf-8")

    result = run_cli(
        "validate",
        "--repo-root",
        str(repo),
        "--author",
        "Alice",
        "--changed-files",
        str(changed),
        "--catalog",
        str(CATALOG),
    )

    assert result.returncode == 0, result.stderr
    assert "validated Alice/model-one" in result.stdout
    assert "effective_games=4" in result.stdout


def test_cli_reports_validation_failure_without_echoing_secret_values(tmp_path) -> None:
    repo = tmp_path / "repo"
    payload = valid_submission()
    secret = "sk-never-print-this-secret"
    payload["api_key"] = secret
    write_submission(repo, "submissions/Alice/model-one.json", payload)
    changed = tmp_path / "changed.txt"
    changed.write_text("submissions/Alice/model-one.json\n", encoding="utf-8")

    result = run_cli(
        "validate",
        "--repo-root",
        str(repo),
        "--author",
        "Alice",
        "--changed-files",
        str(changed),
        "--catalog",
        str(CATALOG),
    )

    assert result.returncode == 1
    assert "api_key" in result.stderr
    assert secret not in result.stderr
    assert secret not in result.stdout


def test_cli_rejects_pr_changing_another_authors_submission(tmp_path) -> None:
    repo = tmp_path / "repo"
    write_submission(repo, "submissions/Alice/model-one.json", valid_submission())
    changed = tmp_path / "changed.txt"
    changed.write_text("submissions/Alice/model-one.json\n", encoding="utf-8")

    result = run_cli(
        "validate",
        "--repo-root",
        str(repo),
        "--author",
        "Bob",
        "--changed-files",
        str(changed),
        "--catalog",
        str(CATALOG),
    )

    assert result.returncode == 1
    assert "author" in result.stderr or "own" in result.stderr


def test_cli_builds_static_site_from_repository_submissions(tmp_path) -> None:
    repo = tmp_path / "repo"
    write_submission(repo, "submissions/Alice/model-one.json", valid_submission())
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
    assert chess_versions[0]["candidates"][0]["owner"] == "Alice"


def test_cli_validates_go_submission_and_builds_go_leaderboard(tmp_path) -> None:
    repo = tmp_path / "repo"
    write_submission(repo, "submissions/Alice/go-one.json", go_submission())
    changed = tmp_path / "changed.txt"
    changed.write_text("submissions/Alice/go-one.json\n", encoding="utf-8")

    result = run_cli(
        "validate",
        "--repo-root",
        str(repo),
        "--author",
        "Alice",
        "--changed-files",
        str(changed),
        "--catalog",
        str(CATALOG),
    )
    assert result.returncode == 0, result.stderr
    assert "validated Alice/go-one" in result.stdout
    assert "effective_games=4" in result.stdout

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
    assert version["candidates"][0]["owner"] == "Alice"
    assert version["candidates"][0]["effective_games"] == 4
    html = (output / "index.html").read_text(encoding="utf-8")
    assert "Go One" in html
    assert "go-open-v1" in html
    assert "围棋" in html

    tampered = go_submission()
    tampered["games"][0]["outcome"] = "white_win"
    write_submission(repo, "submissions/Alice/go-one.json", tampered)
    result = run_cli(
        "validate",
        "--repo-root",
        str(repo),
        "--author",
        "Alice",
        "--changed-files",
        str(changed),
        "--catalog",
        str(CATALOG),
    )
    assert result.returncode == 1
    assert "outcome" in result.stderr or "reason" in result.stderr


def test_repository_example_submission_validates_and_shows_on_generated_site(tmp_path) -> None:
    repo = Path(__file__).resolve().parents[1]
    relative = "submissions/TrueHOOHA/deepseek-v4-pro.json"
    raw = (repo / relative).read_text(encoding="utf-8")
    payload = json.loads(raw)

    assert payload["game_kind"] == "chess"
    assert payload["public_rating_version"] == "chess-sxzq3-v1"
    for field in ("base_url", "api_key", "provider", "temperature", "max_tokens", "script"):
        assert field not in raw

    changed = tmp_path / "changed.txt"
    changed.write_text(relative + "\n", encoding="utf-8")
    result = run_cli(
        "validate",
        "--repo-root",
        str(repo),
        "--author",
        "TrueHOOHA",
        "--changed-files",
        str(changed),
    )
    assert result.returncode == 0, result.stderr
    assert "validated TrueHOOHA/deepseek-v4-pro" in result.stdout
    assert f"effective_games={len(payload['games'])}" in result.stdout

    output = tmp_path / "site"
    result = run_cli("build-site", "--repo-root", str(repo), "--output", str(output))
    assert result.returncode == 0, result.stderr
    data = json.loads((output / "leaderboard.json").read_text(encoding="utf-8"))
    chess = next(kind for kind in data["game_kinds"] if kind["kind"] == "chess")
    version = next(item for item in chess["versions"] if item["id"] == "chess-sxzq3-v1")
    row = next(
        item
        for item in version["candidates"]
        if item["candidate_id"] == "TrueHOOHA/deepseek-v4-pro"
    )
    assert row["owner"] == "TrueHOOHA"
    assert row["model_label"] == "DeepSeek V4 Pro"
    assert row["effective_games"] == len(payload["games"])
    assert row["rating"] is not None
    assert row["ci_low"] is not None and row["ci_high"] is not None

    html = (output / "index.html").read_text(encoding="utf-8")
    assert "DeepSeek V4 Pro" in html
    assert "TrueHOOHA" in html
    for field in ("base_url", "api_key", "provider", "temperature", "max_tokens", "script"):
        assert field not in html


def test_repository_go_example_submission_validates_and_shows_on_generated_site(
    tmp_path,
) -> None:
    repo = Path(__file__).resolve().parents[1]
    relative = "submissions/TrueHOOHA/deepseek-v4-pro-go.json"
    raw = (repo / relative).read_text(encoding="utf-8")
    payload = json.loads(raw)

    assert payload["game_kind"] == "go"
    assert payload["public_rating_version"] == "go-sxzq3-v1"
    assert payload["display_name"] == "DeepSeek V4 Pro"
    assert payload["model_label"] == "DeepSeek V4 Pro (Go)"
    assert {game["reference_id"] for game in payload["games"]} == {
        "deepseek-v4.1-flash",
        "glm-5.3",
    }
    assert {game["candidate_side"] for game in payload["games"]} == {"white", "black"}
    assert len(payload["games"]) == 4
    forbidden = (
        "base_url",
        "api_key",
        "provider",
        "temperature",
        "max_tokens",
        "script",
        "dialogue",
        "transcript",
        "127.0.0.1",
        "localhost",
    )
    for field in forbidden:
        assert field not in raw

    changed = tmp_path / "changed.txt"
    changed.write_text(relative + "\n", encoding="utf-8")
    result = run_cli(
        "validate",
        "--repo-root",
        str(repo),
        "--author",
        "TrueHOOHA",
        "--changed-files",
        str(changed),
    )
    assert result.returncode == 0, result.stderr
    assert "validated TrueHOOHA/deepseek-v4-pro-go" in result.stdout
    assert f"effective_games={len(payload['games'])}" in result.stdout

    output = tmp_path / "site"
    result = run_cli("build-site", "--repo-root", str(repo), "--output", str(output))
    assert result.returncode == 0, result.stderr
    data = json.loads((output / "leaderboard.json").read_text(encoding="utf-8"))
    go = next(kind for kind in data["game_kinds"] if kind["kind"] == "go")
    version = next(item for item in go["versions"] if item["id"] == "go-sxzq3-v1")
    row = next(
        item
        for item in version["candidates"]
        if item["candidate_id"] == "TrueHOOHA/deepseek-v4-pro-go"
    )
    assert row["owner"] == "TrueHOOHA"
    assert row["model_label"] == "DeepSeek V4 Pro (Go)"
    assert row["effective_games"] == len(payload["games"])
    assert row["rating"] is not None
    assert row["ci_low"] is not None and row["ci_high"] is not None

    html = (output / "index.html").read_text(encoding="utf-8")
    assert "DeepSeek V4 Pro (Go)" in html
    assert "TrueHOOHA" in html
    assert "go-sxzq3-v1" in html
    assert "围棋" in html
    for field in forbidden:
        assert field not in html
    board_text = (output / "leaderboard.json").read_text(encoding="utf-8")
    for field in ("base_url", "api_key", "provider", "script", "dialogue", "transcript"):
        assert field not in board_text


def test_github_workflows_call_the_shared_community_entry_point() -> None:
    workflows = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    pr_workflow = (workflows / "community-pr.yml").read_text(encoding="utf-8")
    pages_workflow = (workflows / "community-pages.yml").read_text(encoding="utf-8")
    assert "python -m darkboard.community_ci validate" in pr_workflow
    assert "python -m darkboard.community_ci build-site" in pages_workflow


def test_cli_freezes_benchmark_from_local_calibration_store(tmp_path) -> None:
    from test_community import (
        CHESS_BLACK_MATE,
        CHESS_WHITE_MATE,
        record_pair,
        reference_fixture,
        reference_players,
    )

    from darkboard.store import Store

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
    payload = valid_submission()
    payload["game_kind"] = "weiqi"
    write_submission(repo, "submissions/Alice/model-one.json", payload)
    changed = tmp_path / "changed.txt"
    changed.write_text("submissions/Alice/model-one.json\n", encoding="utf-8")

    result = run_cli(
        "validate",
        "--repo-root",
        str(repo),
        "--author",
        "Alice",
        "--changed-files",
        str(changed),
        "--catalog",
        str(CATALOG),
    )

    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert "Game Kind" in result.stderr
