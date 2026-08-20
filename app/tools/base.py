from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
from dataclasses import dataclass, field
import time


@dataclass
class ToolResult:
    """Standardized result format for all JARVIS tools."""
    success: bool
    message: str
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    duration_ms: float = 0.0
    verified: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "message": self.message,
            "data": self.data,
            "error": self.error,
            "duration_ms": self.duration_ms,
            "verified": self.verified,
        }


class BaseTool(ABC):
    """Abstract base class for all JARVIS tools."""

    name: str
    description: str
    parameters: Dict[str, Any]  # JSON schema parameters
    is_dangerous: bool = False

    @abstractmethod
    def execute(self, **kwargs) -> ToolResult:
        """Executes the tool logic and returns a ToolResult."""
        pass

    def run(self, **kwargs) -> ToolResult:
        """Executes the tool with performance timing and error handling."""
        start_time = time.time()
        try:
            result = self.execute(**kwargs)
            result.duration_ms = round((time.time() - start_time) * 1000, 2)
            return result
        except Exception as e:
            duration = round((time.time() - start_time) * 1000, 2)
            return ToolResult(
                success=False,
                message=f"Tool {self.name} failed: {str(e)}",
                error=str(e),
                duration_ms=duration,
                verified=False,
            )

    def verify(self, result: ToolResult) -> bool:
        """Optional post-execution verification hook."""
        return result.success
