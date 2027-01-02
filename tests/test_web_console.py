import contextlib
import json
import re
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import app_server, free_port, wait_for_server
from playwright.sync_api import Page, expect


def configure_mock(
    page: Page, live_server: str, name: str, script: str, *, model: str | None = None
) -> None:
    page.goto(live_server)
    page.get_by_role("button", name="配置 AI").first.click()
    dialog = page.get_by_role("dialog", name="配置 AI Player")
    dialog.get_by_label("名称").fill(name)
    if model is not None:
        dialog.get_by_label("模型").fill(model)
    dialog.get_by_label("模拟着法（每行一个）").fill(script)
    with page.expect_navigation(wait_until="load"):
        dialog.get_by_role("button", name="保存配置").click()
    expect(dialog).not_to_be_visible()


def configure_openai(
    page: Page,
    live_server: str,
    name: str,
    *,
    api_key: str,
    base_url: str = "http://127.0.0.1:1/v1",
) -> None:
    page.goto(live_server)
    page.get_by_role("button", name="配置 AI").first.click()
    dialog = page.get_by_role("dialog", name="配置 AI Player")
    dialog.get_by_label("名称").fill(name)
    dialog.get_by_label("接入方式").select_option("openai_compatible")
    dialog.get_by_label("模型").fill("gpt-test")
    dialog.get_by_label("接口地址").fill(base_url)
    dialog.get_by_label("API 密钥").fill(api_key)
    with page.expect_navigation(wait_until="load"):
        dialog.get_by_role("button", name="保存配置").click()
    expect(dialog).not_to_be_visible()


def start_calibration(
    page: Page,
    live_server: str,
    version_name: str,
    player_names: list[str],
    *,
    game_kind: str = "chess",
) -> None:
    page.goto(live_server)
    page.get_by_role("button", name="校准参考池").click()
    dialog = page.get_by_role("dialog", name="校准 Reference Pool")
    if game_kind != "chess":
        dialog.get_by_label("棋种").select_option(game_kind)
    dialog.get_by_label("版本名称").fill(version_name)
    for player_name in player_names:
        dialog.get_by_label(player_name, exact=True).check()
    with page.expect_navigation(wait_until="load"):
        dialog.get_by_role("button", name="开始校准").click()


def start_paired_match(
    page: Page,
    live_server: str,
    white_name: str,
    black_name: str,
    *,
    game_kind: str = "chess",
    expect_error: bool = False,
) -> None:
    page.goto(f"{live_server}/matches")
    page.get_by_role("button", name="新建对局").click()
    dialog = page.get_by_role("dialog", name="启动 Paired Match")
    if game_kind == "go":
        dialog.get_by_label("棋种").select_option(game_kind)
        first_label, second_label = "黑方 AI", "白方 AI"
    elif game_kind != "chess":
        dialog.get_by_label("棋种").select_option(game_kind)
        first_label, second_label = "红方 AI", "黑方 AI"
    else:
        first_label, second_label = "白方 AI", "黑方 AI"
    dialog.get_by_label(first_label).select_option(label=white_name)
    dialog.get_by_label(second_label).select_option(label=black_name)
    dialog.get_by_role("button", name="启动 Paired Match").click()
    if not expect_error:
        expect(dialog).not_to_be_visible()


@contextlib.contextmanager
def crashed_server(data_dir: Path) -> Iterator[str]:
    data_dir.mkdir(parents=True, exist_ok=True)
    port = free_port()
    code = (
        "import uvicorn\n"
        "from darkboard.web import create_app\n"
        f"uvicorn.run(create_app(data_dir={str(data_dir)!r}), "
        f"host='127.0.0.1', port={port}, log_level='warning')\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", code],
        cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        wait_for_server(url)
        yield url
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)


def download_transcript_lines(page: Page) -> list[dict[str, object]]:
    with page.expect_download() as download_info:
        page.get_by_role("link", name="下载 JSONL").click()
    text = Path(download_info.value.path()).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def calibrate_two_anchors(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "Anchor A", "resign")
    configure_mock(page, live_server, "Anchor B", "e2e4")
    page.goto(live_server)
    page.get_by_role("button", name="校准参考池").click()
    dialog = page.get_by_role("dialog", name="校准 Reference Pool")
    dialog.get_by_label("版本名称").fill("v1")
    dialog.get_by_label("Anchor A", exact=True).check()
    dialog.get_by_label("Anchor B", exact=True).check()
    with page.expect_navigation(wait_until="load"):
        dialog.get_by_role("button", name="开始校准").click()
    expect(page.locator("#rating-table tbody tr")).to_have_count(2, timeout=15000)


@pytest.mark.browser
def test_console_opens_with_leaderboard_and_match_navigation(page: Page, live_server: str) -> None:
    page.goto(live_server)

    expect(page).to_have_title("Darkboard · 暗弈")
    expect(page.get_by_role("heading", name="AI 盲棋综合评分")).to_be_visible()
    expect(page.get_by_role("link", name="排行榜")).to_be_visible()
    expect(page.get_by_role("link", name="对局")).to_be_visible()


@pytest.mark.browser
def test_user_can_configure_a_mock_ai_from_html(page: Page, live_server: str) -> None:
    page.goto(live_server)
    page.get_by_role("button", name="配置 AI").first.click()
    dialog = page.get_by_role("dialog", name="配置 AI Player")
    expect(dialog).to_be_visible()

    dialog.get_by_label("名称").fill("Mock White")
    dialog.get_by_label("模型").fill("scripted-v1")
    dialog.get_by_label("模拟着法（每行一个）").fill("f2f3\ng2g4")
    dialog.get_by_role("button", name="保存配置").click()

    expect(dialog).not_to_be_visible()
    expect(page.get_by_role("heading", name="已配置 AI")).to_be_visible()
    expect(page.locator(".player-card").get_by_text("Mock White", exact=True)).to_be_visible()
    expect(page.locator(".player-card").get_by_text("scripted-v1", exact=True)).to_be_visible()


@pytest.mark.browser
def test_user_can_start_a_paired_match_from_html(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "Fool White", "resign")
    configure_mock(page, live_server, "Fool Black", "e2e4")

    page.goto(f"{live_server}/matches")
    page.get_by_role("button", name="新建对局").click()
    dialog = page.get_by_role("dialog", name="启动 Paired Match")
    dialog.get_by_label("白方 AI").select_option(label="Fool White")
    dialog.get_by_label("黑方 AI").select_option(label="Fool Black")
    dialog.get_by_role("button", name="启动 Paired Match").click()

    expect(dialog).not_to_be_visible()
    rows = page.locator("tbody tr")
    expect(rows).to_have_count(2, timeout=10000)
    expect(page.get_by_text("已完成", exact=True)).to_have_count(2, timeout=10000)
    expect(page.get_by_text("黑方胜", exact=True)).to_have_count(1)
    expect(page.get_by_text("白方胜", exact=True)).to_have_count(1)


@pytest.mark.browser
def test_human_can_inspect_blind_dialogues_and_replay_board(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "Replay White", "f2f3\ng2g4")
    configure_mock(page, live_server, "Replay Black", "e7e5\nd8h4")
    page.goto(f"{live_server}/matches")
    page.get_by_role("button", name="新建对局").click()
    dialog = page.get_by_role("dialog", name="启动 Paired Match")
    dialog.get_by_label("白方 AI").select_option(label="Replay White")
    dialog.get_by_label("黑方 AI").select_option(label="Replay Black")
    with page.expect_navigation(wait_until="load"):
        dialog.get_by_role("button", name="启动 Paired Match").click()
    expect(page.get_by_text("已完成", exact=True)).to_have_count(2, timeout=10000)

    completed_row = page.locator("tbody tr").filter(has_text="4").first
    completed_row.get_by_role("link", name="观战 / 回放").click()

    expect(page.get_by_role("heading", name="盲棋对局")).to_be_visible()
    expect(page.locator(".board-square")).to_have_count(64)
    expect(page.locator("[data-move]")).to_have_count(4)
    expect(page.locator('[data-square="h4"]')).to_have_text("♛")
    expect(page.locator("#turn-indicator")).to_have_text("对局已结束")

    page.get_by_role("button", name="黑方实际文字").click()
    expect(page.locator("#dialogue-view")).to_contain_text("Opponent move: f2f3.")
    expect(page.locator("#dialogue-view")).not_to_contain_text("FEN:")

    page.get_by_role("button", name="上一步").click()
    expect(page.locator('[data-square="h4"]')).to_have_text("")
    expect(page.locator("#turn-indicator")).to_have_text("黑方行动")
    page.get_by_role("button", name="上一步").click()
    expect(page.locator("#turn-indicator")).to_have_text("白方行动")
    page.get_by_role("button", name="下一步").click()
    expect(page.locator("#turn-indicator")).to_have_text("黑方行动")
    page.get_by_role("button", name="下一步").click()
    expect(page.locator('[data-square="h4"]')).to_have_text("♛")
    expect(page.locator("#turn-indicator")).to_have_text("对局已结束")
    expect(page.get_by_role("link", name="下载 JSONL")).to_be_visible()
    expect(page.get_by_role("combobox", name="回放速度")).to_be_visible()


@pytest.mark.browser
def test_duplicate_scope_is_per_rating_version_and_free_namespace(
    page: Page, live_server: str
) -> None:
    configure_mock(page, live_server, "Twin A", "resign")
    configure_mock(page, live_server, "Twin B", "e2e4")

    start_calibration(page, live_server, "v1", ["Twin A", "Twin B"])
    expect(page.locator("#rating-table tbody tr")).to_have_count(2, timeout=15000)

    start_calibration(page, live_server, "v2", ["Twin A", "Twin B"])
    expect(page.locator("#rating-table tbody tr")).to_have_count(2, timeout=15000)
    effective_metric = page.locator('[data-summary-kind="chess"] [data-summary-effective]')
    expect(effective_metric).to_have_text("2")

    page.goto(f"{live_server}/matches")
    expect(page.locator("tbody tr")).to_have_count(4, timeout=10000)
    expect(page.get_by_text("已完成", exact=True)).to_have_count(4, timeout=10000)
    expect(page.get_by_text("重复", exact=True)).to_have_count(0)

    page.get_by_role("button", name="新建对局").click()
    dialog = page.get_by_role("dialog", name="启动 Paired Match")
    dialog.get_by_label("白方 AI").select_option(label="Twin A")
    dialog.get_by_label("黑方 AI").select_option(label="Twin B")
    dialog.get_by_role("button", name="启动 Paired Match").click()
    expect(dialog).not_to_be_visible()
    expect(page.locator("tbody tr")).to_have_count(6, timeout=10000)
    expect(page.get_by_text("已完成", exact=True)).to_have_count(6, timeout=10000)
    expect(page.get_by_text("重复", exact=True)).to_have_count(0)

    page.goto(live_server)
    expect(page.locator("#rating-table tbody tr")).to_have_count(2, timeout=10000)
    expect(effective_metric).to_have_text("2")


@pytest.mark.browser
def test_running_match_updates_over_sse(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "Live White", "wait:2\nresign")
    configure_mock(page, live_server, "Live Black", "e2e4")
    page.goto(f"{live_server}/matches")
    page.get_by_role("button", name="新建对局").click()
    dialog = page.get_by_role("dialog", name="启动 Paired Match")
    dialog.get_by_label("白方 AI").select_option(label="Live White")
    dialog.get_by_label("黑方 AI").select_option(label="Live Black")
    with page.expect_navigation(wait_until="load"):
        dialog.get_by_role("button", name="启动 Paired Match").click()

    expect(page.get_by_text("进行中", exact=True)).to_have_count(2)
    page.get_by_role("link", name="观战 / 回放").first.click()
    expect(page.locator("#match-status")).to_have_text("进行中")
    expect(page.locator(".board-square")).to_have_count(64)
    expect(page.locator("#match-status")).to_have_text("已完成", timeout=10000)
    expect(page.locator("#dialogue-view")).to_contain_text("resign", timeout=10000)


@pytest.mark.browser
def test_user_can_calibrate_a_reference_pool_from_html(page: Page, live_server: str) -> None:
    calibrate_two_anchors(page, live_server)

    expect(page.locator("#rating-table tbody tr")).to_have_count(2, timeout=15000)
    row_a = page.locator("#rating-table tbody tr").filter(has_text="Anchor A")
    row_b = page.locator("#rating-table tbody tr").filter(has_text="Anchor B")
    rating_a = float(row_a.locator("[data-rating]").get_attribute("data-rating"))
    rating_b = float(row_b.locator("[data-rating]").get_attribute("data-rating"))
    assert rating_b > rating_a
    assert (rating_a + rating_b) / 2 == pytest.approx(1500.0, abs=0.01)
    expect(row_a.locator("[data-effective-games]")).to_have_text("2")
    expect(row_b.locator("[data-effective-games]")).to_have_text("2")
    expect(page.get_by_text("95% CI", exact=True)).to_have_count(2)
    # One calibration pair is below the minimum for a confidence interval.
    expect(row_a.locator('td[data-cell-kind="chess"]')).to_contain_text("样本不足")
    expect(row_b.locator('td[data-cell-kind="chess"]')).to_contain_text("样本不足")
    expect(page.locator('th[data-kind="chess"]')).to_contain_text("国际象棋")


@pytest.mark.browser
def test_candidate_rating_is_cumulative_and_duplicates_count_once(
    page: Page, live_server: str
) -> None:
    calibrate_two_anchors(page, live_server)
    reference_ratings = page.locator("[data-rating]").evaluate_all(
        "elements => elements.map(element => Number(element.dataset.rating)).sort()"
    )
    configure_mock(page, live_server, "Candidate C", "resign")

    for expected_duplicates in (0, 4):
        page.get_by_role("button", name="评测候选 AI").click()
        dialog = page.get_by_role("dialog", name="评测候选 AI")
        dialog.get_by_label("候选 AI").select_option(label="Candidate C")
        dialog.get_by_label("每名参考 AI 的 Paired Match 组数").fill("1")
        with page.expect_navigation(wait_until="load"):
            dialog.get_by_role("button", name="开始评测").click()
        candidate_row = page.locator("#rating-table tbody tr").filter(has_text="Candidate C")
        expect(candidate_row).to_have_count(1, timeout=15000)
        expect(candidate_row.locator("[data-effective-games]")).to_have_text("4", timeout=15000)
        expect(candidate_row.locator("[data-duplicate-games]")).to_have_text(
            str(expected_duplicates), timeout=15000
        )

    updated_references = (
        page.locator("#rating-table tbody tr")
        .filter(has_text="Anchor ")
        .locator("[data-rating]")
        .evaluate_all("elements => elements.map(element => Number(element.dataset.rating)).sort()")
    )
    assert len(updated_references) == 2
    assert updated_references == pytest.approx(reference_ratings, abs=0.000001)


@pytest.mark.browser
def test_console_transcript_download_carries_metadata_and_terminal_result(
    page: Page, live_server: str
) -> None:
    configure_mock(page, live_server, "Meta White", "f2f3\ng2g4")
    configure_mock(page, live_server, "Meta Black", "e7e5\nd8h4")
    start_paired_match(page, live_server, "Meta White", "Meta Black")
    expect(page.get_by_text("已完成", exact=True)).to_have_count(2, timeout=10000)

    rows = page.locator("tbody tr")
    matching_row = None
    for index in range(rows.count()):
        candidate = rows.nth(index)
        if candidate.locator("a.match-player").first.inner_text().strip() == "Meta White":
            matching_row = candidate
            break
    assert matching_row is not None
    match_id = matching_row.get_attribute("data-match-id")
    assert match_id
    page.goto(f"{live_server}/matches/{match_id}")
    expect(page.locator("#match-status")).to_have_text("已完成")

    lines = download_transcript_lines(page)
    metadata = lines[0]
    assert metadata["kind"] == "metadata"
    assert metadata["protocol_version"] == "darkboard-blind-chess-v2"
    assert metadata["match_id"] == match_id
    assert metadata["pair_id"]
    assert metadata["rating_version_id"] is None
    assert metadata["purpose"] == "free"
    assert metadata["batch_id"] is None
    assert metadata["game_kind"] == "chess"

    expected_scripts = {
        "Meta White": "f2f3\ng2g4",
        "Meta Black": "e7e5\nd8h4",
    }
    assert metadata["white"]["name"] == "Meta White"
    assert metadata["black"]["name"] == "Meta Black"
    for side, displayed_name in (("white", "Meta White"), ("black", "Meta Black")):
        snapshot = metadata[side]
        assert snapshot["name"] == displayed_name
        assert snapshot["provider"] == "mock"
        assert snapshot["model"] == "scripted-v1"
        assert snapshot["base_url"] == "https://api.openai.com/v1"
        assert snapshot["temperature"] == 0.0
        assert snapshot["max_tokens"] == 2048
        assert snapshot["script"] == expected_scripts[displayed_name]
        assert isinstance(snapshot["id"], str) and snapshot["id"]
    assert "api_key" not in json.dumps(metadata).lower()

    assert sum(line.get("kind") == "status" for line in lines) == 1
    assert sum(line.get("kind") == "result" for line in lines) == 1
    assert lines[-1]["kind"] == "result"
    assert lines[-1]["status"] == "completed"
    assert lines[-1]["reason"] == "checkmate"
    assert lines[-1]["plies"] == 4
    assert lines[-1]["duplicate_of"] is None

    response = page.request.get(f"{live_server}/api/matches/{match_id}")
    assert response.ok
    body = response.json()
    assert body["metadata"] == metadata
    assert body["match"]["game_kind"] == "chess"
    move_events = [event for event in body["events"] if event["kind"] == "move"]
    assert len(move_events) == 4
    assert [event["side_to_move"] for event in move_events] == [
        "black",
        "white",
        "black",
        "white",
    ]
    assert all((event["board_rows"], event["board_columns"]) == (8, 8) for event in move_events)
    assert "api_key" not in json.dumps(body).lower()

    stream = page.request.get(f"{live_server}/api/matches/{match_id}/stream", timeout=5000)
    assert stream.ok
    stream_events = [
        json.loads(line[6:]) for line in stream.text().splitlines() if line.startswith("data: ")
    ]
    assert any(event["kind"] == "status" for event in stream_events)


@pytest.mark.browser
def test_running_match_without_ai_response_has_downloadable_metadata(
    page: Page, live_server: str
) -> None:
    configure_mock(page, live_server, "Waiting White", "wait:5\nresign")
    configure_mock(page, live_server, "Waiting Black", "wait:5\nresign")
    start_paired_match(page, live_server, "Waiting White", "Waiting Black")
    expect(page.get_by_text("进行中", exact=True)).to_have_count(2, timeout=5000)
    row = page.locator("tbody tr").first
    match_id = row.get_attribute("data-match-id")
    assert match_id
    page.goto(f"{live_server}/matches/{match_id}")
    expect(page.locator("#match-status")).to_have_text("进行中")
    lines = download_transcript_lines(page)
    assert lines[0]["kind"] == "metadata"
    assert lines[0]["match_id"] == match_id
    assert lines[0]["purpose"] == "free"
    assert all(line.get("kind") != "result" for line in lines[1:])
    assert all(line.get("kind") != "move" for line in lines[1:])


@pytest.mark.browser
def test_running_match_list_shows_ply_progress_and_active_side(
    page: Page, live_server: str
) -> None:
    configure_mock(page, live_server, "Slow White", "f2f3\nwait:4\nresign")
    configure_mock(page, live_server, "Quick Black", "e7e5\nd8h4")
    start_paired_match(page, live_server, "Slow White", "Quick Black")

    running_row = page.locator("tbody tr").filter(has_text="进行中")
    expect(running_row).to_have_count(1, timeout=5000)
    expect(running_row.locator("td").nth(5)).to_have_text("2", timeout=5000)
    match_id = running_row.get_attribute("data-match-id")
    assert match_id
    page.goto(f"{live_server}/matches/{match_id}")
    expect(page.locator("#match-status")).to_have_text("进行中")
    expect(page.locator("#turn-indicator")).to_have_text("白方行动")
    expect(page.locator("#match-status")).to_have_text("已完成", timeout=10000)
    expect(page.locator("#turn-indicator")).to_have_text("对局已结束")


@pytest.mark.browser
def test_openai_player_api_key_can_be_recovered_from_html_after_restart(
    page: Page, tmp_path: Path
) -> None:
    data_dir = tmp_path / "var"
    first_secret = "sk-first-secret-123"
    second_secret = "sk-recovered-secret-456"
    updated_secret = "sk-updated-secret-789"
    with app_server(data_dir) as url1:
        configure_openai(page, url1, "Recoverable AI", api_key=first_secret)
        expect(page.locator(".player-card").filter(has_text="Recoverable AI")).to_be_visible()
        expect(page.get_by_role("button", name="更新密钥")).to_be_visible()
        assert first_secret not in page.content()

    with app_server(data_dir) as url2:
        page.goto(url2)
        card = page.locator(".player-card").filter(has_text="Recoverable AI")
        expect(card).to_be_visible()
        expect(card.get_by_text("密钥未配置", exact=True)).to_be_visible()
        expect(card.get_by_role("button", name="补交密钥")).to_be_visible()
        player_id = card.get_attribute("data-player-id")
        assert player_id
        assert first_secret not in page.content()

        configure_mock(page, url2, "Recovery Partner", "resign")
        start_paired_match(page, url2, "Recoverable AI", "Recovery Partner", expect_error=True)
        dialog = page.get_by_role("dialog", name="启动 Paired Match")
        expect(dialog.locator(".form-error")).to_contain_text("密钥")
        page.goto(url2)
        card = page.locator(".player-card").filter(has_text="Recoverable AI")
        card.get_by_role("button", name="补交密钥").click()
        key_dialog = page.locator("#api-key-dialog")
        expect(key_dialog).to_be_visible()
        key_dialog.get_by_label("API 密钥").fill(second_secret)
        with page.expect_navigation(wait_until="load"):
            key_dialog.get_by_role("button", name="保存密钥").click()
        expect(key_dialog).not_to_be_visible()
        card = page.locator(".player-card").filter(has_text="Recoverable AI")
        expect(card).to_have_attribute("data-player-id", player_id)
        expect(card.get_by_text("密钥已配置", exact=True)).to_be_visible()
        expect(card.get_by_role("button", name="更新密钥")).to_be_visible()
        assert first_secret not in page.content()
        assert second_secret not in page.content()

        card.get_by_role("button", name="更新密钥").click()
        key_dialog = page.locator("#api-key-dialog")
        expect(key_dialog).to_be_visible()
        key_dialog.get_by_label("API 密钥").fill(updated_secret)
        with page.expect_navigation(wait_until="load"):
            key_dialog.get_by_role("button", name="保存密钥").click()
        expect(key_dialog).not_to_be_visible()
        card = page.locator(".player-card").filter(has_text="Recoverable AI")
        expect(card).to_have_attribute("data-player-id", player_id)
        expect(card.get_by_role("button", name="更新密钥")).to_be_visible()
        assert first_secret not in page.content()
        assert second_secret not in page.content()
        assert updated_secret not in page.content()

        persisted = b"".join(path.read_bytes() for path in data_dir.rglob("*") if path.is_file())
        for secret in (first_secret, second_secret, updated_secret):
            assert secret.encode() not in persisted

        start_paired_match(page, url2, "Recoverable AI", "Recovery Partner")
        expect(page.locator("tbody tr")).to_have_count(2, timeout=10000)
        row = page.locator("tbody tr").first
        match_id = row.get_attribute("data-match-id")
        assert match_id
        body = page.request.get(f"{url2}/api/matches/{match_id}").json()
        serialized = json.dumps(body)
        for secret in (first_secret, second_secret, updated_secret):
            assert secret not in serialized


@pytest.mark.browser
def test_missing_api_key_blocks_free_calibration_and_candidate_starts(
    page: Page, tmp_path: Path
) -> None:
    data_dir = tmp_path / "var"
    with app_server(data_dir) as url1:
        configure_mock(page, url1, "Key Ref A", "resign")
        configure_mock(page, url1, "Key Ref B", "e2e4")
        configure_openai(page, url1, "Key Missing AI", api_key="sk-temporary-key")
        start_calibration(page, url1, "v-ready", ["Key Ref A", "Key Ref B"])
        expect(page.locator("#rating-table tbody tr")).to_have_count(3, timeout=15000)

    with app_server(data_dir) as url2:
        page.goto(url2)
        openai_id = (
            page.locator(".player-card")
            .filter(has_text="Key Missing AI")
            .get_attribute("data-player-id")
        )
        ref_id = (
            page.locator(".player-card")
            .filter(has_text="Key Ref A")
            .get_attribute("data-player-id")
        )
        version_id = page.locator('.version-selector[data-param="chess_version"]').input_value()
        assert openai_id and ref_id and version_id

        free_response = page.request.post(
            f"{url2}/api/matches",
            data=json.dumps({"white_id": openai_id, "black_id": ref_id}),
            headers={"Content-Type": "application/json"},
        )
        calibration_response = page.request.post(
            f"{url2}/api/rating-versions",
            data=json.dumps({"name": "v-blocked", "player_ids": [openai_id, ref_id]}),
            headers={"Content-Type": "application/json"},
        )
        candidate_response = page.request.post(
            f"{url2}/api/evaluations",
            data=json.dumps(
                {
                    "rating_version_id": version_id,
                    "candidate_id": openai_id,
                    "pairs_per_reference": 1,
                }
            ),
            headers={"Content-Type": "application/json"},
        )
        for response in (free_response, calibration_response, candidate_response):
            assert response.status in (409, 422)
            detail = response.json().get("detail")
            assert isinstance(detail, str)
            assert "密钥" in detail


@pytest.mark.browser
def test_ready_version_without_reference_ratings_disables_and_rejects_evaluation(
    page: Page, live_server: str
) -> None:
    configure_openai(page, live_server, "Null Ref A", api_key="sk-null-a")
    configure_openai(page, live_server, "Null Ref B", api_key="sk-null-b")
    configure_mock(page, live_server, "Null Candidate", "resign")
    start_calibration(page, live_server, "v-null", ["Null Ref A", "Null Ref B"])

    expect(page.locator("#rating-table tbody tr")).to_have_count(3, timeout=15000)
    candidate_row = page.locator("#rating-table tbody tr").filter(has_text="Null Candidate")
    expect(candidate_row.locator('[data-cell-kind="chess"]')).to_contain_text("暂无评分")
    evaluate_button = page.get_by_role("button", name="评测候选 AI")
    expect(evaluate_button).to_be_disabled()
    assert page.locator("#rating-data").get_attribute("data-rating-running") is None

    version_id = page.locator('.version-selector[data-param="chess_version"]').input_value()
    candidate_id = (
        page.locator(".player-card")
        .filter(has_text="Null Candidate")
        .get_attribute("data-player-id")
    )
    assert version_id and candidate_id
    response = page.request.post(
        f"{live_server}/api/evaluations",
        data=json.dumps(
            {
                "rating_version_id": version_id,
                "candidate_id": candidate_id,
                "pairs_per_reference": 1,
            }
        ),
        headers={"Content-Type": "application/json"},
    )
    assert response.status in (409, 422)
    detail = response.json().get("detail")
    assert isinstance(detail, str) and detail
    assert "参考" in detail or "评分" in detail


@pytest.mark.browser
def test_restart_invalidates_running_calibration_and_preserves_valid_evidence(
    page: Page, tmp_path: Path
) -> None:
    data_dir = tmp_path / "var"
    with crashed_server(data_dir) as url1:
        configure_mock(page, url1, "Restart A", "resign")
        configure_mock(page, url1, "Restart B", "e2e4")
        configure_mock(page, url1, "Restart C", "wait:30\nresign")
        start_calibration(page, url1, "v-restart", ["Restart A", "Restart B", "Restart C"])
        page.goto(f"{url1}/matches")
        expect(page.get_by_text("进行中", exact=True)).to_have_count(3, timeout=10000)
        expect(page.get_by_text("已完成", exact=True)).to_have_count(3, timeout=10000)

    with app_server(data_dir) as url2:
        page.goto(url2)
        expect(page.locator("#rating-table tbody tr")).to_have_count(3, timeout=10000)
        assert page.locator("#rating-data").get_attribute("data-rating-running") is None
        effective_metric = page.locator('[data-summary-kind="chess"] [data-summary-effective]')
        expect(effective_metric).to_have_text("3")
        rows = page.locator("#rating-table tbody tr")
        row_a = rows.filter(has_text="Restart A")
        row_b = rows.filter(has_text="Restart B")
        row_c = rows.filter(has_text="Restart C")
        expect(row_a.locator("[data-rating]")).to_be_visible()
        expect(row_b.locator("[data-rating]")).to_be_visible()
        expect(row_c.locator("[data-rating]")).to_be_visible()
        expect(row_a.locator("[data-effective-games]")).to_have_text("3")
        expect(row_b.locator("[data-effective-games]")).to_have_text("2")
        expect(row_c.locator("[data-effective-games]")).to_have_text("1")

        page.goto(f"{url2}/matches")
        expect(page.get_by_text("进行中", exact=True)).to_have_count(0)
        expect(page.get_by_text("无效", exact=True)).to_have_count(3)
        expect(page.get_by_text("已完成", exact=True)).to_have_count(3)
        invalid_row = page.locator("tbody tr").filter(has_text="无效").first
        invalid_id = invalid_row.get_attribute("data-match-id")
        assert invalid_id

        stream = page.request.get(f"{url2}/api/matches/{invalid_id}/stream", timeout=5000)
        assert stream.ok
        stream_events = [
            json.loads(line[6:]) for line in stream.text().splitlines() if line.startswith("data: ")
        ]
        assert any(
            event["kind"] == "status" and event["content"] == "invalid:infrastructure"
            for event in stream_events
        )

        page.goto(f"{url2}/matches/{invalid_id}")
        expect(page.locator("#match-status")).to_have_text("无效")
        lines = download_transcript_lines(page)
        assert lines[0]["kind"] == "metadata"
        assert lines[0]["protocol_version"] == "darkboard-blind-chess-v2"
        assert lines[0]["rating_version_id"] is not None
        assert lines[0]["purpose"] == "calibration"
        assert sum(line.get("kind") == "status" for line in lines) == 1
        assert sum(line.get("kind") == "result" for line in lines) == 1
        assert any(
            line.get("kind") == "status" and line.get("content") == "invalid:infrastructure"
            for line in lines
        )
        assert lines[-1]["kind"] == "result"
        assert lines[-1]["status"] == "invalid"
        assert lines[-1]["outcome"] is None
        assert lines[-1]["reason"] == "infrastructure"
        assert lines[-1]["duplicate_of"] is None


@pytest.mark.browser
def test_restart_finalizes_running_candidate_batch_and_preserves_evidence(
    page: Page, tmp_path: Path
) -> None:
    data_dir = tmp_path / "var"
    with crashed_server(data_dir) as url1:
        configure_mock(page, url1, "Cand Ref A", "resign")
        configure_mock(page, url1, "Cand Ref B", "e2e4")
        start_calibration(page, url1, "v-cand-restart", ["Cand Ref A", "Cand Ref B"])
        expect(page.locator("#rating-table tbody tr")).to_have_count(2, timeout=15000)
        configure_mock(page, url1, "Restart Cand", "wait:30\nresign")
        page.get_by_role("button", name="评测候选 AI").click()
        dialog = page.get_by_role("dialog", name="评测候选 AI")
        dialog.get_by_label("候选 AI").select_option(label="Restart Cand")
        dialog.get_by_label("每名参考 AI 的 Paired Match 组数").fill("1")
        with page.expect_navigation(wait_until="load"):
            dialog.get_by_role("button", name="开始评测").click()
        expect(dialog).not_to_be_visible()
        page.goto(f"{url1}/matches")
        expect(page.get_by_text("进行中", exact=True)).to_have_count(3, timeout=10000)
        expect(page.get_by_text("已完成", exact=True)).to_have_count(3, timeout=10000)

    with app_server(data_dir) as url2:
        page.goto(url2)
        expect(page.locator("#rating-table tbody tr")).to_have_count(3, timeout=10000)
        assert page.locator("#rating-data").get_attribute("data-rating-running") is None
        candidate_row = page.locator("#rating-table tbody tr").filter(has_text="Restart Cand")
        expect(candidate_row).to_have_count(1)
        expect(candidate_row.locator("[data-rating]")).to_be_visible()
        expect(candidate_row.locator("[data-effective-games]")).to_have_text("1")
        expect(candidate_row.locator("[data-duplicate-games]")).to_have_text("0")
        page.goto(f"{url2}/matches")
        expect(page.get_by_text("进行中", exact=True)).to_have_count(0)
        expect(page.get_by_text("无效", exact=True)).to_have_count(3)


@pytest.mark.browser
def test_legacy_sqlite_without_game_kind_columns_migrates_rows_to_chess(
    page: Page, tmp_path: Path
) -> None:
    data_dir = tmp_path / "var"
    data_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(data_dir / "darkboard.db")
    try:
        connection.executescript(
            """
            CREATE TABLE players (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                base_url TEXT NOT NULL,
                temperature REAL,
                max_tokens INTEGER NOT NULL,
                script TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE rating_versions (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                finalized_at TEXT
            );
            CREATE TABLE matches (
                id TEXT PRIMARY KEY,
                pair_id TEXT NOT NULL,
                white_id TEXT NOT NULL,
                black_id TEXT NOT NULL,
                status TEXT NOT NULL,
                outcome TEXT,
                reason TEXT,
                plies INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                finished_at TEXT,
                fingerprint TEXT,
                duplicate_of TEXT,
                rating_version_id TEXT,
                purpose TEXT NOT NULL DEFAULT 'free',
                batch_id TEXT
            );
            """
        )
        for player_id, name in (("legacy-white", "Legacy White"), ("legacy-black", "Legacy Black")):
            connection.execute(
                """
                INSERT INTO players (
                    id, name, provider, model, base_url, temperature,
                    max_tokens, script, created_at
                ) VALUES (?, ?, 'mock', 'scripted-v1', 'https://api.openai.com/v1',
                          0.0, 256, 'resign', '2026-01-01T00:00:00+00:00')
                """,
                (player_id, name),
            )
        connection.execute(
            """
            INSERT INTO rating_versions (id, name, status, created_at, finalized_at)
            VALUES ('legacy-version', 'legacy', 'ready',
                    '2026-01-01T00:00:00+00:00', '2026-01-01T00:01:00+00:00')
            """
        )
        connection.execute(
            """
            INSERT INTO matches (
                id, pair_id, white_id, black_id, status, outcome, reason, plies,
                created_at, finished_at, fingerprint, duplicate_of,
                rating_version_id, purpose, batch_id
            ) VALUES (
                'legacy-match', 'legacy-pair', 'legacy-white', 'legacy-black',
                'completed', 'white_win', 'resignation', 0,
                '2026-01-01T00:00:00+00:00', '2026-01-01T00:01:00+00:00',
                'legacy-fp', NULL, 'legacy-version', 'calibration', NULL
            )
            """
        )
        connection.commit()
    finally:
        connection.close()

    with app_server(data_dir) as url:
        response = page.request.get(f"{url}/api/matches/legacy-match")
        assert response.ok
        body = response.json()
        assert body["match"]["game_kind"] == "chess"
        assert body["metadata"]["game_kind"] == "chess"
        assert body["metadata"]["purpose"] == "calibration"
        page.goto(url)
        expect(page.get_by_role("heading", name="AI 盲棋综合评分")).to_be_visible()


@pytest.mark.browser
def test_graceful_shutdown_cancels_running_match_with_single_terminal_record(
    page: Page, tmp_path: Path
) -> None:
    data_dir = tmp_path / "var"
    with app_server(data_dir) as url1:
        configure_mock(page, url1, "Cancel A", "wait:30\nresign")
        configure_mock(page, url1, "Cancel B", "wait:30\nresign")
        start_paired_match(page, url1, "Cancel A", "Cancel B")
        expect(page.get_by_text("进行中", exact=True)).to_have_count(2, timeout=5000)
        match_id = page.locator("tbody tr").first.get_attribute("data-match-id")
        assert match_id

    with app_server(data_dir) as url2:
        page.goto(f"{url2}/matches/{match_id}")
        expect(page.locator("#match-status")).to_have_text("无效")
        lines = download_transcript_lines(page)
        assert lines[0]["kind"] == "metadata"
        assert sum(line.get("kind") == "status" for line in lines) == 1
        assert sum(line.get("kind") == "result" for line in lines) == 1
        assert lines[-1]["kind"] == "result"
        assert lines[-1]["status"] == "invalid"
        assert lines[-1]["reason"] == "infrastructure"
        page.goto(f"{url2}/matches")
        expect(page.get_by_text("进行中", exact=True)).to_have_count(0)
        expect(page.get_by_text("无效", exact=True)).to_have_count(2)


@pytest.mark.browser
def test_xiangqi_match_board_replay_dialogues_and_transcript(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "XQ Red", "h2e2")
    configure_mock(page, live_server, "XQ Black", "resign")
    start_paired_match(page, live_server, "XQ Red", "XQ Black", game_kind="xiangqi")

    expect(page.locator("tbody tr")).to_have_count(2, timeout=10000)
    expect(page.get_by_text("已完成", exact=True)).to_have_count(2, timeout=10000)
    expect(page.locator("tbody tr").filter(has_text="中国象棋")).to_have_count(2)
    expect(page.get_by_text("红方胜", exact=True)).to_have_count(1)
    expect(page.get_by_text("黑方胜", exact=True)).to_have_count(1)

    winning_row = page.locator("tbody tr").filter(has_text="红方胜")
    assert winning_row.locator("a.match-player").first.inner_text().strip() == "XQ Red"
    expect(winning_row).to_contain_text("红方")
    expect(winning_row).to_contain_text("黑方")
    match_id = winning_row.get_attribute("data-match-id")
    assert match_id

    page.goto(f"{live_server}/matches/{match_id}")
    expect(page.get_by_role("heading", name="盲棋对局")).to_be_visible()
    expect(page.locator("#match-detail")).to_have_attribute("data-game-kind", "xiangqi")
    expect(page.locator(".board-square")).to_have_count(90)
    grid_columns = page.locator("#chessboard").evaluate(
        "element => getComputedStyle(element).gridTemplateColumns.split(' ').length"
    )
    assert grid_columns == 9
    board_metrics = page.locator("#chessboard").evaluate(
        "element => ({ aspect: getComputedStyle(element).aspectRatio, "
        "width: element.getBoundingClientRect().width })"
    )
    assert board_metrics["aspect"].replace(" ", "") == "9/10"
    assert board_metrics["width"] <= 561
    expect(page.locator('[data-square="e2"]')).to_have_text("炮")
    expect(page.locator('[data-square="h2"]')).to_have_text("")
    expect(page.locator('[data-square="e9"]')).to_have_text("将")
    expect(page.locator('[data-square="e0"]')).to_have_text("帅")
    expect(page.locator('[data-ruler="bottom"]')).to_contain_text("红方")
    expect(page.locator('[data-ruler="top"]')).to_contain_text("黑方")
    expect(page.locator("#turn-indicator")).to_have_text("对局已结束")
    expect(page.locator('[data-dialogue="white"]')).to_have_text("红方实际文字")
    expect(page.locator('[data-dialogue="black"]')).to_have_text("黑方实际文字")
    expect(page.locator("[data-move]")).to_have_count(1)
    expect(page.locator("[data-move]")).to_contain_text("h2e2")

    page.get_by_role("button", name="红方实际文字").click()
    expect(page.locator("#dialogue-view")).to_contain_text("You are Red. Red moves first.")
    page.get_by_role("button", name="黑方实际文字").click()
    expect(page.locator("#dialogue-view")).to_contain_text("You are Black. Opponent move: h2e2.")
    expect(page.locator("#dialogue-view")).not_to_contain_text("rnbakabnr/")

    page.get_by_role("button", name="翻转棋盘").click()
    expect(page.locator('[data-ruler="top"]')).to_contain_text("红方")
    expect(page.locator('[data-ruler="bottom"]')).to_contain_text("黑方")
    expect(page.locator('[data-square="e2"]')).to_have_text("炮")
    page.get_by_role("button", name="上一步").click()
    expect(page.locator('[data-square="h2"]')).to_have_text("炮")
    expect(page.locator('[data-square="e2"]')).to_have_text("")
    expect(page.locator("#turn-indicator")).to_have_text("红方行动")
    page.get_by_role("button", name="下一步").click()
    expect(page.locator('[data-square="e2"]')).to_have_text("炮")
    page.locator("#replay-position").evaluate(
        "element => { element.value = '0'; "
        "element.dispatchEvent(new Event('input', { bubbles: true })); }"
    )
    expect(page.locator('[data-square="h2"]')).to_have_text("炮")
    page.locator("#replay-position").evaluate(
        "element => { element.value = '1'; "
        "element.dispatchEvent(new Event('input', { bubbles: true })); }"
    )
    expect(page.locator('[data-square="e2"]')).to_have_text("炮")
    expect(page.get_by_role("combobox", name="回放速度")).to_be_visible()
    page.get_by_role("button", name="播放").click()
    expect(page.locator("#play-replay")).to_have_text("暂停")
    expect(page.locator("#play-replay")).to_have_text("播放", timeout=3000)

    lines = download_transcript_lines(page)
    metadata = lines[0]
    assert metadata["kind"] == "metadata"
    assert metadata["game_kind"] == "xiangqi"
    assert metadata["protocol_version"] == "darkboard-blind-xiangqi-v2"
    assert metadata["purpose"] == "free"
    assert metadata["white"]["name"] == "XQ Red"
    assert metadata["black"]["name"] == "XQ Black"
    assert "api_key" not in json.dumps(metadata).lower()
    moves = [line for line in lines if line.get("kind") == "move"]
    assert len(moves) == 1
    assert moves[0]["move_uci"] == "h2e2"
    assert moves[0]["san"] is None
    assert moves[0]["fen"].split(" ")[1] == "b"
    assert len(moves[0]["fen"].split(" ")[0].split("/")) == 10
    assert lines[-1]["kind"] == "result"
    assert lines[-1]["status"] == "completed"
    assert lines[-1]["outcome"] == "white_win"
    assert lines[-1]["reason"] == "resignation"


@pytest.mark.browser
def test_go_match_board_replay_dialogues_and_transcript(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "Go Black", "d4\npass")
    configure_mock(page, live_server, "Go White", "q16\npass")
    start_paired_match(page, live_server, "Go Black", "Go White", game_kind="go")

    expect(page.locator("tbody tr")).to_have_count(2, timeout=10000)
    expect(page.get_by_text("已完成", exact=True)).to_have_count(2, timeout=10000)
    expect(page.locator("tbody tr").filter(has_text="围棋")).to_have_count(2)
    expect(page.get_by_text("白方胜", exact=True)).to_have_count(2)
    match_id = page.locator("tbody tr").evaluate_all(
        "rows => rows.find(row => "
        "row.querySelector('a.match-player').textContent.trim() === 'Go Black'"
        ").dataset.matchId"
    )
    assert match_id

    page.goto(f"{live_server}/matches/{match_id}")
    expect(page.get_by_role("heading", name="盲棋对局")).to_be_visible()
    expect(page.locator("#match-detail")).to_have_attribute("data-game-kind", "go")
    expect(page.locator(".board-square")).to_have_count(361)
    expect(page.locator(".go-star")).to_have_count(9)
    expect(page.locator(".go-column-label")).to_have_count(38)
    expect(page.locator(".go-row-label")).to_have_count(38)
    top_columns = page.locator('.go-column-label[data-axis="top"]')
    expect(top_columns).to_have_count(19)
    assert "".join(top_columns.all_inner_texts()) == "abcdefghjklmnopqrst"
    left_rows = page.locator('.go-row-label[data-axis="left"]')
    expect(left_rows).to_have_count(19)
    assert left_rows.first.inner_text().strip() == "19"
    assert left_rows.last.inner_text().strip() == "1"
    expect(page.locator('[data-ruler="bottom"]')).to_contain_text("黑方")
    expect(page.locator('[data-ruler="top"]')).to_contain_text("白方")
    expect(page.locator("#match-result")).to_have_text("白方胜")
    expect(page.locator("#turn-indicator")).to_have_text("对局已结束")
    expect(page.locator('[data-dialogue="white"]')).to_have_text("黑方实际文字")
    expect(page.locator('[data-dialogue="black"]')).to_have_text("白方实际文字")
    expect(page.locator(".go-point[data-stone]")).to_have_count(2)
    move_values = page.locator("[data-move]").evaluate_all(
        "elements => elements.map(element => element.dataset.move)"
    )
    assert len(move_values) == 4
    assert set(move_values) == {"d4", "q16", "pass"}
    assert move_values.count("pass") == 2

    page.get_by_role("button", name="黑方实际文字").click()
    expect(page.locator("#dialogue-view")).to_contain_text("You are Black. Black moves first.")
    page.get_by_role("button", name="白方实际文字").click()
    expect(page.locator("#dialogue-view")).to_contain_text("You are White. Opponent move:")
    expect(page.locator("#dialogue-view")).not_to_contain_text("...................")

    page.get_by_role("button", name="翻转棋盘").click()
    expect(page.locator('[data-ruler="top"]')).to_contain_text("黑方")
    expect(page.locator('[data-ruler="bottom"]')).to_contain_text("白方")
    flipped_columns = page.locator('.go-column-label[data-axis="top"]')
    assert "".join(flipped_columns.all_inner_texts()) == "tsrqponmlkjhgfedcba"
    assert page.locator('.go-row-label[data-axis="left"]').first.inner_text().strip() == "1"
    assert page.locator('.go-row-label[data-axis="left"]').last.inner_text().strip() == "19"

    page.locator("#replay-position").evaluate(
        "element => { element.value = '0'; "
        "element.dispatchEvent(new Event('input', { bubbles: true })); }"
    )
    expect(page.locator(".go-point[data-stone]")).to_have_count(0)
    expect(page.locator("#turn-indicator")).to_have_text("黑方行动")
    page.locator("#replay-position").evaluate(
        "element => { element.value = '1'; "
        "element.dispatchEvent(new Event('input', { bubbles: true })); }"
    )
    expect(page.locator(".go-point[data-stone]")).to_have_count(1)
    expect(page.locator("#turn-indicator")).to_have_text("白方行动")
    page.locator("#replay-position").evaluate(
        "element => { element.value = '4'; "
        "element.dispatchEvent(new Event('input', { bubbles: true })); }"
    )
    expect(page.locator(".go-point[data-stone]")).to_have_count(2)
    expect(page.locator("#turn-indicator")).to_have_text("对局已结束")
    expect(page.get_by_role("combobox", name="回放速度")).to_be_visible()
    page.get_by_role("button", name="播放").click()
    expect(page.locator("#play-replay")).to_have_text("暂停")
    expect(page.locator("#play-replay")).to_have_text("播放", timeout=5000)

    lines = download_transcript_lines(page)
    metadata = lines[0]
    assert metadata["kind"] == "metadata"
    assert metadata["game_kind"] == "go"
    assert metadata["protocol_version"] == "darkboard-blind-go-v2"
    assert metadata["purpose"] == "free"
    assert metadata["white"]["name"] == "Go Black"
    assert metadata["black"]["name"] == "Go White"
    assert "api_key" not in json.dumps(metadata).lower()
    moves = [line for line in lines if line.get("kind") == "move"]
    assert len(moves) == 4
    assert sorted(move["move_uci"] for move in moves) == ["d4", "pass", "pass", "q16"]
    assert all(move["san"] is None for move in moves)
    assert all(len(move["fen"].split()) == 4 for move in moves)
    assert all(len(move["fen"].split()[0].split("/")) == 19 for move in moves)
    assert lines[-1]["kind"] == "result"
    assert lines[-1]["status"] == "completed"
    assert lines[-1]["outcome"] == "black_win"
    assert lines[-1]["reason"] == "scoring"


@pytest.mark.browser
def test_go_calibration_evaluation_matrix_and_sort(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "Go Ref A", "resign")
    configure_mock(page, live_server, "Go Ref B", "d4")
    configure_mock(page, live_server, "Go Candidate", "resign")
    page.goto(live_server)
    expect(page.locator(".rating-scope-note")).not_to_contain_text("围棋尚未接入")
    expect(page.locator('th[data-kind="go"]')).to_contain_text("围棋")

    start_calibration(page, live_server, "v1", ["Go Ref A", "Go Ref B"], game_kind="go")

    expect(page.locator('td[data-cell-kind="go"] [data-rating]')).to_have_count(2, timeout=15000)
    expect(page.locator('[data-summary-kind="go"]')).to_contain_text("v1")
    go_selector = page.locator('.version-selector[data-param="go_version"]')
    expect(go_selector).to_have_count(1)
    go_version_id = go_selector.input_value()
    assert f"go_version={go_version_id}" in page.url
    expect(page.locator("#rating-sort option[value='go']")).to_have_count(1)
    expect(page.locator(".metric-strip > div")).to_have_count(3)

    row_b = page.locator("#rating-table tbody tr").filter(has_text="Go Ref B")
    expect(row_b.locator('td[data-cell-kind="go"]')).to_contain_text("参考")
    expect(row_b.locator('td[data-cell-kind="go"] [data-rating]')).to_be_visible()
    expect(page.locator('td[data-cell-kind="go"] [data-rating]')).to_have_count(2)

    page.get_by_role("button", name="评测候选 AI").click()
    dialog = page.get_by_role("dialog", name="评测候选 AI")
    expect(dialog.get_by_label("评分版本")).to_contain_text("围棋 · v1")
    dialog.get_by_label("候选 AI").select_option(label="Go Candidate")
    dialog.get_by_label("每名参考 AI 的 Paired Match 组数").fill("1")
    with page.expect_navigation(wait_until="load"):
        dialog.get_by_role("button", name="开始评测").click()
    expect(dialog).not_to_be_visible()
    candidate_row = page.locator("#rating-table tbody tr").filter(has_text="Go Candidate")
    candidate_cell = candidate_row.locator('td[data-cell-kind="go"]')
    expect(candidate_cell).to_contain_text("候选", timeout=15000)
    expect(candidate_cell.locator("[data-rating]")).to_be_visible(timeout=15000)

    with page.expect_navigation(wait_until="load"):
        page.locator("#rating-sort").select_option("go")
    expect(page).to_have_url(re.compile(r".*sort=go.*"))
    expect(page.locator("#rating-table tbody tr").first).to_contain_text("Go Ref B")


@pytest.mark.browser
def test_xiangqi_calibration_evaluation_matrix_and_go_placeholder(
    page: Page, live_server: str
) -> None:
    configure_mock(page, live_server, "XQ Ref A", "resign")
    configure_mock(page, live_server, "XQ Ref B", "h2e2")
    configure_mock(page, live_server, "XQ Candidate", "resign")
    start_calibration(page, live_server, "v1", ["XQ Ref A", "XQ Ref B"], game_kind="xiangqi")

    expect(page.locator("#rating-table tbody tr")).to_have_count(3, timeout=15000)
    expect(page.locator('[data-summary-kind="xiangqi"]')).to_contain_text("v1")
    expect(page.locator('th[data-kind="go"] select')).to_have_count(0)
    for row_index in range(3):
        row = page.locator("#rating-table tbody tr").nth(row_index)
        expect(row.locator('td[data-cell-kind="go"]')).to_have_text("暂无评分")
        expect(row.locator('td[data-cell-kind="chess"]')).to_contain_text("暂无评分")

    row_a = page.locator("#rating-table tbody tr").filter(has_text="XQ Ref A")
    row_b = page.locator("#rating-table tbody tr").filter(has_text="XQ Ref B")
    cell_a = row_a.locator('td[data-cell-kind="xiangqi"]')
    cell_b = row_b.locator('td[data-cell-kind="xiangqi"]')
    expect(cell_a).to_contain_text("参考")
    expect(cell_b).to_contain_text("参考")
    rating_a = float(cell_a.locator("[data-rating]").get_attribute("data-rating"))
    rating_b = float(cell_b.locator("[data-rating]").get_attribute("data-rating"))
    assert rating_b > rating_a
    assert (rating_a + rating_b) / 2 == pytest.approx(1500.0, abs=0.01)
    expect(cell_a.locator("[data-effective-games]")).to_have_text("2")
    expect(cell_b.locator("[data-effective-games]")).to_have_text("2")
    expect(page.locator('[data-summary-kind="xiangqi"] [data-summary-effective]')).to_have_text("2")
    expect(page.locator('[data-summary-kind="chess"] [data-summary-effective]')).to_have_text("0")

    page.get_by_role("button", name="评测候选 AI").click()
    dialog = page.get_by_role("dialog", name="评测候选 AI")
    expect(dialog.get_by_label("评分版本")).to_contain_text("中国象棋 · v1")
    expect(dialog.get_by_label("评分版本")).not_to_contain_text("国际象棋")
    expect(dialog.get_by_label("候选 AI").locator("option")).to_have_count(1)
    expect(dialog.get_by_label("候选 AI")).to_contain_text("XQ Candidate")
    dialog.get_by_label("候选 AI").select_option(label="XQ Candidate")
    dialog.get_by_label("每名参考 AI 的 Paired Match 组数").fill("1")
    with page.expect_navigation(wait_until="load"):
        dialog.get_by_role("button", name="开始评测").click()
    expect(dialog).not_to_be_visible()

    candidate_row = page.locator("#rating-table tbody tr").filter(has_text="XQ Candidate")
    candidate_cell = candidate_row.locator('td[data-cell-kind="xiangqi"]')
    expect(candidate_cell).to_contain_text("候选", timeout=15000)
    expect(candidate_cell.locator("[data-rating]")).to_be_visible(timeout=15000)
    expect(candidate_row.locator('td[data-cell-kind="chess"]')).to_contain_text("暂无评分")

    version_id = page.locator('.version-selector[data-param="xiangqi_version"]').input_value()
    ref_a_id = row_a.get_attribute("data-player-id")
    assert version_id and ref_a_id
    response = page.request.post(
        f"{live_server}/api/evaluations",
        data=json.dumps(
            {
                "rating_version_id": version_id,
                "candidate_id": ref_a_id,
                "pairs_per_reference": 1,
            }
        ),
        headers={"Content-Type": "application/json"},
    )
    assert response.status == 409
    assert "参考" in response.json()["detail"]


@pytest.mark.browser
def test_two_games_show_independent_scores_side_by_side_and_allow_same_version_names(
    page: Page, live_server: str
) -> None:
    configure_mock(page, live_server, "Chess A", "resign")
    configure_mock(page, live_server, "Chess B", "e2e4")
    configure_mock(page, live_server, "Xiangqi A", "resign")
    configure_mock(page, live_server, "Xiangqi B", "h2e2")
    start_calibration(page, live_server, "v1", ["Chess A", "Chess B"])

    expect(page.locator("#rating-table tbody tr")).to_have_count(4, timeout=15000)
    expect(page.locator('td[data-cell-kind="chess"] [data-rating]')).to_have_count(2, timeout=15000)
    chess_version_id = page.locator('.version-selector[data-param="chess_version"]').input_value()

    start_calibration(page, live_server, "v1", ["Xiangqi A", "Xiangqi B"], game_kind="xiangqi")
    expect(page.locator('td[data-cell-kind="xiangqi"] [data-rating]')).to_have_count(
        2, timeout=15000
    )
    expect(page.locator("#rating-table tbody tr")).to_have_count(4, timeout=15000)
    expect(page.locator('[data-summary-kind="chess"]')).to_contain_text("v1")
    expect(page.locator('[data-summary-kind="xiangqi"]')).to_contain_text("v1")
    expect(page.locator(".metric-strip > div")).to_have_count(3)
    xiangqi_version_id = page.locator(
        '.version-selector[data-param="xiangqi_version"]'
    ).input_value()
    assert chess_version_id != xiangqi_version_id
    assert f"xiangqi_version={xiangqi_version_id}" in page.url

    start_calibration(page, live_server, "v2", ["Xiangqi A", "Xiangqi B"], game_kind="xiangqi")
    expect(page.locator('[data-summary-kind="xiangqi"]')).to_contain_text("v2")
    expect(page.locator('[data-summary-kind="xiangqi"]')).to_contain_text(
        "参考分已冻结", timeout=15000
    )
    expect(page.locator('td[data-cell-kind="xiangqi"] [data-rating]')).to_have_count(
        2, timeout=15000
    )
    xiangqi_v2_id = page.locator('.version-selector[data-param="xiangqi_version"]').input_value()
    assert xiangqi_v2_id != xiangqi_version_id

    page.goto(
        f"{live_server}/?chess_version={chess_version_id}&xiangqi_version={xiangqi_v2_id}&sort=name"
    )
    with page.expect_navigation(wait_until="load"):
        page.locator('.version-selector[data-param="xiangqi_version"]').select_option(
            xiangqi_version_id
        )
    assert f"chess_version={chess_version_id}" in page.url
    assert f"xiangqi_version={xiangqi_version_id}" in page.url
    assert "sort=name" in page.url

    chess_b = page.locator("#rating-table tbody tr").filter(has_text="Chess B")
    xiangqi_b = page.locator("#rating-table tbody tr").filter(has_text="Xiangqi B")
    expect(chess_b.locator('td[data-cell-kind="chess"]')).to_contain_text("参考")
    expect(chess_b.locator('td[data-cell-kind="xiangqi"]')).to_have_text("暂无评分")
    expect(xiangqi_b.locator('td[data-cell-kind="xiangqi"]')).to_contain_text("参考")
    expect(xiangqi_b.locator('td[data-cell-kind="chess"]')).to_have_text("暂无评分")
    for row_index in range(4):
        expect(
            page.locator("#rating-table tbody tr").nth(row_index).locator('td[data-cell-kind="go"]')
        ).to_have_text("暂无评分")

    expect(page.locator("#rating-table tbody tr").first).to_contain_text("Chess A")
    with page.expect_navigation(wait_until="load"):
        page.locator("#rating-sort").select_option("chess")
    expect(page.locator("#rating-table tbody tr").first).to_contain_text("Chess B")
    with page.expect_navigation(wait_until="load"):
        page.locator("#rating-sort").select_option("xiangqi")
    expect(page).to_have_url(re.compile(r".*sort=xiangqi.*"))
    expect(page.locator("#rating-table tbody tr").first).to_contain_text("Xiangqi B")
    with page.expect_navigation(wait_until="load"):
        page.locator("#rating-sort").select_option("name")
    expect(page.locator("#rating-table tbody tr").first).to_contain_text("Chess A")

    page.goto(f"{live_server}/?version={chess_version_id}")
    expect(page.locator('.version-selector[data-param="chess_version"]')).to_have_value(
        chess_version_id
    )
    expect(page.locator('td[data-cell-kind="chess"] [data-rating]')).to_have_count(2)


@pytest.mark.browser
def test_calibrating_xiangqi_version_shows_calibrating_and_auto_refreshes(
    page: Page, live_server: str
) -> None:
    configure_mock(page, live_server, "Slow Ref A", "wait:2\nresign")
    configure_mock(page, live_server, "Slow Ref B", "wait:2\nresign")
    start_calibration(
        page, live_server, "v-slow", ["Slow Ref A", "Slow Ref B"], game_kind="xiangqi"
    )

    expect(page.locator('[data-summary-kind="xiangqi"]')).to_contain_text("校准中")
    assert page.locator("#rating-data").get_attribute("data-rating-running") == ""
    expect(page.locator('td[data-cell-kind="xiangqi"]').filter(has_text="校准中")).to_have_count(2)
    expect(page.locator('td[data-cell-kind="xiangqi"] [data-rating]')).to_have_count(
        2, timeout=15000
    )
    expect(page.locator('[data-summary-kind="xiangqi"]')).to_contain_text("参考分已冻结")


@pytest.mark.browser
def test_evaluation_dialog_filters_candidates_when_switching_versions(
    page: Page, live_server: str
) -> None:
    configure_mock(page, live_server, "Pool A", "resign")
    configure_mock(page, live_server, "Pool B", "resign")
    configure_mock(page, live_server, "Pool C", "resign")
    start_calibration(page, live_server, "pool-ab", ["Pool A", "Pool B"], game_kind="xiangqi")
    expect(page.locator('td[data-cell-kind="xiangqi"] [data-rating]')).to_have_count(
        2, timeout=15000
    )
    start_calibration(page, live_server, "pool-bc", ["Pool B", "Pool C"], game_kind="xiangqi")
    expect(page.locator('[data-summary-kind="xiangqi"]')).to_contain_text("pool-bc")
    expect(page.locator('[data-summary-kind="xiangqi"]')).to_contain_text(
        "参考分已冻结", timeout=15000
    )
    expect(page.locator('td[data-cell-kind="xiangqi"] [data-rating]')).to_have_count(
        2, timeout=15000
    )

    page.get_by_role("button", name="评测候选 AI").click()
    dialog = page.get_by_role("dialog", name="评测候选 AI")
    version_select = dialog.get_by_label("评分版本")
    expect(version_select).to_contain_text("中国象棋 · pool-ab")
    expect(version_select).to_contain_text("中国象棋 · pool-bc")
    version_select.select_option(label="中国象棋 · pool-ab")
    expect(dialog.get_by_label("候选 AI").locator("option")).to_have_count(1)
    expect(dialog.get_by_label("候选 AI")).to_contain_text("Pool C")
    version_select.select_option(label="中国象棋 · pool-bc")
    expect(dialog.get_by_label("候选 AI").locator("option")).to_have_count(1)
    expect(dialog.get_by_label("候选 AI")).to_contain_text("Pool A")


@pytest.mark.browser
def test_leaderboard_renders_rating_without_confidence_interval(page: Page, tmp_path: Path) -> None:
    from darkboard.rating import RatingEstimate
    from darkboard.store import Store

    data_dir = tmp_path / "var"
    store = Store(data_dir)
    try:
        players = []
        for name in ("No CI A", "No CI B"):
            players.append(
                store.players.create(
                    name=name,
                    provider="mock",
                    model="scripted-v1",
                    base_url="https://api.openai.com/v1",
                    temperature=0.0,
                    max_tokens=256,
                    script="resign",
                )
            )
        version = store.ratings.create_version(
            name="v1", player_ids=[player.id for player in players]
        )
        store.ratings.save_reference_ratings(
            version.id,
            {
                players[0].id: RatingEstimate(
                    player_id=players[0].id,
                    rating=1510.0,
                    ci_low=None,
                    ci_high=None,
                    effective_games=2,
                    duplicate_games=0,
                ),
                players[1].id: RatingEstimate(
                    player_id=players[1].id,
                    rating=1490.0,
                    ci_low=None,
                    ci_high=None,
                    effective_games=2,
                    duplicate_games=0,
                ),
            },
        )
    finally:
        store.close()

    with app_server(data_dir) as url:
        response = page.request.get(url)
        assert response.ok
        page.goto(url)
        row = page.locator("#rating-table tbody tr").filter(has_text="No CI A")
        expect(row.locator('td[data-cell-kind="chess"]')).to_contain_text("1510.0")
        expect(row.locator('td[data-cell-kind="chess"]')).to_contain_text("样本不足")


@pytest.mark.browser
def test_match_api_validates_game_kind_and_defaults_to_chess(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "Api White", "resign")
    configure_mock(page, live_server, "Api Black", "e2e4")
    page.goto(live_server)
    player_ids = page.locator(".player-card").evaluate_all(
        "elements => elements.map(element => element.dataset.playerId)"
    )
    white_id, black_id = player_ids[0], player_ids[1]

    bad_kind = page.request.post(
        f"{live_server}/api/matches",
        data=json.dumps({"white_id": white_id, "black_id": black_id, "game_kind": "weiqi"}),
        headers={"Content-Type": "application/json"},
    )
    assert bad_kind.status == 422
    assert "weiqi" in bad_kind.json()["detail"]

    bad_version = page.request.post(
        f"{live_server}/api/rating-versions",
        data=json.dumps(
            {
                "name": "bad",
                "player_ids": [white_id, black_id],
                "game_kind": "weiqi",
            }
        ),
        headers={"Content-Type": "application/json"},
    )
    assert bad_version.status == 422
    page.goto(live_server)
    expect(page.locator(".version-selector")).to_have_count(0)
    page.goto(f"{live_server}/matches")
    expect(page.get_by_text("暂无对局。", exact=True)).to_be_visible()

    default_match = page.request.post(
        f"{live_server}/api/matches",
        data=json.dumps({"white_id": white_id, "black_id": black_id}),
        headers={"Content-Type": "application/json"},
    )
    assert default_match.status == 202
    matches = default_match.json()["matches"]
    assert len(matches) == 2
    assert all(match["game_kind"] == "chess" for match in matches)

    go_match = page.request.post(
        f"{live_server}/api/matches",
        data=json.dumps({"white_id": white_id, "black_id": black_id, "game_kind": "go"}),
        headers={"Content-Type": "application/json"},
    )
    assert go_match.status == 202
    go_matches = go_match.json()["matches"]
    assert len(go_matches) == 2
    assert all(match["game_kind"] == "go" for match in go_matches)

    go_version = page.request.post(
        f"{live_server}/api/rating-versions",
        data=json.dumps(
            {
                "name": "go-api",
                "player_ids": [white_id, black_id],
                "game_kind": "go",
            }
        ),
        headers={"Content-Type": "application/json"},
    )
    assert go_version.status == 202
    assert go_version.json()["version"]["game_kind"] == "go"


@pytest.mark.browser
def test_xiangqi_running_match_streams_board_updates(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "Live XQ Red", "wait:2\nresign")
    configure_mock(page, live_server, "Live XQ Black", "wait:2\nresign")
    start_paired_match(page, live_server, "Live XQ Red", "Live XQ Black", game_kind="xiangqi")
    running_row = page.locator("tbody tr").filter(has_text="进行中").first
    match_id = running_row.get_attribute("data-match-id")
    assert match_id
    page.goto(f"{live_server}/matches/{match_id}")
    expect(page.locator("#match-status")).to_have_text("进行中")
    expect(page.locator(".board-square")).to_have_count(90)
    expect(page.locator("#turn-indicator")).to_have_text("红方行动")
    expect(page.locator("#match-status")).to_have_text("已完成", timeout=10000)
    expect(page.locator("#turn-indicator")).to_have_text("对局已结束")


@pytest.mark.browser
def test_benchmark_page_shows_empty_state_for_archived_default_catalog(
    page: Page, live_server: str
) -> None:
    page.goto(f"{live_server}/benchmark")
    expect(page.get_by_role("heading", name="公开基准")).to_be_visible()
    expect(page.get_by_text("暂无已发布的 Public Rating Version。")).to_be_visible()
    for version_id in ("chess-sxzq3-v1", "xiangqi-sxzq3-v1", "go-sxzq3-v1"):
        expect(page.locator(f'section[data-rating-version="{version_id}"]')).to_have_count(0)
        expect(page.locator("body")).not_to_contain_text(version_id)
    expect(page.get_by_role("button", name="开始基准对局")).to_be_disabled()


@pytest.mark.browser
def test_benchmark_page_displays_published_benchmarks_without_keys(
    page: Page, benchmark_live_server: str
) -> None:
    page.goto(f"{benchmark_live_server}/benchmark")
    expect(page.get_by_role("heading", name="公开基准")).to_be_visible()
    chess_section = page.locator('section[data-rating-version="chess-open-v1"]')
    expect(chess_section).to_be_visible()
    expect(chess_section).to_contain_text("darkboard-blind-chess-v2")
    expect(chess_section).to_contain_text("open-model-a:7b-q4")
    expect(chess_section).to_contain_text("Q4_K_M")
    go_section = page.locator('section[data-rating-version="go-open-v1"]')
    expect(go_section).to_be_visible()
    expect(go_section).to_contain_text("darkboard-blind-go-v2")
    expect(page.locator('section[data-rating-version="go-sxzq3-v1"]')).to_have_count(0)


@pytest.mark.browser
def test_benchmark_go_match_uses_official_benchmark_rules(
    page: Page, benchmark_live_server: str
) -> None:
    live_server = benchmark_live_server
    configure_mock(page, live_server, "Go Ref A", "d4\npass", model="open-model-a:7b-q4")
    configure_mock(page, live_server, "Go Ref B", "q16\npass", model="open-model-b:8b-q4")
    configure_mock(page, live_server, "Go Candidate API", "pass\npass", model="private-model")
    page.goto(live_server)
    players = page.locator(".player-card").evaluate_all(
        "cards => Object.fromEntries(cards.map(card => "
        "[card.querySelector('h3').textContent, card.dataset.playerId]))"
    )
    response = page.request.post(
        f"{live_server}/api/benchmark/matches",
        data=json.dumps(
            {
                "public_rating_version": "go-open-v1",
                "candidate_id": players["Go Candidate API"],
                "reference_player_ids": {
                    "ref-a": players["Go Ref A"],
                    "ref-b": players["Go Ref B"],
                },
                "pairs_per_reference": 1,
            }
        ),
        headers={"Content-Type": "application/json"},
    )
    assert response.status == 202
    body = response.json()
    matches = body["matches"]
    assert len(matches) == 4
    assert all(match["game_kind"] == "go" for match in matches)
    assert all(match["purpose"] == "candidate" for match in matches)
    for match in matches:
        detail = None
        for _ in range(50):
            response = page.request.get(f"{live_server}/api/matches/{match['id']}")
            assert response.ok
            detail = response.json()["match"]
            if detail["status"] != "running":
                break
            page.wait_for_timeout(100)
        assert detail is not None
        assert detail["status"] == "completed"
        assert detail["reason"] == "scoring"
        assert detail["outcome"] in ("white_win", "black_win")


@pytest.mark.browser
def test_benchmark_match_defaults_to_five_pairs_per_reference(
    page: Page, benchmark_live_server: str
) -> None:
    live_server = benchmark_live_server
    configure_mock(page, live_server, "Default Ref A", "resign", model="open-model-a:7b-q4")
    configure_mock(page, live_server, "Default Ref B", "resign", model="open-model-b:8b-q4")
    configure_mock(page, live_server, "Default Candidate", "resign", model="private-model")
    page.goto(live_server)
    players = page.locator(".player-card").evaluate_all(
        "cards => Object.fromEntries(cards.map(card => "
        "[card.querySelector('h3').textContent, card.dataset.playerId]))"
    )
    response = page.request.post(
        f"{live_server}/api/benchmark/matches",
        data=json.dumps(
            {
                "public_rating_version": "chess-open-v1",
                "candidate_id": players["Default Candidate"],
                "reference_player_ids": {
                    "ref-a": players["Default Ref A"],
                    "ref-b": players["Default Ref B"],
                },
            }
        ),
        headers={"Content-Type": "application/json"},
    )
    assert response.status == 202
    matches = response.json()["matches"]
    # Two references x five pairs x two colour-swapped games.
    assert len(matches) == 20
    assert all(match["purpose"] == "candidate" for match in matches)


@pytest.mark.browser
def test_benchmark_match_for_archived_version_returns_422(page: Page, live_server: str) -> None:
    response = page.request.post(
        f"{live_server}/api/benchmark/matches",
        data=json.dumps(
            {
                "public_rating_version": "go-sxzq3-v1",
                "candidate_id": "missing-candidate",
                "reference_player_ids": {},
            }
        ),
        headers={"Content-Type": "application/json"},
    )
    assert response.status == 422
    detail = response.json()["detail"]
    assert "无法开始基准对局" in detail
    assert "已归档" in detail


@pytest.mark.browser
def test_benchmark_page_starts_match_from_dialog(page: Page, benchmark_live_server: str) -> None:
    live_server = benchmark_live_server
    configure_mock(page, live_server, "Ref A Local", "resign", model="open-model-a:7b-q4")
    configure_mock(page, live_server, "Ref B Local", "resign", model="open-model-b:8b-q4")
    configure_mock(page, live_server, "Candidate Local", "resign", model="private-model")

    page.goto(live_server)
    page.get_by_role("link", name="公开基准").click()
    expect(page.get_by_role("heading", name="公开基准")).to_be_visible()
    expect(page.get_by_text("chess-open-v1").first).to_be_visible()
    expect(page.get_by_text("Reference A").first).to_be_visible()
    expect(page.get_by_text("open-model-a:7b-q4").first).to_be_visible()
    expect(page.get_by_text("darkboard-blind-chess-v2").first).to_be_visible()
    expect(page.get_by_text("go-open-v1").first).to_be_visible()
    expect(page.get_by_text("darkboard-blind-go-v2").first).to_be_visible()

    def bind_reference_players(dialog) -> None:
        dialog.locator('[data-reference-binding="ref-a"]').select_option(label="Ref A Local")
        dialog.locator('[data-reference-binding="ref-b"]').select_option(label="Ref B Local")

    page.get_by_role("button", name="开始基准对局").click()
    match_dialog = page.get_by_role("dialog", name="开始基准对局")
    match_dialog.get_by_label("评分版本").select_option("chess-open-v1")
    match_dialog.get_by_label("候选 AI").select_option(label="Candidate Local")
    pairs_input = match_dialog.get_by_label("每名参考 AI 的 Paired Match 组数")
    expect(pairs_input).to_have_value("5")
    pairs_input.fill("1")
    bind_reference_players(match_dialog)
    with page.expect_navigation(wait_until="load"):
        match_dialog.get_by_role("button", name="开始基准对局").click()
    expect(page.get_by_text("已完成", exact=True)).to_have_count(4, timeout=10000)

    # The benchmark version and its candidate score are visible locally.
    page.goto(live_server)
    selector = page.locator('.version-selector[data-param="chess_version"]')
    benchmark_value = selector.locator("option", has_text="benchmark:chess-open-v1:").get_attribute(
        "value"
    )
    assert benchmark_value
    with page.expect_navigation(wait_until="load"):
        selector.select_option(benchmark_value)
    candidate_cell = (
        page.locator("#rating-table tbody tr")
        .filter(has_text="Candidate Local")
        .locator('td[data-cell-kind="chess"]')
    )
    expect(candidate_cell).to_contain_text("候选", timeout=15000)
    expect(candidate_cell).to_contain_text("样本不足")


@pytest.mark.browser
def test_benchmark_match_rejects_a_candidate_that_is_also_a_reference(
    page: Page, benchmark_live_server: str
) -> None:
    live_server = benchmark_live_server
    configure_mock(page, live_server, "Only Player", "resign", model="open-model-a:7b-q4")
    page.goto(live_server)
    players = page.locator(".player-card").evaluate_all(
        "cards => Object.fromEntries(cards.map(card => "
        "[card.querySelector('h3').textContent, card.dataset.playerId]))"
    )
    response = page.request.post(
        f"{live_server}/api/benchmark/matches",
        data=json.dumps(
            {
                "public_rating_version": "chess-open-v1",
                "candidate_id": players["Only Player"],
                "reference_player_ids": {
                    "ref-a": players["Only Player"],
                    "ref-b": players["Only Player"],
                },
            }
        ),
        headers={"Content-Type": "application/json"},
    )
    assert response.status == 422
    assert "候选 AI Player" in response.json()["detail"]


@pytest.mark.browser
def test_benchmark_match_rejects_more_than_one_hundred_pairs(
    page: Page, benchmark_live_server: str
) -> None:
    live_server = benchmark_live_server
    configure_mock(page, live_server, "Cap Ref A", "resign", model="open-model-a:7b-q4")
    configure_mock(page, live_server, "Cap Ref B", "resign", model="open-model-b:8b-q4")
    configure_mock(page, live_server, "Cap Candidate", "resign", model="private-model")
    page.goto(live_server)
    players = page.locator(".player-card").evaluate_all(
        "cards => Object.fromEntries(cards.map(card => "
        "[card.querySelector('h3').textContent, card.dataset.playerId]))"
    )
    response = page.request.post(
        f"{live_server}/api/benchmark/matches",
        data=json.dumps(
            {
                "public_rating_version": "chess-open-v1",
                "candidate_id": players["Cap Candidate"],
                "reference_player_ids": {
                    "ref-a": players["Cap Ref A"],
                    "ref-b": players["Cap Ref B"],
                },
                "pairs_per_reference": 101,
            }
        ),
        headers={"Content-Type": "application/json"},
    )
    assert response.status == 422


@pytest.mark.browser
def test_evaluation_defaults_to_five_pairs_per_reference(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "Default Anchor A", "resign")
    configure_mock(page, live_server, "Default Anchor B", "resign")
    configure_mock(page, live_server, "Default Candidate", "resign")
    start_calibration(page, live_server, "v-default", ["Default Anchor A", "Default Anchor B"])
    expect(page.locator("#rating-table tbody tr")).to_have_count(3, timeout=15000)

    page.get_by_role("button", name="评测候选 AI").click()
    dialog = page.get_by_role("dialog", name="评测候选 AI")
    expect(dialog.get_by_label("每名参考 AI 的 Paired Match 组数")).to_have_value("5")

    version_id = page.locator('.version-selector[data-param="chess_version"]').input_value()
    candidate_id = (
        page.locator(".player-card")
        .filter(has_text="Default Candidate")
        .get_attribute("data-player-id")
    )
    assert version_id and candidate_id
    response = page.request.post(
        f"{live_server}/api/evaluations",
        data=json.dumps({"rating_version_id": version_id, "candidate_id": candidate_id}),
        headers={"Content-Type": "application/json"},
    )
    assert response.status == 202
    page.goto(f"{live_server}/matches")
    # Two calibration games plus two references x five pairs x two games.
    expect(page.locator("tr[data-match-id]")).to_have_count(22, timeout=15000)


@pytest.mark.browser
def test_calibration_accepts_multiple_pairs_per_matchup(page: Page, live_server: str) -> None:
    configure_mock(page, live_server, "Round Anchor A", "resign")
    configure_mock(page, live_server, "Round Anchor B", "resign")
    page.goto(live_server)
    players = page.locator(".player-card").evaluate_all(
        "cards => Object.fromEntries(cards.map(card => "
        "[card.querySelector('h3').textContent, card.dataset.playerId]))"
    )
    response = page.request.post(
        f"{live_server}/api/rating-versions",
        data=json.dumps(
            {
                "name": "v-rounds",
                "player_ids": [players["Round Anchor A"], players["Round Anchor B"]],
                "pairs_per_matchup": 5,
            }
        ),
        headers={"Content-Type": "application/json"},
    )
    assert response.status == 202
    page.goto(f"{live_server}/matches")
    expect(page.locator("tr[data-match-id]")).to_have_count(10, timeout=15000)


@pytest.mark.browser
def test_evaluation_rejects_a_version_of_a_retired_protocol(page: Page, tmp_path: Path) -> None:
    from darkboard.rating import RatingEstimate
    from darkboard.store import Store

    data_dir = tmp_path / "var"
    store = Store(data_dir)
    try:
        players = [
            store.players.create(
                name=name,
                provider="mock",
                model="scripted-v1",
                base_url="https://api.openai.com/v1",
                temperature=0.0,
                max_tokens=256,
                script="resign",
            )
            for name in ("Retired Ref A", "Retired Ref B", "Retired Candidate")
        ]
        version = store.ratings.create_version(
            name="v-retired", player_ids=[players[0].id, players[1].id]
        )
        store.ratings.save_reference_ratings(
            version.id,
            {
                players[0].id: RatingEstimate(
                    player_id=players[0].id,
                    rating=1510.0,
                    ci_low=None,
                    ci_high=None,
                    effective_games=2,
                    duplicate_games=0,
                ),
                players[1].id: RatingEstimate(
                    player_id=players[1].id,
                    rating=1490.0,
                    ci_low=None,
                    ci_high=None,
                    effective_games=2,
                    duplicate_games=0,
                ),
            },
        )
        version_id, candidate_id = version.id, players[2].id
    finally:
        store.close()

    connection = sqlite3.connect(data_dir / "darkboard.db")
    try:
        connection.execute(
            "UPDATE rating_versions SET protocol_version = ? WHERE id = ?",
            ("darkboard-blind-chess-v1", version_id),
        )
        connection.commit()
    finally:
        connection.close()

    with app_server(data_dir) as url:
        response = page.request.post(
            f"{url}/api/evaluations",
            data=json.dumps(
                {
                    "rating_version_id": version_id,
                    "candidate_id": candidate_id,
                    "pairs_per_reference": 1,
                }
            ),
            headers={"Content-Type": "application/json"},
        )
        assert response.status == 409
        assert "protocol" in response.json()["detail"]

        page.goto(url)
        expect(page.get_by_role("button", name="评测候选 AI")).to_be_disabled()
        expect(page.locator('th[data-kind="chess"]')).to_contain_text("协议已退役")
        row = page.locator("#rating-table tbody tr").filter(has_text="Retired Ref A")
        expect(row.locator('td[data-cell-kind="chess"]')).to_contain_text("1510.0")


@pytest.mark.browser
def test_leaderboard_treats_a_zero_width_interval_as_insufficient_sample(
    page: Page, tmp_path: Path
) -> None:
    from darkboard.rating import RatingEstimate
    from darkboard.store import Store

    data_dir = tmp_path / "var"
    store = Store(data_dir)
    try:
        players = [
            store.players.create(
                name=name,
                provider="mock",
                model="scripted-v1",
                base_url="https://api.openai.com/v1",
                temperature=0.0,
                max_tokens=256,
                script="resign",
            )
            for name in ("Point A", "Point B")
        ]
        version = store.ratings.create_version(
            name="v1", player_ids=[player.id for player in players]
        )
        store.ratings.save_reference_ratings(
            version.id,
            {
                player.id: RatingEstimate(
                    player_id=player.id,
                    rating=1500.0,
                    ci_low=1500.0,
                    ci_high=1500.0,
                    effective_games=10,
                    duplicate_games=0,
                )
                for player in players
            },
        )
    finally:
        store.close()

    with app_server(data_dir) as url:
        page.goto(url)
        cell = (
            page.locator("#rating-table tbody tr")
            .filter(has_text="Point A")
            .locator('td[data-cell-kind="chess"]')
        )
        expect(cell).to_contain_text("样本不足")
        expect(cell).not_to_contain_text("1500–1500")


@pytest.mark.browser
def test_match_metadata_reports_the_recorded_protocol_version(
    page: Page, live_server: str, tmp_path: Path
) -> None:
    configure_mock(page, live_server, "Protocol White", "resign")
    configure_mock(page, live_server, "Protocol Black", "resign")
    start_paired_match(page, live_server, "Protocol White", "Protocol Black")
    expect(page.get_by_text("已完成", exact=True)).to_have_count(2, timeout=10000)
    page.goto(f"{live_server}/matches")
    match_id = page.locator("tr[data-match-id]").first.get_attribute("data-match-id")
    assert match_id
    transcript = tmp_path / "var" / "transcripts" / f"{match_id}.jsonl"
    transcript.write_text(
        transcript.read_text(encoding="utf-8").replace(
            "darkboard-blind-chess-v2", "darkboard-blind-chess-v1", 1
        ),
        encoding="utf-8",
    )

    response = page.request.get(f"{live_server}/api/matches/{match_id}")
    assert response.ok
    assert response.json()["metadata"]["protocol_version"] == "darkboard-blind-chess-v1"
