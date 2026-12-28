from pathlib import Path

import pytest
from agent_memory.core.sessions import Message


@pytest.fixture
def replay(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from bounded_evidence import replay

    return replay


def test_notes_first_preserves_bodies_while_excerpts_first_can_displace(replay):
    note = ("book", "x" * 120)
    message = Message(0, "user", "finished reading", "2023-03-01")
    ranked = [("session-11#0", message)]
    budget = replay.Budget(total=150, raw=130)
    base, spare, archive = replay.compare([note], ranked, budget)
    assert not base.sources
    assert spare == base
    assert archive.opened < base.opened
    assert archive.sources == ("session-11#0",)
    assert message.text in archive.text and message.at in archive.text
    assert message.role in archive.text and replay.NOTICE in archive.text
    assert note[0] in archive.text and len(archive.text) <= budget.total


def test_skip_oversized_and_duplicate_messages_without_clipping(replay):
    msg = Message(2, "user", "plum", "now")
    ranked = [
        ("s#1", Message(1, "user", "x" * 4000, "now")),
        ("s#2", msg),
        ("t#2", msg),
        ("s#3", Message(3, "assistant", "plum", "now")),
    ]
    base, spare, _ = replay.compare([("fruit", "from the orchard")], ranked)
    assert spare.text.startswith(base.text)
    assert spare.sources == ("s#2", "s#3")
    assert len(spare.text) - len(base.text) <= replay.Budget().raw
    assert replay.compare([], ranked, replay.Budget(messages=1))[1].sources == ("s#2",)


def test_rank_only_the_given_session_set(replay):
    from agent_memory.harness.dataset import Session, Turn

    session = Session("day", "2023/05/20 (Sat) 02:21", (Turn("user", "apple orchard"),))
    assert replay.search("!!!", [session]) == []
    assert replay.search("apple", []) == []
    [(source, message)] = replay.search("apple", [session])
    assert source == "session-00#0"
    assert message.role == "user" and message.text == "apple orchard"


def test_paired_gains_and_losses_are_separate(replay):
    a = {"notes": 2, "spare": 3, "archive": 0}
    b = {"notes": 5, "spare": 0, "archive": 5}
    assert replay.count([a, b], "spare") == (1, 1, 1)
    assert replay.count([a, b], "archive") == (1, 0, 0)


def test_missing_repeated_or_impossible_observations_fail(replay):
    rows = replay.read_rows()
    with pytest.raises(ValueError):
        replay.validate(rows[:-1])
    with pytest.raises(ValueError):
        replay.validate(rows + rows[:1])
    with pytest.raises(ValueError):
        replay.validate([dict(rows[0], spare=6), *rows[1:]])


def test_replay_checks_source_identity_even_when_lengths_match(replay):
    msg = Message(0, "user", "apple", "today")
    base, spare, archive = replay.compare([("fruit", "tart")], [("s#0", msg)])
    row = {
        "question": "example",
        "round": 1,
        "abstract_lengths": "5",
        "body_lengths": "4",
        "notes_chars": str(len(base.text)),
        "spare_chars": str(len(spare.text)),
        "archive_chars": str(len(archive.text)),
        "spare_sources": "s#0",
        "archive_sources": "s#0",
        "archive_dropped": "0",
    }
    replay.verify(row, [("s#0", msg)])
    with pytest.raises(ValueError, match="spare_sources"):
        replay.verify(row, [("t#0", msg)])


def test_invalid_budget_is_rejected(replay):
    with pytest.raises(ValueError):
        replay.Budget(total=20, raw=21)
