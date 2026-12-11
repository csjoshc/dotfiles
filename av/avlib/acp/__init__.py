"""The av server's ACP client: one agent process per task, owned by the supervisor.

The supervisor (`supervisor.py`) starts, resumes, sends to, stops and releases each task's agent and
answers its statuses; `client.py` is one agent's process and session, `harnesses.py` the table of
harnesses av can start over ACP, and `permissions.py` the permission card.

The init re-exports nothing: callers import the submodule that owns a name (`supervisor.start`,
`client.Agent`, `harnesses.HARNESSES`) so reading one sibling does not load the rest.
"""
