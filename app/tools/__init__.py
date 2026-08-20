from app.tools.registry import tool_registry, ToolRegistry
from app.tools.base import BaseTool, ToolResult
from app.tools.windows import (
    FocusWindowTool,
    ScreenshotTool,
    TakeScreenshotTool,
    KeyboardActionTool,
    KeyPressTool,
    HotkeyTool,
    PressHotkeyTool,
    ClickTool,
    DoubleClickTool,
    FindElementTool,
    LockWorkstationTool,
)
from app.tools.apps import OpenApplicationTool, CloseApplicationTool
from app.tools.browser import (
    OpenChromeTool,
    OpenURLTool,
    OpenWebsiteTool,
    OpenWebsiteInChromeTool,
    FindAndOpenWebsiteTool,
    PlayYouTubeTool,
    GetCurrentWebpageTool,
    NavigateChromeTool,
    SearchGoogleTool,
    SearchInChromeTool,
    SearchWebsiteTool,
)
from app.tools.search import SearchWebTool
from app.tools.whatsapp import WhatsAppTool, SendWhatsAppTool, SearchContactTool, ResolveContactTool
from app.tools.bluetooth import BluetoothStatusTool, EnableBluetoothTool, DisableBluetoothTool
from app.tools.call import CallContactTool
from app.tools.email import EmailTool
from app.tools.notepad import NotepadTool
from app.tools.vscode import VSCodeTool, OpenFolderInVSCodeTool
from app.tools.filesystem import (
    FindFileTool,
    FindFolderTool,
    CreateFileTool,
    WriteFileTool,
    ReadFileTool,
    CreateFolderTool,
    DeleteFileTool,
    DeleteFolderTool,
    RenameFileTool,
    RenameFolderTool,
    MoveFileTool,
    MoveFolderTool,
    CopyFileTool,
    CopyFolderTool,
    OpenFileTool,
    OpenFolderTool,
    ListDirectoryTool,
)
from app.tools.terminal import RunCommandTool
from app.tools.memory import DeleteActivityMemoryTool


# Explicit aliases for standardized action names
class OpenAppTool(OpenApplicationTool):
    name = "open_app"


class CloseAppTool(CloseApplicationTool):
    name = "close_app"


class BluetoothOnTool(EnableBluetoothTool):
    name = "bluetooth_on"


class BluetoothOffTool(DisableBluetoothTool):
    name = "bluetooth_off"


class LockComputerTool(LockWorkstationTool):
    name = "lock_computer"


class SendWhatsAppMessageTool(WhatsAppTool):
    name = "send_whatsapp_message"


def init_default_tools() -> ToolRegistry:
    """Initializes and registers all standard JARVIS tools."""
    tools = [
        # Application & Process Management
        OpenApplicationTool(),
        OpenAppTool(),
        CloseApplicationTool(),
        CloseAppTool(),
        
        # Web & Search
        OpenChromeTool(),
        OpenURLTool(),
        OpenWebsiteTool(),
        OpenWebsiteInChromeTool(),
        FindAndOpenWebsiteTool(),
        PlayYouTubeTool(),
        GetCurrentWebpageTool(),
        NavigateChromeTool(),
        SearchGoogleTool(),
        SearchInChromeTool(),
        SearchWebsiteTool(),
        SearchWebTool(),

        # Bluetooth
        BluetoothStatusTool(),
        EnableBluetoothTool(),
        BluetoothOnTool(),
        DisableBluetoothTool(),
        BluetoothOffTool(),

        # Mouse & Keyboard Automation
        ClickTool(),
        DoubleClickTool(),
        KeyboardActionTool(),       # type_text
        KeyPressTool(),             # keypress
        HotkeyTool(),               # hotkey
        PressHotkeyTool(),          # press_hotkey alias
        ScreenshotTool(),           # screenshot
        TakeScreenshotTool(),       # take_screenshot alias
        FindElementTool(),          # find_element
        FocusWindowTool(),          # focus_window
        LockWorkstationTool(),      # lock_workstation
        LockComputerTool(),         # lock_computer
        
        # Office & Editor Automation
        NotepadTool(),              # open_notepad
        VSCodeTool(),               # open_vscode
        OpenFolderInVSCodeTool(),   # open_folder_in_vscode
        
        # Filesystem Operations
        CreateFileTool(),           # create_file
        WriteFileTool(),            # write_file
        ReadFileTool(),             # read_file
        FindFileTool(),             # find_file
        FindFolderTool(),           # find_folder
        CreateFolderTool(),         # create_folder
        DeleteFileTool(),           # delete_file
        DeleteFolderTool(),         # delete_folder
        RenameFileTool(),
        RenameFolderTool(),
        MoveFileTool(),
        MoveFolderTool(),
        CopyFileTool(),
        CopyFolderTool(),
        OpenFileTool(),
        OpenFolderTool(),
        ListDirectoryTool(),
        
        # System & Terminal
        RunCommandTool(),           # run_command
        DeleteActivityMemoryTool(),
        
        # Communication
        CallContactTool(),          # call_contact
        WhatsAppTool(),             # send_whatsapp
        SendWhatsAppTool(),         # send_whatsapp alias
        SendWhatsAppMessageTool(),  # send_whatsapp_message alias
        SearchContactTool(),        # search_contact
        ResolveContactTool(),       # resolve_contact
        EmailTool(),                # send_email
    ]
    for t in tools:
        tool_registry.register(t)
    return tool_registry


# Auto-initialize tools on import
init_default_tools()
