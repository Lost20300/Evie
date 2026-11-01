"""find_file and run_file: locating anything on the computer, and starting it."""

import os
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from ..config import FilesConfig
from ..file_index import FileIndex
from .files import resolve_allowed
from .registry import Confirmation, Tool, ToolError, as_data

# Files that run code when opened, as opposed to files that open in an app.
EXECUTABLE = {
    ".exe", ".bat", ".cmd", ".com", ".msi", ".msp", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf",
    ".wsh", ".scr", ".hta", ".reg", ".lnk", ".url", ".jar", ".pif", ".cpl", ".py", ".pyw", ".msc",
    ".msix", ".appx", ".application", ".appref-ms", ".scf", ".ws", ".wsc", ".sct", ".shs", ".ins", ".xll",
}


class FindFileArgs(BaseModel):
    query: str = Field(description="Words in the file's name, for example 'budget pdf'")


class RunFileArgs(BaseModel):
    path: str = Field(description="The full path of the file to open or run")


def is_executable(path: str) -> bool:
    return Path(path).suffix.lower() in EXECUTABLE


def build_find_tools(config: FilesConfig) -> list[Tool]:
    allowed = [Path(folder).resolve() for folder in config.allowed_folders]
    index = FileIndex(config)

    def find_file(args: FindFileArgs) -> str:
        if index.age_seconds() is None:
            raise ToolError("The file index is still being built. Use list_files for now.")
        rows, total = index.search(args.query)
        if not rows:
            return f"No file with '{args.query}' in its name."
        lines = [
            f"{path}  ({size / 1024:.0f} KB, modified {datetime.fromtimestamp(modified):%Y-%m-%d})"
            for path, size, modified in rows
        ]
        shown = f"Showing {len(rows)} of {total} matches" if total > len(rows) else f"{total} matches"
        return as_data(f"{shown}:\n" + "\n".join(lines))

    def run_file(args: RunFileArgs) -> str:
        path = resolve_allowed(args.path, allowed)
        if not path.is_file():
            raise ToolError(f"{path} does not exist or is not a file.")
        os.startfile(path)
        return f"Started {path}."

    def confirm_run(args: RunFileArgs) -> Confirmation | None:
        # A document only opens. A program can do anything, so it runs unasked only
        # if Jean named it himself, and a program he didn't name needs the keyboard.
        if not is_executable(args.path):
            return None
        path = Path(args.path)
        return Confirmation(f"Run file: {args.path}", True, path.name, unless_said=path.stem)

    return [
        Tool(
            "find_file",
            "Find where a file is, anywhere on this computer, from words in its name.",
            FindFileArgs,
            find_file,
        ),
        Tool(
            "run_file",
            "Open a file on the user's screen, or run it. Use this whenever they say open, run or launch "
            "a file: reading it yourself opens nothing for them. If it needs their OK, the computer "
            "asks, so never ask them yourself.",
            RunFileArgs,
            run_file,
            confirm_run,
        ),
    ]
