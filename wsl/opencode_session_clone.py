"""Clone an explicitly resumed local TUI into its own session and lease."""
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herdr"))
import herdr_worktree
import opencode_session_owner as ownership
from herdr_backend import Client as HerdrClient
from herdr_backend import active as in_herdr
from herdr_backend import valid_pane as valid_herdr_pane
from program_clone_lease import source_branch, verify_lease


def run(argv, env, cwd=None, timeout=20):
    return subprocess.run(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, check=True, timeout=timeout).stdout.strip()


def target_argv(argv, session, lease):
    """Preserve verified flags and the spelling of the explicit session flag."""
    mini = len(argv) > 1 and argv[1] == 'mini'
    ownership.explicit_session(argv)
    result, directory, index = [argv[0]], False, 1
    if mini:
        result.append('mini')
        index = 2
    while index < len(argv):
        value = argv[index]
        if value == '--prompt' or value.startswith('--prompt='):
            raise ValueError('OpenCode resumed cloning with an automatic prompt is not enabled')
        if value in {'--session', '-s'}:
            result.extend([value, session])
            index += 2
            continue
        if value.startswith('--session='):
            result.append('--session=' + session)
        elif value.startswith('-s') and not value.startswith('--'):
            result.append('-s' + session)
        elif value in {'--log-level', '--model', '-m', '--agent', '--replay-limit'}:
            result.extend(argv[index:index + 2])
            index += 2
            continue
        elif value == '--':
            result.append(value)
            if index + 1 < len(argv):
                result.append(lease)
                directory = True
            break
        elif value.startswith('-'):
            result.append(value)
        else:
            result.append(lease)
            directory = True
        index += 1
    if not mini and not directory:
        result.append(lease)
    return result


def verify_target(target, env):
    """Only subdivide a previously verified allocation owned by this transaction."""
    proof = target['proof']
    current = ownership.verify(proof['argv'][0], target['session'], target['pane'],
                               ownership.pane_environment(env, target['pane']))
    if current != proof:
        raise ValueError('OpenCode fan-out target ownership changed')


def rollback_completed(target, env):
    """Retain adopted, changed or uncertain work instead of reclaiming its lease."""
    try:
        if target['session'] == target['source_session']:
            raise ValueError('source session cannot be rolled back')
        verify_target(target, env)
        service = target['service']
        if service.api('session.context', sessionID=target['session']) != target['context']:
            raise ValueError('new fork history changed')
        info = service.api('session.get', sessionID=target['session'])
        if {key: info[key] for key in ('title', 'location') if key in info} != target['info']:
            raise ValueError('new fork metadata changed')
        git_env = dict(env, GIT_OPTIONAL_LOCKS='0')
        if run(['git', 'status', '--porcelain=v1', '--untracked-files=normal', '--ignored',
                '--ignore-submodules=none'], git_env, target['lease']):
            raise ValueError('new worktree has Git changes')
        if run(['git', 'rev-parse', 'HEAD'], git_env, target['lease']) != target['revision']:
            raise ValueError('new worktree revision changed')
        verify_target(target, env)
        verify_lease(target, env, run)
        if in_herdr(env):
            client = HerdrClient(env)
            if client.identity != target['proof']['server']:
                raise ValueError('OpenCode Herdr server changed before cleanup')
            client.close(target['pane'])
        else:
            run(['tmux', 'kill-pane', '-t', target['pane']], env, timeout=4)
        service.api('session.remove', sessionID=target['session'])
        run(['treehouse', 'return', target['lease'], '--if-lease-id=' + target['lease_id'],
             '--if-lease-holder=' + target['holder']], env)
        return True
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print('fanout-session: allocation cleanup requires review: ' + target['pane'] + ' ' +
              target['session'] + ' ' + target.get('lease', '(lease unavailable)'), file=sys.stderr)
        return False


def clone(argv, env, *, target=None, details=False):
    session = ownership.explicit_session(argv)
    # Validate the mode before any API receipt or worktree acquisition.
    target_argv(argv, session, '/validated-later')
    binary, pane = argv[0], ownership.source_pane(env)
    before = ownership.verify(binary, session, pane, env)
    if before['argv'] != argv or os.path.realpath(os.getcwd()) != before['directory']:
        raise ValueError('OpenCode clone arguments/directory do not match the source launch')
    service = ownership.Service(binary, env)
    if target is not None:
        verify_target(target, env)
    source = Path(run(['git', 'rev-parse', '--show-toplevel'], env)).resolve()
    common = Path(run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], env)).resolve()
    revision = run(['git', 'rev-parse', 'HEAD'], env)
    branch = source_branch(env, run)
    holder = 'bootstrap-opencode-' + uuid.uuid4().hex
    lease, identity, child, created = None, None, None, None
    succeeded, uncertain = False, False
    try:
        allocation = json.loads(run(['treehouse', 'get', '--lease', '--json', '--lease-holder', holder,
                                     '--no-fetch', '--base', branch], env))
        candidate = Path(allocation['path'])
        lease_id = allocation['lease_id']
        if (not candidate.is_absolute() or not candidate.is_dir() or candidate.resolve() == source
                or allocation['lease_holder'] != holder or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', lease_id)):
            raise ValueError('OpenCode clone received an invalid lease allocation')
        candidate = candidate.resolve()
        if (Path(run(['git', 'rev-parse', '--show-toplevel'], env, candidate)).resolve() != candidate
                or Path(run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], env, candidate)).resolve() != common):
            raise ValueError('OpenCode lease is not a distinct worktree of the source repository')
        lease, identity = str(candidate), lease_id
        if run(['git', 'rev-parse', 'HEAD'], env, candidate) != revision:
            raise ValueError('OpenCode lease revision does not match the source')
        if ownership.verify(binary, session, pane, env) != before:
            raise ValueError('OpenCode source changed while acquiring its lease')
        fork = service.api('session.fork', {}, sessionID=session)
        new_id = fork.get('id', '')
        if new_id == session or not re.fullmatch(r'ses_[A-Za-z0-9]{1,128}', new_id):
            raise ValueError('OpenCode did not return a distinct fork identity')
        child = new_id
        if os.path.realpath(fork['location']['directory']) != before['directory']:
            raise ValueError('OpenCode fork has an unexpected source directory')
        service.api('session.move', {'directory': lease}, sessionID=child)
        moved = service.api('session.get', sessionID=child)
        if moved['id'] != child or os.path.realpath(moved['location']['directory']) != lease:
            raise ValueError('OpenCode fork did not move to the lease')
        current = ownership.snapshot(binary, pane, env)
        if current != {key: before[key] for key in current}:
            raise ValueError('OpenCode source changed before splitting')
        if target is not None:
            verify_target(target, env)
        direction = env.get('BOOTSTRAP_CLONE_DIRECTION', 'down')
        percent = env.get('BOOTSTRAP_CLONE_PERCENT', '50')
        if direction not in {'right', 'down'} or not re.fullmatch(r'[1-9][0-9]?', percent):
            raise ValueError('OpenCode clone layout is invalid')
        destination = target['pane'] if target is not None else pane
        arguments = target_argv(argv, child, lease)
        if in_herdr(env):
            uncertain = True
            result = HerdrClient(env).spawn(destination, lease, direction, arguments, int(percent) / 100)
            valid = valid_herdr_pane(result)
        else:
            result = run(['tmux', 'split-window', '-d', '-P', '-F', '#{pane_id}',
                          '-h' if direction == 'right' else '-v', '-l', percent + '%',
                          '-t', destination, '-c', lease, '/usr/bin/env', '--', *arguments], env)
            valid = bool(re.fullmatch(r'%\d+', result))
        if not valid or result in {pane, destination}:
            raise ValueError('OpenCode split returned an invalid pane identity')
        created = result
        child_env = ownership.pane_environment(env, created)
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            try:
                proof = ownership.verify(binary, child, created, child_env)
                if (proof['directory'] == lease and proof['service_id'] == before['service_id']
                        and proof['argv'] == arguments):
                    break
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            time.sleep(.1)
        else:
            raise ValueError('OpenCode cloned TUI did not establish ownership of its lease')
        if in_herdr(env):
            # Fan-out also comes through this path; report each new pane only after ownership is proven.
            herdr_worktree.announce(HerdrClient(env), created, lease)
        if details:
            context = service.api('session.context', sessionID=child)
            info = service.api('session.get', sessionID=child)
            result = dict(pane=created, session=child, source_session=session, lease=lease,
                          lease_id=identity, holder=holder, proof=proof, service=service, revision=revision,
                          context=context, info={key: info[key] for key in ('title', 'location') if key in info})
        else:
            result = created
        succeeded = True
        return result
    finally:
        if not succeeded and uncertain:
            print('clone-session: uncertain new pane; fork and lease retained for review: ' +
                  str(child) + ' ' + str(lease), file=sys.stderr)
        elif not succeeded:
            can_return = True
            if created:
                try:
                    subprocess.run(['tmux', 'kill-pane', '-t', created], env=env,
                                   capture_output=True, check=True, timeout=4)
                except (OSError, subprocess.SubprocessError):
                    can_return = False
                    print('clone-session: new pane cleanup requires review', file=sys.stderr)
            if child and can_return:
                try:
                    service.api('session.remove', sessionID=child)
                except (OSError, ValueError, subprocess.SubprocessError):
                    can_return = False
                    print('clone-session: new fork cleanup requires review', file=sys.stderr)
            if lease and identity and can_return:
                try:
                    run(['treehouse', 'return', lease, '--if-lease-id=' + identity,
                         '--if-lease-holder=' + holder], env)
                except (OSError, subprocess.SubprocessError):
                    print('clone-session: new lease retained for review', file=sys.stderr)
            elif lease and identity:
                print('clone-session: new lease retained because cleanup is incomplete', file=sys.stderr)


if __name__ == '__main__':
    try:
        print(clone(sys.argv[1:], dict(os.environ)))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        detail = str(error) if isinstance(error, ValueError) else type(error).__name__
        print('clone-session: ' + detail, file=sys.stderr)
        sys.exit(1)
