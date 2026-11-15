# Diff pane for pr-review

Review in the current session by default.
Open a diff pane only when the user explicitly requests one:

```bash
~/dotfiles/skills/shared/scripts/side-diff.sh <base>...<head>
```

For a PR that isn't checked out, run `git fetch origin <base> pull/<N>/head` and pass `origin/<base>...FETCH_HEAD`.
It picks Rex, WezTerm, tmux or iTerm2 from the environment and uses delta with navigation enabled.
With no terminal it can split, it prints the command for the user to run and exits 1.
Delta is required; install it through the repository's package setup if missing.
Done when it prints `side-pane: <where>`.
On exit 1, report the diagnostic and any fallback command printed.
