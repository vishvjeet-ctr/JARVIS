import pytest
from app.tools import tool_registry
from app.tools.whatsapp import WhatsAppTool
from app.tools.email import EmailTool
from app.tools.vscode import VSCodeTool
from app.tools.filesystem import CreateFileTool, ReadFileTool, DeleteFileTool
from app.tools.search import SearchWebTool
from app.tools.call import CallContactTool
from app.tools.whatsapp import normalize_contact_name, score_contact_match


def test_tool_registry_initialization():
    schemas = tool_registry.get_schemas()
    assert len(schemas) >= 10
    names = tool_registry.list_tools()
    assert "call_contact" in names
    assert "send_whatsapp" in names
    assert "open_vscode" in names
    assert "open_notepad" in names
    assert "search_web" in names
    assert "send_email" in names


def test_whatsapp_ambiguity_detection():
    tool = WhatsAppTool()
    tool._open_whatsapp = lambda: __import__("app.tools.base", fromlist=["ToolResult"]).ToolResult(
        success=True, message="ok", verified=True
    )
    tool._search_whatsapp_contact = lambda q: __import__("app.tools.base", fromlist=["ToolResult"]).ToolResult(
        success=True, message="ok", verified=True
    )
    tool._collect_candidate_names = lambda name, inj: ["Raj Kumar", "Raj Sharma"]
    res = tool.execute(contact="Raj", message="Hello")
    assert not res.success
    assert res.error == "AmbiguousContact"
    assert "contacts mile hain" in res.message.lower() or "pehle wale" in res.message.lower()


def test_call_tool_execution():
    tool = CallContactTool()
    res = tool.execute(contact_id="cnt_001", contact_name="Amit Sharma")
    assert res.success
    assert "calling amit sharma" in res.message.lower()


def test_vscode_file_creation_and_execution(tmp_path):
    tool = VSCodeTool()
    res = tool.execute(
        filename="test_script.py",
        code='print("Hello From JARVIS Test")',
        run=True,
        directory=str(tmp_path),
    )
    assert res.success
    assert "Hello From JARVIS Test" in res.data["output"]
    assert res.verified is True


def test_filesystem_create_and_read(tmp_path):
    create_tool = CreateFileTool()
    read_tool = ReadFileTool()

    target_file = tmp_path / "jarvis_sample.txt"
    c_res = create_tool.execute(filepath=str(target_file), content="Test content for JARVIS")
    assert c_res.success
    assert target_file.exists()

    r_res = read_tool.execute(filepath=str(target_file))
    assert r_res.success
    assert "Test content for JARVIS" in r_res.data["content"]


def test_email_draft_creation(tmp_path):
    email_tool = EmailTool()
    res = email_tool.execute(to="Raj Kumar", subject="Test Subject", body="Test Body", draft_only=True)
    assert res.success
    assert "draft created" in res.message.lower()
    assert res.data["draft_only"] is True


def test_web_search_live():
    search_tool = SearchWebTool()
    res = search_tool.execute(query="Python programming language", num_results=2)
    assert res.success
    assert len(res.data["results"]) >= 1
    assert "python" in res.data["summary"].lower()


def test_whatsapp_name_normalization_relationship_words():
    normalized = normalize_contact_name("Anshu Bhaiya")
    assert normalized["clean"] == "anshu bhaiya"
    assert normalized["core_tokens"] == ["anshu"]


def test_whatsapp_partial_token_match_radhe_shyam():
    scored = score_contact_match("Radhe Shyam Kumar", "Radhe Shyam Hostel")
    assert scored["score"] >= 0.90
    assert "radhe" in scored["matched_tokens"]
    assert "shyam" in scored["matched_tokens"]


def test_whatsapp_partial_unique_candidate_selection():
    tool = WhatsAppTool()
    tool._open_whatsapp = lambda: __import__("app.tools.base", fromlist=["ToolResult"]).ToolResult(
        success=True, message="ok", verified=True
    )
    tool._search_whatsapp_contact = lambda q: __import__("app.tools.base", fromlist=["ToolResult"]).ToolResult(
        success=True, message="ok", verified=True
    )
    tool._ui.click_search_result = lambda n: True
    tool._ui.wait_for_chat_open = lambda n, timeout=10: True
    tool._ui.focus_message_composer = lambda: True
    tool._ui.type_message = lambda m: True
    tool._ui.send_message = lambda: True
    tool._ui.message_already_sent = lambda m: False
    tool._ui.verify_message_in_chat = lambda m, timeout=15: True
    res = tool.execute(
        contact="Radhe Shyam Kumar",
        message="Hi",
        search_results=["Radhe Shyam Hostel"],
    )
    assert res.success is True
    assert "radhe shyam hostel" in res.data["contact"].lower()
    assert res.data["match"]["score"] >= 0.90


def test_whatsapp_ambiguous_raj_candidates_with_search_results():
    tool = WhatsAppTool()
    tool._open_whatsapp = lambda: __import__("app.tools.base", fromlist=["ToolResult"]).ToolResult(
        success=True, message="ok", verified=True
    )
    tool._search_whatsapp_contact = lambda q: __import__("app.tools.base", fromlist=["ToolResult"]).ToolResult(
        success=True, message="ok", verified=True
    )
    res = tool.execute(
        contact="Raj",
        message="Hi",
        search_results=["Raj Kumar", "Raj Sharma", "Raj Singh"],
    )
    assert res.success is False
    assert res.error == "AmbiguousContact"
    assert len(res.data.get("matches", [])) >= 2
