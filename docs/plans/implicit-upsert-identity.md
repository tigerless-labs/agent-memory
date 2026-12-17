# Keep automatic upserts separate across schema keys

An automatic name can coincide with a memory owned by another project or
type. Treating that match as a move removes the first memory.

1. Define the distinction between an upsert by key and an explicit move in
   the batch write design.
2. Reproduce collisions in Store tests, including a retry in the same batch,
   then exercise scoped recall through the CLI after a rebuild.
3. Resolve implicit upserts under the writer lock against canonical memories.
   Reuse the matching name or allocate a free name without moving another key.
4. Verify the shared write path, explicit moves, history, links and rollback.
   Run the project checks and exercise the installed CLI in a fresh store.

Acceptance: each distinct key remains addressable by its returned name;
retrying an upsert changes only that memory, including after a rebuild.

Verification: the original Store lost the first file in a cross-project
write. With the change, four concurrent CLI processes wrote a shared subject
in distinct scopes. Rebuilding and retrying in reverse order preserved all
four names and scoped results.
