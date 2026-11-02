"""Supported native Wave shell creation, with conservative launch receipts."""

import re
import subprocess

from runtime import block_id, foreground_snapshot, validate_identity

CLONE_GAP = (
    "Native clone/fan-out unavailable in Wave 0.14.5: wsh run copies source identity "
    "and authentication environment into the child. The supported CLI cannot safely "
    "start a paused block after removing those inherited values. No lease was allocated. "
    "Use wave shell and start a fresh agent manually; use WezTerm for leased cloning."
)


def shell(client, identity):
    """Create in the source tab; Wave focuses it, so this is a manual operation."""
    before = foreground_snapshot(client, identity)
    directory = before["directory"]
    if not directory.startswith("/") or "\0" in directory:
        raise ValueError("Wave source cwd is not an absolute Linux path")
    if foreground_snapshot(client, identity) != before:
        raise ValueError("Wave source process changed before launch")
    env = dict(client.env, WAVETERM_TABID=identity.tab)
    validate_identity(client, identity)
    try:
        # wsh term does not copy the caller environment into the new block.
        output = client.command("term", "--", directory, env=env)
    except subprocess.SubprocessError as error:
        raise ValueError("Wave launch outcome is uncertain; inspect Wave before retrying") from error
    match = re.fullmatch(r"terminal block created: block:([0-9a-f-]{36})\s*", output)
    if match is None or match[1] == identity.block:
        raise ValueError("Wave launch receipt is uncertain; inspect Wave before retrying")
    try:
        created = block_id(match[1])
    except ValueError as error:
        raise ValueError("Wave launch receipt is uncertain; inspect Wave before retrying") from error
    return dict(block=created, tab=identity.tab, connection=identity.connection,
                directory=directory, process_verified=False)


def clone(client, identity):
    raise ValueError(CLONE_GAP)


def fan_out(client, identity, count=4):
    raise ValueError(CLONE_GAP)
