"""Automation helpers for JARVIS task execution."""

__all__ = ["ActionVerifier", "ErrorRecoveryEngine", "TaskExecutor"]


def __getattr__(name: str):
    if name == "ActionVerifier":
        from app.automation.verifier import ActionVerifier
        return ActionVerifier
    if name == "ErrorRecoveryEngine":
        from app.automation.recovery import ErrorRecoveryEngine
        return ErrorRecoveryEngine
    if name == "TaskExecutor":
        from app.automation.executor import TaskExecutor
        return TaskExecutor
    raise AttributeError(name)
