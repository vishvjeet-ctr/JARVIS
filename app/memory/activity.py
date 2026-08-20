"""Local, privacy-conscious activity memory backed by SQLite."""

import json
import logging
import re
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from app.config import DATA_DIR, config

logger = logging.getLogger("JARVIS.ActivityMemory")

SCHEMA_VERSION = 1
SENSITIVE_KEY_PARTS = ("password", "secret", "token", "api_key", "apikey", "cookie", "private_key", "authorization")


def _now() -> datetime:
    return datetime.now().astimezone()


def _normalise(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").casefold()).strip()


class ActivityMemoryService:
    """Stores authorised, verified activity metadata locally in SQLite.

    This service deliberately stores a compact event stream rather than browser
    history, contact lists, credentials, or complete conversations.
    """

    def __init__(self, db_path: Optional[Path] = None, memory_mode: Optional[str] = None, retention_days: Optional[str] = None):
        self.db_path = Path(db_path or config.activity_memory_db_path)
        self.mode = (memory_mode or config.memory_mode or "metadata").lower()
        if self.mode not in {"metadata", "summary", "full"}:
            self.mode = "metadata"
        self.retention_days = str(retention_days if retention_days is not None else config.memory_retention_days).lower()
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._migrate()
        self.cleanup_old_events()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=5, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        return connection

    def _migrate(self) -> None:
        with self._lock, self._connect() as connection:
            connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
            current = connection.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0]
            if current < 1:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS activity_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        created_at TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        domain TEXT,
                        title TEXT,
                        url TEXT,
                        application TEXT,
                        project_name TEXT,
                        project_path TEXT,
                        contact_name TEXT,
                        message_summary TEXT,
                        metadata_json TEXT NOT NULL DEFAULT '{}'
                    )
                    """
                )
                connection.execute("CREATE INDEX IF NOT EXISTS idx_activity_events_time ON activity_events(created_at DESC)")
                connection.execute("CREATE INDEX IF NOT EXISTS idx_activity_events_type_time ON activity_events(event_type, created_at DESC)")
                connection.execute("CREATE INDEX IF NOT EXISTS idx_activity_events_domain ON activity_events(domain)")
                connection.execute("CREATE INDEX IF NOT EXISTS idx_activity_events_application ON activity_events(application)")
                connection.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)", (SCHEMA_VERSION, _now().isoformat()))

    @staticmethod
    def _sanitize_metadata(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                str(key): ActivityMemoryService._sanitize_metadata(item)
                for key, item in value.items()
                if not any(secret in str(key).casefold() for secret in SENSITIVE_KEY_PARTS)
            }
        if isinstance(value, (list, tuple)):
            return [ActivityMemoryService._sanitize_metadata(item) for item in value]
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)

    def record_event(self, event_type: str, *, timestamp: Optional[datetime] = None, **data: Any) -> Optional[int]:
        """Persist one verified event and return its database id.

        Callers must invoke this only after a real tool reports verified success.
        """
        event = (event_type or "").strip().upper()
        if not event:
            return None
        clean = self._sanitize_metadata(data)
        url = str(clean.get("url") or "").strip() or None
        domain = str(clean.get("domain") or "").strip().casefold() or None
        if not domain and url:
            domain = (urlparse(url).hostname or "").casefold() or None
        created_at = (timestamp or _now()).astimezone().isoformat()
        columns = {
            "domain": domain,
            "title": clean.get("title"),
            "url": url,
            "application": clean.get("application"),
            "project_name": clean.get("project_name"),
            "project_path": clean.get("project_path"),
            "contact_name": clean.get("contact_name"),
            "message_summary": clean.get("message_summary"),
        }
        metadata = {key: value for key, value in clean.items() if key not in columns}
        with self._lock, self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO activity_events (
                    created_at, event_type, domain, title, url, application,
                    project_name, project_path, contact_name, message_summary, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    created_at, event, columns["domain"], columns["title"], columns["url"], columns["application"],
                    columns["project_name"], columns["project_path"], columns["contact_name"],
                    columns["message_summary"], json.dumps(metadata, ensure_ascii=False, default=str),
                ),
            )
            event_id = int(cursor.lastrowid)
        logger.info("[MEMORY] Recorded %s id=%s", event, event_id)
        return event_id

    def _time_range(self, question: str) -> Tuple[Optional[str], Optional[str], str]:
        text = _normalise(question)
        now = _now()
        if any(term in text for term in ("yesterday", "kal", "बीते कल")):
            day = now.date() - timedelta(days=1)
            start = datetime.combine(day, datetime.min.time(), tzinfo=now.tzinfo)
            return start.isoformat(), (start + timedelta(days=1)).isoformat(), "yesterday"
        if any(term in text for term in ("last week", "pichle hafte", "पिछले हफ्ते", "last 7 days")):
            return (now - timedelta(days=7)).isoformat(), now.isoformat(), "last_week"
        if any(term in text for term in ("today", "aaj", "आज")):
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            return start.isoformat(), (start + timedelta(days=1)).isoformat(), "today"
        if any(term in text for term in ("recent", "abhi", "recent activity", "haal", "हाल")):
            return (now - timedelta(days=7)).isoformat(), now.isoformat(), "recent"
        return (now - timedelta(days=30)).isoformat(), now.isoformat(), "recent"

    @staticmethod
    def _event_types(question: str) -> List[str]:
        text = _normalise(question)
        if any(term in text for term in ("youtube", "video", "song", "suna", "सुना")):
            return ["YOUTUBE_VIDEO_PLAYED", "YOUTUBE_SONG_PLAYED", "WEBSITE_OPENED"]
        if any(term in text for term in ("whatsapp", "message", "baat", "chat", "message kiya", "भेजा")):
            return ["WHATSAPP_MESSAGE_SENT", "WHATSAPP_CHAT_OPENED"]
        if any(term in text for term in ("project", "vscode", "vs code", "kaam", "काम")):
            return ["PROJECT_ACTIVITY", "APPLICATION_OPENED", "FILE_CREATED", "FILE_EDITED"]
        if any(term in text for term in ("folder", "folders", "file", "files", "delete kiya", "banaye", "banaya", "rename", "move", "copy", "फोल्डर", "फाइल")):
            return [
                "FOLDER_CREATED", "FOLDER_DELETED", "FOLDER_RENAMED", "FOLDER_MOVED", "FOLDER_COPIED",
                "FILE_CREATED", "FILE_DELETED", "FILE_RENAMED", "FILE_MOVED", "FILE_COPIED",
            ]
        if any(term in text for term in ("website", "websites", "chrome", "github", "youtube", "google", "wikipedia", "amazon", "openai", "website kholi", "website open")):
            return ["WEBSITE_OPENED", "WEB_SEARCH", "PAGE_VISITED"]
        if any(term in text for term in ("app", "application", "apps use")):
            return ["APPLICATION_OPENED", "APPLICATION_CLOSED"]
        return []

    def query_events(
        self,
        *,
        event_types: Optional[Iterable[str]] = None,
        start_at: Optional[str] = None,
        end_at: Optional[str] = None,
        text_filter: Optional[str] = None,
        limit: int = 25,
    ) -> List[Dict[str, Any]]:
        where, values = ["1=1"], []
        if event_types:
            kinds = [str(kind).upper() for kind in event_types]
            where.append(f"event_type IN ({','.join('?' for _ in kinds)})")
            values.extend(kinds)
        if start_at:
            where.append("created_at >= ?")
            values.append(start_at)
        if end_at:
            where.append("created_at < ?")
            values.append(end_at)
        if text_filter:
            term = f"%{text_filter.casefold()}%"
            where.append("(lower(COALESCE(domain, '')) LIKE ? OR lower(COALESCE(title, '')) LIKE ? OR lower(COALESCE(application, '')) LIKE ? OR lower(COALESCE(project_name, '')) LIKE ? OR lower(COALESCE(contact_name, '')) LIKE ?)")
            values.extend([term] * 5)
        values.append(max(1, min(int(limit), 100)))
        sql = f"SELECT * FROM activity_events WHERE {' AND '.join(where)} ORDER BY created_at DESC LIMIT ?"
        with self._lock, self._connect() as connection:
            rows = connection.execute(sql, values).fetchall()
        events = []
        for row in rows:
            item = dict(row)
            try:
                item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
            except json.JSONDecodeError:
                item["metadata"] = {}
            events.append(item)
        return events

    def summarize_activity(self, events: List[Dict[str, Any]], time_label: str = "recent") -> str:
        if not events:
            return "Mere paas us activity ka reliable record nahi hai."
        descriptions = []
        seen = set()
        for event in reversed(events):
            kind = event["event_type"]
            if kind == "WEBSITE_OPENED":
                item = event.get("title") or event.get("domain") or "website"
                description = f"Chrome mein {item} khola"
            elif kind.startswith("YOUTUBE"):
                item = event.get("title") or "YouTube"
                description = f"YouTube par {item} dekha"
            elif kind == "WHATSAPP_MESSAGE_SENT":
                item = event.get("contact_name") or "contact"
                description = f"WhatsApp par {item} ko message bheja"
            elif kind == "PROJECT_ACTIVITY":
                item = event.get("project_name") or event.get("project_path") or "project"
                description = f"{item} project par kaam kiya"
            elif kind.startswith("FOLDER_"):
                item = event.get("title") or "folder"
                verb = {"FOLDER_CREATED": "banaya", "FOLDER_DELETED": "delete kiya", "FOLDER_RENAMED": "rename kiya", "FOLDER_MOVED": "move kiya", "FOLDER_COPIED": "copy kiya"}.get(kind, "update kiya")
                description = f"{item} folder {verb}"
            elif kind.startswith("FILE_"):
                item = event.get("title") or "file"
                verb = {"FILE_CREATED": "banayi", "FILE_DELETED": "delete ki", "FILE_RENAMED": "rename ki", "FILE_MOVED": "move ki", "FILE_COPIED": "copy ki"}.get(kind, "update ki")
                description = f"{item} file {verb}"
            elif kind == "APPLICATION_OPENED":
                description = f"{event.get('application') or 'app'} use kiya"
            elif kind in ("FILE_CREATED", "FILE_EDITED"):
                description = f"{event.get('title') or 'file'} par kaam kiya"
            else:
                continue
            if description not in seen:
                seen.add(description)
                descriptions.append(description)
        if not descriptions:
            return "Mere paas us activity ka reliable record nahi hai."
        return f"{time_label.capitalize()} activity ke hisaab se aapne " + ", phir ".join(descriptions[:5]) + "."

    def query_memory(self, question: str) -> Dict[str, Any]:
        """Answer a personal-activity question entirely from local events."""
        start_at, end_at, label = self._time_range(question)
        types = self._event_types(question)
        filter_term = None
        for marker in ("github", "youtube", "google", "wikipedia", "amazon", "openai", "raj", "gokul"):
            if marker in _normalise(question):
                filter_term = marker
                break
        events = self.query_events(event_types=types or None, start_at=start_at, end_at=end_at, text_filter=filter_term)
        text = _normalise(question)
        if not events:
            return {"answer": "Mere paas us activity ka reliable record nahi hai.", "events": [], "certain": False}
        # Opening YouTube is observable through the browser tool, but a particular
        # video/song is only recorded when its metadata is actually available.
        # Do not turn a site visit into a fabricated playback record.
        if any(term in text for term in ("youtube", "video", "song", "suna", "सुना")):
            playback = [row for row in events if row["event_type"] in {"YOUTUBE_VIDEO_PLAYED", "YOUTUBE_SONG_PLAYED"}]
            if not playback:
                return {
                    "answer": "Mere paas YouTube kholne ka record hai, lekin specific video ya song ka reliable record nahi hai.",
                    "events": events,
                    "certain": True,
                }
        if "kab" in text or "when" in text or "last time" in text:
            event = events[0]
            stamp = datetime.fromisoformat(event["created_at"]).strftime("%d %b, %I:%M %p")
            item = event.get("title") or event.get("domain") or event.get("application") or event.get("contact_name") or "woh activity"
            return {"answer": f"Mere record ke mutabik aapne {item} {stamp} par use kiya tha.", "events": events[:1], "certain": True}
        if any(term in text for term in ("kya message", "what message")):
            event = next((row for row in events if row["event_type"] == "WHATSAPP_MESSAGE_SENT"), None)
            if event:
                if self.mode == "metadata":
                    return {"answer": f"Record mein {event.get('contact_name') or 'is contact'} ko message bhejne ka time hai, lekin privacy setting metadata hai, isliye content store nahi kiya gaya.", "events": [event], "certain": True}
                summary = event.get("message_summary") or "message summary available nahi hai"
                return {"answer": f"Record ke mutabik {event.get('contact_name') or 'is contact'} ko message: {summary}", "events": [event], "certain": True}
        return {"answer": self.summarize_activity(events, label), "events": events, "certain": True}

    def is_memory_question(self, question: str) -> bool:
        text = _normalise(question)
        signals = (
            "maine", "meri activity", "activity summary", "aaj ka activity", "kal ki activity",
            "recent activity", "recent work", "memory", "tumhe mere baare", "last time",
            "kal kaunsi", "aaj kaunsi", "what did i", "which websites did i", "i opened",
            "kis project", "kis se whatsapp", "maine kya kiya", "aaj kya kiya",
        )
        return any(signal in text for signal in signals)

    def recent_events(self, limit: int = 12) -> List[Dict[str, Any]]:
        return self.query_events(limit=limit)

    def delete_events(self, *, before: Optional[datetime] = None) -> int:
        sql, values = "DELETE FROM activity_events", []
        if before:
            sql += " WHERE created_at < ?"
            values.append(before.astimezone().isoformat())
        with self._lock, self._connect() as connection:
            cursor = connection.execute(sql, values)
            return int(cursor.rowcount)

    def delete_all_memory(self) -> int:
        return self.delete_events()

    def cleanup_old_events(self) -> int:
        if self.retention_days in {"unlimited", "none", "0", ""}:
            return 0
        try:
            days = int(self.retention_days)
        except ValueError:
            days = 90
        if days <= 0:
            return 0
        return self.delete_events(before=_now() - timedelta(days=days))


activity_memory = ActivityMemoryService()
