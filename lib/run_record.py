"""The run record's names: the keys a task's run is kept under in its bead's metadata, and the
value /todo writes as what drives it. The board writes and reads a run and a /todo drive writes
the same record, so the names live here, in the folder both load and neither imports the other through.
"""

HARNESS = "av_harness"  # a run's harness field, named in RUN_KEYS
RUN_KEYS = ("av_worktree", "av_branch", "av_base", HARNESS, "av_session")  # a run's five fields
DRIVER = "av_driver"  # what drives the task when the board does not
TODO_DRIVE = "todo"  # DRIVER's value for a /todo drive
