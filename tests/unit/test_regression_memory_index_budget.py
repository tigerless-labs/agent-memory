import dataclasses

from agent_memory.core import memory_md


def test_one_oversized_entry_does_not_hide_every_remaining_memory(store):
    first = store.record(abstract="A" * 180, type="fact", body="long", name="long")
    second = store.record(abstract="short fact", type="fact", body="short", name="short")
    first.weight, second.weight = 5.0, 1.0
    config = dataclasses.replace(
        store.config, memory_md=dataclasses.replace(store.config.memory_md, budget_bytes=100)
    )
    rendered = memory_md.render([first, second], config, str(store.root))
    assert "[short]" in rendered
    assert "[long]" not in rendered
    assert len(rendered.encode("utf-8")) <= config.memory_md.budget_bytes


def test_equal_weights_inject_the_most_recently_updated_first(store):
    """Observed live: with every weight still 1.0 the index held only the store's first day."""
    older = store.record(abstract="older fact", type="fact", name="older")
    newer = store.record(abstract="newer fact", type="fact", name="newer")
    older.updated, newer.updated = "2026-09-09T00:00:00Z", "2026-12-08T00:00:00Z"
    rendered = memory_md.render([older, newer], store.config, str(store.root))
    assert rendered.index("[newer]") < rendered.index("[older]")


def test_excluded_types_stay_out_of_the_injected_index(store):
    """Observed live: newest-first filled the index with dated events and dead file pointers."""
    store.config.memory_md.exclude_types = ["event", "reference"]
    kept = store.record(abstract="kept fact", type="fact", name="kept")
    event = store.record(abstract="ci went green", type="event", fields={"subject": "ci"})
    rendered = memory_md.render([kept, event], store.config, str(store.root))
    assert "[kept]" in rendered
    assert f"[{event.name}]" not in rendered


def test_root_index_header_cannot_exceed_its_byte_budget(store):
    from agent_memory.core import memory_md

    for budget in (0, 5, 13):
        store.config.memory_md.budget_bytes = budget
        rendered = memory_md.render([], store.config)
        assert len(rendered.encode("utf-8")) <= budget
