import logging
import inspect
from typing import Dict, Any, List, Optional, Type
from app.tools.base import BaseTool, ToolResult
from app.config import config

logger = logging.getLogger("JARVIS.Tools")


class ToolRegistry:
    """Central registry and executor for all JARVIS tools."""

    def __init__(self):
        self._tools: Dict[str, BaseTool] = {}

    def register(self, tool: BaseTool):
        """Registers a BaseTool instance."""
        if not isinstance(tool, BaseTool):
            raise TypeError(f"Expected BaseTool instance, got {type(tool)}")
        self._tools[tool.name] = tool
        logger.info(f"Registered tool: {tool.name}")

    def get_tool(self, name: str) -> Optional[BaseTool]:
        return self._tools.get(name)

    def list_tools(self) -> List[str]:
        return list(self._tools.keys())

    def get_schemas(self) -> List[Dict[str, Any]]:
        """Returns JSON schema definitions for all registered tools."""
        schemas = []
        for name, tool in self._tools.items():
            schemas.append({
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                }
            })
        return schemas

    def execute_tool(
        self,
        name: str,
        args: Dict[str, Any],
        skip_safety_check: bool = False
    ) -> ToolResult:
        """Executes a registered tool with error handling, retries, and safety checks."""
        tool = self.get_tool(name)
        if not tool:
            return ToolResult(
                success=False,
                message=f"Unknown tool: '{name}'",
                error="ToolNotFound",
            )

        # Dangerous action safety check
        if tool.is_dangerous and config.require_confirmation_for_dangerous and not skip_safety_check:
            return ToolResult(
                success=False,
                message=f"Action '{name}' is potentially destructive and requires explicit confirmation.",
                error="ConfirmationRequired",
                data={"requires_confirmation": True, "tool": name, "args": args},
            )

        # Retry loop
        retries = max(1, config.max_tool_retries)
        last_result: Optional[ToolResult] = None

        for attempt in range(1, retries + 1):
            try:
                result = tool.run(**args)
                if result.success:
                    # Run post-execution verification
                    verified = tool.verify(result)
                    result.verified = verified
                    return result
                last_result = result
            except Exception as e:
                logger.error(f"Error executing {name} (attempt {attempt}/{retries}): {e}")
                last_result = ToolResult(
                    success=False,
                    message=f"Error executing {name}: {str(e)}",
                    error=str(e),
                )

        return last_result or ToolResult(
            success=False,
            message=f"Tool {name} failed after {retries} attempts.",
            error="MaxRetriesExceeded",
        )


# Global registry instance
tool_registry = ToolRegistry()
