"""Put lib's own test support on sys.path for the suites in this folder.

Trial B shape (spike): a conftest here, not a per-folder pytest.ini, which would shadow the root
conftest's pure-process ban and caller-env isolation. Root pyproject still owns testpaths.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))
