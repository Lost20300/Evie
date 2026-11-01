"""Knows where every file is: an index of names and locations, never of contents.

Walking a whole drive is too slow to do for each question, so it happens in the
background and questions search the saved result instead.
"""

import os
import sqlite3
import threading
import time
from pathlib import Path

from .config import PROJECT_ROOT, FilesConfig
from .wake import normalize

INDEX_FILE = PROJECT_ROOT / "file_index.sqlite"
BATCH_SIZE = 5000
CHECK_EVERY_SECONDS = 600
SCHEMA = """
CREATE TABLE files (path TEXT NOT NULL, plain_name TEXT NOT NULL, size INTEGER, modified REAL);
CREATE TABLE info (built_at REAL NOT NULL);
"""


class FileIndex:
    def __init__(self, config: FilesConfig, path: Path = INDEX_FILE):
        self.roots = config.allowed_folders
        self.max_age_seconds = config.index_hours * 3600
        self.path = path

    def _walk(self):
        for root in self.roots:
            # Folders Windows won't let her read are skipped, not fatal.
            for folder, _, names in os.walk(os.path.normpath(root)):
                for name in names:
                    full = os.path.join(folder, name)
                    try:
                        info = os.stat(full, follow_symlinks=False)
                    except OSError:
                        continue
                    yield full, normalize(name), info.st_size, info.st_mtime

    def build(self) -> int:
        """Writes a new index beside the old one and swaps them, so search never stops."""
        fresh = self.path.with_suffix(".new")
        fresh.unlink(missing_ok=True)
        database = sqlite3.connect(fresh)
        database.executescript(SCHEMA)
        count = 0
        batch = []
        for row in self._walk():
            batch.append(row)
            if len(batch) >= BATCH_SIZE:
                database.executemany("INSERT INTO files VALUES (?, ?, ?, ?)", batch)
                count += len(batch)
                batch = []
        database.executemany("INSERT INTO files VALUES (?, ?, ?, ?)", batch)
        count += len(batch)
        database.execute("INSERT INTO info VALUES (?)", (time.time(),))
        database.commit()
        database.close()
        os.replace(fresh, self.path)
        return count

    def age_seconds(self) -> float | None:
        if not self.path.exists():
            return None
        database = sqlite3.connect(self.path)
        try:
            row = database.execute("SELECT built_at FROM info").fetchone()
        except sqlite3.DatabaseError:
            return None
        finally:
            database.close()
        return time.time() - row[0] if row else None

    def search(self, query: str, limit: int = 15) -> tuple[list[tuple[str, int, float]], int]:
        """Files whose name has every word. His own folders first, then the newest."""
        words = [word for word in normalize(query).split() if word]
        if not words or not self.path.exists():
            return [], 0
        where = " AND ".join("plain_name LIKE ? ESCAPE '\\'" for _ in words)
        patterns = [
            "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            for word in words
        ]
        home = str(Path.home()).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        database = sqlite3.connect(self.path)
        try:
            total = database.execute(f"SELECT COUNT(*) FROM files WHERE {where}", patterns).fetchone()[0]
            # AppData is inside his home folder, but it's program data, not his files.
            rows = database.execute(
                f"SELECT path, size, modified FROM files WHERE {where} "
                "ORDER BY (path LIKE ? ESCAPE '\\' AND path NOT LIKE '%\\AppData\\%') DESC, "
                "(path LIKE '%\\AppData\\%') ASC, modified DESC LIMIT ?",
                (*patterns, home, limit),
            ).fetchall()
        finally:
            database.close()
        return rows, total

    def keep_fresh(self) -> None:
        def loop() -> None:
            while True:
                age = self.age_seconds()
                if age is None or age > self.max_age_seconds:
                    try:
                        self.build()
                    except (OSError, sqlite3.Error) as e:
                        print(f"\nFile index error: {e}", flush=True)
                time.sleep(CHECK_EVERY_SECONDS)

        threading.Thread(target=loop, daemon=True).start()
