"""梗词侦察兵 — 本地词库（SQLite）。

四张表：
  jargon_cache     — 自动搜索命中并落库的词条
  jargon_miss      — 搜索无结果的词，记录重试次数
  jargon_manual    — 手动维护的词条，优先级最高
  jargon_blocklist — 拉黑名单：WebUI 删除自动词条时写入，搜索/同步不再自动录入
"""

from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


_lock = threading.Lock()
_DDL = """
CREATE TABLE IF NOT EXISTS jargon_cache (
    term        TEXT PRIMARY KEY,
    meaning     TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL,
    hit_count   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS jargon_miss (
    term            TEXT PRIMARY KEY,
    search_count    INTEGER NOT NULL DEFAULT 1,
    last_searched   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS jargon_manual (
    term        TEXT PRIMARY KEY,
    meaning     TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS jargon_blocklist (
    term        TEXT PRIMARY KEY,
    created_at  INTEGER NOT NULL
);
"""

# 旧库迁移：给 jargon_cache 补校验状态列（review: '' 未校验 / approved 通过 / rejected 存疑）
_MIGRATIONS = [
    "ALTER TABLE jargon_cache ADD COLUMN review TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE jargon_cache ADD COLUMN review_note TEXT NOT NULL DEFAULT ''",
]


@dataclass
class JargonEntry:
    term: str
    meaning: str
    source: str = ""
    is_manual: bool = False
    review: str = ""        # '' 未校验 / approved 通过 / rejected 存疑
    review_note: str = ""


class JargonDB:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._path = str(db_path)
        with _lock:
            conn = sqlite3.connect(self._path)
            conn.executescript(_DDL)
            for stmt in _MIGRATIONS:
                try:
                    conn.execute(stmt)
                except sqlite3.OperationalError:
                    pass  # 列已存在
            conn.commit()
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn

    # ── 查询 ────────────────────────────────────────────────────────────────

    def lookup(self, term: str) -> Optional[JargonEntry]:
        """按优先级返回：manual > cache。找不到返回 None。"""
        key = term.strip().lower()
        with _lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT term, meaning, note FROM jargon_manual WHERE lower(term)=?", (key,)
                ).fetchone()
                if row:
                    return JargonEntry(term=row["term"], meaning=row["meaning"],
                                       source="手动词库", is_manual=True)
                row = conn.execute(
                    "SELECT term, meaning, source, review, review_note FROM jargon_cache WHERE lower(term)=?", (key,)
                ).fetchone()
                if row:
                    conn.execute(
                        "UPDATE jargon_cache SET hit_count=hit_count+1 WHERE lower(term)=?", (key,)
                    )
                    conn.commit()
                    return JargonEntry(
                        term=row["term"], meaning=row["meaning"], source=row["source"],
                        review=row["review"], review_note=row["review_note"],
                    )
            finally:
                conn.close()
        return None

    def get_miss_count(self, term: str) -> int:
        key = term.strip().lower()
        with _lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT search_count FROM jargon_miss WHERE lower(term)=?", (key,)
                ).fetchone()
                return row["search_count"] if row else 0
            finally:
                conn.close()

    # ── 写入 ────────────────────────────────────────────────────────────────

    def save_cache(self, term: str, meaning: str, source: str = "",
                   review: str = "", review_note: str = "") -> None:
        if self.is_blocklisted(term):
            return
        now = int(time.time())
        with _lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO jargon_cache(term, meaning, source, created_at, hit_count, review, review_note) "
                    "VALUES(?,?,?,?,0,?,?) ON CONFLICT(term) DO UPDATE SET meaning=excluded.meaning, "
                    "source=excluded.source, review=excluded.review, review_note=excluded.review_note",
                    (term.strip(), meaning.strip(), source.strip(), now,
                     review.strip(), review_note.strip()),
                )
                # 搜到了，清除 miss 记录
                conn.execute("DELETE FROM jargon_miss WHERE lower(term)=?", (term.strip().lower(),))
                conn.commit()
            finally:
                conn.close()

    def upsert_cache_many(self, items, source: str = "") -> None:
        """批量写入词条（词库同步用），单事务。items: [(term, meaning)]。拉黑词自动跳过。"""
        now = int(time.time())
        with _lock:
            conn = self._connect()
            try:
                blocked = {
                    r["term"].lower()
                    for r in conn.execute("SELECT term FROM jargon_blocklist").fetchall()
                }
                conn.executemany(
                    "INSERT INTO jargon_cache(term, meaning, source, created_at, hit_count) "
                    "VALUES(?,?,?,?,0) ON CONFLICT(term) DO UPDATE SET meaning=excluded.meaning, "
                    "source=excluded.source",
                    [
                        (t.strip(), m.strip(), source, now)
                        for t, m in items
                        if t.strip().lower() not in blocked
                    ],
                )
                conn.commit()
            finally:
                conn.close()

    def terms_with_source(self, source: str) -> dict:
        """返回指定来源的全部词条 {term: meaning}（词库同步用）。"""
        with _lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT term, meaning FROM jargon_cache WHERE source=?", (source,)
                ).fetchall()
                return {r["term"]: r["meaning"] for r in rows}
            finally:
                conn.close()

    def record_miss(self, term: str) -> int:
        """记录未命中，返回累计次数。"""
        now = int(time.time())
        key = term.strip().lower()
        with _lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT search_count FROM jargon_miss WHERE lower(term)=?", (key,)
                ).fetchone()
                if row:
                    new_count = row["search_count"] + 1
                    conn.execute(
                        "UPDATE jargon_miss SET search_count=?, last_searched=? WHERE lower(term)=?",
                        (new_count, now, key),
                    )
                else:
                    new_count = 1
                    conn.execute(
                        "INSERT INTO jargon_miss(term, search_count, last_searched) VALUES(?,1,?)",
                        (term.strip(), now),
                    )
                conn.commit()
                return new_count
            finally:
                conn.close()

    def save_manual(self, term: str, meaning: str, note: str = "") -> None:
        now = int(time.time())
        with _lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO jargon_manual(term, meaning, note, created_at) VALUES(?,?,?,?) "
                    "ON CONFLICT(term) DO UPDATE SET meaning=excluded.meaning, note=excluded.note",
                    (term.strip(), meaning.strip(), note.strip(), now),
                )
                conn.commit()
            finally:
                conn.close()

    def delete_cache(self, term: str) -> None:
        with _lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM jargon_cache WHERE lower(term)=?", (term.strip().lower(),))
                conn.commit()
            finally:
                conn.close()

    def delete_miss(self, term: str) -> None:
        with _lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM jargon_miss WHERE lower(term)=?", (term.strip().lower(),))
                conn.commit()
            finally:
                conn.close()

    def delete_manual(self, term: str) -> None:
        with _lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM jargon_manual WHERE lower(term)=?", (term.strip().lower(),))
                conn.commit()
            finally:
                conn.close()

    # ── 拉黑名单 ─────────────────────────────────────────────────────────────

    def is_blocklisted(self, term: str) -> bool:
        key = term.strip().lower()
        with _lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT 1 FROM jargon_blocklist WHERE lower(term)=?", (key,)
                ).fetchone()
                return row is not None
            finally:
                conn.close()

    def delete_cache_and_block(self, term: str) -> None:
        """删除自动词条并拉黑：之后搜索与词库同步都不会再自动录入该词。"""
        now = int(time.time())
        key = term.strip().lower()
        with _lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM jargon_cache WHERE lower(term)=?", (key,))
                conn.execute("DELETE FROM jargon_miss WHERE lower(term)=?", (key,))
                row = conn.execute(
                    "SELECT term FROM jargon_blocklist WHERE lower(term)=?", (key,)
                ).fetchone()
                if row is None:
                    conn.execute(
                        "INSERT INTO jargon_blocklist(term, created_at) VALUES(?,?)",
                        (term.strip(), now),
                    )
                conn.commit()
            finally:
                conn.close()

    def remove_blocklist(self, term: str) -> None:
        """解除拉黑，允许重新自动录入。"""
        with _lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM jargon_blocklist WHERE lower(term)=?", (term.strip().lower(),))
                conn.commit()
            finally:
                conn.close()

    def set_review(self, term: str, review: str, note: str = "") -> None:
        """人工改判校验状态（approved / rejected），不改动释义本身。"""
        key = term.strip().lower()
        assert review in ("approved", "rejected")
        with _lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE jargon_cache SET review=?, review_note=? WHERE lower(term)=?",
                    (review, note.strip(), key),
                )
                conn.commit()
            finally:
                conn.close()

    # ── WebUI 列表查询 ───────────────────────────────────────────────────────

    def list_cache(self, limit: int = 200) -> list[dict]:
        with _lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT term, meaning, source, created_at, hit_count, review, review_note "
                    "FROM jargon_cache ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def list_miss(self, limit: int = 200) -> list[dict]:
        with _lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT term, search_count, last_searched FROM jargon_miss "
                    "ORDER BY search_count DESC LIMIT ?", (limit,)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def list_manual(self, limit: int = 200) -> list[dict]:
        with _lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT term, meaning, note, created_at FROM jargon_manual "
                    "ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def list_blocklist(self, limit: int = 200) -> list[dict]:
        with _lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT term, created_at FROM jargon_blocklist "
                    "ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()
