"""Live smoke of av's ACP client against devin's own ACP server, in-process: acp_smoke_live.Smoke, run by tests/live.sh."""

import unittest

import acp_smoke_live


class DevinSmoke(acp_smoke_live.Smoke, unittest.TestCase):
    HARNESS = "devin"


if __name__ == "__main__":
    unittest.main()
