"""The tables of av-attach, the helper that opens a terminal on the machine with the browser: which kind
of machine this is, its terminals, and what makes it open an av-attach:// link with the helper.

Beside avlib and never inside it: this is client code, so it is no part of the server's version
(avlib/restart.py), and an edit here restarts no server. Nothing in avlib or av.py imports it.
"""
