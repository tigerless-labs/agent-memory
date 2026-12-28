# Can short excerpts recover details missing from notes?

This diagnostic compares three ways to fit notes and historical messages into
the same space. In a targeted sample, keeping the notes and adding excerpts
fixed 12 answers and broke 2. Both regressions came from the same question.
The [design](../../docs/design/bounded-evidence-replay.md) explains the
access boundary. The replay is independent of the current Context settings.

## Reproduce the comparison

From the repository root with Python 3.12, run the first command even in a
shallow checkout. It uses only the standard library and [recorded votes](pilot.csv).

```sh
python tools/bounded_evidence/replay.py
```

| Policy | Round 1 | Round 2 | Correct | Gained vs notes | Lost vs notes |
| --- | ---: | ---: | ---: | ---: | ---: |
| notes | 6/17 | 5/17 | 11/34 | 0 | 0 |
| spare | 10/17 | 11/17 | 21/34 | 12 | 2 |
| archive | 10/17 | 10/17 | 20/34 | 12 | 3 |

To replay retrieval as well, use a full Git checkout and SQLite with FTS5.
Install the workspace dependencies once. The replay itself uses no network,
model, credentials or existing memory store.

```sh
uv sync --all-packages --frozen
uv run --no-sync python tools/bounded_evidence/replay.py --verify-retrieval
uv run --no-sync pytest -q tests/unit/test_bounded_evidence.py tests/system/test_bounded_replay.py
```

Expect `Verified retrieval for 34 question-rounds.` followed by the same table.
The replay reads the public LongMemEval 12-session corpus at
[the pinned revision](https://github.com/tigerless-labs/agent-memory/tree/d302022ca2c69ecc96f958a24ea866065afc3167/experiments/data)
from local Git history into a temporary directory. For a shallow clone, fetch
the full history first with `git fetch --unshallow`. The check fails on a
different source order, context length or count of displaced note bodies.

## What the numbers mean

The 17 questions were selected after reviewing earlier runs. Ten answerable
questions had failed twice, three had passed twice and four required abstention.
Each question appeared in two rounds. Within each round the three policies saw
the same question, date and first successful search hits from the frozen W3
store. The answerer received fixed material with tools disabled. An agent
searching on its own could behave differently. These data cannot establish a
population accuracy gain or rank two policies separated by one answer.

| Question group | Notes | Spare | Archive |
| --- | ---: | ---: | ---: |
| Missing details | 0/10 | 7/10 | 6/10 |
| Time | 0/6 | 2/6 | 5/6 |
| Multiple sessions | 0/4 | 0/4 | 0/4 |
| Previously correct controls | 4/6 | 6/6 | 3/6 |
| Abstentions | 7/8 | 6/8 | 6/8 |

- **Recovered detail** (`ad7109d1`). A network speed mentioned in an unrelated
  exchange became visible and both answers changed from wrong to right.
- **Lost context** (`2ebe6c90`). The notes left too little room for a reading
  start date. Archive displaced two note bodies per round and recovered both
  answers. Across the panel it displaced a body in 21 of 34 cases. Spare
  displaced none.
- **False connection** (`a96c20ee_abs`). A conference venue did not establish
  where an undergraduate project was presented. Both excerpt policies turned
  two correct abstentions into confident mistakes.
- **Incomplete set** (`d682f1a2`). Only two of three services reached the answerer.
  Neither excerpt policy fixed this question.

## How to audit a row

Each row of [pilot.csv](pilot.csv) is one question and round. The three policy
columns count positive votes out of five. Three votes pass. A gain changes a
failed notes answer into a pass on that same row. A loss is the reverse.
No majority is taken across rounds.

The pilot used Codex CLI 0.178.0-alpha.5, gpt-5.6-luna for writing and answering,
and gpt-5.6-terra for grading. Identical prompts within one question and round
shared an answer and its votes. The 102 primary comparisons used 87 distinct
answer calls. A separate two-message check on two questions used four more
calls and is excluded from both tables. The full run took approximately
18 minutes to answer and 8 minutes to grade. Across the primary rows, spare
added about 308 input tokens on average including host overhead and cached input.

The length lists retain the ordered first-hit abstracts and the first four
bodies in Unicode characters. Placeholders of those lengths reproduce the fit
decisions without distributing note contents. Only the question and its own
redacted messages enter the archive search. The tool uses the project's ASCII
query terms and SQLite FTS5 rank with message order breaking ties. Whole
messages carry session, zero-based index, timestamp and speaker. Repeated
messages with the same speaker, timestamp and text count once.

The total context budget is 4,000 characters. Notes packs abstracts before
bodies. Spare fills unused space with at most four messages and 1,600
characters including the warning and attribution. Archive packs those messages
first. The source columns record the resulting ordered positions. The character
limit covers retrieved material only.

The replay verifies selection and recomputes historical grades. It cannot
regenerate model answers from lengths. Fresh answers require the original
note text or a new write run and a separate evaluation. No transcripts,
model replies, account details or private store paths are in the fixture.
