# OMP terminal acceptance

`./wezterm/tests/run.sh --omp-ux-contract` loads the production WezTerm config and the installed OMP settings.
It verifies that OMP leaves mouse tracking off, and, when the dark theme is a custom file in `~/.omp/agent/themes`, that it assigns dim colors to the transcript and user messages.
The theme itself is a profile choice that bootstrap leaves alone; a built-in theme has no file to inspect.

`./wezterm/tests/run.sh --omp-interaction-contract` evaluates the real callbacks and bindings from the production WezTerm config.
It verifies that Cmd is the mouse bypass key, that the single plain-click binding is the `links.lua` callback, that a click on a link copies it through the real `open-uri` handler while Cmd+click leaves it to WezTerm's opener, and that double and triple click copy the selection with a toast.
It also verifies that no binding takes clicks or drags from an app that captures the mouse and that Ctrl+click has no binding.
This proves callback configuration and invocation in the Lua harness; it does not observe native selection highlighting, a macOS notification, or browser handoff.

`./wezterm/tests/run.sh --omp-tui-e2e` starts installed OMP through production Zsh in a private WezTerm mux using the production config.
It points `PI_CODING_AGENT_DIR` at a temporary directory and symlinks the existing config, selected theme directory, MCP config, and auth-bearing `agent.db` into that runtime.
The test checks each shared target resolves to the existing profile and keeps OMP prompt history and session files in the temporary directory.
It sends Shift+Return and Return through the real OMP PTY, and checks wrapped multiline retention, cwd/context status, response content in scrollback, and non-white terminal background colors. The config contract confirms `tui.mouse=false` and that the production WezTerm mouse table keeps its default wheel actions in the normal screen buffer. This proves configured event routing and scrollback content, not a physical trackpad gesture.

The band composer uses blank indented continuation rows for wrapped and subsequent lines.
The test verifies those rows and the retained text in OMP's composer.

PTY output and ANSI attributes are automated evidence for the configured terminal path.
They do not prove the native WezTerm selection paint, copy toast appearance, Cmd+click browser or VS Code launch, or a physical trackpad gesture.
Those behaviors require observing the native UI and hardware.
