"""The single write path (Invariant 2). Every adapter, and Manage itself, enters here.

A write names a type and fills that type's fields; the store derives the path (ADR-008),
decides update versus replacement (ADR-009), and reprojects. Nothing here deletes a file.
"""

from __future__ import annotations

import dataclasses
import hashlib
import os
import pathlib
import tempfile

from . import chunking, memory_md, observation, placement, timestamp
from . import record as record_module
from . import trace as trace_module
from .access_log import KIND_READ, AccessEntry, AccessLog
from .archive import Archive
from .clock import Clock
from .config import Config, resolve_store_root
from .database import Database
from .embeddings import Embedder, create_embedder
from .errors import FieldError, NotFoundError, ValidationError
from .indexer import Indexer, IndexReport
from .locking import store_lock
from .paths import StoreLayout
from .record import MemoryRecord
from .schema import MODE_ADD_ONLY, SOURCE_MENU, MemorySchema, SchemaRegistry, source_of
from .search_index import SearchIndex
from .sessions import Message, parse_pointer, resolve

LEVEL_ABSTRACT = "abstract"
LEVEL_OUTLINE = "outline"
LEVEL_FULL = "full"
FIRST_SUCCESSOR_ORDINAL = 2
LEVELS = (LEVEL_ABSTRACT, LEVEL_OUTLINE, LEVEL_FULL)
UNKNOWN_AGENT = "unknown"

RECORD_FIELDS = frozenset(
    {
        "abstract",
        "type",
        "fields",
        "body",
        "name",
        "author",
        "links",
        "valid_from",
        "provenance",
        "weight",
        "supersedes",
        "create_group",
    }
)
UPDATABLE_IN_PLACE = ("abstract", "links", "weight", "provenance")


@dataclasses.dataclass(frozen=True)
class Rejected:
    index: int
    errors: list[FieldError]

    def as_dict(self) -> dict[str, object]:
        return {"index": self.index, "errors": [error.as_dict() for error in self.errors]}


@dataclasses.dataclass(frozen=True)
class _Prepared:
    candidate: MemoryRecord
    target: pathlib.Path
    moved_from: pathlib.Path | None
    predecessor: MemoryRecord | None


class _WriteNames:
    """Resolve names against the current batch's Markdown, ahead of the projection."""

    def __init__(self, store: Store):
        self.store = store
        self.schemas: dict[str, MemorySchema] | None = None
        self.key_by_name: dict[str, tuple[str, ...]] = {}
        self.paths_by_key: dict[tuple[str, ...], dict[str, pathlib.Path | None]] = {}
        self.ordinals: dict[str, int] = {}

    @staticmethod
    def _key(schema: MemorySchema, fields: dict[str, str]) -> tuple[str, ...]:
        return (schema.type, *(fields.get(k, "").lower() for k in schema.key))

    def remember(self, record: MemoryRecord) -> None:
        if self.schemas is None:
            return
        if old := self.key_by_name.get(record.name):
            del self.paths_by_key[old][record.name]
        schema = self.schemas.get(record.type)
        key = self._key(schema, record.fields) if schema else (record.type,)
        self.key_by_name[record.name] = key
        paths = self.paths_by_key.setdefault(key, {})
        paths[record.name] = record.path if record.is_active() else None

    def resolve(
        self, schema: MemorySchema, placed: placement.Placement, *, successor: bool
    ) -> placement.Placement:
        if self.schemas is None:
            self.schemas = self.store.schemas.load()
            for record in self.store.records(include_invalid=True):
                self.remember(record)

        matches = self.paths_by_key.get(self._key(schema, placed.fields))
        if matches and not successor:
            active = [(name, path) for name, path in matches.items() if path is not None]
            if len(active) != 1:
                raise ValidationError([FieldError("name", "key has no unique active memory")])
            name, path = active[0]
            return dataclasses.replace(
                placed, name=name, relative_path=path.relative_to(self.store.root)
            )

        limit = self.store.config.storage.slug_max_length
        ordinal = self.ordinals.get(placed.name, FIRST_SUCCESSOR_ORDINAL)
        name = placed.name
        target = self.store.root / placed.relative_path
        while name in self.key_by_name or target.with_stem(name).exists():
            suffix = f"-{ordinal}"
            stem = placed.name[: max(0, limit - len(suffix))].rstrip("-")
            if not stem:
                raise ValidationError([FieldError("name", "no room for a distinct name")])
            name = stem + suffix
            self.ordinals[placed.name] = ordinal
            ordinal += 1
        return dataclasses.replace(
            placed, name=name, relative_path=placed.relative_path.with_stem(name)
        )


@dataclasses.dataclass(frozen=True)
class BatchResult:
    written: list[MemoryRecord]
    rejected: list[Rejected]

    def as_dict(self) -> dict[str, object]:
        return {
            "written": [
                {"name": record.name, "path": str(record.path), "updated": record.updated}
                for record in self.written
            ],
            "rejected": [item.as_dict() for item in self.rejected],
        }


@dataclasses.dataclass(frozen=True)
class ReadResult:
    record: MemoryRecord
    level: str
    text: str
    outline: tuple[str, ...]


class Store:
    def __init__(
        self,
        root: str | pathlib.Path | None = None,
        config: Config | None = None,
        clock: Clock | None = None,
        agent: str = UNKNOWN_AGENT,
        embedder: Embedder | None = None,
    ):
        self.root = resolve_store_root(root)
        self.config = config or Config.load(self.root)
        self.config.validate_index()
        self.layout = StoreLayout(self.root, self.config)
        self.clock = clock or Clock()
        self.agent = agent
        self.archive = Archive(self.layout, self.clock)
        self.schemas = SchemaRegistry(self.layout)
        if self.config.index.vector_enabled and embedder is None:
            embedder = create_embedder(self.config.index.vector_model)
        self.embedder = embedder
        self._indexer = Indexer(self.layout, self.clock, embedder)
        self._database = Database(self.layout)

    def init(self) -> StoreLayout:
        self.layout.ensure()
        self.schemas.ensure_factory()
        if not (self.root / "config.toml").exists():
            self.config.save(self.root)
        self._indexer.sync()
        return self.layout

    def record(self, **spec: object) -> MemoryRecord:
        """One memory. A batch of one, so there is exactly one way into the store."""
        result = self.record_many([spec])
        if result.rejected:
            raise ValidationError(result.rejected[0].errors)
        return result.written[0]

    def record_many(self, specs: list[dict[str, object]]) -> BatchResult:
        """Many memories, one lock and one projection.

        A host pays a turn per tool call, so writing one memory per call taxes exactly the
        hosts with the tightest turn budgets. Batching removes that tax and costs the store
        nothing: each record is prepared and persisted exactly as a single write would be,
        and only the projection is shared.
        """
        self.layout.ensure()
        self.schemas.ensure_factory()
        written: list[MemoryRecord] = []
        rejected: list[Rejected] = []
        snapshots: dict[pathlib.Path, bytes | None] = {}
        if not specs:
            return BatchResult(written=written, rejected=rejected)
        with store_lock(self.layout):
            names = _WriteNames(self)
            try:
                for index, spec in enumerate(specs):
                    try:
                        record, changed = self._write_one(_known_fields(spec), names)
                        written.append(record)
                        for path, original in changed.items():
                            snapshots.setdefault(path, original)
                    except ValidationError as error:
                        rejected.append(Rejected(index=index, errors=list(error.errors)))
                self._project()
            except Exception:
                self._restore_files(snapshots)
                self._project()
                raise
        return BatchResult(written=written, rejected=rejected)

    def check_many(self, specs: list[object]) -> list[Rejected]:
        """The rejections record_many would report, without writing anything.

        Each item is prepared by the same code the write uses, so a check and a write can
        only disagree where siblings in one batch interact or the store changes in between."""
        rejected: list[Rejected] = []
        names = _WriteNames(self)
        for index, spec in enumerate(specs):
            try:
                self._prepare(_known_fields(spec), archive_excerpts=False, names=names)
            except ValidationError as error:
                rejected.append(Rejected(index=index, errors=list(error.errors)))
        return rejected

    def _write_one(
        self, spec: dict[str, object], names: _WriteNames | None = None
    ) -> tuple[MemoryRecord, dict[pathlib.Path, bytes | None]]:
        """One malformed item is one rejection: a batch is many memories, and the rest of
        them reaching disk is what keeps a single stray key from costing a conversation."""
        prepared = self._prepare(spec, archive_excerpts=True, names=names or _WriteNames(self))
        record, changed = self._persist(prepared)
        if names is not None:
            names.remember(record)
            if prepared.predecessor is not None:
                names.remember(prepared.predecessor)
        return record, changed

    def _prepare(
        self, spec: dict[str, object], *, archive_excerpts: bool, names: _WriteNames
    ) -> _Prepared:
        schema = self.schemas.require(str(spec.get("type") or ""))
        if not str(spec.get("abstract") or "").strip():
            raise ValidationError([FieldError("abstract", "required")])
        now = self.clock.timestamp()
        valid_from = str(spec.get("valid_from") or "") or None
        if valid_from and not timestamp.is_valid(valid_from):
            raise ValidationError(
                [FieldError("valid_from", "must be an ISO 8601 day or zone-aware instant")]
            )
        placed = placement.resolve(
            schema,
            _as_mapping(spec.get("fields")),
            self.config,
            self.layout.groups_of(schema.type),
            valid_from=valid_from,
            now=now,
            name=str(spec["name"]) if spec.get("name") else None,
            create_group=bool(spec.get("create_group")),
            fallback=str(spec.get("abstract") or "") or None,
        )
        supersedes = str(spec.get("supersedes") or "") or None
        implicit = not spec.get("name") and (schema.mode != MODE_ADD_ONLY or bool(supersedes))
        if implicit:
            placed = names.resolve(schema, placed, successor=bool(supersedes))
        target = self.root / placed.relative_path
        if self.layout.type_of(target) != schema.type:
            raise ValidationError([FieldError("path", "memory must belong to this store")])
        existing = self._at(target)
        moved_from: pathlib.Path | None = None
        if existing is None and not implicit:
            elsewhere = self.find(placed.name)
            if elsewhere is not None and elsewhere.path is not None:
                existing = elsewhere
                if schema.mode != MODE_ADD_ONLY:
                    moved_from = elsewhere.path
        if existing is not None and schema.mode == MODE_ADD_ONLY:
            placed = dataclasses.replace(
                placed,
                name=f"{placed.name}-{self.clock.stamp().lower()}",
                relative_path=placed.relative_path.with_name(
                    f"{placed.name}-{self.clock.stamp().lower()}{placed.relative_path.suffix}"
                ),
            )
            target = self.root / placed.relative_path
            existing = None
        elif existing is not None and not existing.is_active():
            raise ValidationError(
                [FieldError("name", f"{existing.name} is invalid; supersede it instead")]
            )

        weight = spec.get("weight")
        try:
            parsed_weight = float(str(weight)) if weight is not None else self.config.weight.initial
        except ValueError as error:
            raise ValidationError([FieldError("weight", "must be a number")]) from error
        candidate = MemoryRecord(
            name=placed.name,
            abstract=str(spec.get("abstract") or "").strip(),
            type=schema.type,
            author=str(spec.get("author") or self.agent),
            created=existing.created if existing else now,
            updated=now,
            body=str(spec.get("body") or ""),
            valid_from=valid_from or (existing.valid_from if existing else now),
            weight=parsed_weight,
            links=[str(link) for link in _as_sequence(spec.get("links"))],
            provenance=list(existing.provenance) if existing else [],
            fields=dict(placed.fields),
            path=target,
        )
        if existing is not None and supersedes is None:
            self._enforce_update_only(existing, candidate)
        record_module.validate(candidate, self.config, schema)
        record_module.canonicalise_dates(candidate)
        self._validate_links(candidate, existing, replace_links=spec.get("links") is not None)
        predecessor = self._predecessor(candidate, supersedes)

        for excerpt in _as_sequence(spec.get("provenance")):
            item = str(excerpt)
            if parse_pointer(item) is None and not archive_excerpts:
                continue
            pointer = self._store_provenance(candidate.name, item)
            if pointer not in candidate.provenance:
                candidate.provenance.append(pointer)
        self._reject_facts_dated_after_their_evidence(candidate)
        if predecessor is not None and predecessor.path is not None:
            record_module.invalidate(predecessor, candidate.valid_from or now, candidate.name)
            predecessor.updated = now
            record_module.validate(predecessor, self.config, self.schemas.get(predecessor.type))
        return _Prepared(candidate, target, moved_from, predecessor)

    def _persist(
        self, prepared: _Prepared
    ) -> tuple[MemoryRecord, dict[pathlib.Path, bytes | None]]:
        candidate, target = prepared.candidate, prepared.target
        moved_from, predecessor = prepared.moved_from, prepared.predecessor
        changed_paths = {target}
        if moved_from is not None:
            changed_paths.add(moved_from)
        if predecessor is not None and predecessor.path is not None:
            changed_paths.add(predecessor.path)
        snapshots = {path: path.read_bytes() if path.exists() else None for path in changed_paths}
        try:
            payload = candidate.to_text().encode("utf-8")
            self._replace_file(target, payload)
            if moved_from is not None and moved_from != target:
                moved_from.unlink(missing_ok=True)
            if predecessor is not None and predecessor.path is not None:
                self._replace_file(predecessor.path, predecessor.to_text().encode("utf-8"))
        except Exception:
            self._restore_files(snapshots)
            raise
        candidate.source_hash = hashlib.sha256(payload).hexdigest()
        return candidate, snapshots

    def _enforce_update_only(self, existing: MemoryRecord, candidate: MemoryRecord) -> None:
        """An in-place write may change how a fact is described, never the fact itself."""
        if candidate.body.strip() and candidate.body.strip() != existing.body.strip():
            raise ValidationError(
                [FieldError("body", "the fact changed: write a successor with supersedes")]
            )
        if not candidate.body.strip():
            candidate.body = existing.body
        if not candidate.links:
            candidate.links = list(existing.links)

    def _store_provenance(self, name: str, item: str) -> str:
        if parse_pointer(item) is not None:
            return item.strip()
        stored = self.archive.append_provenance(name, item, source=self.agent)
        return stored.relative_to(self.root).as_posix()

    def _reject_facts_dated_after_their_evidence(self, record: MemoryRecord) -> None:
        """A fact cannot hold from later than the conversation that stated it."""
        if not record.valid_from:
            return
        stated = [message.at for message in self.trace_record(record) if message.at]
        if not stated:
            return
        latest = max(timestamp.parse(at) for at in stated)
        if timestamp.parse(record.valid_from) > latest:
            raise ValidationError(
                [FieldError("valid_from", "later than the messages this memory cites")]
            )

    def trace(self, name: str, pointer: str | None = None) -> list[Message]:
        """Read cited messages without changing the store; legacy list return type."""
        return [
            message
            for evidence in self.trace_evidence(name, pointer).evidence
            for message in evidence.messages
        ]

    def trace_evidence(self, name: str, pointer: str | None = None) -> trace_module.TraceResult:
        # find() opens/initializes SQLite. Trace must also work with a missing index and
        # must not record access, so use the same truth-file fallback without the cache.
        current = self._at(self._scan_for(name))
        if current is None:
            raise NotFoundError(f"no memory named {name}")
        return trace_module.read(self.layout, current, pointer)

    def trace_record(self, record: MemoryRecord) -> list[Message]:
        messages: list[Message] = []
        for item in record.provenance:
            pointer = parse_pointer(item)
            if pointer is not None:
                messages.extend(resolve(self.layout, pointer, strict=False))
        return messages

    def _predecessor(self, candidate: MemoryRecord, supersedes: str | None) -> MemoryRecord | None:
        if not supersedes:
            return None
        if supersedes == candidate.name:
            raise ValidationError([FieldError("supersedes", "cannot supersede itself")])
        found = self.find(supersedes)
        if found is None:
            raise NotFoundError(f"no memory named {supersedes}")
        if not found.is_active():
            raise ValidationError([FieldError("supersedes", f"{supersedes} is already invalid")])
        return found

    def correct(
        self,
        name: str,
        abstract: str | None = None,
        body: str | None = None,
        supersede_with: str | None = None,
        links: list[str] | None = None,
        valid_from: str | None = None,
        provenance: list[str] | None = None,
        expected_source_hash: str | None = None,
        expected_successor_hash: str | None = None,
    ) -> MemoryRecord:
        with store_lock(self.layout):
            current = self.find(name)
            if current is None or current.path is None:
                raise NotFoundError(f"no memory named {name}")
            if not current.is_active():
                raise ValidationError(
                    [FieldError("status", "correction requires an active memory")]
                )
            self._require_source_hash(current, expected_source_hash)
            now = self.clock.timestamp()
            if supersede_with:
                successor = self.find(supersede_with)
                if successor is None:
                    raise NotFoundError(f"no memory named {supersede_with}")
                if not successor.is_active():
                    raise ValidationError(
                        [FieldError("supersede_with", "successor must be active")]
                    )
                self._require_source_hash(successor, expected_successor_hash)
                record_module.invalidate(current, successor.valid_from or now, supersede_with)
            if abstract is not None:
                current.abstract = abstract.strip()
            if body is not None:
                current.body = body
            if links is not None:
                current.links = list(links)
            if valid_from is not None:
                current.valid_from = valid_from
            current.updated = now
            return self._write_locked(
                current, replace_links=links is not None, provenance=provenance
            )

    def delete(self, name: str, *, expected_source_hash: str | None = None) -> MemoryRecord:
        """End the current interval while retaining the file for historical reads."""
        with store_lock(self.layout):
            current = self.find(name)
            if current is None or current.path is None:
                raise NotFoundError(f"no memory named {name}")
            self._require_source_hash(current, expected_source_hash)
            if not current.is_active():
                return current
            now = self.clock.timestamp()
            record_module.invalidate(current, now)
            current.updated = now
            return self._write_locked(current)

    def supersede(
        self,
        old: str,
        new: str,
        *,
        expected_source_hash: str | None = None,
        expected_successor_hash: str | None = None,
    ) -> MemoryRecord:
        return self.correct(
            old,
            supersede_with=new,
            expected_source_hash=expected_source_hash,
            expected_successor_hash=expected_successor_hash,
        )

    def merge_exact_duplicate(
        self, duplicate: MemoryRecord, keeper: MemoryRecord, at: str
    ) -> MemoryRecord | None:
        """Invalidate ``duplicate`` into ``keeper`` under one writer lock, after
        revalidating the keeper against the live store.

        Manage picks the keeper from a snapshot taken before any lock. If the
        keeper was deleted, superseded or otherwise invalidated between that
        snapshot and this write, invalidating the duplicate anyway would orphan
        its content into a dead name — both records gone while each looked
        individually consistent. The stale-write detection in ``_write_locked``
        cannot catch this: it only guards the file being written, here the
        duplicate. Re-finding the keeper inside the same lock closes the
        window; a keeper that no longer reads back active makes the merge a
        no-op (returns ``None``) so a later pass can re-group the duplicate."""
        with store_lock(self.layout):
            fresh = self.find(keeper.name)
            if fresh is None or not fresh.is_active():
                return None
            record_module.invalidate(duplicate, at, keeper.name)
            return self._write_locked(duplicate)

    def merge(
        self,
        names: list[str],
        abstract: str,
        body: str,
        name: str | None = None,
        *,
        expected_source_hashes: dict[str, str] | None = None,
    ) -> MemoryRecord:
        """Create one current memory and end its sources in a single locked transaction."""
        if len(names) < len(("first", "second")) or len(names) != len(set(names)):
            raise ValidationError([FieldError("names", "merge needs distinct sources")])
        with store_lock(self.layout):
            sources = [self.find(source) for source in names]
            if any(source is None or not source.is_active() for source in sources):
                raise ValidationError([FieldError("names", "sources must be active memories")])
            active = [source for source in sources if source is not None]
            for source in active:
                self._require_source_hash(source, (expected_source_hashes or {}).get(source.name))
            if len({source.type for source in active}) != 1:
                raise ValidationError([FieldError("type", "merge sources must share a type")])
            keeper = active[0]
            target_name = name or f"{keeper.name}-merged"
            if self.find(target_name) is not None:
                raise ValidationError([FieldError("name", "merge target already exists")])
            links = sorted({link for source in active for link in source.links} - set(names))
            snapshots: dict[pathlib.Path, bytes | None] = {}
            try:
                merged, changed = self._write_one(
                    {
                        "name": target_name,
                        "type": keeper.type,
                        "fields": dict(keeper.fields),
                        "abstract": abstract,
                        "body": body,
                        "links": links,
                        "weight": max(source.weight for source in active),
                        "create_group": True,
                    }
                )
                snapshots.update(changed)
                merged.provenance = list(
                    dict.fromkeys(pointer for source in active for pointer in source.provenance)
                )
                assert merged.path is not None
                payload = merged.to_text().encode("utf-8")
                self._replace_file(merged.path, payload)
                merged.source_hash = hashlib.sha256(payload).hexdigest()
                now = merged.valid_from or self.clock.timestamp()
                for source in active:
                    assert source.path is not None
                    snapshots.setdefault(source.path, source.path.read_bytes())
                    record_module.invalidate(source, now, merged.name)
                    source.updated = self.clock.timestamp()
                    record_module.validate(source, self.config, self.schemas.get(source.type))
                    self._replace_file(source.path, source.to_text().encode("utf-8"))
                self._project()
            except Exception:
                self._restore_files(snapshots)
                self._project()
                raise
            return merged

    @staticmethod
    def _require_source_hash(record: MemoryRecord, expected: str | None) -> None:
        if expected is not None and record.source_hash != expected:
            raise ValidationError(
                [FieldError("updated", f"memory {record.name} changed since proposal generation")]
            )

    def gc(self) -> list[str]:
        """Physically removes invalid files. A human runs this; Manage cannot reach it."""
        removed: list[str] = []
        with store_lock(self.layout):
            for record in self.records(include_invalid=True):
                if record.is_active() or record.path is None:
                    continue
                record.path.unlink(missing_ok=True)
                removed.append(record.name)
            self._project()
        return removed

    def write(self, record: MemoryRecord) -> MemoryRecord:
        """Validate, persist, reproject. Agent writes and Manage rewrites share this path."""
        with store_lock(self.layout):
            return self._write_locked(record)

    def regroup(
        self, name: str, group: str, *, expected_source_hash: str | None = None
    ) -> MemoryRecord:
        with store_lock(self.layout):
            current = self.find(name)
            if current is None or current.path is None:
                raise NotFoundError(f"no memory named {name}")
            self._require_source_hash(current, expected_source_hash)
            schema = self.schemas.require(current.type)
            if not schema.group or source_of(schema.group, self.config) != SOURCE_MENU:
                raise ValidationError([FieldError("group", "regrouping requires a menu group")])
            now = self.clock.timestamp()
            placed = placement.resolve(
                schema,
                {**current.fields, schema.group: group},
                self.config,
                self.layout.groups_of(current.type),
                valid_from=current.valid_from,
                now=now,
                name=current.name,
                create_group=True,
            )
            candidate = dataclasses.replace(
                current,
                fields={**current.fields, schema.group: placed.fields[schema.group]},
                path=self.root / placed.relative_path,
                updated=now,
            )
            return self._write_locked(candidate, moved_from=current.path)

    def _write_locked(
        self,
        record: MemoryRecord,
        *,
        replace_links: bool = False,
        provenance: list[str] | None = None,
        moved_from: pathlib.Path | None = None,
    ) -> MemoryRecord:
        self._validate_write(record, replace_links=replace_links)
        assert record.path is not None
        source = moved_from or record.path
        previous = source.read_bytes() if source.exists() else None
        if previous is not None and (
            record.source_hash is None or hashlib.sha256(previous).hexdigest() != record.source_hash
        ):
            raise ValidationError([FieldError("updated", "memory changed since it was read")])
        if moved_from is not None and record.path != moved_from and record.path.exists():
            raise ValidationError([FieldError("path", "regroup destination already exists")])
        evidence = dataclasses.replace(
            record,
            provenance=record.provenance + [
                item.strip() for item in provenance or [] if parse_pointer(item) is not None
            ],
        )
        self._reject_facts_dated_after_their_evidence(evidence)
        for excerpt in provenance or []:
            record.provenance.append(self._store_provenance(record.name, excerpt))
        record, snapshots = self._persist(_Prepared(record, record.path, moved_from, None))
        try:
            self._project()
        except Exception:
            self._restore_files(snapshots)
            self._project()
            raise
        return record

    def _replace_file(self, path: pathlib.Path, payload: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            temporary.write(payload)
            staged = pathlib.Path(temporary.name)
        try:
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)

    def _restore_files(self, snapshots: dict[pathlib.Path, bytes | None]) -> None:
        for path, previous in snapshots.items():
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                self._replace_file(path, previous)

    def _validate_write(self, record: MemoryRecord, *, replace_links: bool = False) -> None:
        if record.path is None or self.layout.type_of(record.path) != record.type:
            raise ValidationError([FieldError("path", "memory must belong to this store")])
        record_module.validate(record, self.config, self.schemas.get(record.type))
        record_module.canonicalise_dates(record)
        self._validate_links(record, self.find(record.name), replace_links=replace_links)

    def _validate_links(
        self, record: MemoryRecord, existing: MemoryRecord | None, *, replace_links: bool = False
    ) -> None:
        if replace_links and len(record.links) != len(set(record.links)):
            raise ValidationError([FieldError("links", "duplicate target")])
        names = (
            set(record.links)
            if replace_links
            else set(record.links) - set(existing.links if existing else [])
        )
        for name in sorted(names):
            target = self.find(name)
            if name == record.name or target is None or not target.is_active():
                raise ValidationError(
                    [FieldError("links", f"{name} must name another active memory")]
                )

    def feedback(self, name: str, delta: float) -> MemoryRecord:
        with store_lock(self.layout):
            current = self.find(name)
            if current is None or current.path is None:
                raise NotFoundError(f"no memory named {name}")
            current.weight = min(
                self.config.weight.ceiling, max(self.config.weight.floor, current.weight + delta)
            )
            return self._write_locked(current)

    def read(self, name: str, level: str = LEVEL_FULL) -> ReadResult:
        if level not in LEVELS:
            raise ValidationError([FieldError("level", f"must be one of {', '.join(LEVELS)}")])
        current = self.find(name)
        if current is None:
            raise NotFoundError(f"no memory named {name}")
        headings = tuple(entry.title for entry in chunking.outline(current.body, self.config))
        if level == LEVEL_ABSTRACT:
            text = current.abstract
        elif level == LEVEL_OUTLINE:
            text = "\n".join(headings)
        else:
            text = current.body
        stamp = self.clock.now().isoformat()
        self._log_access([AccessEntry(stamp, name, "", KIND_READ, self.agent)])
        observation.emit("read_return", name=name, level=level, text=text, outline=headings)
        return ReadResult(record=current, level=level, text=text, outline=headings)

    def find(self, name: str) -> MemoryRecord | None:
        with self._database.connect() as connection:
            row = SearchIndex(connection).row(name)
        path = (self.root / str(row["path"])) if row else self._scan_for(name)
        return self._at(path) if path is not None else None

    def records(self, include_invalid: bool = False) -> list[MemoryRecord]:
        found: list[MemoryRecord] = []
        for path in self.layout.truth_files():
            record = self._at(path)
            if record is None:
                continue
            if include_invalid or record.is_active():
                found.append(record)
        return found

    def schema_of(self, record: MemoryRecord) -> MemorySchema | None:
        return self.schemas.get(record.type)

    def sync_index(self) -> IndexReport:
        with store_lock(self.layout):
            return self._project()

    def rebuild_index(self) -> IndexReport:
        with store_lock(self.layout):
            report = self._indexer.rebuild()
            memory_md.write(self.layout, self.records())
            return report

    def _project(self) -> IndexReport:
        report = self._indexer.sync()
        memory_md.write(self.layout, self.records())
        return report

    def _log_access(self, entries: list[AccessEntry]) -> None:
        with self._database.connect() as connection:
            AccessLog(connection).append(entries)

    def _at(self, path: pathlib.Path | None) -> MemoryRecord | None:
        if path is None or not path.exists() or self.layout.type_of(path) is None:
            return None
        return MemoryRecord.from_file(path)

    def _scan_for(self, name: str) -> pathlib.Path | None:
        for path in self.layout.truth_files():
            record = self._at(path)
            if record is not None and record.name == name:
                return path
        return None


def _known_fields(spec: object) -> dict[str, object]:
    if not isinstance(spec, dict):
        raise ValidationError([FieldError("spec", "must be an object")])
    unknown = sorted(set(spec) - RECORD_FIELDS)
    if unknown:
        raise ValidationError([FieldError("spec", f"unknown field: {', '.join(unknown)}")])
    return spec


def _as_sequence(value: object) -> list[object]:
    return list(value) if isinstance(value, (list, tuple)) else []


def _as_mapping(value: object) -> dict[str, object]:
    return dict(value) if isinstance(value, dict) else {}
