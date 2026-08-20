"""Central task manager for non-blocking, timeout-aware JARVIS operations."""

import logging
import threading
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from app.config import config

logger = logging.getLogger("JARVIS.TaskManager")


class ManagedTaskState(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"


@dataclass
class ManagedTask:
    """A single tracked JARVIS operation."""

    task_id: str
    description: str
    state: ManagedTaskState = ManagedTaskState.PENDING
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    timeout_seconds: float = 20.0
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    _future: Optional[Future] = None

    @property
    def elapsed(self) -> float:
        start = self.started_at or self.created_at
        end = self.completed_at or time.time()
        return max(0.0, end - start)

    def is_active(self) -> bool:
        return self.state in {
            ManagedTaskState.PENDING,
            ManagedTaskState.RUNNING,
            ManagedTaskState.WAITING_FOR_USER,
        }


class TaskManager:
    """Manages concurrent JARVIS tasks with watchdog, cancellation, and timeouts."""

    # Per-tool task timeouts.  These map onto the config values that actually
    # exist (config.browser_timeout / filesystem_timeout / windows_action_timeout
    # do NOT exist and would crash every plan).  WhatsApp gets a generous window
    # because the full UI chain (launch → search → type → send → verify) is slow.
    _TOOL_TIMEOUTS = {
        "search_web": lambda: float(max(config.task_timeout * 2, 60)),
        "find_and_open_website": lambda: float(max(config.task_timeout * 2, 60)),
        "open_website": lambda: float(max(config.task_timeout * 2, 60)),
        "open_website_in_chrome": lambda: float(max(config.task_timeout * 2, 60)),
        "search_in_chrome": lambda: float(max(config.task_timeout * 2, 60)),
        "search_google": lambda: float(max(config.task_timeout * 2, 60)),
        "navigate_chrome": lambda: float(max(config.task_timeout * 2, 60)),
        "send_whatsapp": lambda: float(max(config.task_timeout * 2, 60)),
        "send_whatsapp_message": lambda: float(max(config.task_timeout * 2, 60)),
        "create_folder": lambda: float(config.action_timeout),
        "delete_folder": lambda: float(config.action_timeout),
        "delete_file": lambda: float(config.action_timeout),
        "find_folder": lambda: float(config.filesystem_search_timeout),
        "find_file": lambda: float(config.filesystem_search_timeout),
        "open_folder_in_vscode": lambda: float(config.action_timeout),
        "open_vscode": lambda: float(config.action_timeout),
        "enable_bluetooth": lambda: float(config.action_timeout),
        "disable_bluetooth": lambda: float(config.action_timeout),
        "bluetooth_on": lambda: float(config.action_timeout),
        "bluetooth_off": lambda: float(config.action_timeout),
        "wifi_on": lambda: float(config.action_timeout),
        "wifi_off": lambda: float(config.action_timeout),
        "get_wifi_status": lambda: float(config.action_timeout),
    }

    def __init__(self, max_workers: int = 3):
        self._lock = threading.RLock()
        self._tasks: Dict[str, ManagedTask] = {}
        self._active_task_id: Optional[str] = None
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="jarvis-task")
        self._watchdog_stop = threading.Event()
        self._watchdog_thread = threading.Thread(target=self._watchdog_loop, daemon=True, name="jarvis-watchdog")
        self._watchdog_thread.start()

    def _timeout_for_tool(self, tool_name: str) -> float:
        getter = self._TOOL_TIMEOUTS.get(tool_name)
        if getter:
            return float(getter())
        return float(config.task_timeout)

    def create_task(self, description: str, timeout_seconds: Optional[float] = None) -> ManagedTask:
        task = ManagedTask(
            task_id=str(uuid.uuid4())[:8],
            description=description,
            timeout_seconds=timeout_seconds or float(config.task_timeout),
        )
        with self._lock:
            self._tasks[task.task_id] = task
        logger.debug("[TASK] Created %s: %s", task.task_id, description)
        return task

    def start_task(self, task: ManagedTask) -> None:
        with self._lock:
            task.state = ManagedTaskState.RUNNING
            task.started_at = time.time()
        logger.debug("[TASK] Started %s", task.task_id)

    def complete_task(self, task: ManagedTask, result: Dict[str, Any]) -> None:
        with self._lock:
            task.state = ManagedTaskState.SUCCESS
            task.completed_at = time.time()
            task.result = result
            if self._active_task_id == task.task_id:
                self._active_task_id = None
        logger.debug("[TASK] Completed %s in %.1fs", task.task_id, task.elapsed)

    def fail_task(self, task: ManagedTask, error: str, result: Optional[Dict[str, Any]] = None) -> None:
        with self._lock:
            task.state = ManagedTaskState.FAILED
            task.completed_at = time.time()
            task.error = error
            task.result = result
            if self._active_task_id == task.task_id:
                self._active_task_id = None
        logger.warning("[TASK] Failed %s: %s", task.task_id, error)

    def timeout_task(self, task: ManagedTask) -> None:
        with self._lock:
            task.state = ManagedTaskState.TIMEOUT
            task.completed_at = time.time()
            task.error = "Task timed out"
            if task._future and not task._future.done():
                task._future.cancel()
            task.cancel_event.set()
            if self._active_task_id == task.task_id:
                self._active_task_id = None
        logger.warning("[TASK] Timed out %s after %.1fs", task.task_id, task.elapsed)

    def cancel_task(self, task: ManagedTask, reason: str = "cancelled") -> None:
        with self._lock:
            if not task.is_active():
                return
            task.state = ManagedTaskState.CANCELLED
            task.completed_at = time.time()
            task.error = reason
            task.cancel_event.set()
            if task._future and not task._future.done():
                task._future.cancel()
            if self._active_task_id == task.task_id:
                self._active_task_id = None
        logger.info("[TASK] Cancelled %s: %s", task.task_id, reason)

    def cancel_active_task(self, reason: str = "superseded by new command") -> Optional[str]:
        """Cancel the currently active task. Returns cancelled task id if any."""
        with self._lock:
            if not self._active_task_id:
                return None
            task = self._tasks.get(self._active_task_id)
            if task and task.is_active():
                self.cancel_task(task, reason)
                return task.task_id
        return None

    def get_active_task(self) -> Optional[ManagedTask]:
        with self._lock:
            if self._active_task_id:
                return self._tasks.get(self._active_task_id)
        return None

    def run_plan(
        self,
        plan: List[Dict[str, Any]],
        execute_fn: Callable[[List[Dict[str, Any]]], Dict[str, Any]],
        description: str = "execute plan",
    ) -> Dict[str, Any]:
        """Run a plan in a background thread with timeout. Cancels any prior active task."""
        self.cancel_active_task()

        primary_tool = plan[0].get("tool", "") if plan else ""
        timeout = self._timeout_for_tool(primary_tool) if primary_tool else config.default_task_timeout

        task = self.create_task(description, timeout_seconds=timeout)
        with self._lock:
            self._active_task_id = task.task_id

        def _worker() -> Dict[str, Any]:
            if task.cancel_event.is_set():
                return {"success": False, "status": "cancelled", "spoken_summary": "Task cancel kar diya.", "response": "Task cancel kar diya."}
            self.start_task(task)
            return execute_fn(plan)

        future = self._executor.submit(_worker)
        task._future = future

        try:
            result = future.result(timeout=timeout)
            if task.cancel_event.is_set() or task.state == ManagedTaskState.CANCELLED:
                return {"success": False, "status": "cancelled", "spoken_summary": "Thik hai, task cancel kar diya.", "response": "Thik hai, task cancel kar diya."}
            if result.get("success"):
                self.complete_task(task, result)
            else:
                self.fail_task(task, result.get("error") or "execution failed", result)
            return result
        except FuturesTimeoutError:
            self.timeout_task(task)
            return {
                "success": False,
                "status": "timeout",
                "spoken_summary": "Ye kaam abhi complete nahi ho paaya. Kya main dobara try karun?",
                "response": "Ye kaam abhi complete nahi ho paaya. Kya main dobara try karun?",
            }
        except Exception as exc:
            self.fail_task(task, str(exc))
            return {
                "success": False,
                "status": "error",
                "spoken_summary": "Kuch gadbad ho gayi. Dobara try karein.",
                "response": "Kuch gadbad ho gayi. Dobara try karein.",
                "error": str(exc),
            }

    def _watchdog_loop(self) -> None:
        """Detects stuck RUNNING tasks and marks them TIMEOUT."""
        while not self._watchdog_stop.is_set():
            try:
                now = time.time()
                with self._lock:
                    for task in list(self._tasks.values()):
                        if task.state != ManagedTaskState.RUNNING:
                            continue
                        if task.started_at and (now - task.started_at) > task.timeout_seconds:
                            logger.warning("[WATCHDOG] Task %s stuck > %.0fs", task.task_id, task.timeout_seconds)
                            self.timeout_task(task)
                # Prune old completed tasks (keep last 50)
                with self._lock:
                    completed = [
                        t for t in self._tasks.values()
                        if t.state in {ManagedTaskState.SUCCESS, ManagedTaskState.FAILED, ManagedTaskState.TIMEOUT, ManagedTaskState.CANCELLED}
                    ]
                    if len(completed) > 50:
                        completed.sort(key=lambda t: t.completed_at or 0)
                        for old in completed[:-50]:
                            self._tasks.pop(old.task_id, None)
            except Exception as exc:
                logger.debug("Watchdog notice: %s", exc)
            self._watchdog_stop.wait(2.0)

    def shutdown(self) -> None:
        self._watchdog_stop.set()
        self.cancel_active_task("shutdown")
        self._executor.shutdown(wait=False, cancel_futures=True)


# Global singleton
task_manager = TaskManager()
