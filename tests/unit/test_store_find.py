"""A name the index lacks is looked for only in files the index has not read since they changed."""

import os

from agent_memory.core.record import MemoryRecord
from agent_memory.core.store import Store


def _seed(store):
    return [
        store.record(type="fact", fields={"project": "p", "subject": subject}, abstract=subject)
        for subject in ("alpha fact", "beta fact", "gamma fact")
    ]


def _count_parses(monkeypatch):
    parsed = []
    original = MemoryRecord.from_file.__func__

    def counting(cls, path):
        parsed.append(path)
        return original(cls, path)

    monkeypatch.setattr(MemoryRecord, "from_file", classmethod(counting))
    return parsed


def _rename_in_text(path, old, new):
    return path.read_text(encoding="utf-8").replace(f"name: {old}", f"name: {new}", 1)


def test_an_absent_name_parses_no_indexed_file(tmp_path, config, monkeypatch):
    store = Store(tmp_path, config=config, agent="t")
    _seed(store)
    parsed = _count_parses(monkeypatch)

    assert store.find("no-such-memory") is None
    assert parsed == []


def test_a_file_written_beside_the_index_is_still_found(tmp_path, config):
    store = Store(tmp_path, config=config, agent="t")
    first = _seed(store)[0]
    stray = first.path.with_name("hand-written.md")
    stray.write_text(_rename_in_text(first.path, first.name, "hand-written"), encoding="utf-8")

    found = store.find("hand-written")

    assert found is not None and found.path == stray


def test_an_indexed_file_renamed_in_place_is_found_under_its_new_name(tmp_path, config):
    store = Store(tmp_path, config=config, agent="t")
    first = _seed(store)[0]
    first.path.write_text(_rename_in_text(first.path, first.name, "renamed-in-place"), "utf-8")
    later = first.path.stat().st_mtime + 5
    os.utime(first.path, (later, later))

    found = store.find("renamed-in-place")

    assert found is not None and found.path == first.path
