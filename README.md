# JARVIS — Voice-First AI Computer Assistant

JARVIS is a voice-first AI computer agent that understands natural English, Hindi, and Hinglish commands and performs real actions on a Windows computer. Speak naturally — JARVIS listens, understands, and executes.

---

## Features

- **100% Hands-Free Voice Control** — Continuous listening with configurable wake word, conversational follow-up window, and real-time interruption
- **Multilingual Understanding** — Natural Hindi, Hinglish, and English commands without translation
- **Windows Automation** — Launch apps, lock workstation, control settings, manage files
- **WhatsApp Automation** — Search contacts, send messages, verify delivery through UI automation
- **File & Folder Management** — Create, delete, rename, move, copy files and folders
- **Web Search & Browsing** — Open websites, search the web, navigate Chrome
- **VS Code Integration** — Open folders, create files, write and run code
- **Notepad Automation** — Generate professional drafts and write documents
- **Wi-Fi & Bluetooth Control** — Toggle system settings with voice
- **Email Automation** — Draft and send emails via SMTP/Gmail
- **Background Task Manager** — Non-blocking operations with timeout and cancellation
- **Personal Activity Memory** — SQLite-backed local memory of your interactions
- **AI Voice Responses** — ElevenLabs neural voice with Edge-TTS and SAPI5 fallbacks
- **Health Check System** — Startup diagnostics showing system readiness
- **Modern Desktop HUD** — Dark CustomTkinter GUI with status badges and controls

---

## Architecture

```
                    ┌──────────────────────────┐
                    │    Microphone Input      │
                    └────────────┬─────────────┘
                                 │
                    ┌────────────▼─────────────┐
                    │  Wake Word + STT Engine  │
                    │  (Google / Whisper /     │
                    │   OpenAI / Vosk)         │
                    └────────────┬─────────────┘
                                 │
                    ┌────────────▼─────────────┐
                    │     JARVIS AI Brain      │
                    │  (OpenRouter / Offline   │
                    │   Semantic Engine)       │
                    └────────────┬─────────────┘
                                 │
                    ┌────────────▼─────────────┐
                    │   Tool Registry + Router │
                    │  (Safety + Validation)   │
                    └────────────┬─────────────┘
                                 │
        ┌────────────┬───────────┼───────────┬────────────┐
        ▼            ▼           ▼           ▼            ▼
  ┌──────────┐ ┌──────────┐ ┌────────┐ ┌────────┐ ┌──────────┐
  │ Windows  │ │ WhatsApp │ │ VS Code│ │ Chrome │ │ Wi-Fi /  │
  │ Apps     │ │ Desktop  │ │        │ │        │ │ Bluetooth│
  └──────────┘ └──────────┘ └────────┘ └────────┘ └──────────┘
                                 │
                    ┌────────────▼─────────────┐
                    │    Verification Engine   │
                    └────────────┬─────────────┘
                                 │
                    ┌────────────▼─────────────┐
                    │  ElevenLabs / Edge /     │
                    │  SAPI5 TTS Voice        │
                    └──────────────────────────┘
```

---

## Technology Stack

| Component | Technology |
|---|---|
| Language | Python 3.10+ (3.12 recommended) |
| LLM Gateway | OpenRouter (OpenAI-compatible API) |
| Offline Fallback | Built-in semantic intent engine |
| TTS (primary) | ElevenLabs AI Voice |
| TTS (fallbacks) | Edge-TTS (neural), Windows SAPI5 |
| STT | Google Speech Recognition (default) |
| Browser Automation | pywinauto + pyautogui + Chrome |
| WhatsApp UI | pywinauto (Windows UI Automation) |
| Search | DuckDuckGo (default) |
| Database | SQLite (local activity memory) |
| GUI | CustomTkinter + pywebview |
| Config | python-dotenv (.env file) |

---

## Requirements

- **OS**: Windows 10 or Windows 11
- **Python**: 3.10+ (Python 3.12 recommended)
- **Hardware**: Working microphone and speakers
- **Browser**: Google Chrome (for web automation and WhatsApp)
- **Optional**: Visual Studio Code (for VS Code integration)
- **Optional**: WhatsApp Desktop (for WhatsApp automation)

---

## Installation

### One-Command Setup (Recommended)

Double-click `setup.bat`. It will:
1. Check that Python is installed
2. Create a virtual environment (`.venv/`)
3. Install all dependencies from `requirements.txt`
4. Copy `.env.example` to `.env` if it doesn't exist

### Manual Setup

```bash
# Clone the repository
git clone https://github.com/YOUR_USERNAME/JARVIS.git
cd JARVIS

# Create virtual environment
python -m venv .venv

# Activate it
.venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Copy config template
copy .env.example .env
```

---

## Configuration

Edit `.env` to configure your API keys and preferences.

### Required Configuration

At minimum, configure one LLM provider. Without any API key, JARVIS runs in **offline mode** using its built-in semantic intent engine (no internet required for basic commands).

### Environment Variables

#### AI / LLM Provider

| Variable | Description | Default |
|---|---|---|
| `LLM_PROVIDER` | `openrouter`, `openai`, or `antigravity` | `openrouter` |
| `OPENROUTER_API_KEY` | Your OpenRouter API key | (empty = offline mode) |
| `OPENROUTER_MODEL` | Model to use via OpenRouter | `openrouter/auto` |
| `OPENROUTER_BASE_URL` | OpenRouter API endpoint | `https://openrouter.ai/api/v1` |
| `LLM_FINAL_RESPONSE` | Use LLM for natural final responses | `true` |

#### Voice (TTS)

| Variable | Description | Default |
|---|---|---|
| `TTS_PROVIDER` | `elevenlabs`, `edge`, or `sapi5` | `elevenlabs` |
| `ELEVENLABS_API_KEY` | Your ElevenLabs API key | (empty = fallback to Edge/SAPI5) |
| `ELEVENLABS_VOICE_ID` | ElevenLabs voice ID | `21m00Tcm4TlvDq8ikWAM` |
| `ELEVENLABS_MODEL_ID` | ElevenLabs model | `eleven_multilingual_v2` |
| `JARVIS_STABILITY` | Voice expressiveness (0.0–1.0) | `0.38` |
| `JARVIS_SIMILARITY` | Voice identity strength (0.0–1.0) | `0.80` |
| `JARVIS_STYLE` | Conversational style (0.0–1.0) | `0.52` |
| `JARVIS_SPEECH_SPEED` | Speech speed multiplier | `1.0` |

#### Speech-to-Text (STT)

| Variable | Description | Default |
|---|---|---|
| `STT_PROVIDER` | `google`, `openai`, `whisper`, or `vosk` | `google` |
| `STT_LANGUAGE` | STT language code | `en-US` |

#### User Profile

| Variable | Description | Default |
|---|---|---|
| `USER_NAME` | Your name (used in greetings) | `User` |
| `WAKE_WORD` | Voice wake word | `jarvis` |
| `WAKE_GREETING` | What JARVIS says when woken | (Hindi greeting) |

---

## API Setup

### OpenRouter (Recommended)

1. Go to [openrouter.ai](https://openrouter.ai)
2. Sign up for an account
3. Go to **API Keys** and create a new key
4. Add to `.env`:
   ```
   OPENROUTER_API_KEY=your_key_here
   OPENROUTER_MODEL=openrouter/auto
   ```

**Cost**: OpenRouter charges per API call. The `openrouter/auto` model selects the best available model automatically.

### ElevenLabs (Recommended for Voice)

1. Go to [elevenlabs.io](https://elevenlabs.io)
2. Sign up for an account
3. Go to **Profile + API key** and copy your key
4. Add to `.env`:
   ```
   ELEVENLABS_API_KEY=your_key_here
   ```

**Free tier**: 10,000 characters/month. Sufficient for typical personal use.

**If ElevenLabs is unavailable**, JARVIS automatically falls back to the neural Edge-TTS voice (free, no API key needed) and then to Windows SAPI5.

---

## Running JARVIS

### Double-click Start

Double-click `start.bat` — JARVIS launches with the GUI.

### Command Line

```bash
# Activate virtual environment
.venv\Scripts\activate

# Launch with GUI (default)
python run.py

# Launch headless (console only, no GUI)
python run.py --no-gui

# Run a single command
python run.py --no-gui --no-voice --command "open Chrome"

# Run system health check
python run.py --no-gui --no-voice --check
```

### System Check

On startup, JARVIS runs a health check:

```
===============================================
           JARVIS SYSTEM CHECK
===============================================
[ OK ]  Microphone   21 device(s) found
[ OK ]  STT          provider=google
[WARN]  OpenRouter   API key not configured
[ OK ]  ElevenLabs   API key valid - synthesis OK
[ OK ]  Windows      pywinauto + pyautogui ready
[ OK ]  Chrome       browser automation ready
[ OK ]  Filesystem   read/write OK
===============================================
JARVIS ONLINE (warnings above - optional components degraded)
===============================================
```

**WARN** means the feature is optional and JARVIS will use its fallback.

---

## Voice Commands

### Applications

| Command | Action |
|---|---|
| "Chrome kholo" / "Open Chrome" | Launches Google Chrome |
| "Notepad kholo" / "Open Notepad" | Launches Notepad |
| "Calculator kholo" / "Open Calculator" | Launches Calculator |
| "Spotify kholo" / "Open Spotify" | Launches Spotify |
| "Lock my computer" | Locks Windows workstation |

### Websites & Search

| Command | Action |
|---|---|
| "YouTube kholo" / "Open YouTube" | Opens YouTube in Chrome |
| "GitHub kholo" / "Open GitHub" | Opens GitHub in Chrome |
| "StrangerTalk kholo" | Resolves alias and opens in Chrome |
| "Google par search karo AI news" | Searches Google and reads results |
| "Mujhe online game khelna hai, koi website kholo" | Searches web, opens suitable site |

### File & Folder Management

| Command | Action |
|---|---|
| "Gokul naam ka folder bana do" | Creates folder on Desktop |
| "Desktop par Projects folder bana do" | Creates folder at Desktop\Projects |
| "Gokul folder delete kar do" | Deletes the folder (with confirmation) |
| "Gokul folder VS Code mein kholo" | Opens exact folder in VS Code |
| "Gokul folder open kar do" | Opens folder in Explorer |

### WhatsApp

| Command | Action |
|---|---|
| "Ayush ko Hi bhej do" | Sends "Hi" to Ayush via WhatsApp |
| "Raj ko message karo main 8 baje aaunga" | Sends the message to Raj |
| "Ayush ko WhatsApp pe good morning bhejo" | Sends good morning to Ayush |

**Note**: WhatsApp Desktop must be installed and logged in. JARVIS operates through UI automation on your own session — no credentials are stored.

### System Settings

| Command | Action |
|---|---|
| "WiFi on karo" / "WiFi off karo" | Toggles Wi-Fi |
| "Bluetooth on karo" / "Bluetooth off kar do" | Toggles Bluetooth |

### Development

| Command | Action |
|---|---|
| "VS Code mein hello.py kholo" | Opens file in VS Code |
| "Notepad mein email draft kholo" | Opens Notepad with email draft |
| "VS Code mein Hello World Python mein likh do" | Creates and opens hello.py |

---

## Local LLM Setup (Optional)

JARVIS can run entirely offline using Ollama as a local LLM backend.

### Setup

1. Install [Ollama](https://ollama.com/download/windows)
2. Download a model:
   ```bash
   ollama pull llama3.1
   ```
3. Configure `.env`:
   ```
   OLLAMA_BASE_URL=http://localhost:11434
   OLLAMA_MODEL=llama3.1
   ```

**Without Ollama or OpenRouter**, JARVIS uses its built-in offline semantic engine — no internet required for basic commands like folder creation, app launching, and Bluetooth/Wi-Fi control.

---

## WhatsApp Setup

1. Install [WhatsApp Desktop](https://www.whatsapp.com/download) on Windows
2. Log in with your WhatsApp account (scan QR code on first run)
3. Keep WhatsApp Desktop running while using JARVIS

**How it works**: JARVIS uses Windows UI Automation to open WhatsApp, search contacts, open chats, type messages, and verify sending. It operates through your own WhatsApp session — no credentials are stored or transmitted.

**Limitations**:
- Requires WhatsApp Desktop (not web-only mode)
- The WhatsApp window must not be minimized to the system tray
- Contact names must match your saved contacts

---

## Chrome Setup

JARVIS requires Google Chrome for web automation:

1. Install [Google Chrome](https://www.google.com/chrome/)
2. JARVIS automatically detects Chrome's installation path

If Chrome is not installed, JARVIS will show:
```
[FAIL]  Chrome       Google Chrome not found
```

---

## VS Code Setup (Optional)

For VS Code integration:

1. Install [Visual Studio Code](https://code.visualstudio.com/)
2. Ensure the `code` command is available in PATH (check "Add to PATH" during VS Code installation)

If VS Code is not installed, JARVIS will show a warning but continue working.

---

## Memory

JARVIS maintains a local SQLite database (`data/jarvis_memory.db`) that stores:

- **Activity logs**: What commands you gave and what JARVIS did
- **Contact interactions**: Message history for disambiguation
- **Context**: Recent conversation context for follow-up commands

**Privacy**: All data stays on your local machine. The database is never uploaded or shared.

**Storage**: Configurable via `MEMORY_RETENTION_DAYS` (default: 90 days). Set to `unlimited` to keep everything.

---

## Troubleshooting

### "No module named 'pyaudio'"
```bash
pip install pipwin
pipwin install pyaudio
```
Or download the prebuilt `.whl` from [Christoph Gohlke's page](https://www.lfd.uci.edu/~gohlke/pythonlibs/#pyaudio).

### "Microphone not found"
Check that your microphone is connected and set as the default Windows recording device. Run:
```bash
python run.py --no-gui --no-voice --check
```

### "ElevenLabs fails with 401"
Your API key is invalid or expired. Get a new one from [elevenlabs.io](https://elevenlabs.io) or switch to Edge TTS:
```
TTS_PROVIDER=edge
```

### "OpenRouter returns 401"
Your API key is invalid. Get a new one from [openrouter.ai](https://openrouter.ai). Or run offline:
```
LLM_PROVIDER=antigravity
```

### "WhatsApp contact not found"
- Ensure WhatsApp Desktop is installed and logged in
- The contact name must match your saved contacts exactly
- Try the full name: "Ayush Kumar" instead of just "Ayush"

### "Chrome not found"
Install Google Chrome from [google.com/chrome](https://www.google.com/chrome/).

---

## Security

- **No secrets in code**: All API keys are loaded from `.env`, never from source code
- **`.env` is gitignored**: Your credentials are never committed to the repository
- **Secret masking**: API keys are masked in logs and spoken responses
- **Confirmation required**: Destructive actions (delete, system changes) require voice confirmation
- **Prompt injection defense**: Web search results are sanitized before being passed to the LLM
- **Local-only memory**: All activity data stays on your machine

---

## Project Structure

```
JARVIS/
├── run.py                  # Entry point
├── setup.bat               # One-click installer
├── start.bat               # One-click launcher
├── requirements.txt        # Python dependencies
├── .env.example            # Configuration template
├── .env                    # Your configuration (not committed)
├── LICENSE                 # MIT License
├── README.md               # This file
│
├── app/
│   ├── main.py             # Application bootstrap & startup
│   ├── config.py           # Central configuration (loads .env)
│   ├── health.py           # System health check panel
│   │
│   ├── agent/
│   │   ├── brain.py        # Intent extraction & reasoning
│   │   ├── agent.py        # Task execution orchestrator
│   │   ├── llm_provider.py # OpenRouter / OpenAI gateway
│   │   ├── prompts.py      # LLM system prompts
│   │   ├── profile.py      # User profile manager
│   │   ├── contacts.py     # Contact resolution
│   │   ├── memory.py       # Activity memory
│   │   └── security.py     # Prompt injection defense
│   │
│   ├── tools/
│   │   ├── registry.py     # Tool registration & routing
│   │   ├── browser.py      # Chrome automation
│   │   ├── filesystem.py   # File/folder operations
│   │   ├── vscode.py       # VS Code integration
│   │   ├── whatsapp.py     # WhatsApp messaging
│   │   ├── wifi.py         # Wi-Fi control
│   │   ├── bluetooth.py    # Bluetooth control
│   │   ├── apps.py         # Application launcher
│   │   ├── search.py       # Web search
│   │   └── ...
│   │
│   ├── automation/
│   │   ├── executor.py     # Tool execution engine
│   │   ├── task_manager.py # Background task manager
│   │   └── whatsapp_ui.py  # WhatsApp UI automation
│   │
│   ├── voice/
│   │   ├── tts.py          # Text-to-speech engine
│   │   ├── stt.py          # Speech-to-text engine
│   │   ├── wakeword.py     # Wake word detection
│   │   └── language.py     # Language detection
│   │
│   ├── ui/                 # Desktop HUD GUI
│   └── memory/             # Activity memory database
│
├── data/                   # Local data (not committed)
│   ├── user_profile.json
│   ├── contacts.json
│   ├── jarvis_memory.db
│   └── website_registry.json
│
├── tests/                  # Test suite
├── cache/                  # Temporary audio/cache files
├── logs/                   # Application logs
└── screenshots/            # Captured screenshots
```

---

## Running Tests

```bash
.venv\Scripts\activate
python -m pytest tests/ -v
```

---

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

Please ensure:
- All existing tests pass
- New features include tests
- No API keys or secrets are committed

---

## License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.

---

## Acknowledgments

- [OpenRouter](https://openrouter.ai) — LLM gateway
- [ElevenLabs](https://elevenlabs.io) — AI voice synthesis
- [Edge-TTS](https://github.com/rany2/edge-tts) — Free neural TTS fallback
- [pywinauto](https://pywinauto.readthedocs.io/) — Windows UI Automation
- [pyautogui](https://pyautogui.readthedocs.io/) — Cross-platform GUI automation
