"""Owned single-clone allocations and private fan-out process/lease receipts."""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import tomllib
import uuid
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, NoReturn

sys.path.insert(0, str(Path(__file__).resolve().parent))
import procinfo
from herdr_backend import Client as HerdrClient
from herdr_backend import active as in_herdr
from herdr_backend import valid_pane as valid_herdr_pane
from opencode_session_owner import explicit_session

# What modules outside herdr/ and wsl/ may import (wezterm/wsl_bridge.py, wezterm/codex_hook.py,
# iterm2/agent.py); herdr/ and wsl/ modules may use the rest. The command line is build_parser().
__all__ = [
    'TOOL_DIRS',
    'allocate',
    'local_mode',
    'new_holder',
    'process',
    'repository_root',
    'rewrite',
    'rollback',
    'sweep_later',
    'validate_session_launch',
]

Env = Mapping[str, str]
Runner = Callable[..., str]
HOLDER_PREFIX = 'bootstrap-fanout-'
# The label of a lease the Freebuff launcher takes for `fbs` (freebuff/launch.py). It execs Freebuff and so
# never learns that it ended either: the sweep returns its leases by the same rules.
FREEBUFF_HOLDER = 'freebuff'
# Treehouse lists no process for a lease whose program is still starting; leave young leases alone.
SWEEP_GRACE = timedelta(minutes=10)
# GUI-spawned processes inherit a minimal PATH; these are where treehouse and git get installed.
TOOL_DIRS = ('/opt/homebrew/bin', '/usr/local/bin', str(Path.home() / '.local/bin'), str(Path.home() / '.cargo/bin'))
# The runtime plugin's manifest when the pane does not name the root Herdr launched it from.
HERDR_PLUGIN = Path(__file__).resolve().parent / 'herdr-plugin.toml'
# Seconds a new pane gets to exec past its launcher and hold still; past it the clone fails, never guesses.
# The wait ends as soon as the proof holds, so the bound costs time only on a failing clone. 5 s failed
# a healthy clone at load 24 on 16 cores; the launcher alone execs in 0.15 s (0.35 s at worst) at load 16.
FOREGROUND_WAIT = 15

CODEX_VALUE_OPTIONS = {'-c', '--config', '--enable', '--disable', '--remote', '--remote-auth-token-env',
                       '-i', '--image', '-m', '--model', '--local-provider', '-p', '--profile',
                       '-s', '--sandbox', '--add-dir', '-a', '--ask-for-approval', '-C', '--cd',
                       '--thread-source', '--cyber-access-program', '--output-schema', '--color',
                       '-o', '--output-last-message'}
# Codex subcommands that do not run the foreground TUI whose pane a hook may trust.
CODEX_NONINTERACTIVE = {'agents', 'exec', 'e', 'review', 'login', 'logout', 'mcp', 'plugin',
                        'app-server', 'remote-control', 'completion', 'update', 'doctor',
                        'sandbox', 'debug', 'apply', 'a', 'queue', 'archive', 'delete',
                        'migrate-rollouts', 'unarchive', 'cloud', 'exec-server', 'features',
                        'help', 'app'}


OMP_VALUE_OPTIONS = {'--cwd', '--config', '--add-dir', '--mode', '--fork', '--provider',
                     '--model', '--smol', '--slow', '--goal', '--prewalk-into',
                     '--plan-yolo-into', '--max-time', '--service-tier', '--api-key',
                     '--system-prompt', '--system-prompt-template', '--append-system-prompt',
                     '--provider-session-id', '--prompt-cache-key', '--session-dir',
                     '--models', '--tools', '--thinking', '--export', '--hook', '--extension',
                     '-e', '--trusted-extension', '--plugin-dir', '--skills', '--approval-mode',
                     '--profile', '--alias'}


def codex_arg_start(argv):
    """Recognize the native CLI and the existing installed npm launcher form."""
    if not argv:
        return None
    program = Path(argv[0]).name
    if program == 'codex':
        return 1
    if (program in {'node', 'nodejs'} and len(argv) > 1 and Path(argv[1]).exists()
            and os.path.realpath(argv[1]).endswith('/@openai/codex/bin/codex.js')):
        return 2
    return None


def local_mode(argv):
    """Whether argv is a foreground non-daemon Codex TUI, whose pane a hook may trust."""
    index = codex_arg_start(argv)
    if index is None:
        return False
    local = False
    while index < len(argv):
        token = argv[index]
        if token == '--':
            return local
        if not token.startswith('-'):
            return local and token not in CODEX_NONINTERACTIVE
        if token in CODEX_VALUE_OPTIONS:
            index += 2
        elif token == '--no-daemon':
            local = True
            index += 1
        else:
            index += 1
    return local


def run(args, env, cwd=None, timeout=20):
    return subprocess.run(args, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, check=True, timeout=timeout).stdout.strip()


def repository_root(env, cwd=None):
    directory = Path(cwd or os.getcwd()).resolve()
    try:
        return Path(run(['git', 'rev-parse', '--show-toplevel'], dict(env, LC_ALL='C'), directory)).resolve()
    except subprocess.CalledProcessError as error:
        if (error.returncode != 128 or not (error.stderr or '').startswith(
                'fatal: not a git repository (or any of the parent directories):')
                or env.get('GIT_DIR') or env.get('GIT_WORK_TREE')
                or any(os.path.lexists(parent / '.git') for parent in (directory, *directory.parents))):
            raise
        return None


def process(pid):
    info = procinfo.stat(pid)
    if info.uid != os.getuid():
        raise ValueError('foreign process owner')
    return info


def server(env):
    if in_herdr(env):
        return HerdrClient(env).identity
    return run(['tmux', 'display-message', '-p', '#{socket_path}:#{pid}'], env)


def pane_pid(pane, env):
    if in_herdr(env):
        return HerdrClient(env).process_id(pane)
    return int(run(['tmux', 'display-message', '-p', '-t', pane, '#{pane_pid}'], env))


def close_pane(pane, env):
    if in_herdr(env):
        HerdrClient(env).close(pane)
    else:
        run(['tmux', 'kill-pane', '-t', pane], env, timeout=4)


def valid_pane(pane, env):
    return valid_herdr_pane(pane) if in_herdr(env) else bool(re.fullmatch(r'%\d+', pane))


class ManifestError(ValueError):
    """The runtime plugin's manifest could not be read: no later snapshot can fix it, so the clone stops."""


@cache
def herdr_launcher(manifest: Path) -> list[str]:
    """The command every Herdr pane this module opens starts with, before it execs the program."""
    try:
        panes = tomllib.loads(manifest.read_text())['panes']
        return next(pane['command'] for pane in panes if pane['id'] == 'launch')
    except (OSError, ValueError, KeyError, TypeError, StopIteration) as error:
        raise ManifestError(f'cannot read the Herdr launch manifest {manifest}: {type(error).__name__}') from None


def launcher(argv: list[str], env: Env, pid: int) -> str | None:
    """Name the launch wrapper a new pane still runs, or None once the program has replaced it."""
    if Path(argv[0]).name == 'env':
        return argv[0]  # tmux's /usr/bin/env, or a #!/usr/bin/env script's: env always execs or exits.
    tail = None
    if in_herdr(env):
        # Herdr runs the plugin it linked, which may be another checkout's; the pane's environment names it.
        root = procinfo.environ(pid, {'HERDR_PLUGIN_ROOT'}).get('HERDR_PLUGIN_ROOT')
        tail = herdr_launcher(Path(root, 'herdr-plugin.toml') if root else HERDR_PLUGIN)[1:]
    # A python3 shim (pyenv's script, macOS's re-exec) changes what precedes the arguments, not them.
    if tail and argv[-len(tail):] == tail:
        return 'Herdr launch.py'
    return None


def snapshot(pane, env):
    pid = pane_pid(pane, env)
    root = process(pid)
    front = root.tpgid
    fields = process(front)
    if int(root.tty) == 0 or fields.tty != root.tty:
        raise ValueError('foreground process does not own the pane tty')
    argv = procinfo.argv(front)
    if not argv:
        raise ValueError('foreground argv is unavailable')
    proof = dict(pane=pane, root_pid=pid, root_start=root.start, pid=front, start=fields.start,
                 tty=fields.tty, argv=argv, directory=procinfo.cwd(front),
                 executable=procinfo.executable(front), server=server(env))
    if in_herdr(env):
        current = HerdrClient(env).get(pane)
        proof.update(pane=current['pane_id'], terminal_id=current['terminal_id'])
    return proof


def rewrite(argv, lease):
    """Keep explicit agent cwd options inside the allocated worktree."""
    result = list(argv)
    program, first = Path(result[0]).name, 1
    if program == 'opencode':
        if result[1:2] == ['mini']:
            return result
        index = 1
        while index < len(result):
            token = result[index]
            if token in {'--prompt', '--log-level'}:
                index += 2
                continue
            if token == '--':
                if index + 1 < len(result):
                    result[index + 1] = lease
                    return result
                break
            if not token.startswith('-'):
                result[index] = lease
                return result
            index += 1
        return result + [lease]
    codex_first = codex_arg_start(result)
    if codex_first is not None:
        index, found = codex_first, False
        while index < len(result) and result[index] != '--':
            token = result[index]
            if token in {'-C', '--cd'}:
                if index + 1 >= len(result):
                    raise ValueError('agent cwd option requires a directory')
                result[index + 1], found = lease, True
                index += 2
            elif token.startswith('--cd=') or (token.startswith('-C') and len(token) > 2):
                prefix = '--cd=' if token.startswith('--cd=') else ('-C=' if token.startswith('-C=') else '-C')
                result[index], found = prefix + lease, True
                index += 1
            elif token in CODEX_VALUE_OPTIONS:
                if index + 1 >= len(result):
                    raise ValueError('Codex option requires a value: ' + token)
                index += 2
            else:
                index += 1
        if not found:
            # A saved fork can restore its source workspace without chdir'ing
            # the process. Pin Codex's logical cwd as well as tmux's launch cwd.
            result[index:index] = ['-C', lease]
        return result
    if program == 'omp':
        index = first
        while index < len(result):
            token = result[index]
            if token == '--':
                break
            if token == '--cwd':
                if index + 1 >= len(result):
                    raise ValueError('agent cwd option requires a directory')
                result[index + 1] = lease
                index += 1
            elif token.startswith('--cwd='):
                result[index] = token.split('=', 1)[0] + '=' + lease
            elif token in OMP_VALUE_OPTIONS:
                # Built-in values may look like flags; preserve their literal text.
                index += 1
            index += 1
    return result


def validate_session_launch(argv):
    """Refuse saved-session replay without verified distinct-session ownership.

    Native --fork is distinct: installed acceptance proves a new session is
    created in the launch cwd. Resume/continue need a separate source resolver.
    Value flags mirror the v18.12.2 CLI table (recheck when OMP adds flags); don't interpret their
    literal values as selectors. Unknown flags remain conservative boundaries.
    """
    if Path(argv[0]).name == 'opencode':
        if explicit_session(argv, required=False) is not None:
            raise ValueError('OpenCode session cloning needs a verified distinct-session fork')
        return
    first = codex_arg_start(argv)
    if first is not None:
        index, exec_mode = first, False
        while index < len(argv):
            token = argv[index]
            if token == '--':
                return
            if token in CODEX_VALUE_OPTIONS:
                index += 2
                continue
            if token.startswith('-'):
                index += 1
                continue
            if token == 'resume':
                raise ValueError('Codex resume cloning needs a verified distinct-session fork')
            if not exec_mode and token in {'exec', 'e'}:
                exec_mode = True
                index += 1
                continue
            return
        return
    if Path(argv[0]).name != 'omp':
        return
    selectors = {'--resume', '-r', '--session', '--restore', '--continue', '-c'}
    index = 1
    while index < len(argv):
        token = argv[index]
        if token == '--':
            break
        if token.split('=', 1)[0] in selectors:
            raise ValueError('OMP session resume/continue cloning needs a verified source resolver; '
                             'use an explicit native --fork path for a separate session')
        # --plan may be a boolean extension when followed by another flag.
        plan_value = (token == '--plan' and index + 1 < len(argv)
                      and not argv[index + 1].startswith('-'))
        index += 2 if token in OMP_VALUE_OPTIONS or plan_value else 1


def verify_pane(receipt, env):
    pane = receipt['pane']
    if pane in {receipt['origin'], receipt['target']} or server(env) != receipt['server']:
        raise ValueError('source/server ownership changed')
    if 'proof' in receipt:
        if snapshot(pane, env) != receipt['proof']:
            raise ValueError('new pane process changed')
    elif in_herdr(env):
        pid = pane_pid(pane, env)
        if pid != receipt['pane_pid'] or process(pid).start != receipt.get('pane_start'):
            raise ValueError('new Herdr pane process generation changed')
    else:
        pid, dead = run(['tmux', 'display-message', '-p', '-t', pane,
                         '#{pane_pid} #{pane_dead}'], env).split()
        if int(pid) != receipt['pane_pid']:
            raise ValueError('new pane generation changed')
        if dead != '1':
            if process(int(pid)).start != receipt.get('pane_start'):
                raise ValueError('new pane process generation changed')


def verify_lease(receipt, env, runner=None):
    runner = runner or run
    entries = json.loads(runner(['treehouse', 'status', '--json'], env, receipt['lease']))
    if not isinstance(entries, list) or not all(
            isinstance(entry, dict) and isinstance(entry.get('path'), str) for entry in entries):
        raise ValueError('worktree lease listing is invalid')
    matches = [entry for entry in entries if os.path.realpath(entry['path']) == receipt['lease']]
    if (len(matches) != 1 or matches[0]['lease_id'] != receipt['lease_id']
            or matches[0]['lease_holder'] != receipt['holder']):
        raise ValueError('new worktree lease ownership changed')


def rollback(receipt, env):
    """Reclaim only unchanged new resources; never force dirty/adopted work away."""
    try:
        pane = receipt.get('pane')
        if pane:
            verify_pane(receipt, env)
        if 'lease' not in receipt:
            if pane:
                close_pane(pane, env)
            return True
        git_env = dict(env, GIT_OPTIONAL_LOCKS='0')
        lease = receipt['lease']
        if (run(['git', 'status', '--porcelain=v1', '--untracked-files=normal', '--ignored',
                 '--ignore-submodules=none'], git_env, lease)
                or run(['git', 'rev-parse', 'HEAD'], git_env, lease) != receipt['revision']):
            raise ValueError('new worktree changed')
        if pane:
            verify_pane(receipt, env)
            verify_lease(receipt, env)
            close_pane(pane, env)
        run(['treehouse', 'return', lease, '--if-lease-id=' + receipt['lease_id'],
             '--if-lease-holder=' + receipt['holder']], env)
        return True
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print('fanout: allocation cleanup requires review: ' + receipt.get('pane', '(no pane)') +
              ' ' + receipt.get('lease', '(lease unavailable)'), file=sys.stderr)
        return False


def source_branch(env, runner):
    """Resolve only an existing branch at a detached source's exact HEAD."""
    branch = runner(['git', 'branch', '--show-current'], env)
    if not branch:
        # Treehouse --base accepts branch names, not SHAs. A pooled checkout
        # normally has detached HEAD at a source branch tip; reuse only an
        # existing local ref at that exact commit, never the default branch.
        candidates = runner(['git', 'for-each-ref', '--format=%(refname:lstrip=2)',
                             '--points-at=HEAD', 'refs/heads/'], env).splitlines()
        if not candidates:
            raise ValueError('no local branch at the detached source commit; create a branch before cloning')
        branch = sorted(candidates)[0]
    return branch


def allocate(argv, env, cwd=None):
    """Acquire a verified lease and rewrite launch cwd without depending on a frontend."""
    if not argv:
        raise ValueError('missing clone program')
    validate_session_launch(argv)
    source = repository_root(env, cwd)
    if source is None:
        directory = str(Path(cwd or os.getcwd()).resolve())
        return dict(cwd=directory, argv=rewrite(argv, directory))
    common = Path(run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], env, cwd)).resolve()
    revision = run(['git', 'rev-parse', 'HEAD'], env, cwd)
    branch = source_branch(env, lambda args, env: run(args, env, cwd))
    holder = new_holder()
    receipt = None
    try:
        allocation = json.loads(run(['treehouse', 'get', '--lease', '--json', '--lease-holder', holder,
                                     '--no-fetch', '--base', branch], env, cwd))
        path, identity = Path(allocation['path']), allocation['lease_id']
        if (not path.is_absolute() or not path.is_dir() or path.resolve() == source
                or allocation['lease_holder'] != holder or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', identity)):
            raise ValueError('invalid fan-out lease allocation')
        path = path.resolve()
        if (Path(run(['git', 'rev-parse', '--show-toplevel'], env, path)).resolve() != path
                or Path(run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], env, path)).resolve() != common):
            raise ValueError('lease is not a distinct worktree of the source repository')
        receipt = dict(lease=str(path), lease_id=identity, holder=holder, revision=revision)
        if run(['git', 'rev-parse', 'HEAD'], env, path) != revision:
            raise ValueError('lease revision differs from source')
        receipt['argv'] = rewrite(argv, str(path))
        return receipt
    except BaseException:
        if receipt:
            rollback(receipt, env)
        raise


def new_holder() -> str:
    """Every frontend labels its leases this way, so the sweep knows which ones it may return."""
    return HOLDER_PREFIX + uuid.uuid4().hex


def idle_clone_leases(entries: object, now: datetime) -> Iterator[dict[str, Any]]:
    """Pool slots a clone leased, that nothing runs in any more, past the launch grace period."""
    if not isinstance(entries, list) or not all(
            isinstance(entry, dict) and isinstance(entry.get('path'), str) for entry in entries):
        raise ValueError('worktree lease listing is invalid')
    for entry in entries:
        holder = str(entry.get('lease_holder') or '')
        if (entry.get('status') != 'leased' or not (holder.startswith(HOLDER_PREFIX) or holder == FREEBUFF_HOLDER)
                or entry.get('processes') or not isinstance(entry.get('leased_at'), str)):
            continue
        try:
            age = now - datetime.fromisoformat(entry['leased_at'])
        except (TypeError, ValueError):
            continue  # An unreadable or naive timestamp cannot prove the grace period has passed.
        if age >= SWEEP_GRACE:
            yield entry


def reclaimable(path: str, env: Env, runner: Runner) -> bool:
    """A return resets the slot, so only a clean tree whose HEAD a local branch holds loses nothing.

    A slot git cannot read (gone from disk, locked) is kept; treehouse keeps listing it for review.
    """
    git_env = dict(env, GIT_OPTIONAL_LOCKS='0')
    try:
        return (not runner(['git', 'status', '--porcelain=v1', '--untracked-files=normal'], git_env, path)
                and bool(runner(['git', 'for-each-ref', '--format=%(refname)', '--contains', 'HEAD', 'refs/heads/'],
                                git_env, path)))
    except (OSError, subprocess.SubprocessError):
        return False


def sweep(env: Env, cwd: str, runner: Runner | None = None) -> list[str]:
    """Return the clone leases nothing uses; the paths returned."""
    runner = runner or run
    entries = json.loads(runner(['treehouse', 'status', '--json'], env, cwd))
    returned = []
    for entry in idle_clone_leases(entries, datetime.now(UTC)):
        if not reclaimable(entry['path'], env, runner):
            continue
        try:
            runner(['treehouse', 'return', entry['path'], '--if-lease-id=' + str(entry.get('lease_id')),
                    '--if-lease-holder=' + entry['lease_holder']], env, cwd)
        except subprocess.CalledProcessError:
            continue  # Taken or changed since the listing; the next sweep sees the current state.
        returned.append(entry['path'])
    return returned


def sweep_once(env: Env, cwd: str) -> list[str]:
    """One sweep per repository at a time: a second caller leaves at once."""
    env = dict(env, PATH=os.pathsep.join([env.get('PATH', ''), *(d for d in TOOL_DIRS if os.path.isdir(d))]))
    common = Path(run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], env, cwd))
    with open(common / 'bootstrap-lease-sweep.lock', 'w') as lock:
        if os.name == 'posix':
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return []
        return sweep(env, cwd)


def sweep_later(env: Env, cwd: str) -> None:
    """Sweep in the background once this launch is out of the way; nothing outside a repository.

    Best effort: the launch it follows has already succeeded, so a sweep that cannot start is not an error.
    """
    try:
        if repository_root(env, cwd) is None:
            return
        subprocess.Popen([sys.executable, __file__, '--sweep', str(cwd)], env=env, cwd=cwd,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


def foreground_proof(pane, env, path):
    """The new pane's snapshot once the program its launcher execs holds still in the lease."""
    deadline, previous, waiting, failure = time.monotonic() + FOREGROUND_WAIT, None, None, ''
    while time.monotonic() < deadline:
        # The error names what the last read saw, not the last read that succeeded.
        try:
            proof = snapshot(pane, env)
            # A launcher can hold still for many reads under load; only the program it execs is proof.
            waiting, failure = launcher(proof['argv'], env, proof['pid']), ''
            if not waiting and proof == previous and os.path.realpath(proof['directory']) == str(path):
                return proof
            previous = proof
        except ManifestError:
            raise
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            waiting, failure = None, f' (last read: {error or type(error).__name__})'
        time.sleep(.1)
    if waiting:
        raise ValueError(f'new program did not exec past its launcher ({waiting}) within {FOREGROUND_WAIT} s')
    raise ValueError('new program did not establish a stable foreground in its lease' + failure)


def clone(argv, env, *, wait_foreground=True, cwd=None):
    target = ((env.get('HERDR_ACTIVE_PANE_ID') or env.get('HERDR_PANE_ID', ''))
              if in_herdr(env) else env.get('TMUX_PANE', ''))
    origin = env.get('BOOTSTRAP_FANOUT_SOURCE_PANE', target)
    direction = env.get('BOOTSTRAP_CLONE_DIRECTION', 'down')
    percent = env.get('BOOTSTRAP_CLONE_PERCENT', '50')
    if (not argv or not (in_herdr(env) or env.get('TMUX')) or not valid_pane(target, env) or not valid_pane(origin, env)
            or direction not in {'right', 'down'} or not re.fullmatch(r'[1-9][0-9]?', percent)):
        raise ValueError('invalid fan-out source/layout')
    validate_session_launch(argv)
    before = snapshot(target, env)
    receipt, succeeded, uncertain = None, False, False
    try:
        receipt = allocate(argv, env, cwd)
        receipt.update(origin=origin, target=target, server=before['server'])
        path = Path(receipt.get('lease', receipt.get('cwd')))
        arguments = receipt.pop('argv')
        if snapshot(target, env) != before:
            raise ValueError('fan-out target changed before splitting')
        if in_herdr(env):
            uncertain = True
            pane = HerdrClient(env).spawn(target, str(path), direction, arguments, int(percent) / 100)
        else:
            pane = run(['tmux', 'split-window', '-d', '-P', '-F', '#{pane_id}',
                        '-h' if direction == 'right' else '-v', '-l', percent + '%',
                        '-t', target, '-c', str(path), '/usr/bin/env', '--', *arguments], env)
        uncertain = True
        if not valid_pane(pane, env) or pane in {origin, target}:
            raise ValueError('invalid new pane identity; lease retained for review')
        receipt['pane'] = pane
        if not wait_foreground:
            # Preserve the public single-clone contract for short-lived commands:
            # a successful tmux split returns its ID even if the command exits.
            succeeded = True
            return receipt
        receipt['pane_pid'] = pane_pid(pane, env)
        try:
            receipt['pane_start'] = process(receipt['pane_pid']).start
        except FileNotFoundError:
            pass  # remain-on-exit may have retained a command which already failed.
        uncertain = False
        receipt['proof'] = foreground_proof(pane, env, path)
        succeeded = True
        return receipt
    finally:
        if not succeeded and receipt:
            if uncertain:
                print('fanout: uncertain new pane; allocation retained: ' +
                      str(receipt.get('lease', receipt.get('cwd'))), file=sys.stderr)
            else:
                rollback(receipt, env)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        # A refusal like any other: exit 1 with one prefixed stderr line, not argparse's usage and exit 2.
        raise ValueError(message)


def build_parser() -> argparse.ArgumentParser:
    """The command line wezterm/lib/panes.lua, herdr/fanout.sh and herdr/clone.sh call: one mode per call."""
    parser = _Parser(prog='program_clone_lease.py', allow_abbrev=False,
                     description='Clone a pane program into a leased worktree, and the steps around it.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--repository-root', metavar='DIR', help='print the repository root of DIR as JSON, null outside one')
    mode.add_argument('--native-argv', nargs=2, metavar=('DESTINATION', 'ARGV_JSON'),
                      help='print the JSON argv rewritten to run in DESTINATION')
    mode.add_argument('--rollback', action='store_true', help='reclaim the unchanged allocation of the receipt on stdin')
    mode.add_argument('--pane', action='store_true', help='print the pane of the receipt on stdin')
    mode.add_argument('--sweep', metavar='DIR', help="return the idle clone leases of DIR's repository; print their paths")
    mode.add_argument('--sweep-later', metavar='DIR', help='start that sweep in the background')
    mode.add_argument('--single', action='store_true', help='clone PROGRAM into a split of this pane; print the new pane')
    parser.add_argument('--holder', action='store_true',
                        help='print a new lease holder label; with --repository-root, on the line after the root')
    # A positional REMAINDER keeps a `--` inside the program argv on Python 3.12 to 3.15;
    # an option's REMAINDER drops it on 3.12 (Ubuntu 24.04), so --single is a switch, not a list.
    parser.add_argument('program', nargs=argparse.REMAINDER, metavar='PROGRAM',
                        help='the argv to clone: with --single, or alone for one fan-out cell (receipt printed as JSON)')
    return parser


def main(arguments: list[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(arguments)
    env = dict(os.environ)
    modal = any(getattr(args, name) not in (None, False) for name in
                ('repository_root', 'native_argv', 'rollback', 'pane', 'sweep', 'sweep_later'))
    if args.program and (modal or args.holder):
        parser.error('unrecognized arguments: ' + ' '.join(args.program))
    if args.holder and (modal or args.single) and args.repository_root is None:
        parser.error('--holder goes alone or with --repository-root')
    if args.repository_root is not None:
        root = repository_root(env, args.repository_root)
        print(json.dumps(str(root) if root else None))
    elif args.native_argv:
        destination, encoded = args.native_argv
        argv = json.loads(encoded)
        if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) for arg in argv):
            raise ValueError('foreground argv is unavailable')
        validate_session_launch(argv)
        print(json.dumps(rewrite(argv, destination)))
    elif args.rollback:
        return 0 if rollback(json.load(sys.stdin), env) else 1
    elif args.pane:
        pane = json.load(sys.stdin)['pane']
        if not valid_pane(pane, env):
            raise ValueError('invalid receipt pane')
        print(pane)
    elif args.sweep is not None:
        print('\n'.join(sweep_once(env, args.sweep)))
    elif args.sweep_later is not None:
        sweep_later(env, args.sweep_later)
    elif args.single:
        print(clone(args.program, env, wait_foreground=False)['pane'])
        sweep_later(env, os.getcwd())
    elif not args.holder:
        # A fan-out cell; fanout.sh sweeps once after the whole grid.
        print(json.dumps(clone(args.program, env)))
    if args.holder:
        print(new_holder())
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        detail = str(error) if isinstance(error, ValueError) else type(error).__name__
        prefix = {'--single': 'clone: ', '--sweep': 'sweep: '}.get(sys.argv[1] if sys.argv[1:] else '', 'fanout: ')
        print(prefix + detail, file=sys.stderr)
        sys.exit(1)
