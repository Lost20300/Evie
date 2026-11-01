from ..config import Config
from .files import build_file_tools
from .find import build_find_tools
from .registry import Confirmation, Tool, ToolError, ToolRegistry
from .system import build_system_tools

__all__ = ["Confirmation", "Tool", "ToolError", "ToolRegistry", "build_registry"]


def build_registry(config: Config) -> ToolRegistry:
    tools = (
        build_file_tools(config.files) + build_find_tools(config.files) + build_system_tools(config.system)
    )
    available = {tool.name: tool for tool in tools}
    unknown = set(config.tools.enabled) - set(available)
    if unknown:
        raise ValueError(f"Unknown tools in config.yaml: {', '.join(sorted(unknown))}")
    return ToolRegistry([available[name] for name in config.tools.enabled])
