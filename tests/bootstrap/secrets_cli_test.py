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
OVERLAY = "# Atlassian API token for Jira.\nJIRA_API_TOKEN=\n# Confluence site base URL, not a secret.\nCONFLUENCE_URL=\n"
needs_sops = pytest.mark.skipif(not (shutil.which("sops") and shutil.which("age-keygen")),
                                reason="needs sops and age (Brewfile)")


class Home:
    """A HOME whose work store declares two names through a pack overlay and holds one value."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.dir = root / ".config/secrets"
        self.work = self.dir / "work.env"
        self.key = root / ".config/sops/age/keys.txt"
        (self.dir / "templates.d").mkdir(parents=True)
        self.dir.chmod(0o700)
        (self.dir / "templates.d/10-work-core.env.example").write_text(OVERLAY)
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


def test_lint_is_clean_on_a_home_with_nothing_declared(tmp_path: Path) -> None:
    result = subprocess.run([sys.executable, "-B", str(CLI), "lint"], env={"HOME": str(tmp_path), "PATH": os.environ["PATH"]},
                            capture_output=True, text=True, timeout=60)
    assert (result.returncode, result.stdout.strip()) == (0, "secrets: ok"), result.stdout + result.stderr


def test_lint_names_each_problem_once_with_its_fix(home: Home) -> None:
    home.dir.chmod(0o755)
    home.work.chmod(0o644)
    found = home.problems()
    assert [p for p in found if p.startswith(f"{home.dir} is mode 755,") and p.endswith(f"chmod 700 {home.dir}")]
    assert [p for p in found if p.startswith(f"{home.work} is mode 644,") and p.endswith(f"chmod 600 {home.work}")]
    assert [p for p in found if "plaintext" in p and p.endswith("secrets encrypt work")]
    assert [p for p in found if "empty in work.env: CONFLUENCE_URL" in p]
    assert len(found) == len(set(found)) == 4, found
    text = home.run("lint")
    assert text.returncode == 1 and text.stdout.count("fix: ") == 4, text.stdout


def test_describe_lists_names_and_states_and_how_to_pass_one_to_a_tool(home: Home) -> None:
    data = json.loads(home.run("describe", "--json").stdout)
    work = next(s for s in data["stores"] if s["name"] == "work")
    assert (work["path"], work["backend"]) == (str(home.work), "plaintext")
    assert work["names"] == {"JIRA_API_TOKEN": "set", "CONFLUENCE_URL": "empty"}
    assert next(s for s in data["stores"] if s["name"] == "personal")["backend"] == "missing"
    assert data["launch"][:2] == ["secrets", "run"]
    assert data["check"] == "secrets lint"
    text = home.run("describe").stdout
    assert "JIRA_API_TOKEN set" in text and "secrets run <binding>" in text and "secrets lint" in text


def test_edit_refuses_a_plaintext_store(home: Home) -> None:
    result = home.run("edit", "work")
    assert result.returncode == 1 and "secrets encrypt work" in result.stderr, result.stderr


@needs_sops
def test_encrypt_leaves_no_plaintext_and_the_launcher_still_delivers_the_value(home: Home) -> None:
    result = home.run("encrypt", "work")
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"keep any copy under {home.key.parent}" in result.stdout, "a new key says where a copy stays unreadable"
    assert sorted(p.name for p in home.dir.iterdir()) == ["templates.d", "work.env"], "no backup or temp file"
    assert FAKE not in home.work.read_text() and "sops_version=" in home.work.read_text()
    assert (home.work.stat().st_mode & 0o777, home.key.stat().st_mode & 0o777) == (0o600, 0o600)
    remaining = home.problems()
    assert remaining == ["empty in work.env: CONFLUENCE_URL -> fill them in with: secrets edit work"]
    work = json.loads(home.run("describe", "--json").stdout)["stores"][0]
    assert (work["backend"], work["names"]) == ("sops", {"JIRA_API_TOKEN": "set", "CONFLUENCE_URL": "empty"})
    child = subprocess.run(
        [sys.executable, "-I", str(REPO / "skills/shared/credential_exec.py"), "--file", str(home.work), "--var",
         "JIRA_API_TOKEN", "--", sys.executable, "-I", "-c", "import os; print(os.environ['JIRA_API_TOKEN'])"],
        env={"HOME": str(home.root), "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
    assert (child.returncode, child.stdout.strip()) == (0, FAKE), child.stderr
    again = home.run("encrypt", "work")
    assert again.returncode == 0 and "already encrypted" in again.stdout
    piped = home.run("edit", "work")
    assert piped.returncode == 1 and "needs a terminal" in piped.stderr, "a script cannot read values through edit"


@needs_sops
def test_lint_names_a_store_its_key_cannot_decrypt(home: Home) -> None:
    assert home.run("encrypt", "work").returncode == 0
    home.key.rename(home.key.with_name("moved.txt"))
    assert [p for p in home.problems() if str(home.key) in p and "missing" in p]
    subprocess.run(["age-keygen", "-o", str(home.key)], check=True, capture_output=True)
    assert [p for p in home.problems() if "cannot be decrypted" in p and str(home.work) in p]


BINDING = '[jira]\nstore = "work"\nenv = { JIRA_TOKEN = "JIRA_API_TOKEN", ALT_TOKEN = "JIRA_API_TOKEN" }\nallow = ["sh"]\n'


def bind(home: Home, text: str = BINDING) -> None:
    (home.dir / "bindings.toml").write_text(text)


def test_run_delivers_one_stored_value_under_every_name_the_binding_maps(home: Home) -> None:
    bind(home)
    check = f'[ "$JIRA_TOKEN" = {FAKE} ] && [ "$ALT_TOKEN" = {FAKE} ]'
    result = home.run("run", "jira", "--", "sh", "-c", check)
    assert result.returncode == 0, result.stderr


def test_run_refuses_a_program_outside_the_allow_list_and_a_path_to_one(home: Home) -> None:
    bind(home)
    for program in ("bash", "/bin/sh", "env"):
        result = home.run("run", "jira", "--", program, "-c", "true")
        assert result.returncode == 1 and "runs only sh" in result.stderr, (program, result.stderr)


def test_run_names_the_known_bindings_when_one_is_missing(home: Home) -> None:
    bind(home)
    result = home.run("run", "nope", "--", "sh")
    assert result.returncode == 1 and "known: jira" in result.stderr, result.stderr


def test_run_names_the_fix_when_the_store_lacks_the_value(home: Home) -> None:
    bind(home, BINDING.replace('"JIRA_API_TOKEN" }', '"MISSING_ONE" }').replace('ALT_TOKEN = "JIRA_API_TOKEN"', 'ALT_TOKEN = "MISSING_ONE"'))
    result = home.run("run", "jira", "--", "sh", "-c", "true")
    assert result.returncode == 1 and "fix: secrets edit work" in result.stderr, result.stderr


def test_a_malformed_binding_is_reported_not_run(home: Home) -> None:
    bind(home, '[jira]\nstore = "work"\nenv = { A = "B" }\nallow = ["sh"]\nextra = 1\n')
    result = home.run("run", "jira", "--", "sh", "-c", "true")
    assert result.returncode == 1 and "needs exactly store, env and allow" in result.stderr, result.stderr


def test_describe_and_lint_use_the_names_in_the_store_without_a_template_entry(home: Home) -> None:
    home.work.write_text(f"JIRA_API_TOKEN={FAKE}\nCONFLUENCE_URL=\nGIT_READ_NPM={FAKE}\n")
    bind(home, '[npm]\nstore = "work"\nenv = { NPM_TOKEN = "GIT_READ_NPM" }\nallow = ["npm"]\n')
    data = json.loads(home.run("describe", "--json").stdout)
    work = next(s for s in data["stores"] if s["name"] == "work")
    assert work["names"]["GIT_READ_NPM"] == "set"
    assert data["bindings"]["npm"]["allow"] == ["npm"]
    assert not [p for p in home.problems() if "binding" in p]


def test_lint_names_a_binding_whose_value_the_store_lacks(home: Home) -> None:
    bind(home, '[npm]\nstore = "work"\nenv = { NPM_TOKEN = "GIT_READ_NPM" }\nallow = ["npm"]\n')
    assert [p for p in home.problems() if p.startswith("binding npm needs GIT_READ_NPM") and p.endswith("secrets edit work")]
