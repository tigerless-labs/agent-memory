# Bounded evidence replay

A summary can omit the detail a question needs. A related conversation can also
suggest an answer the user never gave. This pilot measures both outcomes on the
same questions with the same initial Memory hits.

## Decision

Keep [explicit raw evidence reads](raw-evidence-reads.md) unchanged. Compare three
ways to assemble a fixed exam in an isolated benchmark. The control keeps notes.
The notes-first policy uses only spare space for historical messages. The
excerpts-first policy reserves space for matching messages and repacks the notes.
It can expose a missing date at the cost of losing a useful note.

A single budget covers the returned notes, whole excerpts, source references and
a warning that historical text is data. Each question owns a separate archive.
The replay searches that archive independently of citations. This authority
exists only in the benchmark. It grants no new access to Recall, Trace or a host.

## What a reviewer can verify

The [replay guide](../../tools/bounded_evidence/README.md) separates three observations.

- Source positions show which original messages fit alongside the notes.
- Displacement shows which policy dropped previously visible note bodies.
- Votes show where fixed answers gained or lost credit, including abstentions.

A source position cannot prove a fact was used. A different message or a summary
can contain the same fact. Recorded votes cannot predict a new model run.
Require independent evaluation on representative questions and a scoped archive
access policy before considering any change to production defaults.
