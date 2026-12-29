"""agent-memory-core: cross-session structured memory.

Pure-Python (stdlib only) core. Stores natural-language facts in SQLite (WAL
mode with foreign keys and busy timeout), auto-extracts entities, and recalls
facts by keyword-overlap relevance with a recency tie-break.

Public API:
    Memory(db_path)
        .add_fact(text, ts=None) -> int
        .recall(query, limit=5, entity=None) -> list[dict]
        .list_facts(limit=50, offset=0) -> list[dict]
        .delete_fact(fact_id) -> bool
        .entities_of(fact_id) -> list[str]
        .close()
"""
from __future__ import annotations

import math
import re
import sqlite3
import threading
import time
from typing import Dict, List, Optional, Sequence

# A "word" token: letters/digits/underscore runs. Used for both query
# tokenization and fact tokenization so overlap scoring is symmetric.
# ASCII behaviour is unchanged. Non-ASCII letters are words too (so "café" or
# "Москва" can be recalled), and each CJK/kana/hangul character is its own
# token because those scripts have no spaces — otherwise such facts were stored
# successfully but could never be recalled.
_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff"
_WORD_RE = re.compile("[%s]|[^\\W%s]+" % (_CJK, _CJK))

# Entity extraction patterns.
_QUOTED_RE = re.compile(r'"([^"]+)"')
_BACKTICK_RE = re.compile(r"`([^`]+)`")
# Capitalized single token; multi-word entities come from quotes.
_CAP_TOKEN_RE = re.compile(r"\b([A-Z][A-Za-z0-9_]*)\b")


def _tokenize(text: str) -> List[str]:
    """Lowercased word tokens for overlap scoring."""
    return [m.group(0).lower() for m in _WORD_RE.finditer(text)]


def _extract_entities(text: str) -> List[str]:
    """Deterministically extract entities, de-duplicated, order-stable.

    Rules:
      - text inside double quotes,
      - text inside backticks,
      - capitalized single tokens.
    Quoted/backticked spans are removed before capitalized-token scanning so a
    capitalized word inside a quote is not double-counted as a bare entity.
    """
    found: List[str] = []
    seen = set()

    def _add(raw: str) -> None:
        cleaned = raw.strip().strip("\"'`.,;:!?()[]{}")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            found.append(cleaned)

    masked = text
    for span in _QUOTED_RE.findall(text):
        _add(span)
    for span in _BACKTICK_RE.findall(text):
        _add(span)
    # Mask the quoted/backticked regions so their internal capitalized words
    # are not re-extracted as standalone entities.
    masked = _QUOTED_RE.sub(" ", masked)
    masked = _BACKTICK_RE.sub(" ", masked)
    for span in _CAP_TOKEN_RE.findall(masked):
        _add(span)
    return found


class Memory:
    """SQLite-backed structured fact store."""

    def __init__(self, db_path: str):
        if not db_path or not isinstance(db_path, str):
            raise ValueError("db_path must be a non-empty string")
        self.db_path = db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            try:
                cur = self._conn.cursor()
                cur.execute("PRAGMA foreign_keys = ON")
                cur.execute("PRAGMA busy_timeout = 5000")
                cur.execute("PRAGMA journal_mode = WAL")
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS facts (
                        id   INTEGER PRIMARY KEY AUTOINCREMENT,
                        text TEXT NOT NULL,
                        ts   REAL NOT NULL
                    )
                    """
                )
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS entities (
                        fact_id INTEGER NOT NULL,
                        entity  TEXT NOT NULL,
                        FOREIGN KEY (fact_id) REFERENCES facts(id) ON DELETE CASCADE
                    )
                    """
                )
                # Upgrade legacy non-expression index if present.
                cur.execute(
                    "SELECT sql FROM sqlite_master "
                    "WHERE type = 'index' AND name = 'idx_entities_lower'"
                )
                existing_idx = cur.fetchone()
                if existing_idx is not None:
                    idx_sql = (existing_idx["sql"] or "").lower()
                    if "lower(entity)" not in idx_sql:
                        cur.execute("DROP INDEX idx_entities_lower")
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS idx_entities_lower "
                    "ON entities (LOWER(entity))"
                )
                cur.execute(
                    "CREATE INDEX IF NOT EXISTS idx_entities_fact_id "
                    "ON entities (fact_id)"
                )
                self._conn.commit()
            except sqlite3.Error as exc:
                raise RuntimeError(f"Failed to initialize schema: {exc}") from exc

    def _batch_entities(self, fact_ids: Sequence[int]) -> Dict[int, List[str]]:
        """Fetch entities for multiple facts in a single SQL query."""
        if not fact_ids:
            return {}
        placeholders = ",".join("?" for _ in fact_ids)
        cur = self._conn.cursor()
        cur.execute(
            f"SELECT fact_id, entity FROM entities "
            f"WHERE fact_id IN ({placeholders}) ORDER BY fact_id, rowid",
            tuple(int(fid) for fid in fact_ids),
        )
        mapping: Dict[int, List[str]] = {int(fid): [] for fid in fact_ids}
        for row in cur.fetchall():
            mapping.setdefault(int(row["fact_id"]), []).append(row["entity"])
        return mapping

    def add_fact(self, text: str, ts: Optional[float] = None) -> int:
        """Store a fact, auto-extract entities, return the new fact id."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("fact text must be a non-empty string")
        if ts is None:
            ts = time.time()
        elif isinstance(ts, bool):
            raise ValueError("ts must be a number")
        try:
            ts = float(ts)
        except (TypeError, ValueError) as exc:
            raise ValueError("ts must be a number") from exc
        if not math.isfinite(ts):
            # NaN is stored by SQLite as NULL (misleading constraint error) and
            # inf/NaN break the deterministic recency ordering.
            raise ValueError("ts must be a finite number")

        with self._lock:
            try:
                cur = self._conn.cursor()
                cur.execute(
                    "INSERT INTO facts (text, ts) VALUES (?, ?)", (text, ts)
                )
                fact_id = cur.lastrowid
                extracted = _extract_entities(text)
                if extracted:
                    cur.executemany(
                        "INSERT INTO entities (fact_id, entity) VALUES (?, ?)",
                        [(fact_id, entity) for entity in extracted],
                    )
                self._conn.commit()
                return int(fact_id)
            except sqlite3.Error as exc:
                self._conn.rollback()
                raise RuntimeError(f"Failed to add fact: {exc}") from exc

    def entities_of(self, fact_id: int) -> List[str]:
        """Return the extracted entities for one fact, insertion order."""
        if isinstance(fact_id, bool) or not isinstance(fact_id, int):
            raise ValueError("fact_id must be an integer")
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                "SELECT entity FROM entities WHERE fact_id = ? ORDER BY rowid",
                (fact_id,),
            )
            return [row["entity"] for row in cur.fetchall()]

    def delete_fact(self, fact_id: int) -> bool:
        """Delete a fact and its associated entities. Returns True if deleted."""
        if isinstance(fact_id, bool) or not isinstance(fact_id, int):
            raise ValueError("fact_id must be an integer")
        with self._lock:
            try:
                cur = self._conn.cursor()
                cur.execute("DELETE FROM entities WHERE fact_id = ?", (fact_id,))
                cur.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
                deleted = cur.rowcount > 0
                self._conn.commit()
                return deleted
            except sqlite3.Error as exc:
                self._conn.rollback()
                raise RuntimeError(f"Failed to delete fact: {exc}") from exc

    def list_facts(self, limit: int = 50, offset: int = 0) -> List[dict]:
        """List stored facts ordered newest-first with pagination."""
        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise ValueError("offset must be a non-negative integer")

        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                "SELECT id, text, ts FROM facts ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            )
            rows = cur.fetchall()
            if not rows:
                return []
            ids = [int(row["id"]) for row in rows]
            entities_by_fact = self._batch_entities(ids)
            return [
                {
                    "id": int(row["id"]),
                    "text": row["text"],
                    "ts": float(row["ts"]),
                    "entities": entities_by_fact.get(int(row["id"]), []),
                }
                for row in rows
            ]

    def recall(
        self,
        query: str,
        limit: int = 5,
        entity: Optional[str] = None,
    ) -> List[dict]:
        """Recall facts ranked by keyword overlap, recency tie-break."""
        if not isinstance(query, str):
            raise ValueError("query must be a string")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        if entity is not None and not isinstance(entity, str):
            raise ValueError("entity must be a string or None")

        query_tokens = set(_tokenize(query))
        if not query_tokens:
            return []

        with self._lock:
            cur = self._conn.cursor()
            if entity is not None:
                # Case-insensitive entity filter backed by idx_entities_lower.
                cur.execute(
                    """
                    SELECT DISTINCT f.id, f.text, f.ts
                    FROM facts f
                    JOIN entities e ON e.fact_id = f.id
                    WHERE LOWER(e.entity) = LOWER(?)
                    """,
                    (entity,),
                )
            else:
                cur.execute("SELECT id, text, ts FROM facts")
            rows = cur.fetchall()

            scored = []
            for row in rows:
                fact_tokens = set(_tokenize(row["text"]))
                score = len(query_tokens & fact_tokens)
                if score <= 0:
                    continue
                scored.append(
                    {
                        "id": int(row["id"]),
                        "text": row["text"],
                        "ts": float(row["ts"]),
                        "score": score,
                    }
                )

            # score desc, ts desc, id desc — fully deterministic.
            scored.sort(key=lambda r: (r["score"], r["ts"], r["id"]), reverse=True)
            top = scored[:limit]
            if not top:
                return []

            entities_by_fact = self._batch_entities([item["id"] for item in top])
            for item in top:
                item["entities"] = entities_by_fact.get(item["id"], [])
            return top

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass

    def __enter__(self) -> "Memory":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
