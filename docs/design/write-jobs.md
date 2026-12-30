# Write jobs

A boundary hands distillation to a detached worker; the hand-off is a durable Write job, not a
process that may vanish. The job queue is runtime state beside the watermarks and the pending
queue: one file per requested distillation, written atomically under one Store-local advisory
lock. Truth files stay untouched, and losing the queue costs retries, never memories.

## Jobs

A job records its session, the target message index it must distill through — the archive
watermark's consumed value when the job was created — and its state: queued, running,
succeeded, failed, dead, or cancelled. Enqueueing is idempotent per session, and it respects
what a run can honestly claim: a queued job for the same session is extended to the newest
target, so duplicate boundaries coalesce into one run, while a boundary arriving during a run
records a follow-up queued job instead — the running worker distills the backlog snapshot it
took, and the success fence lets the follow-up complete without a reasoner call once that run
has already covered the ground.

Claiming is atomic. A worker takes the oldest due queued job, or reclaims a running job whose
lease expired while that session's distill lock is free — a lock still held means a worker is
alive and the claim stands down. A running worker extends its lease by heartbeat. A caught
failure marks the job failed with exponential backoff carrying a bounded, per-job deterministic
jitter, and it re-enters the claimable pool when the backoff elapses; a job that exhausts its
attempt cap dies and returns to the queue only by an explicit retry command.

The watermark is the success fence. Before a worker reasons, and again once it holds the
distill lock, a job whose session has already distilled through the job's target completes
without a reasoner call. A crash after the watermark settles but before the job closes
therefore never repeats a Write — and neither does a crash after claiming, before reasoning,
or mid-trace: the recovery run closes the job, and a trace torn mid-write is sealed by the
next append. A corrupt job file is renamed aside and reported; a broken record never crashes
a hook.

## Traces

Every job run appends one JSONL trace: the run's target and transport, each batch and round,
every tool call as an argument digest and length, applied and rejected operations with their
field errors, repair rounds, reported usage, and finish counts. When Claude Code succeeds
without an accepted submission, the validation error and trace include the result subtype,
turn and permission denial counts, stop reason, and a short redacted answer excerpt.
Tool arguments stay digested unless explicitly enabled. Strings are redacted on write and
read. Traces are runtime state bounded by size and retention.

## Surface

The hook enqueues before it spawns the detached worker, which runs that one job; a failed
spawn leaves the job queued for the next opportunity. SessionStart and empty boundaries —
where Dream recovery already runs — launch one detached drain worker when due jobs exist. They
first queue any captured backlog that no job covers: a host may kill a hook after it archives
and before it enqueues, and that backlog would otherwise hold Dream back for good.
Single-job failures propagate. A drain reports each failure with a redacted error and
continues through due jobs so one failure cannot starve later work. `mem jobs` lists,
inspects — with the job's trace on request — retries, cancels, and collects; doctor reports
dead, failed, and lease-expired jobs, plus quarantined job files. There is no resident service
and no supervisor: lease expiry and re-entry do the recovery.
