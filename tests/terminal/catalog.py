"""Stable suite membership and supported adapters for desktop acceptance."""

from scenarios.appearance import CASES as APPEARANCE_CASES
from scenarios.macros import MACRO_CASES
from scenarios.native import CASES

SUITES = {'Native': CASES, 'Macros': MACRO_CASES, 'Appearance': APPEARANCE_CASES}
SUPPORTED_FRONTENDS = {
    'Native': frozenset({'Terminal', 'WezTerm'}),
    'Macros': frozenset({'Terminal', 'WezTerm'}),
    'Appearance': frozenset({'WezTerm'}),
}

# Curated production dependency closure for the workflows observed by this harness.
# Paths are canonical repository-relative POSIX paths, shared with the driver.
HARNESS_SOURCES = (
    'tests/terminal/catalog.py', 'tests/terminal/coverage.py',
    'tests/terminal/scenarios/appearance.py',
    'tests/terminal/platforms/windows/appearance.ps1',
    'tests/terminal/platforms/windows/agent_status.ps1',
    'tests/terminal/platforms/windows/desktop_suite.ps1',
    'tests/terminal/assertions/review.py', 'tests/terminal/fixtures/image.py',
    'tests/terminal/fixtures/receipts.py', 'tests/terminal/scenarios/native.py',
    'tests/terminal/scenarios/macros.py', 'tests/terminal/platforms/windows/run.ps1',
    'tests/terminal/platforms/windows/input.cs', 'tests/terminal/platforms/windows/frontend.ps1',
    'tests/terminal/platforms/windows/worker.py', 'tests/terminal/platforms/windows/macros.ps1',
    'tests/terminal/platforms/windows/tmux_fixture.py', 'tests/terminal/platforms/windows/group.ps1',
)
WSL_SOURCES = ('wsl/zshrc', 'wsl/notify.sh', 'wsl/native-notify.py', 'wsl/terminal_target.py',
               'wsl/inline-image.py', 'wsl/open-image.py', 'wsl/open-file.py', 'wsl/project_label.py', 'wsl/pane-context.py',
               'wsl/native_toast.py', 'wsl/native_toast_policy.py', 'wsl/toast.py',
               'wsl/toast_policy.py', 'wsl/toast_agent.py',
               'windows/lib/notifications.ps1', 'windows/lib/toast-shortcut.cs')
MACRO_SOURCES = ('wsl/tmux.conf', 'wsl/clone.sh', 'wsl/fanout.sh', 'wsl/program_clone_lease.py',
                 'wsl/agent-summary.py', 'wsl/jump-agent.py', 'wsl/select-pane.py',
                 'wsl/quick-select.py', 'wsl/workspace.py', 'wsl/scrollback.py',
                 'wsl/open-file.py', 'wsl/pane-context.py', 'wsl/pane-command.py',
                 'wsl/opencode_session_owner.py', 'wsl/opencode_session_clone.py', 'wsl/opencode_session_fanout.py',
                 'wsl/project_label.py', 'wsl/toast.py', 'wsl/toast_policy.py', 'wsl/toast_agent.py',
                 'wsl/procinfo.py')
WEZTERM_SOURCES = ('wezterm/wezterm.lua', 'wezterm/wsl_bridge.py', 'wezterm/wsl.zsh', 'wezterm/lib/idle_windows.lua',
                   'harness/claude.py', 'wezterm/notify.sh', 'wezterm/notify.ps1',
                   'wezterm/lib/shortcuts.lua', 'wezterm/lib/look.lua', 'wezterm/lib/panes.lua',
                   'wezterm/lib/wsl.lua', 'wezterm/lib/broadcast.lua', 'wezterm/lib/agent_status.lua',
                   'wezterm/lib/export.lua', 'wezterm/lib/links.lua', 'wezterm/lib/mouse.lua',
                   'wezterm/lib/platform.lua', 'wezterm/lib/prune.lua', 'wezterm/lib/session.lua',
                   'wezterm/lib/status_files.lua', 'wezterm/lib/util.lua',
                   'wsl/program_clone_lease.py', 'wsl/opencode_session_owner.py', 'wsl/procinfo.py')


def required_sources(frontend, suite):
    if frontend not in {'Terminal', 'WezTerm'} or suite not in SUITES:
        raise ValueError('Unknown frontend or suite')
    if frontend not in SUPPORTED_FRONTENDS[suite]:
        raise ValueError(f'{suite} is not supported by {frontend}')
    platform_sources = WEZTERM_SOURCES if frontend == 'WezTerm' else ('windows/terminal.json',)
    runtime_sources = () if suite == 'Appearance' else WSL_SOURCES
    macro_sources = MACRO_SOURCES if suite == 'Macros' else ()
    return tuple(sorted(set(HARNESS_SOURCES + platform_sources + runtime_sources + macro_sources)))


def suite_matrix(frontend, suite):
    if frontend not in {'Terminal', 'WezTerm', 'Both'} or suite not in {*SUITES, 'All'}:
        raise ValueError('Unknown frontend or registered suite')
    hosts = ('Terminal', 'WezTerm') if frontend == 'Both' else (frontend,)
    suites = tuple(SUITES) if suite == 'All' else (suite,)
    unsupported = [(host, name) for host in hosts for name in suites
                   if host not in SUPPORTED_FRONTENDS[name]]
    if unsupported:
        pairs = ', '.join(f'{host}/{name}' for host, name in unsupported)
        raise ValueError(f'Unsupported frontend/suite combination: {pairs}')
    return [dict(frontend=host, suite=name) for host in hosts for name in suites]


if __name__ == '__main__':
    import argparse
    import json
    parser = argparse.ArgumentParser(description='Print source manifest or current desktop dispatch matrix')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--sources', action='store_true')
    mode.add_argument('--matrix', action='store_true')
    parser.add_argument('--frontend', choices=('Terminal', 'WezTerm', 'Both'), required=True)
    parser.add_argument('--suite', choices=(*SUITES, 'All'), required=True)
    args = parser.parse_args()
    try:
        if args.matrix:
            print(json.dumps(suite_matrix(args.frontend, args.suite)))
        else:
            if args.frontend == 'Both' or args.suite == 'All':
                parser.error('--sources requires a single frontend and suite')
            print('\n'.join(required_sources(args.frontend, args.suite)))
    except ValueError as error:
        parser.error(str(error))
