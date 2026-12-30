"""Sleep-time consolidation, value-based forgetting, tree evolution.

The layer everything else exists to make possible. Nobody approves a sleep (Invariant 6):
the deterministic half tidies dates, weight, links and directories; the judged half — merge,
split, supersede, delete — is ruled by a reasoner that can only choose from the menu the core
drafted, is capped per kind per sleep, and never removes a file. Every sleep leaves a report,
and a git commit when the store lives in a repository, so a wrong call is visible and
reversible from outside the loop.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import tempfile
import time
from collections import Counter
from collections.abc import Iterable, Iterator

from . import reasoning, timestamp
from .access_log import KIND_READ, AccessLog
from .clock import Clock
from .database import Database
from .errors import FieldError, MemoryStoreError, NotFoundError, ValidationError
from .ledger import VERDICT_ACCEPTED, VERDICT_REJECTED, Decision, DecisionLedger
from .record import DATE_FIELDS, MemoryRecord
from .schema import SOURCE_MENU, source_of
from .sessions import parse_pointer
from .store import Store

PROPOSAL_MERGE = reasoning.PROPOSAL_MERGE
PROPOSAL_SUPERSEDE = reasoning.PROPOSAL_SUPERSEDE
PROPOSAL_SPLIT = reasoning.PROPOSAL_SPLIT
PROPOSAL_DELETE = reasoning.PROPOSAL_DELETE
PROPOSAL_ABSTRACT_REVIEW = reasoning.PROPOSAL_ABSTRACT_REVIEW

ACTION_DATE_NORMALISED = "date-normalised"
ACTION_DUPLICATE_MERGED = "duplicate-merged"
ACTION_LINK_ADDED = "link-added"
ACTION_WEIGHT_SETTLED = "weight-settled"
ACTION_CLUSTERED = "clustered"
ACTION_GROUP_MERGED = "group-merged"

PROPOSAL_ID_LENGTH = 12
REPORT_SUFFIX = ".md"
MERGED_SUFFIX = "-merged"
SECTION_PREFIX = "## "
GIT = "git"
_WORDS = re.compile(r"[0-9a-z]+")
_STOPWORDS = frozenset(
    {"the", "a", "an", "and", "or", "of", "to", "is", "are", "for", "in", "on", "with", "that"}
)
_PLURAL = "s"
_ROUNDING_SLACK = 1e-9


@dataclasses.dataclass(frozen=True)
class Proposal:
    kind: str
    targets: tuple[str, ...]
    reason: str
    evidence: str = ""

    @property
    def id(self) -> str:
        material = self.kind + "|" + "|".join(sorted(self.targets))
        return hashlib.sha256(material.encode("utf-8")).hexdigest()[:PROPOSAL_ID_LENGTH]

    def as_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "kind": self.kind,
            "targets": list(self.targets),
            "reason": self.reason,
            "evidence": self.evidence,
        }


@dataclasses.dataclass(frozen=True)
class Action:
    kind: str
    target: str
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "target": self.target, "detail": self.detail}


@dataclasses.dataclass(frozen=True)
class DreamReport:
    at: str
    actions: tuple[Action, ...]
    proposals: tuple[Proposal, ...]
    inspected: int
    path: str = ""
    decisions: tuple[Decision, ...] = ()
    withheld: tuple[str, ...] = ()
    committed: bool = False
    dream_id: str = ""
    review: reasoning.ReviewOutcome | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "at": self.at,
            "inspected": self.inspected,
            "actions": [action.as_dict() for action in self.actions],
            "proposals": [proposal.as_dict() for proposal in self.proposals],
            "decisions": [decision.as_dict() for decision in self.decisions],
            "withheld": list(self.withheld),
            "committed": self.committed,
            "path": self.path,
            "dream_id": self.dream_id,
            "review": _review_dict(self.review),
        }


class Manage:
    def __init__(self, store: Store, clock: Clock | None = None):
        self._store = store
        self._config = store.config
        self._clock = clock or store.clock
        self._database = Database(store.layout)

    def due(self, sessions_since: int) -> bool:
        last = self._last_sleep()
        if last is None:
            return sessions_since >= self._config.manage.trigger_min_sessions
        elapsed_hours = (self._clock.now() - last).total_seconds() / SECONDS_PER_HOUR
        return (
            elapsed_hours >= self._config.manage.trigger_min_hours
            and sessions_since >= self._config.manage.trigger_min_sessions
        )

    def sleep(
        self, reasoner: reasoning.Reasoner | None = None, *, dream_id: str = ""
    ) -> DreamReport:
        records = self._store.records()
        hits, reads, last_access = self._usage()

        actions: list[Action] = []
        actions.extend(self._normalise_dates(records))
        actions.extend(self._settle_weights(records, reads, last_access))
        actions.extend(self._add_cooccurrence_links(records))
        actions.extend(self._merge_exact_duplicates(records))
        actions.extend(self._merge_near_duplicate_groups())
        actions.extend(self._cluster(self._store.records()))

        records = self._store.records()
        proposals = self.proposals(records=records, hits=hits)
        decisions, withheld, review = self._review(proposals, records, reasoner)
        settled = {decision.proposal_id for decision in decisions}

        report = DreamReport(
            at=self._clock.now().isoformat(),
            actions=tuple(actions),
            proposals=tuple(p for p in proposals if p.id not in settled),
            inspected=len(records),
            decisions=decisions,
            withheld=withheld,
            dream_id=dream_id,
            review=review,
        )
        report = dataclasses.replace(report, path=str(self._write_report(report)))
        return dataclasses.replace(report, committed=self._commit(report))

    def _review(
        self,
        proposals: list[Proposal],
        records: list[MemoryRecord],
        reasoner: reasoning.Reasoner | None,
    ) -> tuple[tuple[Decision, ...], tuple[str, ...], reasoning.ReviewOutcome | None]:
        """A reasoner may refuse anything and accept up to the per-kind cap; a verdict on
        something that is not open, or that an earlier verdict invalidated, is dropped."""
        if reasoner is None or not proposals:
            return (), (), None
        request = reasoning.prepare(proposals, records, self._review_limits())
        if isinstance(reasoner, reasoning.ManageToolReasoner):
            from .manage_toolkit import ManageReviewToolkit

            kit = ManageReviewToolkit(self._store, request)
            runtime = reasoner.review_converse(
                reasoning.native_instructions(), reasoning.native_material(request), kit
            )
            outcome = dataclasses.replace(
                kit.outcome(),
                duration_seconds=runtime.duration_seconds,
                startup_seconds=runtime.startup_seconds,
                model_wait_seconds=runtime.model_wait_seconds,
                mcp_seconds=runtime.mcp_seconds,
                shutdown_seconds=runtime.shutdown_seconds,
                model_requests=runtime.model_requests,
                agent_turns=runtime.agent_turns,
                input_tokens=runtime.input_tokens,
                cached_input_tokens=runtime.cached_input_tokens,
                output_tokens=runtime.output_tokens,
            )
            if not outcome.complete:
                raise ValidationError([FieldError("review", outcome.error)])
        else:
            outcome = reasoning.review_text(request, reasoner)
        apply_started = time.monotonic()
        open_now = {proposal.id: proposal for proposal in proposals}
        reviewed = {proposal.id: proposal for proposal in request.proposals}
        caps = self._caps()
        accepted: dict[str, int] = {}
        decisions: list[Decision] = []
        withheld: list[str] = []
        for verdict in outcome.verdicts:
            # Ruled once: a repeated verdict is dropped. Rule on this snapshot rather than
            # through decide(), which recomputes every proposal per verdict; the source check
            # still refuses anything an earlier verdict in this loop changed.
            proposal = open_now.pop(verdict.proposal_id, None)
            if proposal is None:
                continue
            if verdict.accept and accepted.get(proposal.kind, 0) >= caps.get(proposal.kind, 0):
                withheld.append(proposal.id)
                continue
            try:
                decisions.append(
                    self._rule(proposal, verdict.accept, verdict, reviewed[proposal.id].sources)
                )
            except MemoryStoreError:
                withheld.append(proposal.id)
                continue
            if verdict.accept:
                accepted[proposal.kind] = accepted.get(proposal.kind, 0) + 1
        outcome = dataclasses.replace(outcome, apply_seconds=time.monotonic() - apply_started)
        return tuple(decisions), tuple(withheld), outcome

    def _review_limits(self) -> reasoning.ReviewLimits:
        manage = self._config.manage
        executor = self._config.executor
        return reasoning.ReviewLimits(
            max_steps=manage.review_max_steps,
            max_tool_calls=manage.review_max_tool_calls,
            timeout_seconds=executor.manage.timeout_seconds or executor.timeout_seconds,
            tool_result_chars=manage.review_tool_result_chars,
            evidence_chars=manage.review_evidence_chars,
            raw_session_evidence=manage.review_raw_session_evidence,
        )

    def _caps(self) -> dict[str, int]:
        manage = self._config.manage
        return {
            PROPOSAL_MERGE: manage.max_merges_per_sleep,
            PROPOSAL_SUPERSEDE: manage.max_supersedes_per_sleep,
            PROPOSAL_SPLIT: manage.max_splits_per_sleep,
            PROPOSAL_DELETE: manage.max_deletes_per_sleep,
            PROPOSAL_ABSTRACT_REVIEW: len(self._store.records()),
        }

    def proposals(
        self, records: list[MemoryRecord] | None = None, hits: dict[str, int] | None = None
    ) -> list[Proposal]:
        """Everything worth a ruling that nobody has ruled on yet. Pure: nothing is written."""
        inspected = self._store.records() if records is None else records
        counts = self._usage()[0] if hits is None else hits
        decided = self._ledger().decided()
        drafted: list[Proposal] = []
        drafted.extend(self._propose_merges(inspected))
        drafted.extend(self._propose_splits(inspected))
        drafted.extend(self._propose_abstract_review(inspected))
        drafted.extend(self._propose_deletions(inspected, counts))
        return [proposal for proposal in drafted if proposal.id not in decided]

    def decide(
        self,
        proposal_id: str,
        accept: bool,
        text: str = "",
        verdict: reasoning.Verdict | None = None,
        *,
        expected_sources: tuple[reasoning.ReviewSource, ...] = (),
    ) -> Decision:
        """Rule on one proposal. Acceptance applies it through the write path."""
        proposal = self._open(proposal_id)
        content = verdict or reasoning.Verdict(proposal_id, accept, text=text)
        return self._rule(proposal, accept, content, expected_sources)

    def _rule(
        self,
        proposal: Proposal,
        accept: bool,
        verdict: reasoning.Verdict,
        expected_sources: tuple[reasoning.ReviewSource, ...],
    ) -> Decision:
        self._require_sources(expected_sources)
        detail = self._apply(proposal, verdict, expected_sources) if accept else ""
        return self._ledger().append(
            Decision(
                proposal_id=proposal.id,
                verdict=VERDICT_ACCEPTED if accept else VERDICT_REJECTED,
                at=self._clock.now().isoformat(),
                detail=detail,
            )
        )

    def _require_sources(self, sources: tuple[reasoning.ReviewSource, ...]) -> None:
        for source in sources:
            current = self._store.find(source.name)
            if current is None or not current.is_active():
                raise ValidationError(
                    [FieldError("proposal", f"source {source.name} is no longer active")]
                )
            if current.source_hash != source.source_hash:
                raise ValidationError(
                    [FieldError("proposal", f"source {source.name} changed during review")]
                )

    def _open(self, proposal_id: str) -> Proposal:
        for proposal in self.proposals():
            if proposal.id == proposal_id:
                return proposal
        raise NotFoundError(f"no open proposal {proposal_id}")

    def _apply(
        self,
        proposal: Proposal,
        verdict: reasoning.Verdict,
        sources: tuple[reasoning.ReviewSource, ...] = (),
    ) -> str:
        expected = {source.name: source.source_hash for source in sources}
        if proposal.kind == PROPOSAL_MERGE:
            return self._merge(proposal, verdict, expected)
        if proposal.kind == PROPOSAL_SUPERSEDE:
            return self._supersede(proposal, expected)
        if proposal.kind == PROPOSAL_SPLIT:
            return self._split(proposal, verdict, expected)
        if proposal.kind == PROPOSAL_DELETE:
            return self._delete(proposal, expected)
        return self._rewrite_abstract(proposal, verdict.text, expected)

    def _merge(
        self, proposal: Proposal, verdict: reasoning.Verdict, expected: dict[str, str]
    ) -> str:
        """The reasoner writes the knowledge; the library computes time, identity, evidence."""
        if not verdict.abstract.strip() or not verdict.body.strip():
            raise ValidationError(
                [FieldError("body", "accepting a merge needs the merged abstract and body")]
            )
        entries = [self._entry(name) for name in proposal.targets]
        keeper = max(entries, key=lambda record: (len(record.body), record.created, record.name))
        name = keeper.name + MERGED_SUFFIX
        if self._store.find(name) is not None:
            name += "-" + self._clock.stamp().lower()
        merged = self._store.merge(
            [record.name for record in entries],
            verdict.abstract,
            verdict.body,
            name=name,
            expected_source_hashes=expected,
        )
        return f"merged into {merged.name}"

    def _supersede(self, proposal: Proposal, expected: dict[str, str]) -> str:
        entries = [self._entry(name) for name in proposal.targets]
        keeper = max(entries, key=lambda record: (len(record.body), record.created, record.name))
        for record in entries:
            if record.name == keeper.name:
                continue
            self._store.supersede(
                record.name,
                keeper.name,
                expected_source_hash=expected.get(record.name),
                expected_successor_hash=expected.get(keeper.name),
            )
        return f"kept {keeper.name}"

    def _split(
        self, proposal: Proposal, verdict: reasoning.Verdict, expected: dict[str, str]
    ) -> str:
        """The original keeps its name as the first part; every other part is a new file."""
        parts = [part for part in verdict.parts if part.abstract.strip() and part.body.strip()]
        if len(parts) < len(("first", "second")):
            raise ValidationError(
                [FieldError("parts", "accepting a split needs at least two parts with content")]
            )
        original = self._entry(proposal.targets[0])
        original.source_hash = expected.get(original.name, original.source_hash)
        own = set(original.provenance)
        now = self._clock.timestamp()
        names = []
        for index, part in enumerate(parts):
            provenance = [pointer for pointer in part.provenance if pointer in own] or list(own)
            if index == 0:
                original.abstract = part.abstract.strip()
                original.body = part.body.strip()
                original.provenance = provenance
                original.updated = now
                self._rewrite(original)
                names.append(original.name)
                continue
            written = self._store.record(
                type=original.type,
                name=f"{original.name}-{index}",
                fields=dict(original.fields),
                abstract=part.abstract.strip(),
                body=part.body.strip(),
                links=list(original.links),
                weight=original.weight,
                valid_from=original.valid_from,
                provenance=provenance,
                create_group=True,
            )
            names.append(written.name)
        return "split into " + ", ".join(names)

    def _delete(self, proposal: Proposal, expected: dict[str, str]) -> str:
        name = proposal.targets[0]
        removed = self._store.delete(name, expected_source_hash=expected.get(name))
        return f"marked {removed.name} invalid"

    def _rewrite_abstract(self, proposal: Proposal, text: str, expected: dict[str, str]) -> str:
        if not text.strip():
            raise ValidationError(
                [FieldError("text", "accepting an abstract review needs the replacement abstract")]
            )
        record = self._entry(proposal.targets[0])
        record.source_hash = expected.get(record.name, record.source_hash)
        record.abstract = text.strip()
        self._rewrite(record)
        return f"rewrote the abstract of {record.name}"

    def _entry(self, name: str) -> MemoryRecord:
        record = self._store.find(name)
        if record is None:
            raise NotFoundError(f"no memory named {name}")
        return record

    def _ledger(self) -> DecisionLedger:
        return DecisionLedger(self._store.layout)

    def _usage(self) -> tuple[dict[str, int], dict[str, int], dict[str, str]]:
        """Lifetime counts decide what was never useful; only new reads earn weight, so one
        read is settled once however many sleeps follow it."""
        since = self._last_sleep()
        with self._database.connect() as connection:
            log = AccessLog(connection)
            hits = log.counts()
            last_access = log.last_access()
            query = "SELECT name, COUNT(*) AS hits FROM access_log WHERE kind = ?"
            parameters: tuple[object, ...] = (KIND_READ,)
            if since is not None:
                query += " AND at > ?"
                parameters += (since.isoformat(),)
            reads = {
                str(row["name"]): int(row["hits"])
                for row in connection.execute(query + " GROUP BY name", parameters)
            }
        return hits, reads, last_access

    def _normalise_dates(self, records: list[MemoryRecord]) -> list[Action]:
        actions: list[Action] = []
        for record in records:
            wanted = {field: _as_instant(getattr(record, field)) for field in DATE_FIELDS}
            changed = {
                field: value
                for field, value in wanted.items()
                if value and value != getattr(record, field)
            }
            if not changed:
                continue
            for field, value in changed.items():
                setattr(record, field, value)
            self._rewrite(record)
            actions.append(Action(ACTION_DATE_NORMALISED, record.name, ", ".join(sorted(changed))))
        return actions

    def _settle_weights(
        self, records: list[MemoryRecord], reads: dict[str, int], last_access: dict[str, str]
    ) -> list[Action]:
        actions: list[Action] = []
        now = self._clock.now()
        for record in records:
            before = record.weight
            after = before + self._config.weight.boost_step * min(
                reads.get(record.name, 0), self._config.manage.max_boosts_per_sleep
            )
            if self._idle_days(record, last_access, now) >= self._config.weight.decay_after_days:
                after -= self._config.weight.decay_step
            after = min(self._config.weight.ceiling, max(self._config.weight.floor, after))
            if after == before:
                continue
            record.weight = after
            self._rewrite(record)
            actions.append(
                Action(ACTION_WEIGHT_SETTLED, record.name, f"{before:.2f} -> {after:.2f}")
            )
        return actions

    def _add_cooccurrence_links(self, records: list[MemoryRecord]) -> list[Action]:
        with self._database.connect() as connection:
            rows = connection.execute(
                "SELECT at, agent, query, name FROM access_log "
                "WHERE query != '' AND kind = 'recall'"
            ).fetchall()
        together: dict[tuple[str, str], int] = {}
        by_query: dict[tuple[str, str, str], set[str]] = {}
        for row in rows:
            key = (str(row["at"]), str(row["agent"]), str(row["query"]))
            by_query.setdefault(key, set()).add(str(row["name"]))
        for names in by_query.values():
            for left in names:
                for right in names:
                    if left < right:
                        together[(left, right)] = together.get((left, right), 0) + 1

        known = {record.name: record for record in records}
        actions: list[Action] = []
        for (left, right), count in sorted(together.items()):
            if count < self._config.manage.link_cooccurrence_min:
                continue
            for source, target in ((left, right), (right, left)):
                record = known.get(source)
                if record is None or target not in known or target in record.links:
                    continue
                record.links.append(target)
                self._rewrite(record)
                actions.append(Action(ACTION_LINK_ADDED, source, target))
        return actions

    def _merge_exact_duplicates(self, records: list[MemoryRecord]) -> list[Action]:
        seen: dict[str, MemoryRecord] = {}
        actions: list[Action] = []
        for record in sorted(records, key=lambda item: (item.created, item.name)):
            if not record.is_active():
                continue
            key = _duplicate_key(record)
            original = seen.get(key)
            if original is None:
                seen[key] = record
                continue
            merged = self._store.merge_exact_duplicate(
                record, original, self._clock.timestamp()
            )
            if merged is not None:
                actions.append(Action(ACTION_DUPLICATE_MERGED, record.name, original.name))
        return actions

    def _menu_group_fields(self) -> dict[str, str]:
        return {
            schema.type: schema.group
            for schema in self._store.schemas.all()
            if schema.group and source_of(schema.group, self._config) == SOURCE_MENU
        }

    def _merge_near_duplicate_groups(self) -> list[Action]:
        """Two group directories that differ only in spelling are one topic split in two."""
        actions: list[Action] = []
        layout = self._store.layout
        for type_name, group_field in self._menu_group_fields().items():
            by_key: dict[str, list[str]] = {}
            for group in sorted(layout.groups_of(type_name)):
                by_key.setdefault(_group_key(group), []).append(group)
            for variants in by_key.values():
                if len(variants) < len(("one", "other")):
                    continue
                keeper = max(
                    variants, key=lambda group: (self._group_size(type_name, group), group)
                )
                for group in variants:
                    if group == keeper:
                        continue
                    for record in self._store.records():
                        if record.type == type_name and record.fields.get(group_field) == group:
                            self._move(record, keeper)
                            actions.append(
                                Action(ACTION_GROUP_MERGED, record.name, f"{group} -> {keeper}")
                            )
                    self._prune_empty_groups()
        return actions

    def _cluster(self, records: list[MemoryRecord]) -> list[Action]:
        """A directory holding many files that share vocabulary is a topic without a name yet;
        naming it is a directory operation, so it happens without a ruling."""
        actions: list[Action] = []
        group_fields = self._menu_group_fields()
        by_parent: dict[pathlib.Path, list[MemoryRecord]] = {}
        for record in records:
            if record.type not in group_fields:
                continue
            if record.is_active() and record.path is not None:
                by_parent.setdefault(record.path.parent, []).append(record)
        for _, flat in sorted(by_parent.items()):
            buckets: dict[str, set[str]] = {}
            for record in flat:
                for token in _tokens(f"{record.name} {record.abstract}"):
                    buckets.setdefault(token, set()).add(record.name)
            groups: dict[frozenset[str], set[str]] = {}
            for token, names in buckets.items():
                if len(names) < self._config.manage.cluster_min_files:
                    continue
                groups.setdefault(frozenset(names), set()).add(token)
            known = {record.name: record for record in flat}
            for grouped, shared in sorted(groups.items(), key=lambda group: sorted(group[0])):
                if len(shared) < self._config.manage.cluster_min_shared_tokens:
                    continue
                label = "-".join(sorted(shared))[: self._config.storage.slug_max_length]
                movable = []
                for name in sorted(grouped):
                    group_field = group_fields[known[name].type]
                    if known[name].fields.get(group_field, "") == label:
                        continue
                    if label in self._store.layout.groups_of(known[name].type):
                        continue
                    movable.append((known[name], group_field))
                for record, group_field in movable:
                    current = record.fields.get(group_field, "")
                    known[record.name] = self._move(record, label)
                    actions.append(Action(ACTION_CLUSTERED, record.name, f"{current} -> {label}"))
                self._prune_empty_groups()
        return actions

    def _prune_empty_groups(self) -> None:
        for type_name in self._menu_group_fields():
            for group in self._store.layout.groups_of(type_name):
                folder = self._store.layout.type_dir(type_name) / group
                if not any(folder.iterdir()):
                    folder.rmdir()

    def _move(self, record: MemoryRecord, group: str) -> MemoryRecord:
        return self._store.regroup(
            record.name, group, expected_source_hash=record.source_hash
        )

    def _group_size(self, type_name: str, group: str) -> int:
        folder = self._store.layout.type_dir(type_name) / group
        return len(list(folder.glob("*.md"))) if folder.is_dir() else 0

    def _propose_merges(self, records: list[MemoryRecord]) -> list[Proposal]:
        """Two entries saying one thing: supersede when one already holds the other, merge
        when each holds something the other lacks and one file could hold both."""
        active = [record for record in records if record.is_active()]
        words = [_tokens(record.abstract) for record in active]
        proposals: list[Proposal] = []
        for first, second, overlap in _similar_pairs(
            words, self._config.manage.merge_proposal_similarity
        ):
            left, right = active[first], active[second]
            if words[first] <= words[second] or words[second] <= words[first]:
                kind = PROPOSAL_SUPERSEDE
            elif left.type == right.type:
                kind = PROPOSAL_MERGE
            else:
                continue
            proposals.append(
                Proposal(
                    kind=kind,
                    targets=(left.name, right.name),
                    reason="abstracts overlap above the proposal threshold",
                    evidence=f"similarity={overlap:.2f}",
                )
            )
        return proposals

    def _propose_splits(self, records: list[MemoryRecord]) -> list[Proposal]:
        """A file with several sections drawn from several conversations will go stale in
        pieces, and a file is the invalidation atom (Invariant 7)."""
        minimum = self._config.manage.split_min_sections
        proposals: list[Proposal] = []
        for record in records:
            if not record.is_active():
                continue
            sections = sum(
                1 for line in record.body.splitlines() if line.startswith(SECTION_PREFIX)
            )
            sessions = {
                pointer.session
                for pointer in (parse_pointer(item) for item in record.provenance)
                if pointer is not None
            }
            if sections >= minimum and len(sessions) >= len(("one", "other")):
                proposals.append(
                    Proposal(
                        kind=PROPOSAL_SPLIT,
                        targets=(record.name,),
                        reason="one file holds parts that will expire separately",
                        evidence=f"sections={sections}, sessions={len(sessions)}",
                    )
                )
        return proposals

    def _propose_abstract_review(self, records: list[MemoryRecord]) -> list[Proposal]:
        limit = self._config.storage.abstract_max_chars
        return [
            Proposal(
                kind=PROPOSAL_ABSTRACT_REVIEW,
                targets=(record.name,),
                reason="abstract is too thin to recognise this memory by",
                evidence=f"words={len(_tokens(record.abstract))}",
            )
            for record in records
            if record.is_active()
            and (
                len(_tokens(record.abstract)) < self._config.manage.abstract_min_words
                or len(record.abstract) > limit
            )
        ]

    def _propose_deletions(
        self, records: list[MemoryRecord], hits: dict[str, int]
    ) -> list[Proposal]:
        return [
            Proposal(
                kind=PROPOSAL_DELETE,
                targets=(record.name,),
                reason="never recalled and already at the weight floor",
                evidence=f"weight={record.weight:.2f}",
            )
            for record in records
            if record.is_active()
            and hits.get(record.name, 0) == 0
            and record.weight <= self._config.weight.floor
        ]

    def _idle_days(
        self, record: MemoryRecord, last_access: dict[str, str], now: dt.datetime
    ) -> float:
        stamp = last_access.get(record.name) or record.updated
        try:
            seen = timestamp.parse(stamp)
        except ValueError:
            seen = timestamp.parse(record.updated)
        return timestamp.days_between(now, seen)

    def _rewrite(self, record: MemoryRecord) -> None:
        self._store.write(record)

    def _write_report(self, report: DreamReport) -> str:
        folder = self._store.layout.dream_reports
        folder.mkdir(parents=True, exist_ok=True)
        filename = (
            f"auto-{report.dream_id}{REPORT_SUFFIX}"
            if report.dream_id
            else (self._clock.stamp() + REPORT_SUFFIX)
        )
        path = folder / filename
        lines = [
            f"# dream report {report.at}",
            "",
            f"inspected: {report.inspected}",
            f"dream_id: {report.dream_id}" if report.dream_id else "",
            "",
            "## applied",
            "",
        ]
        lines.extend(
            f"- {action.kind}: {action.target} — {action.detail}" for action in report.actions
        )
        lines.extend(["", "## decided", ""])
        lines.extend(
            f"- {decision.proposal_id} {decision.verdict}"
            + (f" — {decision.detail}" if decision.detail else "")
            for decision in report.decisions
        )
        lines.extend(["", "## proposals (open)", ""])
        lines.extend(
            f"- {proposal.kind}: {', '.join(proposal.targets)} — {proposal.reason}"
            f" ({proposal.evidence})"
            for proposal in report.proposals
        )
        if report.withheld:
            lines.extend(["", "## withheld (over the cap or refused by the write path)", ""])
            lines.extend(f"- {proposal_id}" for proposal_id in report.withheld)
        if report.review is not None:
            lines.extend(["", "## review execution", ""])
            lines.extend(
                [
                    f"- submitted: {str(report.review.submitted).lower()}",
                    f"- complete: {str(report.review.complete).lower()}",
                    f"- rounds: {report.review.rounds}",
                    f"- tool_calls: {report.review.tool_calls}",
                    f"- duration_seconds: {report.review.duration_seconds:.3f}",
                    f"- startup_seconds: {_seconds(report.review.startup_seconds)}",
                    f"- model_wait_seconds: {_seconds(report.review.model_wait_seconds)}",
                    f"- mcp_seconds: {_seconds(report.review.mcp_seconds)}",
                    f"- shutdown_seconds: {_seconds(report.review.shutdown_seconds)}",
                    f"- apply_seconds: {report.review.apply_seconds:.3f}",
                    f"- model_requests: {_metric(report.review.model_requests)}",
                    f"- agent_turns: {_metric(report.review.agent_turns)}",
                    f"- input_tokens: {_metric(report.review.input_tokens)}",
                    f"- cached_input_tokens: {_metric(report.review.cached_input_tokens)}",
                    f"- output_tokens: {_metric(report.review.output_tokens)}",
                    _report_values(
                        "evidence_reads",
                        (f"{proposal}/{name}" for proposal, name in report.review.evidence_reads),
                    ),
                    _report_values(
                        "provenance_reads",
                        (
                            f"{proposal}/{name}/{pointer}"
                            for proposal, name, pointer in report.review.provenance_reads
                        ),
                    ),
                    _report_values(
                        "tool_trace",
                        (
                            f"{name}{'!error' if failed else ''}"
                            for name, failed in report.review.tool_trace
                        ),
                    ),
                ]
            )
        rendered = "\n".join(lines) + "\n"
        with tempfile.NamedTemporaryFile(
            "w", dir=path.parent, delete=False, encoding="utf-8"
        ) as temporary:
            temporary.write(rendered)
            staged = pathlib.Path(temporary.name)
        try:
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)
        return str(path)

    def _commit(self, report: DreamReport) -> bool:
        """One sleep, one commit: the audit trail a human reviews from outside the loop."""
        if not self._config.manage.git_commit:
            return False
        root = str(self._store.root)
        try:
            inside = subprocess.run(
                [GIT, "-C", root, "rev-parse", "--is-inside-work-tree"],
                capture_output=True,
                text=True,
                check=False,
            )
            if inside.returncode != 0 or inside.stdout.strip() != "true":
                return False
            subprocess.run(
                [GIT, "-C", root, "add", "-A", "--", root], check=True, capture_output=True
            )
            done = subprocess.run(
                [GIT, "-C", root, "commit", "-q", "-m", f"sleep {report.at}", "--", root],
                capture_output=True,
                text=True,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0

    def _last_sleep(self) -> dt.datetime | None:
        folder = self._store.layout.dream_reports
        reports = sorted(folder.glob("*" + REPORT_SUFFIX)) if folder.exists() else []
        found: list[dt.datetime] = []
        for path in reports:
            try:
                found.append(dt.datetime.strptime(path.stem, STAMP_FORMAT).replace(tzinfo=dt.UTC))
            except ValueError:
                try:
                    heading = path.read_text(encoding="utf-8").splitlines()[0]
                    found.append(timestamp.parse(heading.removeprefix("# dream report ").strip()))
                except (OSError, IndexError, ValueError):
                    continue
        return max(found) if found else None

    def last_sleep(self) -> dt.datetime | None:
        """Latest completed report, including stable-id reports from automatic workers."""
        return self._last_sleep()


def _review_dict(outcome: reasoning.ReviewOutcome | None) -> dict[str, object] | None:
    if outcome is None:
        return None
    return {
        "mode": outcome.mode,
        "submitted": outcome.submitted,
        "complete": outcome.complete,
        "rounds": outcome.rounds,
        "tool_calls": outcome.tool_calls,
        "duration_seconds": outcome.duration_seconds,
        "startup_seconds": outcome.startup_seconds,
        "model_wait_seconds": outcome.model_wait_seconds,
        "mcp_seconds": outcome.mcp_seconds,
        "shutdown_seconds": outcome.shutdown_seconds,
        "apply_seconds": outcome.apply_seconds,
        "model_requests": outcome.model_requests,
        "agent_turns": outcome.agent_turns,
        "input_tokens": outcome.input_tokens,
        "cached_input_tokens": outcome.cached_input_tokens,
        "output_tokens": outcome.output_tokens,
        "evidence_reads": [list(item) for item in outcome.evidence_reads],
        "provenance_reads": [list(item) for item in outcome.provenance_reads],
        "tool_trace": [
            {"name": name, "is_error": is_error} for name, is_error in outcome.tool_trace
        ],
        "error": outcome.error,
    }


def _metric(value: int | None) -> str:
    return str(value) if value is not None else "unavailable"


def _seconds(value: float | None) -> str:
    return f"{value:.3f}" if value is not None else "unavailable"


def _report_values(label: str, values: Iterable[str]) -> str:
    rendered = ", ".join(values)
    return f"- {label}:" + (f" {rendered}" if rendered else "")


def _tokens(text: str) -> set[str]:
    return {word for word in _WORDS.findall(text.lower()) if word not in _STOPWORDS}


def _similar_pairs(entries: list[set[str]], threshold: float) -> Iterator[tuple[int, int, float]]:
    """Every pair of word sets overlapping by at least the threshold, in index order.

    Two such sets must share one of their rarest words, so only pairs that do are compared."""
    frequency = Counter(word for entry in entries for word in entry)
    rarest: list[list[str]] = []
    holders: dict[str, list[int]] = {}
    for index, entry in enumerate(entries):
        ranked = sorted(entry, key=lambda word: (frequency[word], word))
        must_share = math.ceil(threshold * len(ranked) - _ROUNDING_SLACK)
        rarest.append(ranked[: len(ranked) - must_share + 1])
        for word in rarest[index]:
            holders.setdefault(word, []).append(index)
    for left, entry in enumerate(entries):
        candidates = {right for word in rarest[left] for right in holders[word] if right > left}
        for right in sorted(candidates):
            overlap = len(entry & entries[right]) / len(entry | entries[right])
            if overlap >= threshold:
                yield left, right, overlap


def _duplicate_key(record: MemoryRecord) -> str:
    return json.dumps(
        {
            "type": record.type,
            "fields": record.fields,
            "abstract": record.abstract,
            "body": record.body,
            "valid_from": record.valid_from or record.created,
            "author": record.author,
            "links": record.links,
            "provenance": record.provenance,
        },
        sort_keys=True,
        ensure_ascii=False,
    )


def _group_key(group: str) -> str:
    key = "".join(_WORDS.findall(group.lower()))
    return key[: -len(_PLURAL)] if key.endswith(_PLURAL) and len(key) > len(_PLURAL) else key


def _as_instant(value: str | None) -> str:
    if not value:
        return ""
    try:
        return timestamp.canonical(value)
    except ValueError:
        return ""


SECONDS_PER_HOUR = 3600.0
STAMP_FORMAT = "%Y%m%dT%H%M%S%f"
