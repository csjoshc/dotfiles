"""tests/run.sh re-executes itself in a memory-capped scope, so a test worker is the OOM victim.

The Pi's 4 GiB user slice held Paseo and four agents, and a full run filled it: the kernel killed
Freebuff, then Paseo itself (docs/linux-native.md, Deadman switch). A small host now runs the
suites in turn inside a scope capped at the slice's headroom, so a worker dies at the cap instead.
"""

import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "tests/run.sh"


def stub(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/bash\n{body}\n")
    path.chmod(0o755)


def run_help(tmp_path: Path, **env: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    """`tests/run.sh --help` with a systemd-run that records its argv and runs what follows `--`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    record = tmp_path / "scope-args.txt"
    stub(bin_dir / "systemd-run",
         f'printf "%s\\n" "$@" > "{record}"\n'
         'while [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"')
    # The suite itself may be running inside the scope, or under an override; the child must decide.
    caller = {key: value for key, value in os.environ.items()
              if key not in ("TESTS_SCOPED", "TESTS_MEMORY_MAX", "TESTS_SLICE_CGROUP")}
    done = subprocess.run([str(SCRIPT), "--help"], env={**caller, "PATH": f"{bin_dir}:/usr/bin:/bin", **env},
                          capture_output=True, text=True, timeout=30)
    return done, record


def cgroup(tmp_path: Path, maximum: int, anon: int, current: int | None = None, name: str = "slice") -> Path:
    """A stand-in for the login user's slice: the files the cap reads, the page cache included."""
    path = tmp_path / name
    path.mkdir()
    (path / "memory.max").write_text(f"{maximum}\n")
    (path / "memory.current").write_text(f"{current if current is not None else anon}\n")
    (path / "memory.stat").write_text(f"anon {anon}\nfile {max(0, (current if current is not None else anon) - anon)}\n")
    return path


def test_the_run_reexecutes_inside_a_capped_scope(tmp_path: Path) -> None:
    done, record = run_help(tmp_path, TESTS_SCOPE="1", TESTS_MEMORY_MAX="1G")

    assert done.returncode == 2, done.stderr  # --help is not a suite
    args = record.read_text().splitlines()
    assert args[:2] == ["--user", "--scope"]
    assert "MemoryMax=1G" in args
    assert "TESTS_SCOPED=1" in args  # or the child would scope itself again
    assert args[-2:] == [str(SCRIPT), "--help"]


def test_the_cap_is_the_slice_headroom_less_the_agent_reserve(tmp_path: Path) -> None:
    slice_dir = cgroup(tmp_path, maximum=2_097_152_000, anon=419_430_400)  # 2000 MiB less 400 MiB
    done, record = run_help(tmp_path, TESTS_SCOPE="1", TESTS_SLICE_CGROUP=str(slice_dir))

    assert done.returncode == 2, done.stderr
    assert "MemoryMax=1472M" in record.read_text().splitlines()  # 2000 - 400 - 128


def test_page_cache_the_kernel_can_reclaim_does_not_shrink_the_cap(tmp_path: Path) -> None:
    # 1.4 GiB of cache in the Pi's slice left the bootstrap suite 256 MiB and the kernel killed it.
    slice_dir = cgroup(tmp_path, maximum=2_097_152_000, anon=419_430_400, current=1_992_294_400)
    done, record = run_help(tmp_path, TESTS_SCOPE="1", TESTS_SLICE_CGROUP=str(slice_dir))

    assert done.returncode == 2, done.stderr
    assert "MemoryMax=1472M" in record.read_text().splitlines()


def test_a_full_slice_leaves_the_floor_a_suite_needs(tmp_path: Path) -> None:
    slice_dir = cgroup(tmp_path, maximum=524_288_000, anon=419_430_400)
    done, record = run_help(tmp_path, TESTS_SCOPE="1", TESTS_SLICE_CGROUP=str(slice_dir))

    assert done.returncode == 2, done.stderr
    assert "MemoryMax=512M" in record.read_text().splitlines()  # above the largest suite: 380 MiB


def test_a_slice_without_memory_stat_runs_unscoped(tmp_path: Path) -> None:
    slice_dir = cgroup(tmp_path, maximum=1_048_576_000, anon=419_430_400)
    (slice_dir / "memory.stat").unlink()
    done, record = run_help(tmp_path, TESTS_SCOPE="1", TESTS_SLICE_CGROUP=str(slice_dir))

    assert done.returncode == 2, done.stderr
    assert not record.exists()


def test_tests_scope_zero_runs_where_it_was_started(tmp_path: Path) -> None:
    done, record = run_help(tmp_path, TESTS_SCOPE="0")

    assert done.returncode == 2, done.stderr
    assert not record.exists()
