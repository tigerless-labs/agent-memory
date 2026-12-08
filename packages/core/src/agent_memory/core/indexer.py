"""Truth → projection. Incremental by content hash, read only for files modified since the
index last read them; a full rebuild is the same code path."""

from __future__ import annotations

import dataclasses
import datetime as dt
import os
import pathlib

from . import chunking
from . import record as record_module
from .clock import Clock
from .database import Database
from .embeddings import Embedder
from .errors import ValidationError
from .manifest import IndexMeta, Manifest, content_hash
from .paths import StoreLayout
from .record import MemoryRecord
from .schema import SchemaRegistry
from .search_index import SearchIndex
from .tokenization import TOKENIZER_ASCII
from .vector_index import VectorIndex


@dataclasses.dataclass(frozen=True)
class IndexReport:
    reindexed: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    unreadable: tuple[str, ...] = ()
    dangling_links: tuple[tuple[str, str], ...] = ()

    def is_empty(self) -> bool:
        return not (self.reindexed or self.removed)


class Indexer:
    def __init__(
        self, layout: StoreLayout, clock: Clock | None = None, embedder: Embedder | None = None
    ):
        self._layout = layout
        self._config = layout.config
        self._clock = clock or Clock()
        self._database = Database(layout)
        self._schemas = SchemaRegistry(layout)
        self._embedder = embedder

    def sync(self) -> IndexReport:
        if self._tokenizer_drifted():
            self._database.drop()
        # Wall time, not the injected clock: it is compared with file mtimes, and a write
        # landing after this instant is re-read by the next sync.
        started = dt.datetime.now(dt.UTC).isoformat()
        with self._database.connect() as connection:
            manifest = Manifest(connection, self._config.index.hash_prefix_length)
            present = self._present_hashes(manifest)
            index = SearchIndex(connection, self._config.index.tokenizer)
            IndexMeta(connection).set_tokenizer(self._config.index.tokenizer)
            delta = manifest.diff(present)
            unreadable: list[str] = []
            reindexed: list[str] = []
            for relative in delta.touched:
                path = self._layout.root / relative
                record = self._load(path)
                index.remove_path(relative)
                if record is None:
                    manifest.forget(relative)
                    unreadable.append(relative)
                    continue
                index.upsert(record, chunking.chunks(record, self._config), relative)
                manifest.record(relative, record.name, present[relative], started)
                reindexed.append(relative)
            for relative in delta.removed:
                index.remove_path(relative)
                manifest.forget(relative)
            if self._config.index.vector_enabled:
                assert self._embedder is not None
                self._sync_vectors(connection, present, self._embedder)
            dangling = self._dangling_links(index)
        return IndexReport(
            reindexed=tuple(reindexed),
            removed=delta.removed,
            unreadable=tuple(unreadable),
            dangling_links=dangling,
        )

    def _sync_vectors(self, connection, present: dict[str, str], embedder: Embedder) -> None:
        vectors = VectorIndex(connection, embedder, self._config.index.vector_model)
        memory_paths = present
        known = vectors.known()
        for relative in sorted(set(known) - set(memory_paths)):
            vectors.remove_path(relative)
        for relative, digest in sorted(memory_paths.items()):
            if known.get(relative) == (digest, self._config.index.vector_model):
                continue
            record = self._load(self._layout.root / relative)
            if record is not None:
                vectors.upsert(relative, digest, record, chunking.chunks(record, self._config))
            else:
                vectors.remove_path(relative)

    def rebuild(self) -> IndexReport:
        self._database.drop()
        return self.sync()

    def _tokenizer_drifted(self) -> bool:
        """A changed tokenizer means the FTS projection is stale even though file hashes are not."""
        if not self._layout.index_db.exists():
            return False
        with self._database.connect() as connection:
            stored = IndexMeta(connection).tokenizer()
        if stored is None:
            return self._config.index.tokenizer != TOKENIZER_ASCII
        return stored != self._config.index.tokenizer

    def _present_hashes(self, manifest: Manifest) -> dict[str, str]:
        """A file not modified since the index read it keeps its recorded hash: hashing every
        file on every write held the store lock for seconds.

        shortcut: an edit that keeps an older mtime (cp -p, a restored backup) stays unseen
        until `mem rebuild`; store a size or inode beside the hash if that ever matters."""
        known = manifest.known()
        read_at = {
            path: dt.datetime.fromisoformat(at).timestamp()
            for path, at in manifest.indexed_at().items()
        }
        prefix = len(str(self._layout.root)) + 1
        present: dict[str, str] = {}
        for path in self._layout.truth_files():
            relative = str(path)[prefix:].replace(os.sep, "/")
            seen = read_at.get(relative)
            if seen is not None and relative in known and path.stat().st_mtime <= seen:
                present[relative] = known[relative]
                continue
            present[relative] = content_hash(
                path.read_text(encoding="utf-8"), self._config.index.hash_prefix_length
            )
        return present

    def _load(self, path: pathlib.Path) -> MemoryRecord | None:
        type_name = self._layout.type_of(path)
        if type_name is None:
            return None
        try:
            record = MemoryRecord.from_file(path)
            record_module.validate(record, self._config, self._schemas.get(type_name))
        except ValidationError:
            return None
        if record.type != type_name:
            return None
        return record

    def _dangling_links(self, index: SearchIndex) -> tuple[tuple[str, str], ...]:
        rows = index.rows()
        known = {row["name"] for row in rows}
        dangling: list[tuple[str, str]] = []
        for row in rows:
            for link in str(row["links"]).split(","):
                target = link.strip()
                if target and target not in known:
                    dangling.append((str(row["name"]), target))
        return tuple(sorted(dangling))
