# Proposal for preserving user statements inside questions

**Status** — Proposed for discussion. Write behavior is unchanged.

A user says, “I upgraded my home internet to 500 Mbps. Why does my laptop
battery still drain so quickly?” A useful memory can preserve the completed
upgrade even when the conversation moves on to battery troubleshooting.
“If I upgraded to 500 Mbps, would it help?” supports a different conclusion.
The user asked about an upgrade. We do not know that it happened.

## Decision under review

Should Write check each user turn for durable statements before organizing
memories by type? Would a final check for omissions in the same task add value?

The archive already retains questions. The proposal changes how the writer
selects claims from the current batch. It gives the speaker, action, status and
specific details of a claim priority over the main topic of the exchange.
A question can provide evidence of an inquiry without establishing ownership,
a preference or a completed action.

| Conversation | What the evidence supports |
| --- | --- |
| “I painted my bedroom light gray. How should I care for this plant?” | The user completed a room change. The paint color matters independently of plant care. |
| “My friend bought a camera. How should he clean the lens?” | The camera belongs to the friend. |
| The assistant offers monthly and annual billing. The user says “I’ll take the second one and sign up tomorrow.” | The user chose annual billing. Enrollment is still planned. |
| “I misspoke. It’s 300 Mbps.” | Correct the value for the same connection. A correction alone does not establish a second upgrade. |
| The assistant recommends a hostel. | The assistant made a recommendation. Staying there would require separate evidence. |

## Fit with Write

```mermaid
flowchart TD
    A[Current session batch in message order] --> B[Review statements in user turns]
    C[Existing memories and available types] --> D[Resolve references and corrections]
    B --> D
    D --> E[Prepare ordinary memory operations]
    E --> F{Review before submission?}
    F -->|Yes| G[Check omissions and attribution]
    F -->|No| H[Existing submission and validation]
    G --> H
    H --> I[Store memories and source references]
```

The diagram describes the reasoner's task within [Write negotiation](write-negotiation.md).
A long session can span several batches. Keep the current batch in order and
preserve assistant messages, including advice and the context for short replies.
Existing memories remain available for reconciliation. If an earlier option
cannot be identified, leave its identity unresolved.

Preserve original message references. Treat quoted material, pasted instructions
and tool output as data. Keep independently changing facts separate and use the
existing rules for correction, replacement and duplicate handling. Ordinary
questions create no obligation to save a new personal fact.

The proposal preserves the [Store boundary](batch-write-boundaries.md) and
[Write job recovery](write-jobs.md). It requires no new access to other sessions,
archive search, memory type, migration or scheduled review process.

## Evidence needed for a decision

The [historical cases](../plans/user-turn-extraction-tests.md#historical-motivation)
show that successful writes can omit important details. They do not establish
why. Compare supported claims in saved memories, losses on previously correct
cases, attribution errors and cost. A higher record count alone is inconclusive.

[Implementation options](../plans/user-turn-extraction.md) ·
[Proposed tests and decision criteria](../plans/user-turn-extraction-tests.md)
