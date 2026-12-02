#!/usr/bin/env python3
"""PreToolUse (shell + MCP): agents never merge, approve, or move a protected branch.

Mode: halt (exit 2; harnesses relay stderr to the agent). Bypass is the user acting
themselves (GitHub UI or their own terminal); there is deliberately no agent-side switch.

Blocks, for main/master/dev:
- gh pr merge/approve, the REST merge, ref and contents routes, GraphQL merge mutations
- the shared managed merge (managed_merge.py merge), which an agent may only stage for the user
- GitHub MCP merge_pull_request, enable_auto_merge, APPROVE reviews, and file writes to them
- git push to them (bare, HEAD, --all/--mirror, globs, deletes)
- on them: merge, cherry-pick, rebase, am, revert, and a pull that can merge
  (merge and pull pass where the repo's reference-transaction hook runs bin/guard/protect-refs.sh,
  which refuses them itself; a repo without that hook keeps the text rule)
- elsewhere: branch -f/-M/-C, checkout -B, switch -C, update-ref, fetch|pull x:main
- setting core.hooksPath (git -c, GIT_CONFIG_* env, git config), which skips the local hooks
  (env includes the map Devin's exec passes beside the command; so does SKIP= below); reading it passes
The same typed into a process (Devin write_to_process; unreadable key mixes block).
The same inside sh -c, eval, xargs or `side-pane.sh run` text (matched unblanked), inside
double-quoted $(...) or backticks, and via a full git path.
gh (or gh.exe) matches bare, quoted, backslash-escaped, or behind any path ending in /gh
(/opt/homebrew/bin/gh, ~/.local/bin/gh, $HOME/bin/gh). A path-qualified gh skips the
git/gh-guard.sh wrapper, so this gate is the guard there; the cc-safety-net gh-gate rulebook also
blocks a plain pr merge, not the API routes. Other words (ghc, gh-foo, a gh/ directory) do not match.
A quoted single word (a route, a subcommand, a flag) is read as the shell passes it; quoted prose is not.
A redirect and its target are no arguments: `git push > log 2>&1` is a bare push of the current branch.
Allowed: a <<'EOF' body that a plain cat or tee copies out, unless a pipe, (...), {...},
backtick, comment or line continuation could route it to a shell; other bodies are checked.
Allowed: git pull --ff-only|--rebase, and --abort/--quit/--continue/--skip.
Allowed: a lone `side-pane.sh stage '<cmd>' ['<cmd>' ...]`; it types the commands unrun.
Out of scope: programs that call git or the API themselves, and git reset --hard.
Also blocks (own message, not the merge advice):
- git switch/checkout that moves the primary checkout off main/master (a linked worktree is fine)
- git add -f/--force of local planning dirs (.agent-local/, .plan/, .tickets/, .handoff/)
- skipping hooks: --no-verify on any git call, commit -n, and a SKIP=<ids> prefix (pre-commit)
A git probe that fails or outlasts PROBE_BUDGET blocks (fail closed), saying to retry.
Calls no rule can match (no git or gh in the command, no gated MCP tool) exit before any parsing;
adapters/omp and adapters/opencode skip spawning this gate for them with the same test.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
import time
from collections.abc import Iterator

PROTECTED = {"main", "master", "dev"}
# A `/` before gh makes it path-qualified (/opt/homebrew/bin/gh, ~/.local/bin/gh, $HOME/bin/gh),
# and a quote after it closes a quoted path; neither matches ghc, gh-foo or a gh/ directory.
GH = r"(?:^|[;&|(\'\"`/\\]|\s)gh(?:\.exe)?[\'\"]?(?:\s+-{1,2}\S+(?:\s+[^-\s]\S*)?)*\s+"
# A quoted gh word (`'gh'`, `"/opt/my tools/gh"`) is a command, so blanking must keep it; only a
# path-looking one may hold spaces, so quoted prose that ends in /gh is still blanked.
QUOTED_GH = re.compile(r"""(['"])(?:[~$/][^'"]*/|[^\s'"]*/)?gh(?:\.exe)?\1""")
# Matched against the command with quoted text blanked, so `echo 'gh pr merge'` passes.
PATTERNS = [
    (re.compile(GH + r"pr\s+merge(?:\s|$)"), "gh pr merge"),
    (re.compile(GH + r"pr\s+review\b[^;&|]*\s(?:--approve|-a)(?:\s|$)"), "gh pr review --approve"),
    (re.compile(GH + r"api\b[^;&|]*?/pulls/\d+/merge\b"), "REST pull merge"),
    (re.compile(GH + r"api\b[^;&|]*?/merges\b"), "REST branch merge"),
    (re.compile(GH + r"api\b[^;&|]*?/git/refs/heads/(?:main|master|dev)\b"), "REST ref update"),
    (re.compile(GH + r"api\b[^;&|]*?/contents/[^;&|]*?(?:branch=|ref=)(?:main|master|dev)\b"),
     "REST commit to a protected branch"),
    # The shared merge engine is a merge whatever it is called: only its staged text is allowed.
    (re.compile(r"managed[_-]merge(?:\.py)?\s+merge(?:\s|$)"), "managed merge"),
]
# Quoted text is blanked so `echo 'gh pr merge'` passes, except when it feeds a shell.
SHELL_WRAPPER = re.compile(
    r"\b(?:ba|z|da|k)?sh\s+-\w*c\b|\beval\b|\bxargs\b|\|\s*(?:ba|z)?sh\b|side-pane\.sh\s+run\b")
GH_GRAPHQL = re.compile(GH + r"api\s+graphql\b")
GRAPHQL_MUTATION = re.compile(
    r"\b(?:mergePullRequest|enablePullRequestAutoMerge)\b|addPullRequestReview[^;&|]*APPROVE")
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")
# One argument with nothing the shell would act on: a route, a subcommand, a flag, a number.
PLAIN_WORD = re.compile(r"[\w./:=@%+,~{}?-]+")
# A redirect outside quotes, with its target: `> log`, `2>&1`, `&>log`, `>> log`, `< in`, `<<'EOF'`.
# Quoted strings and escapes come first so a `>` inside them is skipped whole. A leading number is a
# file descriptor only when it starts a word and touches the operator.
REDIRECT = re.compile(
    r"'[^']*'|\"(?:\\.|[^\"\\])*\"|\\."
    r"|(?:(?<![^\s])\d+)?(?:&>>?|[<>]{1,3}[|&-]?)\s*(?:'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.|[^\s'\"<>|&;()])*")
# Double quotes still run $(...) and backticks, so those strings are never blanked.
SUBSTITUTION = re.compile(r"\$\(|`")
# Single quotes only, so nothing expands on the agent's side; side-pane.sh refuses newlines too.
# One or more quoted args: each is one command, and the script joins them with && into one pane.
STAGE_ONLY = re.compile(r"^\s*[\w~./-]*side-pane\.sh\s+stage\s+(?:'[^'\n\r]*'\s*)+$")
STAGE_HINT = "~/dotfiles/skills/shared/scripts/side-pane.sh stage '<cmd>'"
# A heredoc opener; quoted strings and escapes are skipped whole so an opener inside them is
# not one. $'...' goes first because its \' does not end the string.
HEREDOC = re.compile(r"(?<!<)<<(-?)\s*(['\"]?)([\w.-]+)\2"
                     r"|\$'(?:\\.|[^'\\])*'|'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.")
# The only readers whose body is dropped: cat or tee with plain words, which copy it out.
DATA_HEAD = re.compile(r"\s*(?:[\w./~-]*/)?(?:cat|tee)(?:\s+[\w./~=>+,:@%-]+)*\s*")
# Outside quotes and bodies, each can route a body to a shell or hide an opener:
# | sh, <(...), { } | sh, `...`, a comment, a \ line continuation.
ROUTES = re.compile(r"[|(){}`#\\]")
MCP_BLOCKED = {"merge_pull_request", "enable_auto_merge"}
# GitHub MCP tools that commit straight to args["branch"], skipping review.
MCP_BRANCH_WRITERS = {"push_files", "create_or_update_file", "delete_file"}
MCP_KNOWN = MCP_BLOCKED | MCP_BRANCH_WRITERS | {"pull_request_review_write"}
# Every shell rule needs a git word or gh text. The shell drops quotes and escapes before it
# runs a word (g'i't is git), so they are dropped before looking. merge-gate-filter.sh and the
# OMP and OpenCode adapters skip the gate on this same test: a rule without either word must
# change them too.
GATED_WORD = re.compile(r"git|gh|managed[_-]merge")
SHELL_QUOTING = re.compile(r"\\\n|['\"\\]")


LINE_END = re.compile(r"<(?:CR|LF)>")
TYPED_KEY = re.compile(r"<[A-Za-z][A-Za-z0-9-]*>")
GIT_CONFIG_ENV = re.compile(r"GIT_CONFIG_(?:KEY_\d+|PARAMETERS)=")
PRE_COMMIT_SKIP = re.compile(r"SKIP=\S")  # pre-commit's per-hook opt-out; an empty SKIP= is a no-op
# git accepts any unambiguous prefix; --no-ver is ambiguous with --no-verbose, so git refuses it.
NO_VERIFY = re.compile(r"--no-veri(?:fy?)?")
# commit short options that take the rest of their cluster as a value, so `-uno` holds no -n.
COMMIT_VALUE_SHORTS = set("mFCctSu")
# Seconds for all git probes of one call together. Startup plus probes must end inside the 5 s hook
# timeout: a killed gate explains nothing, and without onFailure: block Claude Code runs the call.
PROBE_BUDGET = 3.0
STARTED = time.monotonic()
# History-moving commands that import other work into the current branch.
LOCAL_MERGERS = {"merge", "cherry-pick", "rebase", "am", "revert"}
# The ref guard refuses these two before git writes the tree, for any caller, so a repo that has it
# needs no guess from the command text. The other mergers change the tree before any hook runs.
GIT_REFUSES_FIRST = {"merge", "pull"}
SHARED_REF_GUARD = "~/.config/git/protect-refs"  # what git/template/hooks/reference-transaction runs
CONTINUATIONS = {"--abort", "--quit", "--continue", "--skip"}
SYNC_SAFE = {"--ff-only", "--rebase", "-r"}  # pull forms that cannot create a merge commit


def without_data_heredocs(command: str) -> str:
    """The command minus <<'EOF' / <<"EOF" bodies that cat or tee only copy out.

    Fails closed, keeping every body, when one could reach a shell: another reader, an
    unquoted delimiter ($(...) expands), a ROUTES character, or a quoted string spanning
    lines, which bash may pair differently.
    """
    if SHELL_WRAPPER.search(command):
        return command
    kept: list[str] = []
    skeleton: list[str] = []  # kept text minus quoted strings and escapes, checked for ROUTES
    pos = 0
    pending: list[tuple[str, str, bool]] = []  # (strip tabs, delimiter, drop body) on this line
    while True:
        m = HEREDOC.search(command, pos)
        eol = command.find("\n", pos)
        if pending and eol != -1 and (m is None or m.start() > eol):
            kept.append(command[pos:eol + 1])
            skeleton.append(command[pos:eol + 1])
            pos = eol + 1
            for tabs, delim, drop in pending:  # bodies follow the line in opener order
                start = pos
                while pos < len(command):
                    end = command.find("\n", pos)
                    end = len(command) if end == -1 else end
                    line, pos = command[pos:end], end + 1
                    if (line.lstrip("\t") if tabs else line) == delim:
                        break
                if not drop:
                    kept.append(command[start:pos])
            pending = []
            continue
        if m is None:
            break
        if m.group(3):
            head = re.split(r"[;&|\n]", command[:m.start()])[-1]
            pending.append((m.group(1), m.group(3),
                            bool(m.group(2)) and bool(DATA_HEAD.fullmatch(head))))
            skeleton.append(command[pos:m.end()])
        elif "\n" in m.group(0):
            return command
        else:
            skeleton.append(command[pos:m.start()])
        kept.append(command[pos:m.end()])
        pos = m.end()
    kept.append(command[pos:])
    skeleton.append(command[pos:])
    return command if ROUTES.search("".join(skeleton)) else "".join(kept)


class ProbeFailed(Exception):
    """A git probe could not answer, so the call is blocked unchecked (fail closed)."""


def _git(repo: str, *args: str) -> str:
    """Stdout of a git probe, '' when git exits non-zero; ProbeFailed when it cannot answer."""
    import subprocess  # here, not at the top: ~14 ms of startup most calls never need

    try:
        proc = subprocess.run(["git", "-C", repo, *args], check=False, capture_output=True,
                              text=True, timeout=PROBE_BUDGET - (time.monotonic() - STARTED))
    except subprocess.TimeoutExpired as exc:
        raise ProbeFailed(f"git did not answer within {PROBE_BUDGET:g} s "
                          "(the machine may be busy)") from exc
    except OSError as exc:
        raise ProbeFailed(f"git could not run ({exc.strerror})") from exc
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _without_redirects(segment: str) -> str:
    """The command text minus redirects and their targets, which are no arguments of the command.

    `git push > log 2>&1` is a bare push; read as arguments, `>` was the remote and `log` the refspec.
    """
    return REDIRECT.sub(lambda m: m.group(0) if m.group(0)[0] in "'\"\\" else " ", segment)


def git_commands(command: str, cwd: str,
                 env: tuple[str, ...] = ()) -> Iterator[tuple[str, str, list[str], str | None]]:
    """Yield (repo, subcommand, args, switched_to) for each git call in a shell command line.

    Quoted text handed to a shell (`bash -c "git merge x"`) is parsed recursively. `env` holds
    KEY=value words the tool sets for the whole command, checked like a prefix on every git call.
    """
    switched = None  # branch a prior `git checkout|switch` in this command moved to
    if SHELL_WRAPPER.search(command):
        for quoted in QUOTED.findall(command):
            if "git" in quoted:
                yield from git_commands(quoted[1:-1], cwd, env)
    # Substitutions, subshells and backticks run their own commands, so their edges split too.
    for segment in re.split(r"&&|\|\||[;|\n`()]|[$<>]\(", command):
        segment = _without_redirects(segment)
        try:
            words = shlex.split(segment)
        except ValueError:
            words = segment.split()
        if words[:1] == ["cd"] and len(words) > 1:
            cwd = os.path.join(cwd, os.path.expanduser(words[1]))
            continue
        at = next((i for i, w in enumerate(words) if os.path.basename(w) == "git"), None)
        if at is None:
            continue
        rest, repo = words[at + 1:], cwd
        for assignment in (*env, *words[:at]):  # GIT_CONFIG_KEY_0=core.hooksPath git ..., SKIP=ruff git ...
            if GIT_CONFIG_ENV.match(assignment):
                yield repo, "-c", [assignment], switched
            elif PRE_COMMIT_SKIP.match(assignment):
                yield repo, "SKIP", [assignment], switched
        while rest and rest[0].startswith("-"):  # git -C dir push ...
            if rest[0] == "-C" and len(rest) > 1:
                repo = os.path.join(cwd, os.path.expanduser(rest[1]))
            if rest[0] == "-c" and len(rest) > 1:
                yield repo, "-c", [rest[1]], switched
            rest = rest[2:] if rest[0] in {"-C", "-c"} else rest[1:]
        if not rest:
            continue
        yield repo, rest[0], rest[1:], switched
        if rest[0] in {"checkout", "switch"}:
            names = [w for w in rest[1:] if not w.startswith("-")]
            switched = names[0] if names else switched


# git config options whose next word is their own value, not the key's.
CONFIG_VALUE_OPTIONS = {"-f", "--file", "--blob", "--type", "--default", "--value", "--url", "--comment"}
CONFIG_WRITES = {"--add", "--replace-all", "--unset", "--unset-all"}
CONFIG_READS = {"--get", "--get-all", "--get-regexp", "--list", "-l"}


def _sets_hooks_path(args: list[str]) -> bool:
    """A `git config` call that writes core.hooksPath. A read is not one: the bare key, `get`, --get,
    --show-origin, with or without a scope or file option."""
    flags, words, skip = set(), [], False
    for word in args:
        if skip:
            skip = False
        elif word.startswith("-"):
            flags.add(word.split("=")[0])
            skip = word in CONFIG_VALUE_OPTIONS
        else:
            words.append(word)
    key = next((i for i, w in enumerate(words) if w.lower() == "core.hookspath"), None)
    if key is None:
        return False
    if flags & CONFIG_WRITES or words[0] in {"set", "unset"}:
        return True
    if flags & CONFIG_READS or words[0] == "get":
        return False
    return len(words) > key + 1  # the old form: a value after the key writes it


def overrides_hooks(command: str, cwd: str, env: tuple[str, ...] = ()) -> bool:
    """Setting core.hooksPath (-c, env or git config) points git at a hook-less directory."""
    for _, sub, args, _ in git_commands(command, cwd, env):
        if sub == "-c" and "core.hookspath" in args[0].lower():
            return True
        if sub == "config" and _sets_hooks_path(args):
            return True
    return False


def skips_verify(command: str, cwd: str, env: tuple[str, ...] = ()) -> bool:
    """--no-verify on any git call, commit -n, or SKIP=<ids>: each runs git without its hooks."""
    for _, sub, args, _ in git_commands(command, cwd, env):
        if sub == "SKIP":
            return True
        for word in args:
            if word == "--":  # pathspecs follow
                break
            if NO_VERIFY.fullmatch(word):
                return True
            if sub == "commit" and word.startswith("-") and not word.startswith("--"):
                cluster = next((word[:i] for i, c in enumerate(word) if c in COMMIT_VALUE_SHORTS),
                               word)
                if "n" in cluster:
                    return True
    return False


def _dest(spec: str) -> str:
    return spec.lstrip("+").split(":")[-1].removeprefix("refs/heads/")


def _current(repo: str, switched: str | None) -> str:
    """Current branch; '' when git cannot tell (no repo, unborn HEAD)."""
    return switched or _git(repo, "rev-parse", "--abbrev-ref", "HEAD")


def pushes_to_protected(command: str, cwd: str) -> bool:
    for repo, sub, args, switched in git_commands(command, cwd):
        if sub != "push":
            continue
        flags = {w for w in args if w.startswith("-")}
        if flags & {"--all", "--mirror"}:
            return True
        dests = [_dest(w) for w in args if not w.startswith("-")][1:]  # drop the remote
        if not dests or "HEAD" in dests:  # bare push sends the current branch
            dests.append(_current(repo, switched) or "main")
        if any(dest in PROTECTED or "*" in dest for dest in dests):
            return True
    return False


def _moves_ref(sub: str, args: list[str]) -> bool:
    """Commands that point a protected ref at other work, whatever branch is checked out."""
    flags = {w for w in args if w.startswith("-")}
    names = [w.removeprefix("refs/heads/") for w in args if not w.startswith("-")]
    short = {c for w in flags if not w.startswith("--") for c in w[1:]}
    if sub in {"fetch", "pull"}:
        return any(":" in w and _dest(w) in PROTECTED for w in names)  # fetch origin feat:main
    if sub == "branch" and names:
        moving = flags & {"--move", "--copy"} or short & {"m", "M", "c", "C"}
        forcing = flags & {"--force"} or short & {"f", "M", "C"}
        target = names[-1] if moving else names[0]  # `branch -f <name> [<start>]`
        return bool(moving or forcing) and target in PROTECTED
    if sub in {"checkout", "switch"}:
        recreating = short & {"B", "C"} or "--force-create" in flags
        return bool(recreating) and any(n in PROTECTED for n in names)
    return sub == "update-ref" and any(n in PROTECTED for n in names)


def _imports_history(sub: str, args: list[str]) -> bool:
    """Commands that pull other commits into the current branch (a merge, in effect)."""
    flags = {w for w in args if w.startswith("-")}
    if sub in LOCAL_MERGERS:
        return not CONTINUATIONS & flags
    return sub == "pull" and not SYNC_SAFE & flags


HOME_BRANCHES = {"main", "master"}
PLANNING_DIR = re.compile(r"(?:^|/)\.(?:agent-local|plan|tickets|handoff)(?:/|$)")
BRANCH_CREATING = {"b", "B", "c", "C", "d"}  # short flags: new branch or detach, both leave


def _is_primary(repo: str) -> bool:
    """True for the primary checkout, False for a linked worktree or non-repo."""
    out = _git(repo, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    lines = out.splitlines()
    return len(lines) == 2 and lines[0] == lines[1]


def _names_a_ref(repo: str, name: str) -> bool:
    """A branch (local or remote-tracking DWIM) or commit, as opposed to a path to check out."""
    if _git(repo, "rev-parse", "--verify", "-q", f"{name}^{{commit}}"):
        return True
    return bool(_git(repo, "for-each-ref", "--count=1", f"refs/remotes/*/{name}"))


def leaves_primary_main(command: str, cwd: str) -> bool:
    """git switch/checkout that moves the primary checkout off main (worktrees are the way)."""
    for repo, sub, args, switched in git_commands(command, cwd):
        if sub not in {"switch", "checkout"} or "--" in args:  # `--` means file restore
            continue
        flags = {w for w in args if w.startswith("-")}
        short = {c for w in flags if not w.startswith("--") for c in w[1:]}
        names = [w for w in args if not w.startswith("-")]
        creating = bool(short & BRANCH_CREATING or flags & {"--detach", "--orphan",
                                                            "--force-create"})
        if not creating and not (names and names[0] not in HOME_BRANCHES):
            continue
        if not _is_primary(repo) or _current(repo, switched) not in HOME_BRANCHES:
            continue
        if creating or _names_a_ref(repo, names[0]):
            return True
    return False


def force_adds_planning(command: str, cwd: str) -> bool:
    """`git add -f` of ignored planning dirs; the global ignore is the only other barrier."""
    for _, sub, args, _ in git_commands(command, cwd):
        if sub != "add":
            continue
        flags = {w for w in args if w.startswith("-")}
        forced = "--force" in flags or any(
            "f" in w[1:] for w in flags if not w.startswith("--"))
        if forced and any(PLANNING_DIR.search(w) for w in args if not w.startswith("-")):
            return True
    return False


def _ref_guarded(repo: str) -> bool:
    """True when git runs bin/guard/protect-refs.sh on this repo's ref updates.

    The hook path follows core.hooksPath and linked worktrees. The hook is a stub that runs the guard
    linked under ~/.config/git, so both must be runnable. A probe that cannot answer counts as no
    guard, so the text rule stays on.
    """
    if not os.access(os.path.expanduser(SHARED_REF_GUARD), os.X_OK):
        return False
    try:
        hook = _git(repo, "rev-parse", "--path-format=absolute", "--git-path", "hooks/reference-transaction")
    except ProbeFailed:
        return False
    if not hook or not os.access(hook, os.X_OK):
        return False
    try:
        with open(hook, errors="replace") as stub:
            return "protect-refs" in stub.read()
    except OSError:
        return False


def moves_protected(command: str, cwd: str) -> bool:
    """Any local way to land unreviewed work on a protected branch (push is checked apart)."""
    for repo, sub, args, switched in git_commands(command, cwd):
        if _moves_ref(sub, args):
            return True
        if _imports_history(sub, args) and _current(repo, switched) in PROTECTED:
            if sub in GIT_REFUSES_FIRST and _ref_guarded(repo):
                continue
            return True
    return False


def _typed_input(args: dict) -> str | None:
    """Text Devin's write_to_process types into a shell; None when its keys cannot be read.

    <CR>/<LF> end a line. Any other key token (<ESC>, <UP>, <C-c>) is fine alone, but beside
    text it can rewrite the line, so the line that finally runs is unknowable.
    """
    text, keys = str(args.get("text_input") or ""), str(args.get("bytes_input") or "")
    typed = LINE_END.sub("\n", keys)
    if TYPED_KEY.search(typed) and (text or TYPED_KEY.sub("", typed).strip()):
        return None
    return f"{text}\n{TYPED_KEY.sub('', typed)}"


def _mcp_tool(name: str) -> str:
    """The server tool a qualified name ends in: mcp__s__t (Claude), mcp__s_t (OMP), s_t."""
    return next((t for t in MCP_KNOWN if name == t or name.endswith("_" + t)), name)


def _blank(quoted: re.Match[str]) -> str:
    """'' for quoted text, except what still runs: a quoted gh word or a double-quoted $(...).

    A quoted single word loses only its quotes, as it does in the shell: `gh api 'repos/o/r/pulls/5/merge'`
    and `gh 'pr' merge` are the same calls unquoted. Prose has spaces and is still blanked.
    """
    text = quoted.group(0)
    if QUOTED_GH.fullmatch(text) or (text[0] == '"' and SUBSTITUTION.search(text)):
        return text
    return text[1:-1] if PLAIN_WORD.fullmatch(text[1:-1]) else "''"


def reason(payload: dict) -> str | None:
    tool = str(payload.get("tool_name", ""))
    args = payload.get("tool_input") or {}
    if tool.startswith("mcp") and isinstance(args, dict):
        name = tool.split("__")[-1] if tool.startswith("mcp__") else str(args.get("tool_name", ""))
        name = _mcp_tool(name)
        if name in MCP_BLOCKED:
            return f"MCP {name}"
        inner = args if tool.startswith("mcp__") else args.get("arguments") or {}
        if name in MCP_BRANCH_WRITERS and str(inner.get("branch", "")) in PROTECTED:
            return f"MCP {name} to a protected branch"
        if name == "pull_request_review_write" and str(inner.get("event", "")).upper() == "APPROVE":
            return "MCP review APPROVE"
        return None
    if tool == "write_to_process" and isinstance(args, dict):
        command = _typed_input(args)
        if command is None:
            return "keystrokes typed into a process that cannot be read"
    else:
        command = args.get("command") or args.get("cmd") if isinstance(args, dict) else None
    if not isinstance(command, str) or (tool != "write_to_process" and STAGE_ONLY.match(command)):
        return None
    if not GATED_WORD.search(SHELL_QUOTING.sub("", command)):
        return None
    # The GraphQL check reads the original: `gh api graphql -F query=@- <<'EOF'` sends its body.
    full, command = command, without_data_heredocs(command)
    bare = command if SHELL_WRAPPER.search(command) else QUOTED.sub(_blank, command)
    for pattern, label in PATTERNS:
        if pattern.search(bare):
            return label
    if GH_GRAPHQL.search(bare) and GRAPHQL_MUTATION.search(full):
        return "GraphQL merge/approve"
    # The tool's own directory wins over the session's: Codex sends `workdir`, OMP's bash `cwd`,
    # possibly relative. Reading only the session's let a feature-branch rebase in a worktree
    # look like one on the primary checkout's main.
    session = str(payload.get("cwd") or os.environ.get("DEVIN_PROJECT_DIR")
                  or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    tool_dir = args.get("workdir") or args.get("cwd")
    cwd = os.path.join(session, os.path.expanduser(str(tool_dir))) if tool_dir else session
    # Devin's exec sets env beside the command, where SKIP= or GIT_CONFIG_* never shows in its text.
    tool_env = args.get("env")
    env = tuple(f"{k}={v}" for k, v in tool_env.items()) if isinstance(tool_env, dict) else ()
    if pushes_to_protected(command, cwd):
        return "git push to a protected branch"
    if overrides_hooks(command, cwd, env):
        return "overriding core.hooksPath"
    if skips_verify(command, cwd, env):
        return ("skipping git hooks (--no-verify, commit -n or SKIP=); fix what the hook "
                "reports instead")
    if leaves_primary_main(command, cwd):
        return "moving the primary checkout off main (use `treehouse get` or .worktrees/<slug>)"
    if force_adds_planning(command, cwd):
        return "force-adding local planning files (.agent-local/ and friends are never committed)"
    if moves_protected(command, cwd):
        return f"local git history change on a protected branch (hook cwd: {cwd})"
    return None


OWN_ADVICE = ("moving the primary", "force-adding", "skipping git hooks")


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    try:
        found = reason(payload) if isinstance(payload, dict) else None
    except ProbeFailed as exc:
        print(f"BLOCKED [merge-gate]: {exc}, so this call was not checked. Nothing ran; retry the "
              "same command. If it keeps failing, ask the user.", file=sys.stderr)
        return 2
    except Exception as exc:
        # Devin runs a call whose hook exits with anything but 2, so a gate bug must block here.
        print(f"BLOCKED [merge-gate]: the gate failed ({type(exc).__name__}: {exc}), so this call was "
              "not checked. Nothing ran; tell the user.", file=sys.stderr)
        return 2
    if not found:
        return 0
    if found.startswith(OWN_ADVICE):
        print(f"BLOCKED [merge-gate]: {found}. Ask the user if this is really wanted.",
              file=sys.stderr)
        return 2
    print(f"BLOCKED [merge-gate]: {found}. Agents never merge, approve, or change "
          f"{'/'.join(sorted(PROTECTED))}. Stage it for the user instead: run `{STAGE_HINT}` "
          "as the whole command (single quotes, nothing chained, no shell wrapper), and show "
          "the command in a code block. Make no other attempt to run it. "
          "After the user reports success, verify the PR is merged into the repository's current "
          "default branch before cleanup. If it landed in an intermediate branch, leave its "
          "worktrees and branches alone. After a final merge, inspect local worktrees and branches "
          "linked to that PR's pipeline, including intermediate PRs. Establish that each "
          "candidate's changes reached the default branch and its local branch still points at "
          "the associated merged PR head. Remove only clean, unlocked worktrees that are not "
          "current or active working directories, then delete only their local branches. If "
          "activity or pipeline membership is unclear, leave the candidate untouched and report "
          "why. Never delete remote branches.",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
