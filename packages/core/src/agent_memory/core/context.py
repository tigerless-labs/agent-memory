"""Build notes first, then use spare space for authorized historical dialogue."""

from __future__ import annotations

import dataclasses

from . import evidence
from .recall import Recall
from .store import LEVEL_FULL, Store

HEADER = "Entries from your memory store, most relevant first:"
NOTHING_FOUND = "Your memory store returned nothing for this question."
ENTRY_SEPARATOR = "\n\n"
BULLET = "- "


@dataclasses.dataclass(frozen=True)
class Context:
    text: str
    entries: int
    names: tuple[str, ...]
    evidence_messages: int = 0

    def is_empty(self) -> bool:
        return not (self.entries or self.evidence_messages)


def build(
    store: Store,
    query: str,
    scope: str | None = None,
    as_of: str | None = None,
    limit: int | None = None,
) -> Context:
    hits = Recall(store).recall(query, scope=scope, as_of=as_of, limit=limit)
    cfg = store.config.recall
    remaining = cfg.context_chars - len(HEADER)
    rendered = {}
    for hit in hits:
        line = ENTRY_SEPARATOR + BULLET + hit.abstract
        if not cfg.evidence_enabled or len(line) <= remaining:
            rendered[hit.name] = line
            remaining -= len(line)
    for hit in hits[: max(0, cfg.context_full_text_entries)]:
        if hit.name not in rendered:
            continue
        body = _body(store, hit.name)
        if body.strip() and (not cfg.evidence_enabled or len(body) + 1 <= remaining):
            rendered[hit.name] += "\n" + body
            remaining -= len(body) + 1
    notes = HEADER + "".join(rendered.values()) if rendered else ""
    extra, count = "", 0
    if scope is None and as_of is None:
        extra, count = evidence.supplement(
            store, query, [h for h in hits if h.name in rendered], notes
        )
    return Context(
        text=(notes + extra).lstrip() or NOTHING_FOUND,
        entries=len(rendered),
        names=tuple(rendered),
        evidence_messages=count,
    )


def _body(store: Store, name: str) -> str:
    try:
        return store.read(name, level=LEVEL_FULL).text
    except Exception:
        return ""
