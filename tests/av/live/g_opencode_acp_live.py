"""Live smoke of av's ACP client against opencode's own ACP server, started inside the user's g-opencode launcher: acp_smoke_live.Smoke, run by tests/live.sh."""

import unittest

import acp_smoke_live


class GOpencodeSmoke(acp_smoke_live.Smoke, unittest.TestCase):
    HARNESS = "g-opencode"


if __name__ == "__main__":
    unittest.main()
