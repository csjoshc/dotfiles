# shellcheck shell=bash
# Sourced by every test runner. Tests build their own terminal context; one inherited from the calling
# pane routes the notify helpers to the live tmux or WezTerm pane, no-ops them inside Herdr, and
# switches the image tests to Kitty graphics when TERM_PROGRAM is herdr.
unset TMUX TMUX_PANE WEZTERM_PANE TERM_PROGRAM TERM_PROGRAM_VERSION "${!HERDR_@}" "${!DOTFILES_HERDR_@}"
