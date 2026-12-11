"""Stable suite membership and supported adapters for desktop acceptance."""

from suites import FRONTENDS, SUITES

# Curated production dependency closure for the workflows observed by this harness.
# Paths are canonical repository-relative POSIX paths, shared with the driver.
HARNESS_SOURCES = (
    'tests/terminal/catalog.py', 'tests/terminal/coverage.py', 'tests/terminal/suites.py',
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
WSL_SOURCES = ('linux/zshrc', 'lib/notify-tmux.sh', 'lib/terminal_target.py',
               'wsl/inline-image.py', 'herdr/open-image.py', 'herdr/open-file.py', 'lib/project_label.py', 'lib/pane-context.py')  # link-ok: the open-* helpers live with quick-select in herdr/
MACRO_SOURCES = ('lib/tmux/base.conf', 'herdr/clone.sh', 'herdr/fanout.sh', 'herdr/program_clone_lease.py',
                 'herdr/jump-agent.py', 'herdr/select-pane.py',
                 'herdr/quick-select.py', 'herdr/workspace.py', 'herdr/scrollback.py',
                 'herdr/open-file.py', 'lib/pane-context.py', 'herdr/pane-command.py',
                 'herdr/opencode_session_owner.py', 'herdr/opencode_session_clone.py', 'herdr/opencode_session_fanout.py',
                 'lib/project_label.py',
                 'herdr/procinfo.py')
WEZTERM_SOURCES = ('wezterm/wezterm.lua', 'wezterm/wsl_bridge.py', 'wezterm/wsl.zsh', 'wezterm/lib/idle_windows.lua',
                   'harness/claude.py', 'lib/notify-wezterm.sh', 'wezterm/notify.ps1',
                   'wezterm/lib/shortcuts.lua', 'wezterm/lib/look.lua', 'wezterm/lib/panes.lua',
                   'wezterm/lib/wsl.lua', 'wezterm/lib/broadcast.lua', 'wezterm/lib/agent_status.lua',
                   'wezterm/lib/export.lua', 'wezterm/lib/links.lua', 'wezterm/lib/mouse.lua',
                   'wezterm/lib/platform.lua', 'wezterm/lib/prune.lua', 'wezterm/lib/session.lua',
                   'wezterm/lib/status_files.lua', 'wezterm/lib/util.lua',
                   'herdr/program_clone_lease.py', 'herdr/opencode_session_owner.py', 'herdr/procinfo.py')


def required_sources(frontend, suite):
    if frontend not in FRONTENDS or suite not in SUITES:
        raise ValueError('Unknown frontend or suite')
    runtime_sources = () if suite == 'Appearance' else WSL_SOURCES
    macro_sources = MACRO_SOURCES if suite == 'Macros' else ()
    return tuple(sorted(set(HARNESS_SOURCES + WEZTERM_SOURCES + runtime_sources + macro_sources)))


def suite_matrix(frontend, suite):
    if frontend not in FRONTENDS or suite not in {*SUITES, 'All'}:
        raise ValueError('Unknown frontend or registered suite')
    suites = tuple(SUITES) if suite == 'All' else (suite,)
    return [dict(frontend=frontend, suite=name) for name in suites]


if __name__ == '__main__':
    import argparse
    import json
    parser = argparse.ArgumentParser(description='Print source manifest or current desktop dispatch matrix')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--sources', action='store_true')
    mode.add_argument('--matrix', action='store_true')
    parser.add_argument('--frontend', choices=FRONTENDS, required=True)
    parser.add_argument('--suite', choices=(*SUITES, 'All'), required=True)
    args = parser.parse_args()
    try:
        if args.matrix:
            print(json.dumps(suite_matrix(args.frontend, args.suite)))
        else:
            if args.suite == 'All':
                parser.error('--sources requires a single suite')
            print('\n'.join(required_sources(args.frontend, args.suite)))
    except ValueError as error:
        parser.error(str(error))
