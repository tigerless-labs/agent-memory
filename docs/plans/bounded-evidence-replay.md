# Review a bounded evidence pilot

1. Define the isolated evaluation boundary in the [design](../design/bounded-evidence-replay.md).
   Keep production Memory, Recall and Trace behavior unchanged.
2. Specify the paired score accounting, evidence selection and failure cases in unit and
   command-line tests. Implement only the three policies used in the primary comparison.
3. Publish a small numerical fixture with both rounds, including regressions. Recompute the
   table and verify the selected excerpts against the pinned benchmark without a model.
   Keep raw sessions, model replies, credentials and local paths outside the change.
4. Check the documented commands in a clean checkout and run the project checks.
