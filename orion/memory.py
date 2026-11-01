"""Evie's long-term memory: one SQLite file on this computer, nothing else.

Python does all the writing, using only what Jean said himself. The LLM can read
its memory but has no way to change it, so a planted line in a document can
never end up saved and come back in every future conversation.
"""

import re
import sqlite3
from datetime import datetime
from pathlib import Path

from .config import PROJECT_ROOT, MemoryConfig
from .wake import normalize

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS facts (
    id INTEGER PRIMARY KEY,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""
MAX_LINE_CHARS = 300
MAX_FACT_CHARS = 300

_START = r"^\s*(?:(?:hey|ok|okay|salut|dis)\s+)?(?:evie\s*[,:]?\s*)?(?:(?:please|s'il te pla[iî]t)\s*,?\s*)?"
REMEMBER = re.compile(
    _START + r"(?:remember|don['’]t forget|do not forget|keep in mind|retiens|souviens-toi|"
    r"rappelle-toi|n['’]oublie pas|garde en t[eê]te|garde en m[eé]moire|m[eé]morise|note)\b"
    r"\s*[,:]?\s*(?:that\s+|de\s+|que\s+|qu['’])?(.+)$",
    re.IGNORECASE,
)
REMEMBER_AFTER = re.compile(
    r"^(.+?)\s*[,.;:-]\s*(?:please\s+)?(?:remember that|keep that in mind|hang on to that|hold on to that|"
    r"don['’]t forget that|retiens[- ](?:le|[çc]a)|garde[- ](?:le|[çc]a)|note[- ](?:le|[çc]a)|"
    r"n['’]oublie pas [çc]a)\b.*$",
    re.IGNORECASE,
)
FORGET = re.compile(_START + r"(?:forget|oublie)\b\s*(?:about\s+|that\s+|que\s+|qu['’])?(.+)$", re.IGNORECASE)

# Too common to tell two messages apart, so they can't count as a match.
STOP_WORDS = {
    "what", "when", "where", "which", "with", "that", "this", "have", "your", "about", "from",
    "tell", "does", "know", "there", "they", "were", "will", "would", "could", "should", "just",
    "pour", "dans", "avec", "mais", "quoi", "comment", "quand", "quel", "quelle", "quels", "cette",
    "c'est", "est-ce", "sont", "etre", "avoir", "plus", "tout", "tous", "fait", "faire", "comme",
    "evie",
}


def timestamp() -> str:
    return datetime.now().strftime("%A %d %B %Y, %H:%M")


def keywords(text: str) -> list[str]:
    return [
        word for word in dict.fromkeys(re.findall(r"[\w'-]+", normalize(text)))
        if len(word) > 3 and word not in STOP_WORDS
    ]


def like_patterns(words: list[str]) -> list[str]:
    """Makes words safe for SQL's LIKE, where % and _ are wildcards."""
    return [
        "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        for word in words
    ]


def mentions(text: str, fact: str) -> bool:
    words = keywords(fact)
    return bool(words) and all(word in normalize(text) for word in words)


def parse_remember(text: str) -> str | None:
    """The fact in "retiens que ...". A question like "remember my exam?" isn't a request."""
    if text.strip().endswith("?"):
        return None
    match = REMEMBER.match(text.strip()) or REMEMBER_AFTER.match(text.strip())
    return match.group(1).strip(" .,!:;")[:MAX_FACT_CHARS] or None if match else None


def parse_forget(text: str) -> str | None:
    match = FORGET.match(text.strip())
    if not match or text.strip().endswith("?"):
        return None
    return match.group(1).strip(" .,!:;") or None


class Memory:
    def __init__(self, config: MemoryConfig):
        self.recent_messages = config.recent_messages
        self.db = sqlite3.connect(PROJECT_ROOT / Path(config.path))
        # Lets a search for "ecole" find "école", which SQL's LIKE can't do alone.
        self.db.create_function("plain", 1, normalize)
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def add_fact(self, text: str) -> None:
        with self.db:
            self.db.execute("INSERT INTO facts (text, created_at) VALUES (?, ?)", (text, timestamp()))

    def facts(self) -> list[tuple[int, str]]:
        return self.db.execute("SELECT id, text FROM facts ORDER BY id").fetchall()

    def forget_fact(self, fact_id: int) -> None:
        row = self.db.execute("SELECT text FROM facts WHERE id = ?", (fact_id,)).fetchone()
        with self.db:
            self.db.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
        if row:
            self.scrub(row[0])

    def scrub(self, fact: str) -> None:
        """Deletes the messages that mention a fact, or she could still bring it back."""
        words = keywords(fact)
        if not words:
            return
        condition = " AND ".join("plain(content) LIKE ? ESCAPE '\\'" for _ in words)
        with self.db:
            self.db.execute(f"DELETE FROM messages WHERE {condition}", like_patterns(words))

    def best_fact(self, description: str) -> tuple[int, str] | None:
        """The saved fact sharing the most words with what Jean described."""
        wanted = set(keywords(description))
        scored = [(len(wanted & set(keywords(text))), number, text) for number, text in self.facts()]
        scored = [row for row in scored if row[0] > 0]
        if not scored:
            return None
        _, number, text = max(scored)
        return number, text

    def log_exchange(self, question: str, reply: str) -> None:
        """Only what was said is kept. File contents and command output are not."""
        now = timestamp()
        with self.db:
            self.db.executemany(
                "INSERT INTO messages (role, content, created_at) VALUES (?, ?, ?)",
                [("user", question, now), ("assistant", reply, now)],
            )

    def recent(self) -> list[tuple[str, str, str]]:
        rows = self.db.execute(
            "SELECT role, content, created_at FROM messages ORDER BY id DESC LIMIT ?",
            (self.recent_messages,),
        ).fetchall()
        return rows[::-1]

    def search(self, query: str, limit: int = 3) -> list[tuple[str, str, str]]:
        """A keyword version of RAG's retrieval step, over messages she no longer has in mind.

        Messages sharing the most words with the query come first, newest first on a tie.
        """
        words = keywords(query)
        if not words:
            return []
        score = " + ".join("(plain(content) LIKE ? ESCAPE '\\')" for _ in words)
        patterns = like_patterns(words)
        return self.db.execute(
            f"SELECT role, content, created_at FROM messages "
            f"WHERE ({score}) > 0 AND id <= (SELECT COALESCE(MAX(id), 0) FROM messages) - ? "
            f"ORDER BY ({score}) DESC, id DESC LIMIT ?",
            (*patterns, self.recent_messages, *patterns, limit),
        ).fetchall()

    def wipe(self) -> None:
        with self.db:
            self.db.execute("DELETE FROM messages")
            self.db.execute("DELETE FROM facts")
        # DELETE only hides rows; VACUUM really removes them from the file.
        self.db.execute("VACUUM")


def format_message(role: str, content: str, created_at: str, user_name: str, name: str) -> str:
    speaker = user_name if role == "user" else name
    return f"[{created_at}] {speaker}: {content[:MAX_LINE_CHARS]}"
