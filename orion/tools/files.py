"""read_document and list_files, the two read-only tools of milestone 1."""

import fnmatch
import os
from datetime import datetime
from itertools import islice
from pathlib import Path

import docx
import pymupdf
import pptx
from pydantic import BaseModel, Field

from ..config import FilesConfig
from .registry import Tool, ToolError, as_data

MAX_TEXT_FILE_BYTES = 200 * 1024 * 1024
MAX_SCANNED_ENTRIES = 200_000


class ReadDocumentArgs(BaseModel):
    path: str = Field(description="Path to the file, for example ~/Desktop/report.pdf")
    offset: int = Field(0, ge=0, description="Character to start from, for long documents")


class ListFilesArgs(BaseModel):
    path: str = Field("~", description="Folder to list, for example ~/Desktop")
    pattern: str = Field("*", description="Name filter, for example *.pdf")
    recursive: bool = Field(False, description="Also search inside subfolders")


def resolve_allowed(raw_path: str, allowed: list[Path]) -> Path:
    """Turn a path from the LLM into a real path, refusing anything outside the allowlist."""
    path = Path(os.path.expandvars(raw_path)).expanduser()
    if not path.is_absolute():
        path = Path.home() / path
    # resolve() collapses ".." and follows links, so neither can escape the allowlist.
    path = path.resolve()
    if not any(path.is_relative_to(root) for root in allowed):
        raise ToolError(f"{path} is outside the allowed folders.")
    return path


def read_pdf(path: Path) -> str:
    with pymupdf.open(path) as pdf:
        if pdf.needs_pass:
            raise ToolError(f"{path.name} is password protected.")
        return "\n".join(
            f"[Page {number}]\n{page.get_text()}" for number, page in enumerate(pdf, 1)
        )


def read_docx(path: Path) -> str:
    document = docx.Document(path)
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        parts += [" | ".join(cell.text for cell in row.cells) for row in table.rows]
    return "\n".join(parts)


def read_pptx(path: Path) -> str:
    parts = []
    for number, slide in enumerate(pptx.Presentation(path).slides, 1):
        parts.append(f"[Slide {number}]")
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                parts.append(shape.text_frame.text)
            if shape.has_table:
                parts += [
                    " | ".join(cell.text for cell in row.cells) for row in shape.table.rows
                ]
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            parts.append(f"Speaker notes: {slide.notes_slide.notes_text_frame.text}")
    return "\n".join(parts)


def read_text(path: Path) -> str:
    if path.stat().st_size > MAX_TEXT_FILE_BYTES:
        raise ToolError(f"{path.name} is too large to read.")
    data = path.read_bytes()
    if b"\0" in data[:4096]:
        raise ToolError(f"{path.name} is a binary file, not a readable document.")
    return data.decode("utf-8", errors="replace")


READERS = {".pdf": read_pdf, ".docx": read_docx, ".pptx": read_pptx}


def format_entry(path: Path, label: str) -> str:
    try:
        info = path.stat()
    except OSError:
        return f"?     {label}"
    modified = datetime.fromtimestamp(info.st_mtime).strftime("%Y-%m-%d %H:%M")
    if path.is_dir():
        return f"DIR   {label}/  (modified {modified})"
    return f"FILE  {label}  ({info.st_size / 1024:.0f} KB, modified {modified})"


def build_file_tools(config: FilesConfig) -> list[Tool]:
    allowed = [Path(folder).resolve() for folder in config.allowed_folders]

    def read_document(args: ReadDocumentArgs) -> str:
        path = resolve_allowed(args.path, allowed)
        if not path.is_file():
            raise ToolError(f"{path} does not exist or is not a file.")
        text = READERS.get(path.suffix.lower(), read_text)(path)
        if not text.strip():
            raise ToolError(f"{path.name} has no extractable text. It may be a scanned document.")
        end = min(args.offset + config.max_read_chars, len(text))
        header = f"{path} (characters {args.offset}-{end} of {len(text)})"
        if end < len(text):
            header += f". Call again with offset={end} to read more"
        return as_data(f"{header}\n\n{text[args.offset:end]}")

    def walk(root: Path, pattern: str, recursive: bool):
        if not recursive:
            for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
                if fnmatch.fnmatch(entry.name.lower(), pattern.lower()):
                    yield entry
            return
        scanned = 0
        for folder, subfolders, filenames in os.walk(root):
            for name in subfolders + filenames:
                scanned += 1
                if scanned > MAX_SCANNED_ENTRIES:
                    return
                if fnmatch.fnmatch(name.lower(), pattern.lower()):
                    yield Path(folder) / name

    def list_files(args: ListFilesArgs) -> str:
        root = resolve_allowed(args.path, allowed)
        if not root.is_dir():
            raise ToolError(f"{root} does not exist or is not a folder.")
        # Take one extra entry to know whether the listing was cut off.
        entries = list(
            islice(walk(root, args.pattern, args.recursive), config.max_list_entries + 1)
        )
        cut_off = len(entries) > config.max_list_entries
        lines = [
            format_entry(entry, str(entry.relative_to(root)))
            for entry in entries[: config.max_list_entries]
        ]
        if not lines:
            return f"No entries in {root} match '{args.pattern}'."
        if cut_off:
            lines.append(f"(stopped at {config.max_list_entries} entries; narrow the search)")
        return f"{root}\n" + "\n".join(lines)

    return [
        Tool(
            "read_document",
            "Read the text of a PDF, Word, PowerPoint or plain text file.",
            ReadDocumentArgs,
            read_document,
        ),
        Tool(
            "list_files",
            "List files and folders, or search for files by name.",
            ListFilesArgs,
            list_files,
        ),
    ]
