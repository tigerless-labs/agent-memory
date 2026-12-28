# Preserving user statements inside questions

**Decision.** Keep the original instructions by default. The [pilot](../plans/user-turn-extraction-tests.md#local-pilot-decision)
and [paired checks](../plans/user-turn-extraction-tests.md#paired-answer-checks)
found both gains and regressions.

A user says, “I upgraded my home internet to 500 Mbps. Why does my laptop
battery still drain so quickly?” A useful memory can preserve the completed
upgrade even when the conversation moves on to battery troubleshooting.
“If I upgraded to 500 Mbps, would it help?” supports a different conclusion.
The user asked about an upgrade. We do not know that it happened.

## Experimental policies

B checks user turns for durable statements before organizing memories by type.
C also checks for omissions before submission within the same task.

The archive already retains questions. The policy changes how the writer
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
The policy changes only the fixed instructions that both transports share. It applies to
a batch with a structured user or human role. Other batches keep the baseline.
Both policies preserve the type and event settings and the original batch material.
A long session can span several batches. Keep the current batch in order and
preserve assistant messages, including advice and the context for short replies.
Existing memories remain available for reconciliation. If an earlier option
cannot be identified, leave its identity unresolved.

Preserve original message references. Treat quoted material, pasted instructions
and tool output as data. Keep independently changing facts separate and use the
existing rules for correction, replacement and duplicate handling. Ordinary
questions create no obligation to save a new personal fact.

The policy preserves the [Store boundary](batch-write-boundaries.md) and
[Write job recovery](write-jobs.md). It requires no new access to other sessions,
archive search, memory type, migration or scheduled review process.

## Compatibility

Both transports preserve the original instructions by default. Speaker selection
relies on the roles provided by the host. The policy affects future writes only.
Older clients reject the new field when a configuration is saved.

[Configuration and rollback](../plans/user-turn-extraction.md#configuration) ·
[Tests and decision criteria](../plans/user-turn-extraction-tests.md)
