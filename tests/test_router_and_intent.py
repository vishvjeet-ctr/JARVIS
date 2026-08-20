import pytest
from app.agent.agent import JarvisAgent
from app.agent.brain import JarvisBrain
from app.tools import tool_registry
from app.tools.base import ToolResult


@pytest.fixture
def agent(monkeypatch):
    ag = JarvisAgent()
    # Disable actual TTS speaking for quick headless unit testing
    ag.tts._do_speak = lambda text: None
    return ag


def test_test1_strangertalk_kholo(agent, monkeypatch):
    """TEST 1: 'StrangerTalk kholo.' -> Resolve known alias -> Chrome -> strangertalk.online"""
    decision = agent.brain.plan_and_reason("StrangerTalk kholo.", [])
    assert decision["environment"] == "ONLINE"
    assert decision["action"] == "OPEN_WEBSITE"
    assert "StrangerTalk" in decision["target"] or "strangertalk" in decision["target"].lower()
    assert decision["plan"][0]["tool"] in ["open_website", "open_website_in_chrome"]
    assert decision["plan"][0]["args"]["target"].lower() == "strangertalk"

    # Mock controller navigate on the tool the plan actually uses
    # ("StrangerTalk kholo." routes to `open_website`, not `open_website_in_chrome`).
    chrome_tool = tool_registry.get_tool("open_website")
    monkeypatch.setattr(chrome_tool.controller, "navigate_chrome", lambda url: ToolResult(
        success=True, message=f"Chrome mein strangertalk.online khol diya.", data={"url": url, "domain": "strangertalk.online"}, verified=True
    ))

    report = agent.process_command("StrangerTalk kholo.")
    assert report["success"] is True
    assert "strangertalk" in (report.get("response") or report.get("spoken_summary") or "").lower()


def test_test2_chrome_mein_github_kholo(agent, monkeypatch):
    """TEST 2: 'Chrome mein GitHub kholo.' -> GitHub opens"""
    decision = agent.brain.plan_and_reason("Chrome mein GitHub kholo.", [])
    assert decision["environment"] == "ONLINE"
    assert decision["action"] == "OPEN_WEBSITE"
    assert "GitHub" in decision["target"] or "github" in decision["target"].lower()
    assert decision["plan"][0]["tool"] in ["open_website", "open_website_in_chrome"]
    assert "github" in decision["plan"][0]["args"]["target"].lower()


def test_test3_chrome_mein_github_domain_kholo(agent, monkeypatch):
    """TEST 3: 'Chrome mein github.com kholo.' -> Exact URL opens"""
    decision = agent.brain.plan_and_reason("Chrome mein github.com kholo.", [])
    assert decision["environment"] == "ONLINE"
    assert decision["action"] == "OPEN_WEBSITE"
    assert "github.com" in decision["plan"][0]["args"]["target"].lower()


def test_test4_online_game_khelna_hai(agent, monkeypatch):
    """TEST 4: 'Mujhe online game khelna hai, koi acchi website open karo.' -> Search web -> choose result -> open Chrome"""
    decision = agent.brain.plan_and_reason("Mujhe online game khelna hai, koi acchi website open karo.", [])
    assert decision["environment"] == "ONLINE"
    assert decision["action"] == "FIND_AND_OPEN_WEBSITE"
    assert decision["search_required"] is True
    assert decision["plan"][0]["tool"] == "find_and_open_website"
    assert "game" in decision["plan"][0]["args"]["goal"].lower()

    # Mock controller navigate for find_and_open_website
    find_tool = tool_registry.get_tool("find_and_open_website")
    monkeypatch.setattr(find_tool.controller, "navigate_chrome", lambda url: ToolResult(
        success=True, message="Ho gaya. Ye online game website Chrome mein khol di hai.", data={"url": url}, verified=True
    ))

    report = agent.process_command("Mujhe online game khelna hai, koi acchi website open karo.")
    assert report["success"] is True
    assert "game" in (report.get("response") or report.get("spoken_summary") or "").lower()


def test_test5_google_par_latest_ai_news_search(agent):
    """TEST 5: 'Google par latest AI news search karo.' -> Search Google/web"""
    decision = agent.brain.plan_and_reason("Google par latest AI news search karo.", [])
    assert decision["environment"] == "ONLINE"
    assert decision["search_required"] is True
    assert decision["plan"][0]["tool"] in ["search_in_chrome", "search_web", "search_google"]
    assert "ai news" in decision["plan"][0]["args"]["query"].lower() or "ai" in decision["plan"][0]["args"]["query"].lower()


def test_test6_bluetooth_off_karo(agent, monkeypatch):
    """TEST 6: 'Bluetooth off karo.' -> Windows action"""
    decision = agent.brain.plan_and_reason("Bluetooth off karo.", [])
    assert decision["environment"] == "LOCAL"
    assert decision["action"] == "BLUETOOTH_OFF"
    assert decision["plan"][0]["tool"] in ["disable_bluetooth", "bluetooth_off"]

    # Mock execute
    bt_tool = tool_registry.get_tool("disable_bluetooth")
    monkeypatch.setattr(bt_tool, "execute", lambda **kwargs: ToolResult(
        success=True, message="Bluetooth disabled.", data={"status": "OFF"}, verified=True
    ))

    report = agent.process_command("Bluetooth off karo.")
    assert report["success"] is True


def test_test7_anshu_ko_hi_bhej_do(agent, monkeypatch):
    """TEST 7: 'Anshu ko Hi bhej do.' -> WhatsApp -> contact -> message -> send"""
    decision = agent.brain.plan_and_reason("Anshu ko Hi bhej do.", [])
    assert decision["environment"] in ["BOTH", "ONLINE", "LOCAL"]
    assert decision["action"] == "SEND_MESSAGE"
    assert "anshu" in decision["target"].lower()
    assert decision["plan"][0]["tool"] in ["send_whatsapp", "send_whatsapp_message"]
    assert "anshu" in decision["plan"][0]["args"]["contact"].lower()
    assert "hi" in decision["plan"][0]["args"]["message"].lower()

    # Mock whatsapp send
    wa_tool = tool_registry.get_tool("send_whatsapp")
    monkeypatch.setattr(wa_tool, "execute", lambda *args, **kwargs: ToolResult(
        success=True, message="Ho gaya, Anshu ko Hi bhej diya.", data={"contact": "Anshu", "status": "sent"}, verified=True
    ))

    report = agent.process_command("Anshu ko Hi bhej do.")
    assert report["success"] is True
    assert "anshu" in (report.get("response") or report.get("spoken_summary") or "").lower()


def test_test8_projects_naam_ka_folder_bana_do(agent, tmp_path, monkeypatch):
    """TEST 8: 'Projects naam ka folder bana do.' -> Windows filesystem action"""
    decision = agent.brain.plan_and_reason("Projects naam ka folder bana do.", [])
    assert decision["environment"] == "LOCAL"
    assert decision["action"] == "CREATE_FOLDER"
    assert "projects" in decision["target"].lower()
    assert decision["plan"][0]["tool"] == "create_folder"
    assert "projects" in decision["plan"][0]["args"]["name"].lower()


def test_ambiguous_game_kholo_prompt(agent):
    """Ambiguity test: 'Game kholo' -> Asks clarification without guessing"""
    decision = agent.brain.plan_and_reason("Game kholo", [])
    assert decision["action"] == "CLARIFICATION"
    assert decision["environment"] == "UNKNOWN"
    assert "installed game" in decision["speech_ack"] or "online game" in decision["speech_ack"]
    assert len(decision["plan"]) == 0


def test_direct_canva_and_spotify_names(agent):
    """Direct website entity names: 'Canva kholo', 'Spotify pe le chalo', 'ChatGPT kholo'"""
    d1 = agent.brain.plan_and_reason("Canva kholo", [])
    assert d1["environment"] == "ONLINE"
    assert "canva" in d1["plan"][0]["args"]["target"].lower()

    d2 = agent.brain.plan_and_reason("Spotify pe le chalo", [])
    assert d2["environment"] == "ONLINE"
    assert "spotify" in d2["plan"][0]["args"]["target"].lower()

    d3 = agent.brain.plan_and_reason("ChatGPT open kar do", [])
    assert d3["environment"] == "ONLINE"
    assert "chatgpt" in d3["plan"][0]["args"]["target"].lower()
