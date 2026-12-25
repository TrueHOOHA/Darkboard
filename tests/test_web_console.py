import pytest
from playwright.sync_api import Page, expect


def configure_mock(page: Page, live_server: str, name: str, script: str) -> None:
    page.goto(live_server)
    page.get_by_role("button", name="配置 AI").first.click()
    dialog = page.get_by_role("dialog", name="配置 AI Player")
    dialog.get_by_label("名称").fill(name)
    dialog.get_by_label("模拟着法（每行一个）").fill(script)
    with page.expect_navigation(wait_until="load"):
        dialog.get_by_role("button", name="保存配置").click()
    expect(dialog).not_to_be_visible()


@pytest.mark.browser
def test_console_opens_with_leaderboard_and_match_navigation(
    page: Page, live_server: str
) -> None:
    page.goto(live_server)

    expect(page).to_have_title("Darkboard · 暗对弈")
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
    expect(page.get_by_text("Mock White", exact=True)).to_be_visible()
    expect(page.get_by_text("scripted-v1", exact=True)).to_be_visible()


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
def test_human_can_inspect_blind_dialogues_and_replay_board(
    page: Page, live_server: str
) -> None:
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

    page.get_by_role("button", name="黑方实际文字").click()
    expect(page.locator("#dialogue-view")).to_contain_text("Opponent move: f2f3.")
    expect(page.locator("#dialogue-view")).not_to_contain_text("FEN:")

    page.get_by_role("button", name="上一步").click()
    expect(page.locator('[data-square="h4"]')).to_have_text("")
    page.get_by_role("button", name="下一步").click()
    expect(page.locator('[data-square="h4"]')).to_have_text("♛")
    expect(page.get_by_role("link", name="下载 JSONL")).to_be_visible()
    expect(page.get_by_role("combobox", name="回放速度")).to_be_visible()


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
