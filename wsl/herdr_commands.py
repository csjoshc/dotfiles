from __future__ import annotations

import fcntl
import json
import os
import runpy
import string
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herdr"))
import herdr_worktree
import program_clone_lease as leases
from herdr_backend import Client, HerdrError, identity, runtime_directory, session_socket
from opencode_session_fanout import grid
from opencode_session_owner import explicit_session

ROOT = Path(__file__).resolve().parent


def foreground(client, pane):
    return runpy.run_path(str(ROOT / "pane-command.py"))["foreground"](pane, client.env)


def pane_environment(env, pane, origin=None):
    result = dict(env, HERDR_ACTIVE_PANE_ID=pane, HERDR_PANE_ID=pane)
    if origin:
        result["BOOTSTRAP_FANOUT_SOURCE_PANE"] = origin
    return result


def clone_at(client, target, origin, direction, percent, argv, cwd):
    env = pane_environment(client.env, target, origin)
    env.update(BOOTSTRAP_CLONE_DIRECTION=direction, BOOTSTRAP_CLONE_PERCENT=str(percent))
    if argv:
        receipt = leases.clone(argv, env, cwd=cwd)
        if "lease" in receipt:
            herdr_worktree.announce(client, receipt["pane"], receipt["lease"])
        return receipt
    pane = client.split(target, cwd, direction, percent / 100)
    return dict(pane=pane, origin=origin, target=target, server=client.identity,
                proof=leases.snapshot(pane, env), cwd=cwd)


def clone(client, direction, argv):
    origin = client.current()["pane_id"]
    cwd, detected = foreground(client, origin)
    argv = list(argv or detected)
    try:
        if argv and Path(argv[0]).name == "opencode" and explicit_session(argv, required=False):
            result = subprocess.run([sys.executable, str(ROOT / "opencode_session_clone.py"), *argv],
                                    env=dict(pane_environment(client.env, origin), BOOTSTRAP_CLONE_DIRECTION=direction),
                                    cwd=cwd, capture_output=True, text=True, check=True, timeout=30)
            return result.stdout.strip()
        return clone_at(client, origin, origin, direction,
                        int(client.env.get("BOOTSTRAP_CLONE_PERCENT", "50")), argv, cwd)["pane"]
    finally:
        if argv and cwd:
            leases.sweep_later(client.env, cwd)


def fanout(client, argv):
    origin = client.current()["pane_id"]
    cwd, detected = foreground(client, origin)
    argv = list(argv or detected)
    if argv and Path(argv[0]).name == "opencode" and explicit_session(argv, required=False):
        subprocess.run([sys.executable, str(ROOT / "opencode_session_fanout.py"), *argv], check=True,
                       cwd=cwd, env=pane_environment(client.env, origin), timeout=180)
        leases.sweep_later(client.env, cwd)
        return
    cols, rows = grid(*client.dimensions(origin))
    if cols * rows <= 1:
        print("fanout: pane is already at the minimum readable size")
        return
    before = leases.snapshot(origin, client.env)
    created = []

    def split(target, direction, percent):
        if leases.snapshot(origin, client.env) != before:
            raise ValueError("Herdr fan-out source changed")
        receipt = clone_at(client, target, origin, direction, percent, argv, cwd)
        created.append(receipt)
        return receipt["pane"]

    try:
        columns, rest = [origin], origin
        for remaining in range(cols, 1, -1):
            rest = split(rest, "right", (remaining - 1) * 100 // remaining)
            columns.append(rest)
        if rows == 2:
            for column in columns:
                split(column, "down", 50)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        for receipt in reversed(created):
            leases.rollback(receipt, client.env)
        raise
    finally:
        # Once the grid's own leases are done, so the sweep never contends with them for the pool.
        if argv and cwd:
            leases.sweep_later(client.env, cwd)
    print(f"fanout: created {len(created)} panes in a {cols}x{rows} grid")


def choose(choices, prompt, letters=False, env=None):
    if not choices:
        return None
    command = ["fzf", "--no-multi", "--prompt", prompt, "--layout=reverse"]
    alphabet = string.ascii_lowercase.replace("q", "")[:len(choices)]
    if letters:
        if len(choices) > len(alphabet):
            raise ValueError("pane chooser supports at most 25 panes per tab")
        command += ["--expect=" + ",".join(alphabet), "--bind=q:abort"]
    result = subprocess.run(command, input="\n".join(choices) + "\n", text=True, stdout=subprocess.PIPE, env=env)
    if result.returncode in {1, 130}:
        return None
    result.check_returncode()
    lines = result.stdout.splitlines()
    # Enter prints an empty key line, and "" is in every string: it must reach the highlighted row.
    if letters and len(lines) == 2 and lines[0] and lines[0] in alphabet:
        selected = list(choices)[alphabet.index(lines[0])]
    elif len(lines) == 1 or letters and len(lines) == 2 and not lines[0]:
        selected = lines[-1]
    else:
        raise ValueError("picker returned an ambiguous selection")
    if selected not in choices:
        raise ValueError("picker returned an unknown selection")
    return choices[selected]


def label(value):
    return "".join(char for char in value if char.isprintable())[:90]


def pick_pane(client, swap=False):
    origin = client.current()
    panes = [pane for pane in client.call("pane.list")["panes"] if pane["tab_id"] == origin["tab_id"]]
    alphabet = string.ascii_lowercase.replace("q", "")
    if len(panes) > len(alphabet):
        raise ValueError("pane chooser supports at most 25 panes per tab")
    choices = {f"{letter}: {label(pane.get('label') or pane.get('display_agent') or '')} ({pane['pane_id']})": pane
               for letter, pane in zip(alphabet, panes, strict=False)}
    target = choose(choices, "Swap panes> " if swap else "Jump to pane> ", letters=True, env=client.env)
    if target is None:
        return
    if identity(client.get(origin["pane_id"])) != identity(origin) or identity(client.get(target["pane_id"])) != identity(target):
        raise ValueError("Herdr pane changed while choosing")
    if swap and target["pane_id"] != origin["pane_id"]:
        client.call("pane.swap", source_pane_id=origin["pane_id"], target_pane_id=target["pane_id"])
    else:
        client.call("pane.focus", pane_id=target["pane_id"])


def project_directories(env) -> list[str]:
    """The directories zoxide knows that still exist, resolved; none when zoxide is missing or slow.

    One rule for every workspace picker that imports it (Herdr, Rex); wsl/workspace.py, the tmux
    script, still spells its own.
    """
    try:
        listed = subprocess.check_output(["zoxide", "query", "-l"], text=True, env=env,
                                         stderr=subprocess.DEVNULL, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return []
    return [str(Path(value).resolve()) for value in listed.splitlines()
            if value.isprintable() and Path(value).is_absolute() and Path(value).is_dir()]


def workspace(client):
    choices = {f"Workspace: {label(item['label'])} ({item['workspace_id']})": ("workspace", item["workspace_id"])
               for item in client.call("workspace.list")["workspaces"]}
    for path in project_directories(client.env):
        choices[f"Project: {path}"] = ("project", path)
    selected = choose(choices, "Workspace> ", env=client.env)
    if selected is None:
        return
    kind, target = selected
    if kind == "project":
        if not Path(target).is_dir():
            raise ValueError("project directory no longer exists")
        fd = os.open(runtime_directory(client.env) / "workspaces.lock",
                     os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            matches = [item for item in client.call("workspace.list")["workspaces"]
                       if item.get("tokens", {}).get("dotfiles_project") == target]
            if len(matches) > 1:
                raise ValueError("multiple Herdr workspaces own this project")
            if matches:
                target = matches[0]["workspace_id"]
            else:
                project = target
                target = client.call("workspace.create", cwd=project, label=Path(project).name,
                                     focus=False)["workspace"]["workspace_id"]
                client.call("workspace.report_metadata", workspace_id=target, source="dotfiles",
                            tokens={"dotfiles_project": project})
    client.call("workspace.focus", workspace_id=target)


def agent_quit_command(argv: list[str]) -> str | None:
    """What a known agent's composer takes to exit cleanly, or None for any other program."""
    program = Path(argv[1] if len(argv) > 1 and Path(argv[0]).stem in {"node", "bun"} else argv[0]).stem
    if program == "devin" and "acp" in argv[1:]:
        # `devin acp` reads JSON-RPC on stdin; text typed into it is protocol garbage.
        return None
    return {"claude": "/exit", "codex": "/quit", "devin": "/exit"}.get(program)


def close(client):
    pane = client.current()
    try:
        before = leases.snapshot(pane["pane_id"], client.env)
    except (OSError, ValueError):
        # A foreground leader can be mid-exec or mid-exit; retry once against a settled read.
        # macOS reports a zombie (dead, unreaped) leader as ProcessLookupError, not
        # FileNotFoundError, so the transient class is OSError, not just "missing".
        time.sleep(.1)
        before = leases.snapshot(pane["pane_id"], client.env)
    quit_command = agent_quit_command(before["argv"])
    try:
        if quit_command:
            client.call("pane.send_keys", pane_id=pane["pane_id"], keys=["Ctrl+c"])
            time.sleep(.3)
            try:
                now = leases.snapshot(pane["pane_id"], client.env)
            except (OSError, ValueError):
                # An agent Ctrl+C killed leaves an unreadable corpse for a moment; there is
                # no exit text to send, but the pane still closes on the recheck below.
                now = None
            if now and (now["pid"], now["start"]) == (before["pid"], before["start"]):
                client.call("pane.send_input", pane_id=pane["pane_id"], text=quit_command, keys=["Enter"])
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    if leases.process(before["pid"]).start != before["start"]:
                        break
                except OSError:
                    break
                time.sleep(.1)
            # Only the agent wait gives the pane time to change, so only then is its identity
            # rechecked; an immediate close has nothing to verify, and a churning foreground
            # (devin's tool calls) must not refuse it.
            current = client.get(pane["pane_id"])
            if current["terminal_id"] != pane["terminal_id"]:
                raise ValueError("Herdr terminal changed while closing")
            try:
                now = leases.snapshot(pane["pane_id"], client.env)
                allowed = {(before["pid"], before["start"]), (before["root_pid"], before["root_start"])}
                if now["root_start"] != before["root_start"] or (now["pid"], now["start"]) not in allowed:
                    raise ValueError("Herdr foreground changed while closing")
            except OSError:
                pass
        client.close(pane["pane_id"])
    except HerdrError as error:
        if error.code != "pane_not_found":
            raise


def tab_select(client, which):
    pane = client.current()
    tabs = client.call("tab.list", workspace_id=pane["workspace_id"])["tabs"]
    if tabs:
        index = len(tabs) - 1 if which == "last" else int(which) - 1
        if 0 <= index < len(tabs):
            client.call("tab.focus", tab_id=tabs[index]["tab_id"])


def to_tab(client):
    pane = client.current()
    client.call("pane.move", pane_id=pane["pane_id"],
                destination={"type": "new_tab", "workspace_id": pane["workspace_id"]}, focus=True)


def to_space(client):
    # Every window shows the same server, so a new space replaces tmux's move-to-new-window.
    client.call("pane.move", pane_id=client.current()["pane_id"], destination={"type": "new_workspace"},
                focus=True)


def scrollback(client):
    print(runpy.run_path(str(ROOT / "scrollback.py"))["save"]())


def quick_select(client, kind):
    mode = "open" if kind == "file" else kind
    runpy.run_path(str(ROOT / "quick-select.py"))["choose"](client.current()["pane_id"], mode)


def scroll(client, direction):
    pane = client.current()
    position = pane["scroll"]
    amount = position["viewport_rows"] * direction
    offset = min(position["max_offset_from_bottom"], max(0, position["offset_from_bottom"] + amount))
    client.call("pane.scroll", pane_id=pane["pane_id"], offset_from_bottom=offset)


def menu(client):
    bindings = json.loads((ROOT.parent / "herdr/bindings.json").read_text())
    choices = {}
    for binding in bindings:
        macro = binding.get("macro")
        if macro and macro[0] not in {"menu", "tab-select", "scroll"}:
            title = binding.get("label") or binding["behavior"].replace(".", " ").replace("_", " ")
            choices[title] = macro
    selected = choose(choices, "Herdr macro> ", env=client.env)
    if selected:
        run(selected, client.env, client)


def broadcast(client):
    import herdr_broadcast

    herdr_broadcast.broadcast(client)


def toggle_appearance(client):
    import appearance

    mode = appearance.toggle_system()
    # The refresh is the wezterm adapter's; attach.py hands every pane its path as an env var so
    # this shared code never names a wezterm/ path.
    attach = client.env.get("DOTFILES_HERDR_ATTACH")
    if attach:
        subprocess.run(["bash", attach, "--refresh"], env=client.env, check=True, timeout=15)
    print(mode)


def reviewr_cwd(client, pane):
    """The directory pane's reviewr UI reviews, or None; reviewr's own toggle finds its panes by argv too."""
    try:
        info = client.call("pane.process_info", pane_id=pane)["process_info"]
    except HerdrError as error:
        if error.code != "pane_not_found":
            raise
        return None
    for process in info.get("foreground_processes", []):
        argv = process.get("argv") or [""]
        if Path(process.get("argv0") or argv[0]).stem == "herdr-reviewr" and "--action" not in argv:
            return process.get("cwd") or ""
    return None


def worktree_of(path):
    try:
        return herdr_worktree.toplevel(path) if path else None
    except ValueError:
        return None


def pane_cwd(pane: dict) -> str:
    return pane.get("foreground_cwd") or pane["cwd"]


def worktree_root(client: Client, pane: dict) -> str | None:
    """The pane's first herdr-worktree claim (what $worktree names), else its live cwd's worktree."""
    claims = herdr_worktree.claimed(client, pane)
    return claims[0] if claims else worktree_of(pane_cwd(pane))


def search_bases(root: str | None, cwd: str) -> list[str]:
    """Where a relative path is tried: the cwd, then the worktree root for root-relative output such as
    `git diff --stat`. A claimed worktree the cwd sits outside of goes first, so the claim's version opens."""
    inside = root is not None and (cwd == root or cwd.startswith(root + os.sep))
    order = [cwd, root] if inside or root is None else [root, cwd]
    return list(dict.fromkeys(base for base in order if base))


def edit(client: Client, editor: str, target: str) -> str:
    """Open the clicked text in editor, split right of the current pane and started in its worktree."""
    pane = client.current()
    cwd, root = pane_cwd(pane), worktree_root(client, pane)
    resolve = runpy.run_path(str(ROOT / "open-file.py"))["resolve_target"]
    for base in search_bases(root, cwd):
        try:
            path, location = resolve(target, base)
            break
        except ValueError:
            continue
    else:
        client.call("notification.show", title="No such file", body=target)
        raise ValueError("no such file: " + target)
    return client.launch(root or cwd, [editor, str(path) + location], placement="split",
                         target_pane_id=pane["pane_id"], direction="right", focus=True)


def review(client):
    # reviewr's toggle reviews the focused pane's cwd, the primary checkout for an agent that only
    # claimed a worktree, so the claim picks the repo and the plugin's pane entrypoint opens it.
    pane = client.current()
    fd = os.open(runtime_directory(client.env) / "review.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        listed = client.call("pane.list", workspace_id=pane["workspace_id"])["panes"]
        open_panes = {item["pane_id"]: cwd for item in listed if (cwd := reviewr_cwd(client, item["pane_id"])) is not None}
        target = None
        if pane["pane_id"] not in open_panes:
            target = worktree_root(client, pane)
        for item in open_panes:
            try:
                client.close(item)
            except HerdrError as error:
                if error.code != "pane_not_found":
                    raise
        if open_panes and (target is None or target in map(worktree_of, open_panes.values())):
            return
        if target is None:
            raise ValueError("nothing to review: the focused pane is not in a git worktree")
        try:
            opened = client.call("plugin.pane.open", plugin_id="persiyanov.reviewr", entrypoint="pane", placement="split",
                                 target_pane_id=pane["pane_id"], direction="right", cwd=target, focus=True)
        except HerdrError as error:
            if error.code != "plugin_not_found":
                raise
            pin = runpy.run_path(str(ROOT.parent / "herdr/reviewr_plugin.py"))
            hint = f"install it with: {pin['INSTALL']} (BOM.md, WezTerm section)"
            client.call("notification.show", title="reviewr is not installed", body=hint)
            raise ValueError("reviewr is not installed; " + hint) from None
        # Held until the pane reads as reviewr, so a quick second press closes it instead of opening another.
        deadline = time.monotonic() + 5
        while reviewr_cwd(client, opened["plugin_pane"]["pane"]["pane_id"]) is None and time.monotonic() < deadline:
            time.sleep(.05)


COMMANDS = {
    ("to-tab",): to_tab, ("to-space",): to_space, ("scrollback",): scrollback, ("pick",): pick_pane,
    ("swap",): lambda client: pick_pane(client, swap=True), ("workspace",): workspace, ("close",): close,
    ("menu",): menu, ("broadcast",): broadcast, ("appearance",): toggle_appearance,
    ("review",): review,
    ("scroll", "up"): lambda client: scroll(client, 1), ("scroll", "down"): lambda client: scroll(client, -1),
}
WITH_ARGUMENT = {"tab-select": tab_select, "quick-select": quick_select}


def run(args, env, client=None):
    client = client or Client(env)
    name, rest = (args[0], args[1:]) if args else (None, [])
    command = COMMANDS.get(tuple(args))
    if command:
        command(client)
    elif name == "clone" and rest:
        print(clone(client, rest[0], rest[1:]))
    elif name == "fanout":
        fanout(client, rest)
    elif name == "edit" and len(rest) == 2:
        print(edit(client, rest[0], rest[1]))
    elif name in WITH_ARGUMENT and len(rest) == 1:
        WITH_ARGUMENT[name](client, rest[0])
    else:
        raise ValueError("unknown Herdr command")


def main():
    try:
        env = dict(os.environ)
        # The WezTerm GUI runs macros from outside any pane; the dotfiles session and its focused pane stand in.
        env.setdefault("HERDR_SOCKET_PATH", str(session_socket(env)))
        run(sys.argv[1:], env)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        detail = str(error) if isinstance(error, ValueError) else type(error).__name__
        print("Herdr: " + detail, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
