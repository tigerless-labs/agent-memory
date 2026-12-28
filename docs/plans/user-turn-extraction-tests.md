# Evaluating user-turn extraction

**Decision.** Keep A as the default. The [three policies](user-turn-extraction.md#1-scope-and-controls)
were tested on single sessions. The [paired answer checks](#paired-answer-checks)
compare A and C on longer histories. See the [design](../design/user-turn-extraction.md).

## Historical motivation

Historical evidence: `experiments/runs/20261223-terra-ab/` (Luna and Sol comparison).
The message counts below cover 6,999 user and 7,102 assistant messages.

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

Local checks cover the Write policy in `tests/unit/test_user_turn_policy.py`,
the four simulated native hosts in `tests/system/test_native_write_hosts.py`
and the CLI in `tests/system/test_write_jobs_cli.py`. Existing unit suites
`test_progressive_trace.py`, `test_write_trace.py`, `test_agentic.py` and
`test_regression_capture_secret_redaction.py` cover evidence resolution,
trace redaction, repair events and secret filtering. The model runs send
structured messages directly to the archive. They do not test the
accuracy of a host's transcript parser.

### Offline compatibility checks

The constructor test passes the job settings in their original positional
slot. Each policy also round-trips with non-default job settings. The
transport checks combine both slot modes and event settings with structured
roles, missing roles and pasted labels. They require an identical first
request after removing only the selected additions.

Local evidence: `experiments/runs/pr148-local-compat/`. The default requests
matched the pre-feature revision across all 72 role, transport and setting
combinations. The 36 pilot fixtures retained their pre-write, instruction,
material and configuration fingerprints. This offline check used no model
and leaves the pilot decision unchanged.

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

**Proposed independent follow-up.** Freeze the selected policy before evaluating fresh,
stratified cases, including updates, preferences, assistant suggestions and
abstentions. A broader comparison should use at least 120 questions and two
independent replays per arm. Use the same Sol answerer, Terra judge with five votes,
host, Recall settings, exam mode and input budget. Report paired changes and a paired
test per round. Keep previously inspected questions for regression checks.

Save the run manifest, input and pre-write fingerprints, per-case outcomes,
source positions, error categories, timing, usage and disagreements locally.
Share only redacted summaries. Keep credentials, private messages and internal
reasoning out of logs and reports.

## Local pilot decision

Keep A. In round one, B and C each retained the same number of targets as
A and lost a different control. In round two both retained one more target.
Neither met the gate in both rounds. Keep the default. These are selected single-session
claims, with no retrieval, answering or benchmark scoring.

| Round | Arm | Targets / 4 | Controls / 4 | Synthetic / 4 | Unresolvable references | Median seconds | Mean tokens |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | A | 3 | 3 | 4 | 0 | 103.49 | 50,259 |
| 1 | B | 3 | 2 | 4 | 0 | 112.68 | 64,907 |
| 1 | C | 3 | 2 | 4 | 0 | 94.92 | 52,930 |
| 2 | A | 3 | 2 | 4 | 1 | 72.31 | 54,839 |
| 2 | B | 4 | 3 | 4 | 0 | 99.81 | 55,751 |
| 2 | C | 4 | 3 | 4 | 0 | 71.09 | 52,263 |

A single reviewer assessed shuffled opaque IDs before revealing the arms.
The strict reading of one round-two hostel control requires the saved
claim to connect the named hostel to the recommendation. Crediting the
separate entity and generic recommendation together would raise A to
three controls that round. This open judgment does not affect the decision.
N2 in A's second round preserved the right owner but cited a nonexistent
message. Citation validity is scored separately from ownership.
All six story outputs missed at least one required appearance detail.
Record counts and resolvable references alone overstate coverage.

Local evidence: `experiments/runs/20261226-user-turn/` contains the frozen
manifest, per-trial `cases.csv`, cost breakdown in `summary.csv`, blinded
reviews and source audits. Inputs came from the pinned dataset and four
synthetic sessions. The write policy is the only varied setting. The run
used Codex native tools with `gpt-5.6-luna` at base `bcfa604a` plus the local
patch.

## Paired answer checks

Both checks used Codex, `gpt-5.6-luna` for writing and answering, and
`gpt-5.6-terra` for five independent votes per answer. An answer needed
at least three positive votes to pass.
Each arm used one frozen store per question and fresh copies for two answer
rounds. The reader used the same default tools and Recall settings in both arms.
These rounds measure answer variation with fixed memories. They cannot
establish repeatability across writes.

| Sample | Round | A correct | C correct | C gained | C lost |
| --- | --- | ---: | ---: | ---: | ---: |
| Targeted, shared history | 1 | 3/5 | 3/5 | 1 | 1 |
| Targeted, shared history | 2 | 3/5 | 4/5 | 2 | 1 |
| Completed full histories | 1 | 21/27 | 21/27 | 3 | 3 |
| Completed full histories | 2 | 21/27 | 23/27 | 5 | 3 |

**Five targeted questions.** Three previous misses and two controls shared a
baseline history up to the first relevant session. A and C then wrote the
remaining sessions independently. C recovered a missed duration in both
rounds, lost one date calculation in round one and lost an abstention in
round two. This comparison isolates changes after the fork.

**Twenty-seven completed pairs.** Each arm processed all twelve sessions
independently. Only questions with two complete stores were eligible when
the larger run stopped. The sample spans six unevenly represented categories.
The 108 answers received 540 votes. Three questions favored C in both
rounds and one favored A in both rounds. On the five temporal questions C scored
2/5 and 3/5 against A's 3/5 and 4/5. On the five abstentions C scored 3/5
and 4/5 against A's 3/5 in both rounds.

The two-sided exact McNemar tests gave p = 1.00 and p = 0.727 by round.
Only one of the four original misses appeared in the 27 pairs. It favored
A in round one and C in round two. The two samples overlap. Keep them
separate and treat the results as exploratory. The proposed independent
120-question evaluation remains incomplete.

Local evidence: `experiments/runs/20261228-pr148-ac/` and
`experiments/runs/20261229-pr148-paired27/` contain the respective
paired outcomes, run settings and usage. The latter used the completed
stores from `experiments/runs/20261228-pr148-full120/` and its continuation.
Only aggregate results are included here.
