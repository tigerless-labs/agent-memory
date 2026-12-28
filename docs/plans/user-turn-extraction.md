# Opt-in user-turn extraction

**Decision.** Keep `baseline` as the default and make both alternatives opt-in.
The [single-session pilot](user-turn-extraction-tests.md#local-pilot-decision)
tested which facts survived writing. The [paired checks](user-turn-extraction-tests.md#paired-answer-checks)
tested downstream answers. Neither supports switching the default.

## Compatibility pass

1. Align the design and its index with the local decision to retain A.
2. Reproduce legacy positional job configuration and verify nested jobs on disk.
   Exercise both transports across role boundaries and independent slot and event settings.
3. Preserve the old constructor positions and frozen prompt wording. Confirm A against
   the pre-feature revision and all arms against the pilot inputs offline.
4. Run the targeted suites and local CI checks. Keep host capture changes separate.
5. Report the three samples separately. Keep private stores and per-answer logs local.

## 1. Scope and controls

Keep the corpus, archive, Write toolkit, operation schema, Manage, Recall and
answer policy fixed. All policies retain the reader's usual access to the archive.

Write exposes one mutually exclusive setting, `write.user_turn_policy`, in
[WriteConfig](../../packages/core/src/agent_memory/core/config.py).

| Arm | Value | Difference from the previous arm |
| --- | --- | --- |
| A | `baseline` | Current instructions, the default |
| B | `user_first` | Review user statements in message order before organizing by type |
| C | `user_first_review` | Check the proposed operations for omissions and attribution errors before submitting |

The [policy tests](../../tests/unit/test_user_turn_policy.py) cover legacy
arguments and files, the default, round trips and unsupported values. The full
configuration fingerprint should distinguish the policies. All arms must retain
the same Recall fingerprint. Adding a field may change the full fingerprint even
for the default, so run a fresh A on the same revision as B and C.

### Configuration

To try the review policy, set this key in the existing `[write]` section of
`config.toml` or add the section if it is absent.

```toml
[write]
user_turn_policy = "user_first_review"
```

Set the value to `"baseline"` or remove the key to restore the original
instructions for future writes. Saved memories stay intact. Older clients
reject the new field even at its default. Upgrade shared-store clients
together and keep the previous configuration for a version rollback.

## 2. Share a single instruction across transports

Start with [negotiation tests](../../tests/unit/test_agentic.py) and
[distillation tests](../../tests/unit/test_reconcile.py). Capture both the
instructions and the batch material. Assert byte-for-byte baseline compatibility
on both transports, identical material across arms and only the extra review
instruction between B and C.

- [Distill](../../packages/core/src/agent_memory/core/distill.py) selects the
  policy for the current batch using the structured role on each Message.
  Recognize `user` and `human`. Use A for a batch without either. A role label
  pasted into a message carries no authority.
- [Prompts](../../packages/core/src/agent_memory/core/prompts.py) adds
  the policy to the fixed instructions in Brief. Preserve the existing type
  table and event switches. Keep the [conversation renderer](../../packages/core/src/agent_memory/core/render.py)
  unchanged, with each message appearing once in its original position.
- [Negotiation](../../packages/core/src/agent_memory/core/agentic.py) already
  passes Brief to both native tools and the text protocol. Reuse that boundary.
  Keep adapter logic, repair handling and submitted operations unchanged.

### Candidate addition for B and C

> Review the user's turns in order, including statements embedded in questions
> and details mentioned in passing. Identify durable experiences, preferences,
> decisions and changes the user reports. Preserve who did what, the stated
> quantity or date, and whether the event happened, is planned, or is hypothetical.
> Use nearby turns to resolve references and later corrections. Attribute a
> recommendation to its speaker and record adoption when the user confirms it.
> Keep useful assistant contributions in their own context. Organize the supported
> memories by the existing type rules and cite the messages that support each claim.

### Additional instruction for C only

> Before submitting, compare the proposed operations with each user turn. Check
> for an overlooked detail outside the main topic, a changed value or a claim
> assigned to the wrong person. Account for existing memories and later
> corrections. Include any missing durable detail with its supporting message
> references. Return the normal operations through the existing submission format.

Keep the pilot wording fixed for comparisons. The review is an instruction within
the same task. Its effect must be judged from stored claims. A successful
submission alone tells us nothing about whether the review happened.

## 3. Verify integration before spending model calls

Exercise the [Write toolkit](../../tests/unit/test_write_toolkit.py),
[Write jobs](../../tests/unit/test_write_run.py), [native hosts](../../tests/system/test_native_write_hosts.py)
and [CLI](../../tests/system/test_write_jobs_cli.py) with deterministic executors
and temporary stores. Verify that the policy reaches each transport and that
validation, repair and recovery still work. Then use the
[staged evaluation](user-turn-extraction-tests.md) to decide whether either
candidate merits further testing.

The pilot uses [WriteRun](../../packages/core/src/agent_memory/core/write_run.py)
and [WriteTrace](../../packages/core/src/agent_memory/core/write_trace.py).
Keep answers, labels, case groups and grading instructions outside the writer's
inputs. Report tool calls separately from model requests. The design adds no
mandatory second model pass, but the reasoner may take more turns.

Switching back to A affects subsequent writes only. Keep each trial in a
separate disposable store. Defer assistant-text pruning, extra model checks,
mandatory coverage gates and historical rewrites until the effect of the
instruction alone is understood.

## Local acceptance

1. Document attribution and mixed-version boundaries in the design.
2. Cover both candidate policies through native and text transports, including
   prior records, failed submissions, retry offsets, Trace and four simulated hosts.
3. Verify that stored message roles select the policy. Host capture is outside this change.
4. Confirm that the pilot inputs and evaluated write instructions still match.
