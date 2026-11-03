# Parallel tickets

Use this when work is intentionally split across concurrent workers.

1. Define independently verifiable behavior slices and keep their tests and required consumer changes with them.
2. Record real dependencies in the ticket format the runner uses; check that referenced tickets exist and the graph is acyclic.
3. Run concurrent writes only in separate worktrees or other approved isolation, with disjoint ownership and no hidden shared refactor.
4. Serialize work when shared files, interfaces, or unsettled decisions can conflict.
5. Give each worker the relevant scope, constraints, evidence requirements, and approved decisions.
6. Verify each slice and the affected integration; retain the named retirement step for staged migrations.

Choose concurrency based on the work and available runner, not a fixed worker count.
