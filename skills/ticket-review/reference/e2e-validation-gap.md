# Integration evidence

Unit tests alone may miss failures at a runtime or integration boundary.
Check the ticket's risk and the behavior its evidence must prove.

- For a changed operator command, exercise the command the user will run.
- For deployment changes, check the running artifact when source validation cannot prove startup or connectivity.
- For shared state or external boundaries, test the relevant interactions and failure behavior.
- Reuse existing integration checks when they cover the change.

Report a missing check when it leaves a concrete risk unverified.
Do not require a separate end-to-end test, gate, artifact format, or line count for every ticket.
When an environment is unavailable, record the missing evidence and its effect on confidence.
