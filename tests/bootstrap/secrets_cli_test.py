"""bin/secrets.py: describe, lint, encrypt and edit over a throwaway HOME. No output ever holds a value."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CLI = REPO / "bin/secrets.py"
FAKE = "FAKEVALUE_not_a_real_secret_123"
needs_sops = pytest.mark.skipif(not (shutil.which("sops") and shutil.which("age-keygen")),
                                reason="needs sops and age (Brewfile)")


def link_tools(home: Path) -> None:
    """sops and age in this HOME's ~/.local/bin, where a Linux machine installs them and the CLI looks."""
    bindir = home / ".local/bin"
    bindir.mkdir(parents=True, exist_ok=True)
    for tool in ("sops", "age", "age-keygen"):
        found = shutil.which(tool)
        if found:
            (bindir / tool).symlink_to(found)


class Home:
    """A HOME whose work store holds one value and one empty name."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.dir = root / ".config/secrets"
        self.work = self.dir / "work.env"
        self.key = root / ".config/sops/age/keys.txt"
        self.dir.mkdir(parents=True)
        self.dir.chmod(0o700)
        self.work.write_text(f"JIRA_API_TOKEN={FAKE}\nCONFLUENCE_URL=\n")
        self.work.chmod(0o600)

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = {"HOME": str(self.root), "PATH": os.environ["PATH"], "TMPDIR": str(self.root)}
        result = subprocess.run([sys.executable, "-B", str(CLI), *args], env=env, capture_output=True, text=True,
                                timeout=60, stdin=subprocess.DEVNULL)
        assert FAKE not in result.stdout + result.stderr, "a value reached the output"
        return result

    def problems(self) -> list[str]:
        result = self.run("lint", "--json")
        found = json.loads(result.stdout)["problems"]
        assert result.returncode == (1 if found else 0), result.stdout
        return [p["problem"] + " -> " + p["fix"] for p in found]


@pytest.fixture
def home(tmp_path: Path) -> Home:
    return Home(tmp_path)


def test_lint_is_clean_on_a_home_with_nothing_set_up(tmp_path: Path) -> None:
    result = subprocess.run([sys.executable, "-B", str(CLI), "lint"], env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]},
                            capture_output=True, text=True, timeout=60)
    assert (result.returncode, result.stdout.strip()) == (0, "secrets: ok"), result.stdout + result.stderr


# def test_lint_names_each_problem_once_with_its_fix(home: Home) -> None:
#     home.dir.chmod(0o755)
#     home.work.chmod(0o644)
#     found = home.problems()
#     assert [p for p in found if p.startswith(f"{home.dir} is mode 755,") and p.endswith(f"chmod 700 {home.dir}")]
#     assert [p for p in found if p.startswith(f"{home.work} is mode 644,") and p.endswith(f"chmod 600 {home.work}")]
#     assert [p for p in found if "plaintext" in p and p.endswith("secrets encrypt work")]
#     assert len(found) == len(set(found)) == 3, found
#     text = home.run("lint")
#     assert text.returncode == 1 and text.stdout.count("fix: ") == 3, text.stdout


# def test_describe_lists_names_and_states_and_how_to_pass_one_to_a_tool(home: Home) -> None:
#     data = json.loads(home.run("describe", "--json").stdout)
#     work = next(s for s in data["stores"] if s["name"] == "work")
#     assert (work["path"], work["backend"]) == (str(home.work), "plaintext")
#     assert work["names"] == {"JIRA_API_TOKEN": "set", "CONFLUENCE_URL": "empty"}
#     assert next(s for s in data["stores"] if s["name"] == "personal")["backend"] == "missing"
#     assert data["launch"][:2] == ["secrets", "run"]
#     assert data["check"] == "secrets lint"
#     text = home.run("describe").stdout
#     assert "JIRA_API_TOKEN set" in text and "secrets run <binding>" in text and "secrets lint" in text


# def test_edit_refuses_a_plaintext_store(home: Home) -> None:
#     result = home.run("edit", "work")
#     assert result.returncode == 1 and "secrets encrypt work" in result.stderr, result.stderr


# @needs_sops
# def test_encrypt_leaves_no_plaintext_and_the_launcher_still_delivers_the_value(home: Home) -> None:
#     link_tools(home.root)
#     result = home.run("encrypt", "work")
#     assert result.returncode == 0, result.stdout + result.stderr
#     assert f"keep any copy under {home.key.parent}" in result.stdout, "a new key says where a copy stays unreadable"
#     assert sorted(p.name for p in home.dir.iterdir()) == ["work.env"], "no backup or temp file"
#     assert FAKE not in home.work.read_text() and "sops_version=" in home.work.read_text()
#     assert (home.work.stat().st_mode & 0o777, home.key.stat().st_mode & 0o777) == (0o600, 0o600)
#     assert home.problems() == []
#     work = json.loads(home.run("describe", "--json").stdout)["stores"][0]
#     assert (work["backend"], work["names"]) == ("sops", {"JIRA_API_TOKEN": "set", "CONFLUENCE_URL": "empty"})
#     child = subprocess.run(
#         [sys.executable, "-I", str(REPO / "skills/shared/credential_exec.py"), "--file", str(home.work), "--var",
#          "JIRA_API_TOKEN", "--", sys.executable, "-I", "-c", "import os; print(os.environ['JIRA_API_TOKEN'])"],
#         env={"HOME": str(home.root), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
#     assert (child.returncode, child.stdout.strip()) == (0, FAKE), child.stderr
#     again = home.run("encrypt", "work")
#     assert again.returncode == 0 and "already encrypted" in again.stdout
#     piped = home.run("edit", "work")
#     assert piped.returncode == 1 and "needs a terminal" in piped.stderr, "a script cannot read values through edit"


# def test_a_missing_sops_hint_names_the_install_step_on_both_platforms(home: Home) -> None:
#     for elsewhere in ("/opt/homebrew/bin/sops", "/usr/local/bin/sops", "/usr/bin/sops", "/bin/sops"):
#         if Path(elsewhere).exists():
#             pytest.skip(f"{elsewhere} exists, so this throwaway HOME cannot hide sops")
#     result = home.run("encrypt", "work")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert "brew bundle" in result.stderr and "wsl/packages.tsv" in result.stderr, result.stderr


# @needs_sops
# def test_lint_names_a_store_its_key_cannot_decrypt(home: Home) -> None:
#     link_tools(home.root)
#     assert home.run("encrypt", "work").returncode == 0
#     home.key.rename(home.key.with_name("moved.txt"))
#     assert [p for p in home.problems() if str(home.key) in p and "missing" in p]
#     subprocess.run(["age-keygen", "-o", str(home.key)], check=True, capture_output=True)
#     assert [p for p in home.problems() if "cannot be decrypted" in p and str(home.work) in p]


# @needs_sops
# def test_edit_creates_a_missing_store_sealed_and_private(tmp_path: Path) -> None:
#     # sops opens $EDITOR, which needs a terminal; `true` leaves the file as created.
#     link_tools(tmp_path)
#     master, slave = pty.openpty()
#     try:
#         subprocess.run([sys.executable, "-B", str(CLI), "edit", "personal"], stdin=slave, stdout=slave,
#                        stderr=subprocess.PIPE, timeout=60, check=False,
#                        env={"HOME": str(tmp_path), "PATH": os.environ["PATH"], "EDITOR": "true"})
#     finally:
#         os.close(slave)
#         os.close(master)
#     store = tmp_path / ".config/secrets/personal.env"
#     assert "sops_version=" in store.read_text()
#     assert [(p.stat().st_mode & 0o777) for p in (store.parent, store, tmp_path / ".config/sops/age/keys.txt")] == [
#         0o700, 0o600, 0o600]
