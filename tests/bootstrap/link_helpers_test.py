"""The link helpers equal the os.path one-liners they replaced, and base-links starts no python3.

The oracle holds those one-liners verbatim. Each corpus case builds a layout under tmp_path; one
/bin/bash (3.2 on macOS, 5 on Linux) runs every call; a verdict is each call's exit status and stdout.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SYSTEM_PATH = "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
RTP, LTP, LTM = "relative_link_target", "link_target_path", "link_target_matches"
# NUL-separated <helper> <cwd> <arg> <arg> records in, <status> <stdout> out. The cd is logical,
# so $PWD keeps the alias spelling while the physical cwd does not.
DRIVER = r""". lib/shell/common.sh
while IFS= read -r -d '' fn && IFS= read -r -d '' dir && IFS= read -r -d '' a && IFS= read -r -d '' b; do
  cd "$dir" || exit
  out=$("$fn" "$a" "$b"); printf '%s\0%s\0' "$?" "$out"
done"""
Call = tuple[str, Path | str, str, str]


def oracle(fn: str, a: str, b: str) -> tuple[int, str]:
    """The helpers' old python3 -c bodies, sys.argv as a and b, behind the bash [[ -L ]] guard."""
    try:
        if fn == RTP:
            source=os.path.abspath(a); parent=os.path.realpath(os.path.dirname(b)); return 0, os.path.relpath(source, parent)  # noqa: E501
        if not os.path.islink(a):
            return 1, ""
        path=os.path.abspath(a); parent=os.path.realpath(os.path.dirname(path)); target=os.readlink(path); target=os.path.abspath(target if os.path.isabs(target) else os.path.join(parent, target))  # noqa: E501
        if fn == LTP:
            return 0, target
        return int(target != os.path.abspath(b)), ""
    except OSError:
        return 1, ""


def call(fn: str, a: Path | str, b: Path | str = "", cwd: Path | str = "/") -> Call:
    return fn, cwd, str(a), str(b)


def deep_alias(r: Path) -> Path:
    """r/alias -> deep/er/real, so the physical parent is two levels deeper than the logical one."""
    (r / "deep/er/real").mkdir(parents=True)
    (r / "alias").symlink_to("deep/er/real")
    return r / "alias"


def tree(r: Path, *dirs: str) -> None:
    for d in dirs:
        (r / d).mkdir(parents=True)


def sibling(r: Path) -> list[Call]:
    tree(r, "repo/nvim", "home/.config")
    return [call(RTP, r / "repo/nvim", r / "home/.config/nvim"), call(RTP, r / "repo/nvim", r / "home/x")]


def absolute_target(r: Path) -> list[Call]:
    (r / "l").symlink_to(f"{r}/repo/./x/../file")
    return [call(LTP, r / "l"), call(LTM, r / "l", r / "repo/file"), call(LTM, r / "l", f"{r}/repo/x/../file")]


def relative_target(r: Path) -> list[Call]:
    tree(r, "repo/nvim", "home/.config")
    (r / "home/.config/nvim").symlink_to("../../repo/nvim")
    link = r / "home/.config/nvim"
    return [call(LTP, link), call(LTM, link, r / "repo/nvim"), call(LTM, link, r / "home/repo/nvim")]


def chained(r: Path) -> list[Call]:
    (r / "file").write_text("")
    (r / "b").symlink_to("file")
    (r / "a").symlink_to("b")
    return [call(LTP, r / "a"), call(LTM, r / "a", r / "b"), call(LTM, r / "a", r / "file")]


def dangling(r: Path) -> list[Call]:
    (r / "d").symlink_to(r / "missing/thing")
    return [call(LTP, r / "d"), call(LTM, r / "d", r / "missing/thing")]


def not_a_link(r: Path) -> list[Call]:
    (r / "file").write_text("")
    tree(r, "dir")
    return [c for p in ("file", "dir", "missing") for c in (call(LTP, r / p), call(LTM, r / p, r / p))]


def symlinked_parent(r: Path) -> list[Call]:
    alias = deep_alias(r)
    (alias / "l").symlink_to("../x")
    return [call(RTP, r / "src", alias / "new"), call(LTP, alias / "l"),
            call(LTM, alias / "l", r / "deep/er/x"), call(LTM, alias / "l", r / "x")]


def dotdot_in_dst(r: Path) -> list[Call]:
    alias = deep_alias(r)
    (r / "deep/er/x").symlink_to("a")
    (r / "x").symlink_to("b")
    dst = f"{alias}/../x"
    return [call(RTP, r / "src", dst), call(LTP, dst), call(LTM, dst, r / "b"), call(LTM, dst, r / "deep/er/a")]


def missing_parent(r: Path) -> list[Call]:
    alias = deep_alias(r)
    return [call(RTP, r / "src", alias / "new/deeper/x"), call(RTP, r / "src", f"{alias}/new/../x"),
            call(RTP, r / "src", r / "gone/x")]


def spaces(r: Path) -> list[Call]:
    tree(r, "it's a repo/n vim", "my home/.con fig")
    (r / "a lias").symlink_to("my home")
    link = r / "my home/.con fig/n vim"
    link.symlink_to("../../it's a repo/n vim")
    src = r / "it's a repo/n vim"
    return [call(RTP, src, link), call(RTP, src, r / "a lias/.con fig/x"), call(LTP, link), call(LTM, link, src),
            call(LTP, r / "a lias/.con fig/n vim")]


def var_alias(r: Path) -> list[Call]:
    tree(r, "private/var/repo/nvim", "private/var/home/.config")
    (r / "var").symlink_to("private/var")
    (r / "private/var/home/.config/nvim").symlink_to("../../../../var/repo/nvim")
    calls: list[Call] = []
    # On macOS, also the /var/folders spelling tempfile.gettempdir() gives for /private/var/folders.
    for top in [str(r)] + ([str(r).removeprefix("/private")] if str(r).startswith("/private/var/") else []):
        v = Path(top) / "var"
        calls += [call(RTP, v / "repo/nvim", v / "home/.config/nvim"), call(LTP, v / "home/.config/nvim"),
                  call(LTM, v / "home/.config/nvim", v / "repo/nvim"),
                  call(LTM, v / "home/.config/nvim", r / "private/var/repo/nvim")]
    return calls


def untidy_spelling(r: Path) -> list[Call]:
    tree(r, "repo/nvim", "home/.config")
    (r / "home/.config/l").symlink_to("../..//repo/./nvim/")
    return [call(RTP, f"{r}//repo/./nvim/", f"{r}/home//./.config/nvim"),
            call(RTP, r / "repo/nvim", f"{r}/home/.config/nvim/"),
            call(LTP, f"{r}/home//./.config/l"), call(LTM, f"{r}//home/.config/./l", f"{r}/repo//nvim/")]


def relative_args(r: Path) -> list[Call]:
    alias = deep_alias(r)
    (alias / "l").symlink_to("x")
    return [call(RTP, "../src", "sub/x", alias), call(RTP, "src", "x", alias), call(LTP, "l", cwd=alias),
            call(LTM, "l", "x", alias), call(LTM, "l", r / "deep/er/real/x", alias)]


def same_dir(r: Path) -> list[Call]:
    tree(r, "home/.config")
    return [call(RTP, r / "home/.config", r / "home/.config/x"), call(RTP, "/", "/x")]


CASES: dict[str, Callable[[Path], list[Call]]] = {
    "sibling": sibling,
    "absolute-target": absolute_target,
    "relative-target": relative_target,
    "chained": chained,
    "dangling": dangling,
    "not-a-link": not_a_link,
    "symlinked-parent": symlinked_parent,
    "dotdot-in-dst": dotdot_in_dst,
    "missing-parent": missing_parent,
    "spaces": spaces,
    "var-alias": var_alias,
    "untidy-spelling": untidy_spelling,
    "relative-args": relative_args,
    "same-dir": same_dir,
}


def bash_env(tmp_path: Path) -> dict[str, str]:
    # The old helpers run python3; this one, so they and the oracle share one os.path.
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "bin/python3").symlink_to(sys.executable)
    return {"HOME": str(tmp_path), "PATH": f"{tmp_path}/bin:/usr/bin:/bin"}


def test_helpers_match_os_path_on_every_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # red-first: exempt characterization of the python3 helpers the bash ones replace
    calls: list[tuple[str, str, Path | str, str, str]] = []
    for case, build in CASES.items():
        (tmp_path / case).mkdir()
        calls += [(case, *c) for c in build(tmp_path / case)]
    feed = "".join(f"{fn}\0{cwd}\0{a}\0{b}\0" for _, fn, cwd, a, b in calls)
    run = subprocess.run(["/bin/bash", "-c", DRIVER], cwd=REPO, input=feed, env=bash_env(tmp_path),
                         capture_output=True, text=True, timeout=600)
    fields = run.stdout.split("\0")[:-1]
    assert len(fields) == 2 * len(calls), run.stderr
    bad, detail = [], []
    for (case, fn, cwd, a, b), status, out in zip(calls, fields[::2], fields[1::2], strict=True):
        monkeypatch.chdir(cwd)
        want = oracle(fn, a, b)
        if (int(status), out) != want:
            bad.append(f"{case}/{fn}")
            detail.append(f"{case}/{fn} {a!r} {b!r} in {cwd}: bash {(int(status), out)}, os.path {want}")
    assert bad == [], "\n".join(detail)


@pytest.mark.slow
def test_helpers_leave_the_shell_where_it_was(tmp_path: Path) -> None:
    # red-first: exempt guard: the helpers resolve a symlinked parent by moving the shell there and
    # back, where a subshell used to; the caller's logical and physical cwd must both survive.
    alias = deep_alias(tmp_path)
    (alias / "l").symlink_to("../x")
    (tmp_path / "here").symlink_to("deep")
    script = """. lib/shell/common.sh
cd "$1" || exit
before="$PWD $(pwd -P) ${OLDPWD-}"
relative_link_target "$2" "$3/new" >/dev/null; link_target_path "$3/l" >/dev/null
link_target_matches "$3/l" "$2"; link_target_matches "$3/l" "$3/../x"
[[ "$PWD $(pwd -P) ${OLDPWD-}" == "$before" ]] || { echo "moved: $before -> $PWD $(pwd -P)"; exit 1; }"""
    run = subprocess.run(["/bin/bash", "-c", script, "-", str(tmp_path / "here"), str(tmp_path / "x"), str(alias)],
                         cwd=REPO, env=bash_env(tmp_path), capture_output=True, text=True, timeout=120)
    assert (run.returncode, run.stdout) == (0, ""), run.stdout + run.stderr


@pytest.mark.slow
def test_link_to_under_a_dangling_parent_fails_and_creates_nothing(tmp_path: Path) -> None:
    # red-first: exempt characterization of the python3 helpers the bash ones replace
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo/f").write_text("")
    (tmp_path / "dl").symlink_to(tmp_path / "gone")
    run = subprocess.run(["/bin/bash", "-c", 'DRY=0 STAMP=t; . lib/shell/common.sh; link_to "$1" "$2" backup', "-",
                          str(tmp_path / "repo/f"), str(tmp_path / "dl/x")],
                         cwd=REPO, env=bash_env(tmp_path), capture_output=True, text=True, timeout=120)
    assert run.returncode != 0, run.stdout + run.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ["bin", "dl", "repo"]


class LinkedHome:
    """Every declared shared+mac link made absolute, as check_test.py's World does, and a python3 that logs and fails."""

    def __init__(self, root: Path) -> None:
        self.home, self.log = root / "home", root / "python3.log"
        (root / "bin").mkdir()
        (root / "bin/python3").write_text(f'#!/bin/sh\necho python3 >>"{self.log}"\nexit 97\n')
        (root / "bin/python3").chmod(0o755)
        self.log.write_text("")
        self.home.mkdir()
        self.env = {"HOME": str(self.home), "PATH": f"{root}/bin:{SYSTEM_PATH}"}
        pairs = subprocess.run(
            ["/bin/bash", "-c", '. lib/shell/links.sh; links_load shared mac; for ((i=0; i<${#LINKS_ROWS[@]}; i+=2)); do\n'
                                '  abs_src "${LINKS_ROWS[i]}"; printf "%s\\0%s\\0" "$REPLY" "${LINKS_ROWS[i+1]}"; done'],
            cwd=REPO, env={**self.env, "REPO": str(REPO)}, capture_output=True, text=True, check=True).stdout
        fields = pairs.split("\0")[:-1]
        for src, dst in zip(fields[::2], fields[1::2], strict=True):
            Path(dst).parent.mkdir(parents=True, exist_ok=True)
            Path(dst).symlink_to(src)

    def base_links(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["/bin/bash", str(REPO / "utils/lib/check.sh"), "base-links"], env=self.env,
                              capture_output=True, text=True, timeout=300)


@pytest.mark.slow
def test_base_links_starts_no_python_on_a_linked_home(tmp_path: Path) -> None:
    home = LinkedHome(tmp_path)
    result = home.base_links()
    assert (result.returncode, result.stdout + result.stderr, home.log.read_text()) == (0, "", "")


def load_rows(repo: Path, *partitions: str) -> subprocess.CompletedProcess[str]:
    """links_load against a synthetic REPO holding only the manifests the case wrote."""
    # set -e, as every real caller runs: a failed load ends the run, never a vacuous empty load.
    script = f'set -e; . "{REPO}/lib/shell/links.sh"; links_load {" ".join(partitions)}; printf "%s\\n" "${{LINKS_ROWS[@]}}"'
    return subprocess.run(["/bin/bash", "-c", script], capture_output=True, text=True, timeout=120,
                          env={"REPO": str(repo), "HOME": str(repo / "home"), "PATH": "/usr/bin:/bin"})


def manifest_repo(tmp_path: Path, *texts: str) -> Path:
    repo = tmp_path / "repo"
    (repo / "home").mkdir(parents=True)
    for i, text in enumerate(texts):
        pkg = repo / f"pkg{i}"
        pkg.mkdir()
        (pkg / "component.json").write_text(text)
    return repo


def links_manifest(body: str) -> str:
    return '{\n "components": [],\n "links": {\n' + body + '\n }\n}\n'


@pytest.mark.parametrize("body", [
    # A row split over two lines: neither line is a complete row.
    '  "shared": [\n   ["pkg/a.sh",\n    "~/.local/bin/a"]\n  ]',
    # An escaped quote inside a path.
    '  "shared": [\n   ["pkg/a\\"b.sh", "~/.local/bin/a"]\n  ]',
    # A JSON unicode escape, which the line reader would otherwise load literally.
    '  "shared": [\n   ["pkg/\\u0061.sh", "~/.local/bin/a"]\n  ]',
    # Two rows on one line.
    '  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a"], ["pkg/b.sh", "~/.local/bin/b"]\n  ]',
    # A space after the opening bracket.
    '  "shared": [\n   [ "pkg/a.sh", "~/.local/bin/a"]\n  ]',
    # A space before the partition colon.
    '  "shared" : [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]',
    # The opening bracket on the line after the partition key.
    '  "shared":\n  [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]',
    # An unknown partition key under links.
    '  "bogus": [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]',
    # A partition that never closes.
    '  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a"]',
    # A partition key spelled with a JSON unicode escape.
    '  "shar\\u0065d": [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]',
    # The same partition declared twice: JSON keeps the last, the loader must not union them.
    '  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ],\n  "shared": [\n   ["pkg/b.sh", "~/.local/bin/b"]\n  ]',
    # A literal tab inside a quoted source (the row separator in the loader's storage).
    '  "shared": [\n   ["pkg/a\tb.sh", "~/.local/bin/a"]\n  ]',
    # A literal tab inside a quoted target.
    '  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a\tb"]\n  ]',
])
@pytest.mark.slow
def test_links_load_fails_loudly_on_a_malformed_row(tmp_path: Path, body: str) -> None:
    # The registry test enforces these shapes for committed manifests; the runtime loader must
    # refuse them itself, or base_links_status would pass vacuously over rows never loaded.
    repo = manifest_repo(tmp_path, links_manifest(body))
    result = load_rows(repo, "shared")
    assert result.returncode == 1, result.stdout + result.stderr
    assert str(repo / "pkg0" / "component.json") in result.stderr, result.stderr


@pytest.mark.slow
def test_links_load_fails_on_an_escaped_links_key(tmp_path: Path) -> None:
    # json.loads sees this links key and its row; the literal-spelling reader must refuse it
    # loudly instead of loading zero rows (the F-001 silent-skip class, one level up).
    text = '{\n "components": [],\n "lin\\u006bs": {\n  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]\n }\n}\n'
    repo = manifest_repo(tmp_path, text)
    result = load_rows(repo, "shared")
    assert result.returncode == 1, result.stdout + result.stderr
    assert str(repo / "pkg0" / "component.json") in result.stderr, result.stderr


@pytest.mark.slow
def test_links_load_fails_on_an_escaped_links_key_with_colon_on_the_next_line(tmp_path: Path) -> None:
    # The colon-agnostic literal guard fails this shape loudly; the escaped spelling must too,
    # or python sees links+row while the loader loads zero rows at rc 0.
    text = ('{\n "components": [],\n "lin\\u006bs"\n : {\n  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]\n }\n}\n')
    repo = manifest_repo(tmp_path, text)
    result = load_rows(repo, "shared")
    assert result.returncode == 1, result.stdout + result.stderr
    assert str(repo / "pkg0" / "component.json") in result.stderr, result.stderr


@pytest.mark.slow
def test_links_load_tolerates_an_escaped_quote_colon_inside_a_check_value(tmp_path: Path) -> None:
    # Outside links the guard keys on the first quoted token only (key position): a check
    # string whose value carries an escaped quote before a colon is valid JSON the loader
    # ignores, and the load must succeed with the declared rows.
    text = ('{\n "components": [\n  {\n   "id": "x",\n   "check": "echo \\"a\\": b"\n  }\n ],\n'
            ' "links": {\n  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]\n }\n}\n')
    repo = manifest_repo(tmp_path, text)
    result = load_rows(repo, "shared")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.splitlines() == ["pkg/a.sh", f"{repo}/home/.local/bin/a"], result.stdout


@pytest.mark.slow
def test_links_load_fails_on_an_escaped_non_links_key(tmp_path: Path) -> None:
    # Manifests are machine-written in one fixed format: an escaped key at key position is a
    # spelling this reader cannot see (python would read a different key), so it fails loud
    # even though the key is not links. Escapes inside values load fine (previous test).
    text = ('{\n "tit\\u006ce": "x",\n "components": [],\n'
            ' "links": {\n  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]\n }\n}\n')
    repo = manifest_repo(tmp_path, text)
    result = load_rows(repo, "shared")
    assert result.returncode == 1, result.stdout + result.stderr
    assert str(repo / "pkg0" / "component.json") in result.stderr, result.stderr


@pytest.mark.slow
def test_links_load_fails_on_a_duplicate_links_key(tmp_path: Path) -> None:
    text = ('{\n "components": [],\n "links": {\n  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]\n },\n'
            ' "links": {\n  "shared": [\n   ["pkg/b.sh", "~/.local/bin/b"]\n  ]\n }\n}\n')
    repo = manifest_repo(tmp_path, text)
    result = load_rows(repo, "shared")
    assert result.returncode == 1, result.stdout + result.stderr
    assert str(repo / "pkg0" / "component.json") in result.stderr, result.stderr


@pytest.mark.slow
def test_links_load_rows_match_the_python_json_rows(tmp_path: Path) -> None:
    # The real loader against the same bytes parsed by json: any loader/python drift fails here.
    text = links_manifest(
        '  "shared": [\n   ["~/AGENTS.md", "~/.AGENTS.md"],\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ],\n'
        '  "mac": [\n   ["pkg/b.sh", "~/.local/bin/b"]\n  ]')
    repo = manifest_repo(tmp_path, text)
    result = load_rows(repo, "shared", "mac")
    assert result.returncode == 0, result.stdout + result.stderr
    home = repo / "home"

    def expand(value: str) -> str:
        return f"{home}/{value[2:]}" if value.startswith("~/") else value

    want = sorted(
        (expand(src), expand(dst))
        for part in ("shared", "mac")
        for src, dst in json.loads(text)["links"].get(part, []))
    lines = result.stdout.splitlines()
    got = sorted(zip(lines[::2], lines[1::2], strict=True))
    assert got == want, result.stdout


@pytest.mark.slow
def test_links_load_fails_on_an_unknown_partition(tmp_path: Path) -> None:
    repo = manifest_repo(tmp_path, links_manifest('  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]'))
    result = load_rows(repo, "bogus")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "bogus" in result.stderr, result.stderr


@pytest.mark.slow
def test_links_load_reads_a_valid_manifest_and_dedupes_exact_rows(tmp_path: Path) -> None:
    row = '  "shared": [\n   ["pkg/a.sh", "~/.local/bin/a"]\n  ]'
    repo = manifest_repo(tmp_path, links_manifest(row), links_manifest(row))
    result = load_rows(repo, "shared")
    assert result.returncode == 0, result.stdout + result.stderr
    lines = result.stdout.splitlines()
    assert lines == ["pkg/a.sh", f"{repo}/home/.local/bin/a"], result.stdout


@pytest.mark.slow
def test_base_links_starts_no_python_on_a_broken_home(tmp_path: Path) -> None:
    home = LinkedHome(tmp_path)
    (home.home / "AGENTS.md").unlink()
    (home.home / ".config/starship.toml").unlink()
    (home.home / ".config/starship.toml").symlink_to("/nowhere")
    # A shared row, not a Mac-only one: off Darwin MAC_LINKS are not judged at all.
    (home.home / ".config/git/ignore").unlink()
    (home.home / ".config/git/ignore").write_text("edited\n")
    result = home.base_links()
    words = {line.split()[0] for line in result.stdout.splitlines()}
    assert (result.returncode, words, home.log.read_text()) == (1, {"BROKEN", "MISSING", "WRONG", "REPLACED"}, "")
