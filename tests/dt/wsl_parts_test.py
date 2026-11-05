"""The WSL harness parts that dt checks and applies equal the ones wsl/lib/config.sh applies."""
import json
import re
import unittest

from dtcase import ROOT


def manifest_parts(command):
    # Everything after the profile name is a part id; flags and the profile value come first.
    return command[command.index("wsl") + 1:]


def config_parts():
    text = (ROOT / "wsl/lib/config.sh").read_text()
    call = re.search(r'/apply\.py"(?:[^\n]*\\\n)*[^\n]*', text)
    assert call, "wsl/lib/config.sh no longer calls apply.py"
    return re.findall(r"\b[a-z]+\.[a-z]+\b", call.group(0).split("/apply.py", 1)[1])


class WslHarnessParts(unittest.TestCase):
    def setUp(self):
        components = json.loads((ROOT / "components.json").read_text())["components"]
        self.entry = next(c for c in components if c["id"] == "wsl-harness")

    def test_check_and_apply_list_the_parts_wsl_config_applies(self):
        # Order is not part of the contract: apply.py runs the parts it is given.
        expected = sorted(config_parts())
        self.assertEqual(len(expected), 13)
        self.assertEqual(sorted(manifest_parts(self.entry["check"])), expected)
        self.assertEqual(sorted(manifest_parts(self.entry["apply"])), expected)


if __name__ == "__main__":
    unittest.main()
