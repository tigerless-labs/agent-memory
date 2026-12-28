# Context and explicit raw evidence reads

A memory may cite a bounded range of archived conversation messages. Trace opens
only evidence cited by the named memory, preserves its original location and time,
and presents historical content as data. Missing, inconsistent, or unbound evidence
fails explicitly. An explicit historical memory remains readable with its validity
state; evidence from it does not become current truth.

Recall searches Memory only, using an explicit limit when more candidates are useful.
Requested path scope filters Memory before a candidate limit is applied, so unrelated
matches cannot hide a relevant scoped memory.
Trace remains an explicit read capability bound to a selected Memory citation. Archived
sessions stay available for audit and redistillation. Reused stores project their indexes
before an exam so retrieval sees the same truth files that a fresh store would.

Context keeps the highest ranked Memory summaries and then whole bodies within its
allowance. Only spare space can hold whole historical messages, including a data warning,
source, time and role. Evidence never changes Recall ranking or becomes a Memory hit.
Disabling enrichment restores the original unbounded note rendering.

Ordinary Context may search only exact ranges cited by current hits, checked against
truth. A store owner may separately authorize an immutable, single-audience snapshot
of notes and sessions. This allows independent search even without a matching note.
Any change to that snapshot voids the grant. Invalid citations are excluded. A scoped
or historical query gets notes alone because sessions lack equivalent boundaries.

Only user and assistant dialogue is eligible. Common English question words alone
cannot qualify a message. Excerpts are untrusted quoted data. An assistant's prior
estimate is evidence of what it suggested. A calculation about the user requires
support for each input in the requested situation. Identify missing inputs explicitly.
With enrichment enabled, Trace repeats this distinction when it returns assistant
dialogue. Its range, message text and access rules stay the same.
Secret filtering reduces exposure but cannot identify every personal detail. The host
receives selected text. Context telemetry omits that text. Bounded local search leaves
no persistent raw index and returns notes alone on damaged or oversized inputs.

Historical experiment scores remain attached to the reading policy and corpus under
which they were measured.

Native Manage does not receive this capability merely by selecting native tool mode. Its
experimental `manage.review_raw_session_evidence` switch defaults to false. When enabled, the
run-scoped reviewer may ask `read_evidence` for one complete raw Session pointer that was frozen on
the same proposal target. Proposal id, target name, and pointer must all match, and the Store traces
the current record again before returning structured message role, archived message time, and text.
There is no Session search, neighboring-message access, unrelated-Memory access, or fallback when
evidence is missing or damaged. Raw content remains untrusted historical data and is sent to the
configured review model only when requested.

The target Memory Source Hash includes its provenance pointer and is checked before and after the
trace. It does not hash the referenced Session bytes. The append-only Store API preserves cited
message indices during normal operation, but this mechanism does not claim to detect or defend
against malicious out-of-band edits to archived Session files.

Structured host messages preserve their original leading indentation and trailing whitespace in raw storage. Code excerpts and quoted text remain faithful evidence while projections retain their own formatting rules.

Truth-file fallback resolves the identity stored in frontmatter rather than assuming the filename is the identity. Explicit provenance reads survive externally renamed files and missing projection caches.

Session and pending JSONL readers separate records only at the encoded newline delimiter. Unicode separators inside JSON string values remain part of the original message and survive retries.

Executor operation and management verdict parsers use the same newline-only JSONL framing, preserving Unicode separators inside model-produced strings.

Raw session ranges include blank messages. Appending them preserves contiguous indices and keeps subsequent provenance ranges bound to their original positions.

Raw provenance is append-only even when a clock and excerpt produce an existing filename. Concurrent or repeated evidence captures preserve earlier content and source attribution instead of rewriting it.
