#!/usr/bin/env python3
# AutoLaunch daemon: agent attention, clone/fan-out, scrollback, shortcut help, focus dimming.
# Started by the AutoLaunch shim that iterm2/install.sh writes. RPCs are bound from the
# Dynamic Profile Keyboard Map (Action 60); every other bootstrap key is native iTerm2.

import asyncio
import base64
import ctypes
import ctypes.util
import fcntl
import glob
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "lib"))
sys.path.append(os.path.join(HERE, "..", "herdr"))
import iterm_profile as P  # noqa: E402
from agent import (  # noqa: E402
    KIND_BG,
    NOTIFY,
    NOTIFY_MAX_AGE_SECONDS,
    SOCK_NAME,
    TREEHOUSE,
    attention_osc,
    clone_script,
    decode_event,
    export_dir,
    fan_grid,
    hex_rgb,
    parse_procargs2,
    parse_status,
    pick_next_agent,
    relaunch_argv,
    split_command,
    status_osc,
    tab_summary,
    tint_osc,
)
from program_clone_lease import (  # noqa: E402
    new_holder,
    repository_root,
    rewrite,
    sweep_later,
    validate_session_launch,
)

try:
    import iterm2
except ImportError:  # pure-helper tests run without the API
    iterm2 = None  # type: ignore[assignment]

SUPPORT = os.path.join(os.environ.get("HOME", ""), "Library", "Application Support", "iTerm2")
LOCK_PATH = os.path.join(SUPPORT, "bootstrap-daemon.lock")
PROFILE_PATH = os.path.join(SUPPORT, "DynamicProfiles", "bootstrap.json")
# install.sh stages here too: iTerm2 loads every file in DynamicProfiles, half-written ones included.
STAGING = os.path.join(os.environ.get("HOME", ""), "Library", "Application Support", "bootstrap", ".staging")
CLONE_PREFIX = "bootstrap-clone-"


def log(message):
    # AutoLaunch stderr lands in iTerm2's Script Console (Scripts > Manage > Console).
    print(f"bootstrap: {message}", file=sys.stderr, flush=True)


def socket_path():
    return os.environ.get("ITERM2_NOTIFY_SOCK") or os.path.join(SUPPORT, SOCK_NAME)


def acquire_lock(path=LOCK_PATH):
    # A second daemon (AutoLaunch plus a manual start) would steal the socket and double-apply.
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handle = open(path, "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def procargs(pid):
    # Exact argv of a process via sysctl; iTerm2's commandLine variable is space-joined.
    try:
        libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        mib = (ctypes.c_int * 3)(1, 49, int(pid))  # CTL_KERN, KERN_PROCARGS2
        size = ctypes.c_size_t(0)
        if libc.sysctl(mib, 3, None, ctypes.byref(size), None, 0) != 0:
            return None
        buf = ctypes.create_string_buffer(size.value)
        if libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0) != 0:
            return None
        return parse_procargs2(buf.raw[: size.value])
    except (OSError, ValueError, TypeError, AttributeError):
        return None


async def run(*argv, cwd=None, timeout=8.0):
    # Never block the event loop: every RPC and the focus monitor share it.
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
    except OSError as err:
        return None, "", str(err)
    try:
        out, errout = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return None, "", f"timed out after {timeout:g}s"
    return proc.returncode, out.decode(errors="replace"), errout.decode(errors="replace")


async def git(cwd, *args):
    code, out, _ = await run("git", "-C", cwd, *args)
    return out.rstrip() if code == 0 else None


def _color(hex_value):
    return iterm2.Color(*hex_rgb(hex_value))


class Daemon:
    def __init__(self, connection, app):
        self.connection = connection
        self.app = app
        # Event, focus and jump handlers interleave at every await; one lock keeps
        # agent_status/agent_seen and the visuals derived from them consistent.
        self.lock = asyncio.Lock()
        self.busy_tabs = set()
        self.tasks = set()
        self.announced = {}
        self.tab_kind = {}
        self.dimming = P.PANE_DIMMING  # apply_preferences sets this at startup
        self.mode = P.appearance()
        self.lease_timeout = 20.0
        self.script_dir = tempfile.gettempdir()
        self.profile_path = PROFILE_PATH
        self.staging = STAGING

    # -- plumbing ---------------------------------------------------------------------------

    def spawn(self, coro, label):
        # RPCs return at once so iTerm2's 5 s RPC timeout never fires; failures get logged.
        task = asyncio.create_task(self._guard(coro, label))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def _guard(self, coro, label):
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception:
            log(f"{label} failed:\n{traceback.format_exc()}")

    def session_for(self, session_id):
        if session_id:
            return self.app.get_session_by_id(session_id)
        window = self.app.current_window
        if window is None or window.current_tab is None:
            return None
        return window.current_tab.current_session

    def focused(self):
        # The one pane the user is looking at, or None while iTerm2 is in the background.
        if self.app.app_active is False:
            return None
        return self.session_for(None)

    async def register(self):
        d = self

        @iterm2.RPC
        async def bootstrap_clone_right(session_id=iterm2.Reference("id?")):
            d.spawn(d.clone(session_id, True), "clone_right")

        @iterm2.RPC
        async def bootstrap_clone_down(session_id=iterm2.Reference("id?")):
            d.spawn(d.clone(session_id, False), "clone_down")

        @iterm2.RPC
        async def bootstrap_fan_out(session_id=iterm2.Reference("id?")):
            d.spawn(d.fan_out(session_id), "fan_out")

        @iterm2.RPC
        async def bootstrap_jump_agent(session_id=iterm2.Reference("id?")):
            d.spawn(d.jump(session_id), "jump_agent")

        @iterm2.RPC
        async def bootstrap_save_scrollback(session_id=iterm2.Reference("id?")):
            d.spawn(d.save_scrollback(session_id), "save_scrollback")

        @iterm2.RPC
        async def bootstrap_shortcut_help(session_id=iterm2.Reference("id?")):
            d.spawn(d.shortcut_help(session_id), "shortcut_help")

        @iterm2.RPC
        async def bootstrap_toggle_appearance(session_id=iterm2.Reference("id?")):
            d.spawn(d.toggle_appearance(), "toggle_appearance")

        for rpc in (
            bootstrap_clone_right,
            bootstrap_clone_down,
            bootstrap_fan_out,
            bootstrap_jump_agent,
            bootstrap_save_scrollback,
            bootstrap_shortcut_help,
            bootstrap_toggle_appearance,
        ):
            await rpc.async_register(self.connection)

    async def apply_preferences(self):
        for key, value in P.preferences(self.mode):
            try:
                await iterm2.async_set_preference(self.connection, key, value)
            except Exception as err:
                log(f"preference {key} not set: {err}")

    async def make_default_profile(self, attempts=30, delay=1.0):
        # AutoLaunch can start before Dynamic Profiles finish loading, so wait for the GUID.
        for _ in range(attempts):
            found = await iterm2.PartialProfile.async_query(self.connection, guids=[P.GUID])
            if found:
                await found[0].async_make_default()
                return True
            await asyncio.sleep(delay)
        log("bootstrap profile never loaded; default profile unchanged")
        return False

    # -- agent status -----------------------------------------------------------------------

    async def _paint(self, session, kind):
        # kind is "waiting", "error", "done" or None (clear) for this session's own tint and status pill.
        if kind:
            await session.async_inject((tint_osc(kind, self.mode) + status_osc(kind)).encode())
        else:
            await session.async_inject((tint_osc("clear") + status_osc("clear") + attention_osc("clear")).encode())

    async def _refresh_tab(self, tab):
        # iTerm2 shows the active pane's tab color, so every pane carries the tab-wide summary.
        if tab is None:
            return
        sessions = list(tab.sessions)
        rows = []
        for s in sessions:
            rows.append((await s.async_get_variable("user.agent_status"), await s.async_get_variable("user.agent_seen")))
        kind = tab_summary(rows)
        for s in sessions:
            if self.tab_kind.get(s.session_id, "unset") == kind:
                continue
            change = iterm2.LocalWriteOnlyProfile()
            if kind:
                change.set_tab_color(_color(KIND_BG[kind]))
                change.set_use_tab_color(True)
            else:
                change.set_use_tab_color(False)
            await s.async_set_profile_properties(change)
            self.tab_kind[s.session_id] = kind

    async def _mark_seen(self, session):
        status = await session.async_get_variable("user.agent_status")
        if not parse_status(status):
            return False
        if await session.async_get_variable("user.agent_seen") == status:
            return False
        await session.async_set_variable("user.agent_seen", status)
        await self._paint(session, None)
        return True

    def _visible(self, session):
        window = session.window
        front = self.app.current_window
        return self.app.app_active is not False and window is not None and front is not None and front.window_id == window.window_id

    async def _maybe_notify(self, session, kind, ts):
        if kind not in NOTIFY:
            return
        key = f"{kind}:{ts}"
        if self.announced.get(session.session_id) == key:
            return
        self.announced[session.session_id] = key
        if time.time() - ts > NOTIFY_MAX_AGE_SECONDS or self._visible(session):
            return
        await session.async_inject((attention_osc(kind) + f"\033]9;{NOTIFY[kind]}\a").encode())

    async def apply_event(self, event):
        async with self.lock:
            session = self.app.get_session_by_id(event["session"])
            if session is None:
                return
            kind = event["verb"]
            if kind == "clear":
                await session.async_set_variable("user.agent_status", "")
                await self._paint(session, None)
            else:
                status = f"{kind}:{event['ts']}"
                await session.async_set_variable("user.agent_status", status)
                focused = self.focused()
                if focused is not None and focused.session_id == session.session_id:
                    await session.async_set_variable("user.agent_seen", status)
                    await self._paint(session, None)  # undo notify.sh's no-daemon fallback tint
                else:
                    await self._paint(session, kind)
                    await self._maybe_notify(session, kind, event["ts"])
            await self._refresh_tab(session.tab)

    async def on_focus(self):
        async with self.lock:
            await self.app.async_refresh_focus()
            await self._set_dimming(P.APP_INACTIVE_DIMMING if self.app.app_active is False else P.PANE_DIMMING)
            focused = self.focused()
            if focused is not None and await self._mark_seen(focused):
                await self._refresh_tab(focused.tab)
            self._prune()

    async def safe_focus(self):
        try:
            await self.sync_appearance()
            await self.on_focus()
        except Exception:
            log(f"focus update failed:\n{traceback.format_exc()}")

    async def _set_dimming(self, amount):
        # iTerm2 has one dimming amount for panes and windows, so the app-level focus picks it.
        if self.dimming == amount:
            return
        await iterm2.async_set_preference(self.connection, "SplitPaneDimmingAmount", amount)
        self.dimming = amount

    def _prune(self):
        live = {s.session_id for w in self.app.windows for t in w.tabs for s in t.sessions}
        for cache in (self.announced, self.tab_kind):
            for sid in [k for k in cache if k not in live]:
                del cache[sid]

    async def reconcile(self):
        # Rebuild visuals from session variables, which outlive this daemon and missed datagrams.
        async with self.lock:
            for window in list(self.app.windows):
                for tab in list(window.tabs):
                    for s in list(tab.sessions):
                        await self._drop_old_transparency(s)
                        status = await s.async_get_variable("user.agent_status")
                        seen = await s.async_get_variable("user.agent_seen")
                        parsed = parse_status(status)
                        if parsed and seen != status:
                            await self._paint(s, parsed[0])
                    await self._refresh_tab(tab)

    async def _drop_old_transparency(self, session):
        # The 2026-10-19 daemon set 5%/8% per pane, which outlives the now-opaque profile.
        # Remove this migration once every pane from before that change is gone.
        current = await session.async_get_profile()
        if current.guid != P.GUID or not current.transparency:
            return
        change = iterm2.LocalWriteOnlyProfile()
        change.set_transparency(0)
        await session.async_set_profile_properties(change)

    async def _rows(self):
        rows = []
        for window in self.app.windows:
            for tab in window.tabs:
                for s in tab.sessions:
                    status = await s.async_get_variable("user.agent_status")
                    seen = await s.async_get_variable("user.agent_seen")
                    rows.append({"id": s.session_id, "status": status, "seen": {s.session_id: seen} if seen else {}})
        return rows

    async def jump(self, session_id):
        async with self.lock:
            current = self.session_for(session_id)
            target_id = pick_next_agent(await self._rows(), current.session_id if current else None)
            target = self.app.get_session_by_id(target_id) if target_id else None
            if target is None:
                return
            await target.async_activate(select_tab=True, order_window_front=True)
            # Seen now, not on the focus event, so a quick second press moves on.
            if await self._mark_seen(target):
                await self._refresh_tab(target.tab)

    async def listen(self):
        path = socket_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        sock.bind(path)
        sock.setblocking(False)
        loop = asyncio.get_running_loop()
        try:
            while True:
                data = await loop.sock_recv(sock, 4096)
                try:
                    event = decode_event(json.loads(data.decode()))
                except (ValueError, UnicodeDecodeError):
                    log(f"ignored malformed datagram: {data[:80]!r}")
                    continue
                if event is None:
                    log(f"ignored unknown event: {data[:80]!r}")
                    continue
                try:
                    await self.apply_event(event)
                except Exception:
                    log(f"event {event} failed:\n{traceback.format_exc()}")
        finally:
            sock.close()

    # -- appearance -------------------------------------------------------------------------

    def write_profile(self):
        # iTerm2 re-reads the Dynamic Profile on change and recolors every pane using it.
        # install.sh creates the file; without it there is nothing of ours to recolor.
        text = P.dynamic_profiles_json(self.mode)
        try:
            with open(self.profile_path, encoding="utf-8") as f:
                if f.read() == text:
                    return
        except FileNotFoundError:
            return
        os.makedirs(self.staging, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.staging)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, self.profile_path)

    async def set_appearance(self, mode):
        self.mode = mode
        self.write_profile()
        await iterm2.async_set_preference(self.connection, "TabStyleWithAutomaticOption", P.TAB_STYLE[mode])
        await self.reconcile()  # flagged panes take this mode's tint

    async def sync_appearance(self):
        # WezTerm's Cmd+Shift+T writes the same file; catch up when iTerm2 gains focus.
        mode = P.appearance()
        if mode != self.mode:
            await self.set_appearance(mode)

    async def toggle_appearance(self):
        mode = "dark" if P.appearance() == "light" else "light"
        path = P.appearance_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(mode + "\n")
        await self.set_appearance(mode)

    # -- panes ------------------------------------------------------------------------------

    async def _lease(self, cwd):
        if not cwd:
            return None, "Cannot determine the pane directory, opened a shell"
        try:
            if await asyncio.to_thread(repository_root, dict(os.environ), cwd) is None:
                return cwd, None
        except (OSError, ValueError, subprocess.SubprocessError):
            return None, "Cannot verify the Git repository, opened a shell"
        branch = await git(cwd, "branch", "--show-current") or ""
        argv = [TREEHOUSE, "get", "--lease", "--no-fetch", "--lease-holder", new_holder()]
        if branch:
            argv += ["--base", branch]
        code, out, err = await run(*argv, cwd=cwd, timeout=self.lease_timeout)
        path = out.strip()
        if code != 0 or not path:
            return None, "No worktree, opened a shell: " + (err.strip() or out.strip() or f"exit {code}")
        return path, None

    async def _sweep(self, cwd: str) -> None:
        # Idle clone leases go back to the pool after this action, never during its own leases.
        await asyncio.to_thread(sweep_later, dict(os.environ), cwd)

    async def _program(self, session):
        # (argv to relaunch or None for a bare shell, notice when the program could not be read)
        pid = await session.async_get_variable("jobPid")
        argv = procargs(pid) if pid else None
        if argv is None:
            return None, "Could not read the running program, opened a shell"
        return relaunch_argv(argv), None

    async def _split(self, session, vertical, cwd, argv, notice):
        # Directory and program go in as profile customizations, never as typed text, so
        # nothing races the new shell's startup and no keystrokes reach any pane.
        change = iterm2.LocalWriteOnlyProfile()
        change.set_initial_directory_mode(iterm2.InitialWorkingDirectory.INITIAL_WORKING_DIRECTORY_CUSTOM)
        change.set_custom_directory(cwd)
        script = None
        if argv or notice:
            fd, script = tempfile.mkstemp(prefix=CLONE_PREFIX, suffix=".zsh", dir=self.script_dir)
            with os.fdopen(fd, "w") as f:
                f.write(clone_script(script, argv, notice))
            change.set_use_custom_command("Yes")
            change.set_command(split_command(script))
        try:
            return await session.async_split_pane(vertical=vertical, profile=P.NAME, profile_customizations=change)
        except Exception:
            if script:
                os.unlink(script)
            raise

    def sweep_scripts(self, max_age=600):
        # A pane closed before its shell sourced the script leaves argv on disk; drop old ones.
        cutoff = time.time() - max_age
        for path in glob.glob(os.path.join(self.script_dir, CLONE_PREFIX + "*.zsh")):
            try:
                if os.path.getmtime(path) < cutoff:
                    os.unlink(path)
            except OSError:
                pass

    async def _exclusive(self, session, work):
        # One layout change per tab at a time; a held-down shortcut must not stack splits.
        tab_id = session.tab.tab_id if session.tab else session.session_id
        if tab_id in self.busy_tabs:
            log(f"layout change already running in tab {tab_id}; ignored")
            return
        self.busy_tabs.add(tab_id)
        try:
            await work()
        finally:
            self.busy_tabs.discard(tab_id)

    async def clone(self, session_id, vertical):
        session = self.session_for(session_id)
        if session is None:
            return

        async def work():
            cwd = await session.async_get_variable("path") or os.environ.get("HOME", "/")
            argv, notice = await self._program(session)
            await self._split(session, vertical, *await self._destination(cwd, argv, notice))
            if argv:
                await self._sweep(cwd)

        await self._exclusive(session, work)

    async def _destination(self, cwd, argv, notice):
        # (cwd, argv, notice) for one new pane: a program goes to its own leased worktree, and
        # when there is none it becomes a plain shell that says why. Never start a second agent
        # in the same checkout.
        if not argv:
            return cwd, None, notice
        try:
            validate_session_launch(argv)
            rewrite(argv, cwd)  # Reject malformed options before acquiring a lease.
        except ValueError as error:
            return cwd, None, f"{error}, opened a shell"
        path, reason = await self._lease(cwd)
        if path:
            return path, rewrite(argv, path), None
        return cwd, None, reason

    async def fan_out(self, session_id):
        session = self.session_for(session_id)
        if session is None:
            return
        width, height = session.grid_size.width, session.grid_size.height
        cols, rows = fan_grid(width, height)
        if cols * rows == 1:
            log(f"pane {width}x{height} is too small to fan out")
            return

        async def work():
            cwd = await session.async_get_variable("path") or os.environ.get("HOME", "/")
            argv, notice = await self._program(session)

            async def cell_split(origin, vertical):
                # Each cell leases its own worktree; one failed lease costs that cell, not the grid.
                destination, command, message = await self._destination(cwd, argv, notice)
                try:
                    return await self._split(origin, vertical, destination, command, message)
                except Exception:
                    if command:
                        log(f"Fan-out split failed; lease retained for review: {destination}")
                    raise

            columns = [session]
            grid = [session]
            try:
                for _ in range(cols - 1):
                    columns.append(await cell_split(columns[-1], True))
                    grid.append(columns[-1])
                for column in columns:
                    cell = column
                    for _ in range(rows - 1):
                        cell = await cell_split(cell, False)
                        grid.append(cell)
            finally:
                if argv:
                    await self._sweep(cwd)
            await self._even_out(session, grid, width // cols, height // rows)
            await session.async_activate()

        await self._exclusive(session, work)

    async def _even_out(self, origin, grid, width, height):
        # Splitting the last cell halves it each time; resize the grid's cells to equal shares.
        try:
            await self.app.async_refresh()
            tab = self.app.get_tab_by_id(origin.tab.tab_id)
            if tab is None:
                return
            for cell in grid:
                live = self.app.get_session_by_id(cell.session_id)
                if live is not None:
                    live.preferred_size = iterm2.Size(width, height)
            await tab.async_update_layout()
        except Exception:
            log(f"fan-out layout not evened:\n{traceback.format_exc()}")

    # -- misc -------------------------------------------------------------------------------

    async def save_scrollback(self, session_id):
        session = self.session_for(session_id)
        if session is None:
            return
        cwd = await session.async_get_variable("path")
        root = await git(cwd, "rev-parse", "--show-toplevel") if cwd else None
        dest = export_dir(cwd, os.environ.get("HOME", ""), root)
        os.makedirs(dest, exist_ok=True)
        info = await session.async_get_line_info()
        lines = await session.async_get_contents(info.overflow, info.scrollback_buffer_height + info.mutable_area_height)
        text = "".join(line.string + "\n" for line in lines)
        path = os.path.join(dest, time.strftime("scrollback-%Y%m%d-%H%M%S.txt"))
        with open(path, "w") as f:
            f.write(text.rstrip() + "\n")
        encoded_path = base64.b64encode(path.encode("utf-8")).decode("ascii")
        await session.async_inject(
            f"\033]52;c;{encoded_path}\a\033]9;Saved scrollback: {path}\a".encode()
        )

    async def shortcut_help(self, session_id):
        session = self.session_for(session_id)
        window_id = session.window.window_id if session is not None and session.window else None
        lines: list[str]
        lines, group = [], None
        for row_group, keys, desc in P.SHORTCUTS:
            if row_group != group:
                lines.append(("\n" if lines else "") + row_group)
                group = row_group
            lines.append(f"{keys}  {desc}")
        await iterm2.Alert("Shortcuts", "\n".join(lines), window_id).async_run(self.connection)

    async def watch_focus(self):
        async with iterm2.FocusMonitor(self.connection) as monitor:
            while True:
                await monitor.async_get_next_update()
                await self.safe_focus()


async def main(connection):
    lock = acquire_lock()
    if lock is None:
        log("another bootstrap daemon is running; exiting")
        return
    app = await iterm2.async_get_app(connection)
    d = Daemon(connection, app)
    d.sweep_scripts()
    await d.register()  # first, so shortcuts work while the rest starts
    await d.apply_preferences()
    await d.make_default_profile()
    d.write_profile()  # the mode may have changed while iTerm2 was closed
    await d.reconcile()
    await d.safe_focus()
    d.spawn(d.listen(), "listener")
    await d.watch_focus()


if __name__ == "__main__" and iterm2 is not None:
    iterm2.run_forever(main)  # type: ignore[attr-defined]  # None only when the API is absent
