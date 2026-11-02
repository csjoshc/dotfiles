"""Node lookup for tests that run JS adapters; strict runs fail instead of skipping."""
import os
import shutil

MISSING = 'requires Linux Node.js from the configured zsh environment'


def require_node(test):
    node = shutil.which('node')
    if node:
        return node
    # Set by run.sh --strict so CI cannot go green without running these tests.
    if os.environ.get('WSL_TEST_STRICT') == '1':
        test.fail(MISSING)
    test.skipTest(MISSING)
