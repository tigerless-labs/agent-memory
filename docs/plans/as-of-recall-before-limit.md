# Historical recall before candidate limits

A query for an earlier date can return no hits when later records fill the BM25
pool. Moving those records to history after deletion can hide older matches there too.

1. Define when the validity interval applies in the read contract.
2. Reproduce both cases with a frozen clock and check a scoped CLI query.
3. Reuse the existing interval check when selecting candidates from each surface.
   Keep the default search path and ranking unchanged.
4. Run the affected suites and verify a temporary store through the CLI.
