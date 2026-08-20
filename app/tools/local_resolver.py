"""Central local-first target resolver for files, folders, apps, and projects."""

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import config
from app.tools.apps import KNOWN_APPS, OpenApplicationTool
from app.tools.filesystem import (
    find_files_by_name,
    find_folders_by_name,
    known_locations,
    resolve_location,
)

logger = logging.getLogger("JARVIS.LocalResolver")

TARGET_TYPES = {"FILE", "FOLDER", "APPLICATION", "PROJECT", "WORKSPACE"}


def resolve_local_target(
    name: str,
    target_type: str = "FOLDER",
    scope: Optional[str] = None,
    current_location: Optional[str] = None,
    max_results: int = 5,
) -> Dict[str, Any]:
    """Search configured local directories before any online fallback.

    Returns:
        {
            "found": bool,
            "matches": [...],
            "best_match": {...} | None,
            "target_type": str,
            "environment": "LOCAL",
            "search_scope": [...],
        }
    """
    query = (name or "").strip()
    ttype = (target_type or "FOLDER").upper()
    if ttype not in TARGET_TYPES:
        ttype = "FOLDER"

    if not query and ttype != "APPLICATION":
        return _empty_result(ttype)

    search_scope = _build_scope(scope, current_location)

    if config.debug:
        logger.info(
            "[LOCAL SEARCH] name=%r type=%s scope=%s",
            query, ttype, [str(s) for s in search_scope],
        )

    matches: List[Dict[str, Any]] = []

    if ttype in {"FOLDER", "PROJECT", "WORKSPACE"}:
        matches = find_folders_by_name(
            query,
            scope=scope,
            current_location=current_location,
            max_results=max_results,
        )
        for m in matches:
            m["target_type"] = "FOLDER"

    elif ttype == "FILE":
        matches = find_files_by_name(
            query,
            scope=scope,
            current_location=current_location,
            max_results=max_results,
        )
        for m in matches:
            m["target_type"] = "FILE"

    elif ttype == "APPLICATION":
        app_match = _resolve_application(query)
        if app_match:
            matches = [app_match]

    if matches:
        best = matches[0]
        if config.debug:
            logger.info("[LOCAL SEARCH] Found: %s", best.get("path") or best.get("name"))
        return {
            "found": True,
            "matches": matches,
            "best_match": best,
            "target_type": ttype,
            "environment": "LOCAL",
            "search_scope": [str(p) for p in search_scope],
        }

    if config.debug:
        logger.info("[LOCAL SEARCH] Not found locally: %r", query)
    return {
        "found": False,
        "matches": [],
        "best_match": None,
        "target_type": ttype,
        "environment": "LOCAL",
        "search_scope": [str(p) for p in search_scope],
    }


def classify_open_intent(text: str) -> Dict[str, Any]:
    """Determine whether an 'open X' request should be LOCAL, ONLINE, or UNKNOWN."""
    lowered = (text or "").casefold()
    if any(w in lowered for w in ("website", "online", "internet", "google par", "chrome mein")):
        return {"environment": "ONLINE", "reason": "explicit_online"}
    if any(w in lowered for w in ("wifi", "bluetooth", "folder", "file", "desktop", "documents", "downloads")):
        return {"environment": "LOCAL", "reason": "explicit_local"}
    return {"environment": "UNKNOWN", "reason": "needs_resolution"}


def _build_scope(scope: Optional[str], current_location: Optional[str]) -> List[Path]:
    if scope:
        resolved = resolve_location(scope, current_location)
        return [resolved] if resolved else list(known_locations().values())[:3]
    roots = list(known_locations().values())[:3]
    if current_location:
        current = resolve_location(current_location)
        if current and current not in roots:
            roots.insert(0, current)
    return roots


def _resolve_application(name: str) -> Optional[Dict[str, Any]]:
    query = (name or "").casefold().strip()
    if not query:
        return None
    for app_key, app_data in KNOWN_APPS.items():
        names = [app_key] + app_data.get("names", [])
        for alias in names:
            if query == alias or query in alias or alias in query:
                return {
                    "name": app_data.get("display_name", app_key),
                    "path": app_key,
                    "app_key": app_key,
                    "target_type": "APPLICATION",
                    "score": 1.0,
                    "location": "System",
                }
    return None


def _empty_result(target_type: str) -> Dict[str, Any]:
    return {
        "found": False,
        "matches": [],
        "best_match": None,
        "target_type": target_type,
        "environment": "LOCAL",
        "search_scope": [],
    }
