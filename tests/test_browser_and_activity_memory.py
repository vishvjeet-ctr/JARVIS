from datetime import datetime, timedelta

from app.agent.brain import JarvisBrain
from app.agent.memory import JarvisMemory
from app.automation.executor import TaskExecutor
from app.memory.activity import ActivityMemoryService
from app.tools.base import ToolResult
from app.tools.browser import ChromeController, OpenWebsiteTool, WebsiteResolver, resolve_website_target
from app.tools.memory import DeleteActivityMemoryTool


class FakeChromeController:
    def __init__(self):
        self.urls = []

    def navigate_chrome(self, url):
        self.urls.append(url)
        return ToolResult(success=True, message="opened", data={"url": url, "domain": url.split("//", 1)[-1].split("/", 1)[0]}, verified=True)


def test_known_and_direct_website_resolution():
    assert resolve_website_target("GitHub")["url"] == "https://github.com"
    assert resolve_website_target("github.com")["url"] == "https://github.com"
    assert resolve_website_target("https://example.com/docs")["url"] == "https://example.com/docs"


def test_open_website_routes_to_chrome_controller():
    controller = FakeChromeController()
    result = OpenWebsiteTool(controller=controller).execute(target="Stack Overflow")
    assert result.success is True
    assert controller.urls == ["https://stackoverflow.com"]
    assert result.verified is True


def test_unknown_website_is_not_guessed(monkeypatch):
    resolver = WebsiteResolver()
    monkeypatch.setattr(resolver, "_resolve_unknown", lambda target: {"status": "not_found", "target": target})
    result = OpenWebsiteTool(controller=FakeChromeController(), resolver=resolver).execute(target="TechNova")
    assert result.success is False
    assert result.error == "WebsiteNotResolved"


def test_voice_website_and_chrome_search_plans():
    brain = JarvisBrain(memory=JarvisMemory())
    schemas = []
    github = brain.plan_and_reason("Chrome mein GitHub kholo", schemas)
    assert github["plan"][0]["tool"] == "open_website"
    assert github["plan"][0]["args"]["target"] == "github"
    domain = brain.plan_and_reason("Chrome mein github.com kholo", schemas)
    assert domain["plan"][0]["args"]["target"] == "github.com"
    search = brain.plan_and_reason("Google par Python search karo", schemas)
    assert search["plan"][0]["tool"] == "search_in_chrome"
    assert search["plan"][0]["args"] == {"site": "google", "query": "python"}
    assert brain._extract_website_target("Chrome mein koi website open karo") is None


def test_activity_memory_is_persistent_and_metadata_private(tmp_path):
    db_path = tmp_path / "jarvis_memory.db"
    store = ActivityMemoryService(db_path=db_path, memory_mode="metadata", retention_days="90")
    when = datetime.now().astimezone()
    store.record_event("WEBSITE_OPENED", timestamp=when, url="https://github.com", title="GitHub")
    store.record_event("WHATSAPP_MESSAGE_SENT", timestamp=when, contact_name="Raj")

    reopened = ActivityMemoryService(db_path=db_path, memory_mode="metadata", retention_days="90")
    response = reopened.query_memory("Maine aaj GitHub kab open kiya tha?")
    assert response["certain"] is True
    assert "GitHub" in response["answer"]
    private = reopened.query_memory("Maine Raj ko kya message kiya tha?")
    assert "privacy setting metadata" in private["answer"]
    youtube = reopened.query_memory("Maine YouTube par kya suna tha?")
    assert youtube["certain"] is False


def test_activity_memory_handles_activity_summary_and_does_not_fabricate_youtube(tmp_path):
    store = ActivityMemoryService(db_path=tmp_path / "memory.db")
    store.record_event("WEBSITE_OPENED", url="https://www.youtube.com", title="YouTube")
    assert store.is_memory_question("Aaj ka activity summary do")
    response = store.query_memory("Maine aaj YouTube par kya suna tha?")
    assert "specific video ya song" in response["answer"]


def test_activity_memory_retention_cleanup(tmp_path):
    store = ActivityMemoryService(db_path=tmp_path / "retention.db", retention_days="7")
    store.record_event("WEBSITE_OPENED", timestamp=datetime.now().astimezone() - timedelta(days=10), url="https://example.com")
    store.record_event("WEBSITE_OPENED", url="https://github.com")
    assert store.cleanup_old_events() == 1
    assert len(store.query_events(event_types=["WEBSITE_OPENED"])) == 1


def test_memory_deletion_requires_confirmation(tmp_path):
    store = ActivityMemoryService(db_path=tmp_path / "delete.db")
    store.record_event("WEBSITE_OPENED", url="https://github.com")
    tool = DeleteActivityMemoryTool(store=store)
    assert tool.execute().error == "ConfirmationRequired"
    assert tool.execute(confirmed=True).success is True
    assert store.query_events() == []


def test_memory_deletion_plan_requires_a_follow_up_confirmation(tmp_path):
    brain = JarvisBrain(memory=JarvisMemory(), activity_store=ActivityMemoryService(db_path=tmp_path / "plan.db"))
    response = brain.plan_and_reason("Jarvis, meri memory delete kar do", [])
    assert response["intent"] == "ACTIVITY_MEMORY"
    assert response["requires_confirmation"] is True
    confirmation = brain.plan_and_reason("haan", [])
    assert confirmation["intent"] == "CONFIRMATION_ACCEPTED"
    assert confirmation["plan"][0]["tool"] == "delete_activity_memory"


def test_executor_records_only_verified_events(tmp_path):
    store = ActivityMemoryService(db_path=tmp_path / "executor.db")
    executor = TaskExecutor(memory=JarvisMemory(), activity_store=store)
    verified = ToolResult(success=True, message="ok", data={"url": "https://github.com", "domain": "github.com"}, verified=True)
    executor._update_memory_from_result("open_website", {"target": "GitHub"}, verified)
    unverified = ToolResult(success=True, message="not verified", data={"url": "https://example.com"}, verified=False)
    executor._update_memory_from_result("open_website", {"target": "Example"}, unverified)
    events = store.query_events(event_types=["WEBSITE_OPENED"])
    assert len(events) == 1
    assert events[0]["domain"] == "github.com"
