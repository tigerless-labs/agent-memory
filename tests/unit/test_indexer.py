"""M2 — the projection: incremental, rebuildable, and never authoritative."""

import pathlib

from agent_memory.core import memory_md
from agent_memory.core.database import Database
from agent_memory.core.recall import Recall
from agent_memory.core.search_index import SearchIndex


def _names(hits):
    return {hit.name for hit in hits}


def test_touching_one_file_reindexes_only_that_file(seeded):
    seeded.sync_index()
    seeded.record(
        abstract="Queue drain window is now 90 seconds",
        type="fact",
        name="drain-window",
    )
    report = seeded.sync_index()
    assert report.reindexed == ()

    target = seeded.find("file-truth-invariant")
    target.body = target.body + "\nAppended a line.\n"
    target.path.write_text(target.to_text(), encoding="utf-8")
    report = seeded.sync_index()
    assert [path.split("/")[-1] for path in report.reindexed] == ["file-truth-invariant.md"]


def test_rebuild_after_deleting_the_index_returns_the_same_recall_set(seeded):
    seeded.record(
        abstract="Second deploy note about the drain window",
        type="experience",
        name="drain-window-note",
    )
    seeded.correct("file-truth-invariant", body="Rewritten body about file truth and indexes.")
    queries = ["deploy drain queue", "file truth index rebuild", "concise answers"]
    before = {query: _names(Recall(seeded).recall(query)) for query in queries}

    seeded.layout.index_db.unlink()
    seeded.rebuild_index()

    after = {query: _names(Recall(seeded).recall(query)) for query in queries}
    assert after == before


def test_rebuild_is_idempotent(seeded):
    first = seeded.rebuild_index()
    second = seeded.rebuild_index()
    assert set(first.reindexed) == set(second.reindexed)


def test_a_legacy_dangling_link_is_reported_by_rebuild(store):
    written = store.record(
        abstract="Points at a memory that does not exist yet",
        type="fact",
        name="forward-reference",
    )
    written.links = ["not-written-yet"]
    written.path.write_text(written.to_text())
    report = store.rebuild_index()
    assert ("forward-reference", "not-written-yet") in report.dangling_links


def test_removing_a_file_drops_it_from_the_projection(seeded):
    seeded.find("file-truth-invariant").path.unlink()
    report = seeded.sync_index()
    assert any("file-truth-invariant" in path for path in report.removed)
    with Database(seeded.layout).connect() as connection:
        assert SearchIndex(connection).row("file-truth-invariant") is None


def test_memory_md_holds_one_line_per_active_record_within_budget(seeded):
    text = seeded.layout.memory_index.read_text(encoding="utf-8")
    lines = [line for line in text.splitlines() if line.startswith("- ")]
    assert len(lines) == len([record for record in seeded.records() if record.is_active()])
    assert len(text.encode("utf-8")) <= seeded.config.memory_md.budget_bytes


def test_memory_md_budget_is_a_hard_ceiling(store):
    store.config.memory_md.budget_bytes = len(store.config.memory_md.header) + len("\n\n")
    for index in range(store.config.memory_md.max_lines):
        store.record(
            abstract=f"Filler memory number {index} with a reasonably long abstract line",
            type="fact",
            name=f"filler-{index}",
        )
    text = store.layout.memory_index.read_text(encoding="utf-8")
    assert len(text.encode("utf-8")) <= store.config.memory_md.budget_bytes


def test_a_sync_reads_no_file_the_index_has_read_since_its_last_change(seeded, monkeypatch):
    """Observed live: hashing all 57k files on every write held the store lock for seconds."""
    seeded.sync_index()
    read = []
    original = pathlib.Path.read_text

    def counting(path, *args, **kwargs):
        read.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "read_text", counting)
    report = seeded.sync_index()

    assert report.is_empty()
    assert [path for path in read if path.suffix == ".md" and path.name != "MEMORY.md"] == []


def test_memory_md_rendered_from_the_index_matches_rendering_every_file(seeded):
    seeded.record(type="fact", abstract="Queue timeout is 20 seconds", name="timeout-old")
    seeded.record(type="fact", abstract="Queue timeout is 30 seconds", name="timeout-new")
    seeded.supersede("timeout-old", "timeout-new")
    expected = memory_md.render(seeded.records(), seeded.config, str(seeded.root))
    assert seeded.layout.memory_index.read_text(encoding="utf-8") == expected


def test_a_file_s_records_are_found_by_path_without_a_table_scan(seeded):
    """Observed live: removing 5.7k files scanned the records table once per file for an hour."""
    with Database(seeded.layout).connect() as connection:
        plan = connection.execute(
            "EXPLAIN QUERY PLAN SELECT name FROM records WHERE path = ?", ("fact/x.md",)
        ).fetchall()
    assert any("records_path" in str(tuple(row)) for row in plan)
