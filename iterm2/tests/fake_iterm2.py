# Test double for the iterm2 package: the subset the daemon calls, with the real signatures
# (checked against gnachman/iTerm2 api/library/python). Records what the daemon asked for.
import asyncio
import enum
from types import SimpleNamespace
from typing import Any

REGISTERED: list = []
PREFERENCES: list = []
ALERTS: list = []
DEFAULTS: list = []
PROFILES = {"present": True}


class Reference:
    def __init__(self, name):
        self.name = name


def RPC(func):  # noqa: N802 - mirrors iterm2.RPC
    async def async_register(connection, timeout=None):
        REGISTERED.append(func.__name__)

    func.async_register = async_register
    return func


class InitialWorkingDirectory(enum.Enum):
    INITIAL_WORKING_DIRECTORY_CUSTOM = "Yes"
    INITIAL_WORKING_DIRECTORY_HOME = "No"
    INITIAL_WORKING_DIRECTORY_RECYCLE = "Recycle"


class LocalWriteOnlyProfile:
    def __init__(self):
        self.values = {}

    def __getattr__(self, name):
        if name.startswith("set_"):
            return lambda value: self.values.__setitem__(name[4:], value)
        raise AttributeError(name)


class Size:
    def __init__(self, width, height):
        self.width, self.height = width, height

    def __eq__(self, other):
        return (self.width, self.height) == (other.width, other.height)

    def __hash__(self):
        return hash((self.width, self.height))

    def __repr__(self):
        return f"Size({self.width}, {self.height})"


class Color:
    def __init__(self, r, g, b, a=255):
        self.rgb = (r, g, b)


class Alert:
    def __init__(self, title, subtitle, window_id=None):
        self.title, self.subtitle, self.window_id = title, subtitle, window_id

    async def async_run(self, connection):
        ALERTS.append(self)
        return 0


async def async_set_preference(connection, key, value):
    PREFERENCES.append((key, value))


class _Profile:
    def __init__(self, guid):
        self.guid = guid

    async def async_make_default(self):
        DEFAULTS.append(self.guid)


class PartialProfile:
    @staticmethod
    async def async_query(connection, guids=None, properties=("Guid", "Name")):
        if not PROFILES["present"]:
            return []
        return [_Profile(g) for g in guids or ()]


class _SessionProfile:
    def __init__(self, guid, transparency):
        self.guid, self.transparency = guid, transparency


class Session:
    _next = 0
    created_with: dict[str, Any]  # set on sessions made by async_split_pane

    def __init__(self, tab, width=160, height=44, variables=None):
        Session._next += 1
        self.session_id = f"S{Session._next}"
        self.tab = tab
        self.grid_size = Size(width, height)
        self.preferred_size = self.grid_size
        self.variables = dict(variables or {})
        self.injected = []
        self.properties = []
        self.splits = []
        self.closed = False
        self.broken = False
        self.guid = "c0deba5e-b007-4000-8000-000000000001"
        self.base_transparency = 0
        self.scrollback: list[str] = []
        self.screen: list[str] = []
        self.overflow = 0

    @property
    def window(self):
        return self.tab.window

    async def async_get_variable(self, name):
        # The value is fixed when the request is served; the caller resumes later, which is
        # where interleaved handlers can act on stale reads.
        if self.closed:
            raise RuntimeError("session closed")
        value = self.variables.get(name)
        await asyncio.sleep(0)
        return value

    async def async_set_variable(self, name, value):
        await asyncio.sleep(0)
        if self.broken:
            raise RuntimeError("set_variable failed")
        self.variables[name] = value

    async def async_inject(self, data):
        self.injected.append(data.decode("utf-8"))

    async def async_get_line_info(self):
        return SimpleNamespace(
            overflow=self.overflow,
            scrollback_buffer_height=len(self.scrollback),
            mutable_area_height=len(self.screen),
        )

    async def async_get_contents(self, first_line, number_of_lines):
        lines = self.scrollback + self.screen
        start = max(0, first_line - self.overflow)
        end = max(0, first_line + number_of_lines - self.overflow)
        return [SimpleNamespace(string=line) for line in lines[start:end]]

    async def async_set_profile_properties(self, write_only_profile):
        self.properties.append(dict(write_only_profile.values))

    async def async_split_pane(self, vertical=False, before=False, profile=None, profile_customizations=None):
        await asyncio.sleep(0)
        created = Session(self.tab)
        self.tab.sessions.append(created)
        call = {"vertical": vertical, "profile": profile, "values": dict(profile_customizations.values)}
        self.splits.append(call)
        created.created_with = call
        self.tab.app.focus(created)
        return created

    async def async_activate(self, select_tab=True, order_window_front=True):
        self.tab.app.focus(self)

    async def async_get_profile(self):
        await asyncio.sleep(0)
        transparency = self.last("transparency")
        return _SessionProfile(self.guid, self.base_transparency if transparency is None else transparency)

    def last(self, key):
        for props in reversed(self.properties):
            if key in props:
                return props[key]
        return None


class Tab:
    _next = 0

    def __init__(self, app, window):
        Tab._next += 1
        self.tab_id = f"T{Tab._next}"
        self.app, self.window = app, window
        self.sessions = []
        self.current_session = None
        self.layouts = []

    async def async_update_layout(self):
        self.layouts.append({s.session_id: s.preferred_size for s in self.sessions})


class Window:
    def __init__(self, window_id):
        self.window_id = window_id
        self.tabs = []
        self.current_tab = None


class App:
    def __init__(self):
        self.windows = []
        self.current_window = None
        self.app_active = True

    @property
    def terminal_windows(self):
        return self.windows

    def add_window(self, panes=1, **session_kwargs):
        window = Window(f"W{len(self.windows) + 1}")
        tab = Tab(self, window)
        window.tabs.append(tab)
        window.current_tab = tab
        for _ in range(panes):
            tab.sessions.append(Session(tab, **session_kwargs))
        tab.current_session = tab.sessions[0]
        self.windows.append(window)
        if self.current_window is None:
            self.current_window = window
        return window

    def focus(self, session):
        session.tab.current_session = session
        session.window.current_tab = session.tab
        self.current_window = session.window

    def all_sessions(self):
        return [s for w in self.windows for t in w.tabs for s in t.sessions]

    def get_session_by_id(self, session_id, include_buried=True):
        for s in self.all_sessions():
            if s.session_id == session_id and not s.closed:
                return s
        return None

    def get_tab_by_id(self, tab_id):
        for w in self.windows:
            for t in w.tabs:
                if t.tab_id == tab_id:
                    return t
        return None

    async def async_refresh(self):
        await asyncio.sleep(0)

    async def async_refresh_focus(self):
        await asyncio.sleep(0)


def reset():
    for registry in (REGISTERED, PREFERENCES, ALERTS, DEFAULTS):
        registry.clear()
    PROFILES["present"] = True
