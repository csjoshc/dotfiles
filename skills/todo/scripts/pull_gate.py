"""Identify the plan's linked pull and verify its merged head."""

import hashlib
import json
import re
import subprocess
from pathlib import Path

import drive_ops
import plan_io
from plan_io import Facts, Ticket, TodoError


def origin_repo(project: Path) -> str:
    origin = drive_ops.run(project, "remote", "get-url", "origin").strip()
    repo = re.fullmatch(r"(https://|ssh://git@|git@)([A-Za-z0-9][A-Za-z0-9.-]*)[:/]([\w.-]+/[\w.-]+)", origin, re.ASCII)
    if not repo:
        return ""
    transport, host, path = repo.groups()
    # The Git transport may name an SSH alias rather than a GitHub API hostname.
    if transport != "https://" and host not in ("github.com", "ssh.github.com"):
        config = subprocess.run(["ssh", "-G", host], cwd=project, capture_output=True, text=True, timeout=5, check=False)
        if config.returncode != 0:
            return ""
        host = next((line[9:] for line in config.stdout.splitlines() if line.startswith("hostname ")), "")
    if host == "ssh.github.com":
        host = "github.com"
    return f"{host}/{path.removesuffix('.git')}" if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", host) else ""


def pull_contains_work(facts: Facts, head: str, tip: str, checkpoint: str) -> bool:
    if not plan_io.SHA.fullmatch(head):
        return False
    if tip:
        return head == tip
    if head == checkpoint:
        return True
    landed = {ticket.fields["Landed"].split(" ", 1)[0] for ticket in facts.tickets if ticket.fields.get("Landed")}
    return bool(landed) and all(
        plan_io.SHA.fullmatch(sha) and (sha == head or drive_ops.run(
            facts.primary, "merge-base", sha, head, allowed=(0, 1, 128)).strip() == sha) for sha in landed
    )


def pull_merged(facts: Facts, number: str, checkpoint: str = "") -> bool | None:
    """True on a verified merge, False on a mismatch, None when the check is unavailable."""
    try:
        if not (repo := origin_repo(facts.primary)):
            return None
        branch = facts.header["Feature-Branch"]
        tip = drive_ops.run(facts.primary, "rev-parse", "--verify", f"refs/heads/{branch}", allowed=(0, 128)).strip()
        out = subprocess.run(
            ["gh", "pr", "view", number, "--repo", repo, "--json", "state,headRefName,headRefOid"],
            cwd=facts.primary, capture_output=True, text=True, timeout=5, check=False,
        )
        if out.returncode != 0:
            return None
        pull = json.loads(out.stdout)
        if not isinstance(pull, dict) or pull.get("state") not in ("OPEN", "CLOSED", "MERGED"):
            return None
        head = pull.get("headRefOid")
        return (pull["state"] == "MERGED" and pull.get("headRefName") == branch
                and isinstance(head, str) and pull_contains_work(facts, head, tip, checkpoint))
    except (OSError, subprocess.TimeoutExpired, TodoError, ValueError):
        return None


def landing_digest(tickets: list[Ticket]) -> str:
    # Work landed after link must be verified independently of the old PR head.
    landed = sorted((ticket.id, ticket.fields["Landed"]) for ticket in tickets if ticket.fields.get("Landed"))
    return hashlib.sha256(json.dumps(landed).encode()).hexdigest()
