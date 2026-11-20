"""todo.py append <dag> <ticket-file> --reason <text> [--after <id>]: a written ticket joins the plan.

todo.py's main loads this file by path and hands its own module in as `helper`, so nothing here is
imported from todo. A stub until its ticket fills run() in: it refuses for now.
"""

from typing import Any


def run(helper: Any, args: Any) -> str:
    raise helper.TodoError("append is not built yet")
