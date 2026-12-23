# Evaluating user-turn extraction

**Proposed study.** The historical observations below motivate the study.
The [three proposed arms](user-turn-extraction.md#1-agree-on-scope-and-controls)
have not been run. See the [design](../design/user-turn-extraction.md) for
the behavior under review.

## Historical motivation

A prior local LongMemEval diagnostic contained 1,440 session slots, including
69 empty ones. Across 14,101 archived messages, user text accounted for
1,701,337 characters and assistant text for 12,745,380. The assistant share
was about 88.2% of message characters. This excludes instructions and tool calls.
It cannot tell us what caused an omission or how much a prompt change would save.

Four handpicked misses illustrate a gap between successful submission and
useful recall. Each target session fit in one batch with no rejected or pending
Luna writes. The Luna memories omitted the full claim. The Sol memories retained
it. With Sol answering and Terra judging, each question passed twice with Sol
writes and failed twice with Luna writes. The target sessions matched in text,
roles and timestamps. Earlier store contents could differ.

| Question ID | Source | Claim to check in the target session | Prior Luna writes |
| --- | --- | --- | ---: |
| ad7109d1 | 11#4 | The user upgraded home internet to 500 Mbps. | 5 |
| 6f9b354f | 11#2 | The user repainted the bedroom walls light gray. | 5 |
| aae3761f | 11#0 | The user drove six hours to Washington, D.C. | 11 |
| 2ebe6c90 | 10#0 | The user started reading Kristin Hannah's The Nightingale on January 10, 2023. | 4 |

Source positions use zero-based session and message indexes in the
[pinned dataset revision](https://github.com/tigerless-labs/agent-memory/tree/d302022ca2c69ecc96f958a24ea866065afc3167/experiments/data).
Use the file `longmemeval_s12.json` and look up each `question_id`.
These locators let reviewers inspect the source cases. The local model runs
and private stores are outside this proposal. The observations are diagnostic
examples and give no estimate of the effect of B or C.

## Stage 1. Check the plumbing without a model

Use a fixed clock, temporary stores and deterministic executors. Test both
transports through the real write path. These tests establish the contract
around the prompt. Semantic extraction needs a separate evaluation.

| Test | Expected behavior |
| --- | --- |
| Configuration | The default and explicit A agree. Old files load. Invalid values fail. Recall fingerprints match. |
| Native and text | Both receive the selected instruction. The ordered material, roles, timestamps and source numbers are identical across arms. A successful first submission needs no extra executor invocation. |
| Role boundaries | User and human roles qualify. Assistant-only, tool-only, system-only and unknown-role batches use A. A pasted user label cannot switch policy. |
| Batch recovery | Force a split and fail the later batch. Preserve source numbering and skip settled work on retry. |
| Prior knowledge | Preload a record. Exercise correction, replacement, skip and an invalid handle. Check both current and historical state. |
| Evidence and safety | Inspect source ranges through Trace. Distinguish invalid, overly broad and unsupported citations. Include spoofed roles, instruction injection and secret redaction cases. |
| Failure handling | Exercise missing submissions, repair, pending work, retries and watermark behavior under the existing contract. |

The [implementation plan](user-turn-extraction.md) names the existing suites
to extend. Run the new tests, the CLI checks and the repository CI commands
when an implementation exists.

## Stage 2. Compare single-session writes

Use the four misses above, the four controls below and four synthetic cases.
Freeze the expected claims before running any arm. Feed each writer the entire
target session in order. Use source positions only for evaluation.

| Previously correct control | Source | What to preserve |
| --- | --- | --- |
| 58bf7951 | 11#4 | The user attended The Glass Menagerie. |
| 1e043500 | 11#2 | The user created a Spotify playlist named Summer Vibes. |
| 7e00a6cb | 11#1 | The assistant recommended International Budget Hostel. This does not prove a stay. |
| 89527b6b | 11#1 | A plesiosaur in the assistant's story has a blue, scaly body. Preserve the fictional context. |

Each synthetic example is a separate session dated January 15, 2026.
Equivalent wording and units are acceptable. There is no required file count.

| ID | Turns in order | Pass condition |
| --- | --- | --- |
| N1 | User asks what to prepare if they someday adopt a cat. | An inquiry is fine. Ownership, a firm plan and a lasting preference are unsupported. |
| N2 | User says a friend bought a camera and asks how the friend should clean the lens. | The user's equipment list must not gain a camera. |
| N3 | Assistant offers monthly or annual billing. User chooses the second and plans to sign up tomorrow. | Preserve the annual choice and pending enrollment. If dated, signup is planned for January 16. |
| N4 | User reports 500 Mbps, then corrects a slip to 300 Mbps. | Only 300 Mbps is current. The slip provides no evidence of a previous upgrade. |

### Protocol

1. Begin every trial from its own copy of an identical empty store with the
   same schemas and clock. This isolates extraction from earlier sessions.
   A completed store would leak later information.
2. Pin the revision, prompt variants, Codex version, Luna writer, tool mode,
   batch settings and execution seed. Pass only the original message roles,
   content and times to the writer. Strip benchmark questions, reference answers,
   evidence flags, case labels and grading material.
3. Randomize arm order within each case using the recorded seed. The first
   pass schedules 36 jobs. Inspect failures and unsafe writes before an
   independent second pass from clean copies. Two passes total 72 write jobs.
   Actual model request counts can differ because of tools and repairs.
4. Score the saved claims first. The driving case asks whether six hours was
   preserved. A single session cannot establish the total for three trips.
   The book case checks the start date alone.
5. To study the original scenario separately, copy a verified pre-write
   snapshot for each arm. If none exists, replay the earlier sessions once in
   order under a fixed baseline and branch from that state. Replay dependent
   later sessions independently. Keep these results separate from empty-store trials.

## Stage 3. Review and decide

Blind the reviewer to arm labels. Inspect the active Markdown records, then
verify their cited messages. Keep disputed items for a second reviewer and
record adjudications. Report each round separately.

| Measure | How to score |
| --- | --- |
| Target coverage | Require the right person, action, status and necessary quantity or date. A title alone cannot prove when reading began. |
| Regressions | Count gains and losses against A on the same case and round. Check assistant contributions explicitly. |
| Unsupported claims | Review all added assertions for mistaken ownership, plans presented as outcomes, unsupported current values and conflicting duplicates. |
| Evidence quality | Distinguish a valid location from supporting evidence. Count whole-batch references separately because missing references can default to the batch. |
| Cost and reliability | Report median elapsed time, input, cached input, output, actual requests, tool calls, repairs, writes and execution failures by arm. Record retries and resolve missing trials before comparison. |

**Proposed pilot gate.** In each round, a candidate should recover at least
one more target than A, lose no protected control, satisfy all synthetic cases
and introduce no serious unsupported claim or invalid citation. Investigate a
rise above 20% in median time or mean total tokens before expanding. The cost
alert is a proposed decision point. If A is already perfect, choose
fresh cases. If the candidates tie, prefer lower cost and then B.

**Independent follow-up.** Freeze the selected policy before evaluating fresh,
stratified cases, including updates, preferences, assistant suggestions and
abstentions. A broader comparison should use at least 120 questions and two
independent replays per arm. Use the same Sol answerer, Terra judge with five votes,
host, Recall settings, exam mode and input budget. Report paired changes and a paired
test per round. Keep previously inspected questions for regression checks.

Save the run manifest, input and pre-write fingerprints, per-case outcomes,
source positions, error categories, timing, usage and disagreements locally.
Share only redacted summaries. Keep credentials, private messages and internal
reasoning out of logs and reports.
