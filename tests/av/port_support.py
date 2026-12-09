"""The three loopback ports a test's av server listens on, assigned by the OS.

av uses one port for its API and the next two for its shell and content listeners, so the three must be
free in a row. The first is asked of the OS (bind port 0) and the next two are checked while all three
are held: two test runs, or two servers in one process, then never get the same port.
"""

import socket

TRIES = 100


def neighbours() -> list[socket.socket]:
    """Three sockets holding consecutive free loopback ports, in port order.

    Hold them until the server is about to bind, then close them. A triple whose neighbours are taken
    is dropped and asked for again: the OS assigns the first port, the next two have to be free too.
    """
    from avlib import core

    for _ in range(TRIES):
        held = [socket.socket()]
        # Accepted sockets inherit this flag: without it a restarted server cannot rebind on Linux
        # while the old connections sit in TIME_WAIT (macOS allows the rebind either way).
        held[0].setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        held[0].bind((core.HOST, 0))
        first = held[0].getsockname()[1]
        if first > 65533:  # no room for the next two
            held[0].close()
            continue
        try:
            for port in (first + 1, first + 2):
                held.append(socket.socket())
                held[-1].setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                held[-1].bind((core.HOST, port))
            return held
        except OSError:  # one of the next two is taken
            for taken in held:
                taken.close()
    raise RuntimeError("no three free ports in a row")
