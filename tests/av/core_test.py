"""avlib/core.py: `run`, the one process call every module that starts a process goes through."""

import sys

from avlib import core


def test_run_answers_the_status_and_what_was_printed():
    status, said = core.run([sys.executable, "-c", "import sys; sys.stderr.write('went wrong\\n'); sys.exit(3)"], 15)
    assert (status, said) == (3, "went wrong\n")
    # stderr is preferred on failure, stdout when stderr is empty.
    status, said = core.run([sys.executable, "-c", "print('on stdout')"], 15)
    assert (status, said) == (0, "on stdout\n")
    status, said = core.run([sys.executable, "-c", "import sys; sys.stdout.write('out'); sys.exit(1)"], 15)
    assert (status, said) == (1, "out")
    # Bytes that are not UTF-8 are replaced, never raised.
    status, said = core.run([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'\\xff\\xfe ok')"], 15)
    assert status == 0 and said.endswith(" ok")
    # It takes no input: a call that reads stdin does not hang, and reads nothing.
    status, said = core.run([sys.executable, "-c", "import sys; print(sys.stdin.read() == '')"], 15)
    assert (status, said) == (0, "True\n")
