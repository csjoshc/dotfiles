"""Live smoke of av's ACP client against omp's own ACP server, started inside the user's g-omp launcher: acp_smoke_live.Smoke, run by tests/live.sh."""

import unittest

import acp_smoke_live


class GOmpSmoke(acp_smoke_live.Smoke, unittest.TestCase):
    HARNESS = "g-omp"


if __name__ == "__main__":
    unittest.main()
