"""The index database. Every table here is a cache — deleting the file loses no knowledge.

Two text surfaces: the active surface (default retrieval) and the history surface (only
`--as-of` reads it). A row in records exists for invalid files too,
so supersede chains resolve without touching the tree.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from .paths import StoreLayout

SURFACE_ACTIVE = "chunks"
SURFACE_HISTORY = "history"

SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS files (
        path TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        indexed_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS records (
        name TEXT PRIMARY KEY,
        path TEXT NOT NULL,
        type TEXT NOT NULL,
        abstract TEXT NOT NULL,
        created TEXT NOT NULL,
        updated TEXT NOT NULL,
        valid_from TEXT NOT NULL,
        invalid_at TEXT,
        superseded_by TEXT,
        weight REAL NOT NULL,
        author TEXT NOT NULL,
        links TEXT NOT NULL,
        provenance TEXT NOT NULL
    )
    """,
    # Every reindexed or removed file is looked up by path; without this each lookup scans the
    # table (about 0.7 s at 52k records), so removing 5.7k files held the store lock for an hour.
    "CREATE INDEX IF NOT EXISTS records_path ON records(path)",
    f"""
    CREATE VIRTUAL TABLE IF NOT EXISTS {SURFACE_ACTIVE} USING fts5(
        name UNINDEXED,
        kind UNINDEXED,
        anchor UNINDEXED,
        heading,
        text
    )
    """,
    f"""
    CREATE VIRTUAL TABLE IF NOT EXISTS {SURFACE_HISTORY} USING fts5(
        name UNINDEXED,
        kind UNINDEXED,
        anchor UNINDEXED,
        heading,
        text
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS vector_files (
        path TEXT PRIMARY KEY,
        content_hash TEXT NOT NULL,
        model TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS vector_chunks (
        path TEXT NOT NULL,
        chunk_index INTEGER NOT NULL,
        name TEXT NOT NULL,
        kind TEXT NOT NULL,
        anchor TEXT NOT NULL,
        heading TEXT NOT NULL,
        embedding BLOB NOT NULL,
        PRIMARY KEY(path, chunk_index)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS access_log (
        at TEXT NOT NULL,
        name TEXT NOT NULL,
        query TEXT NOT NULL,
        kind TEXT NOT NULL,
        agent TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS index_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
)


class Database:
    def __init__(self, layout: StoreLayout):
        self._layout = layout

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self._layout.index_dir.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self._layout.index_db)
        connection.row_factory = sqlite3.Row
        try:
            columns = connection.execute("PRAGMA table_info(records)").fetchall()
            if any(column["name"] == "status" for column in columns):
                connection.execute("ALTER TABLE records DROP COLUMN status")
            connection.execute("DROP TABLE IF EXISTS raw_chunks")
            for statement in SCHEMA:
                connection.execute(statement)
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def drop(self) -> None:
        self._layout.index_db.unlink(missing_ok=True)
