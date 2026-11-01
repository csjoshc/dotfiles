"""Atomic native notification claims scoped to a validated, live PTY owner."""
import fcntl
import os
import re
import sqlite3
import stat
import struct
import time
from contextlib import contextmanager
from pathlib import Path

from terminal_target import open_target, publish

APP_ID = 0x4253544e
STATES = {'waiting', 'done', 'processing', 'idle', 'error', 'clear'}


def observation_time(state, observation):
    match = re.fullmatch(r'v1:([a-z]+):([0-9]{13}):([a-f0-9]{16})', observation)
    if state not in STATES or not match or match[1] != state:
        raise ValueError('invalid native state observation')
    return int(match[2])


def validate_owner(owner, tty_fd=None):
    fd = open_target(owner)
    try:
        # /dev/tty's inode has device5:0, regardless of its underlying PTY.
        # Linux TIOCGDEV (asm-generic/ioctls.h) returns the real tty device.
        device = lambda descriptor: struct.unpack('I', fcntl.ioctl(descriptor, 0x80045432, b'\0'*4))[0]
        if tty_fd is not None and device(fd) != device(tty_fd):
            raise ValueError('notification owner differs from originating terminal')
    finally:
        os.close(fd)


def resolve_owner(tty_fd):
    # Validate supplied routing first, without falling back on failure. Scope
    # the claim to the interactive caller itself so its exit invalidates queued
    # delivery even while a parent shell remains alive in the same terminal.
    explicit = os.environ.get('BOOTSTRAP_TERMINAL_TARGET')
    if explicit:
        validate_owner(explicit, tty_fd)
    owner = publish(os.getppid())
    validate_owner(owner, tty_fd)
    return owner


def private(path, directory=False):
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600):
        raise ValueError('native notification cache conflicts with non-private content; preserved')


@contextmanager
def database():
    folder = Path.home()/'.cache/bootstrap-terminal-notify'
    folder.parent.mkdir(parents=True, exist_ok=True)
    try: folder.mkdir(mode=0o700)
    except FileExistsError: pass
    private(folder, directory=True)
    path = folder/'state.sqlite3'
    if path.is_symlink():
        raise ValueError('native notification database is a symlink; preserved')
    fd = os.open(path, os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW, 0o600)
    os.close(fd)
    private(path)
    # CI's twelve-hook burst exceeded one second (#57). Keep this lock wait
    # below bootstrap-notify.js's three-second deadline; the whole hook also does IO.
    connection = sqlite3.connect(path, timeout=2, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute('BEGIN IMMEDIATE')
        app_id = connection.execute('PRAGMA application_id').fetchone()[0]
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        objects = connection.execute('SELECT 1 FROM sqlite_master LIMIT 1').fetchone()
        if app_id == 0 and objects is None:
            connection.execute('CREATE TABLE owners(owner TEXT PRIMARY KEY, current TEXT, focus TEXT, candidate TEXT, phase TEXT, last_result TEXT, updated INTEGER)')
            connection.execute('CREATE TABLE seen(owner TEXT, observation TEXT, expires INTEGER, PRIMARY KEY(owner,observation))')
            connection.execute(f'PRAGMA application_id={APP_ID}')
            connection.execute('PRAGMA user_version=1')
        elif app_id != APP_ID or tables != {'owners', 'seen'} or connection.execute('PRAGMA user_version').fetchone()[0] != 1:
            raise ValueError('native notification database contains foreign content; preserved')
        yield connection
        connection.execute('COMMIT')
    except BaseException:
        if connection.in_transaction: connection.execute('ROLLBACK')
        raise
    finally:
        connection.close()


def observe(owner, state, observation, focus, tty_fd):
    timestamp = observation_time(state, observation)
    if focus not in {'focused', 'unfocused', 'unknown'}:
        raise ValueError('invalid native focus snapshot')
    validate_owner(owner, tty_fd)
    now = int(time.time()*1000)
    with database() as connection:
        connection.execute('DELETE FROM owners WHERE updated < ?', (now-86_400_000,))
        connection.execute('DELETE FROM seen WHERE expires < ? OR owner NOT IN (SELECT owner FROM owners)', (now,))
        row = connection.execute('SELECT * FROM owners WHERE owner=?', (owner,)).fetchone()
        seen = connection.execute('SELECT 1 FROM seen WHERE owner=? AND observation=?', (owner, observation)).fetchone()
        if seen:
            if row and row['current'] == observation:
                # Once focus cancels a pending candidate it cannot be revived by
                # another copy of the same observation after focus is lost.
                connection.execute('UPDATE owners SET focus=?,candidate=CASE WHEN ?="unfocused" THEN candidate ELSE "" END,updated=? WHERE owner=?',
                                   (focus, focus, now, owner))
            return False
        connection.execute('INSERT INTO seen VALUES(?,?,?)', (owner, observation, max(now, timestamp)+30_000))
        if row:
            previous = observation_time(row['current'].split(':')[1], row['current'])
            if timestamp < previous <= now:
                return False  # A delayed older callback cannot replace current state.
        claim = state in {'waiting', 'done'} and focus == 'unfocused' and 0 <= now-timestamp <= 30_000
        connection.execute('INSERT INTO owners VALUES(?,?,?,?,?,?,?) ON CONFLICT(owner) DO UPDATE SET current=excluded.current,focus=excluded.focus,candidate=excluded.candidate,phase=excluded.phase,updated=excluded.updated',
            (owner, observation, focus, observation if claim else '', 'pending' if claim else 'observed', '', now))
        return claim


def take(owner, observation):
    validate_owner(owner)
    parts = observation.split(':')
    timestamp = observation_time(parts[1] if len(parts) > 1 else '', observation)
    if not 0 <= int(time.time()*1000)-timestamp <= 30_000:
        return False
    with database() as connection:
        changed = connection.execute('UPDATE owners SET phase="sending" WHERE owner=? AND current=? AND candidate=? AND focus="unfocused" AND phase="pending"',
                                     (owner, observation, observation)).rowcount
        return changed == 1


def result(owner, observation, outcome):
    if not re.fullmatch(r'[A-Za-z]{1,32}', outcome):
        raise ValueError('invalid notification outcome')
    with database() as connection:
        connection.execute('UPDATE owners SET last_result=? WHERE owner=?', (outcome+':'+observation, owner))


def status(owner):
    with database() as connection:
        row = connection.execute('SELECT * FROM owners WHERE owner=?', (owner,)).fetchone()
        return dict(row) if row else {}
