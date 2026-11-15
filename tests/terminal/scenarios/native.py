"""Native UI behavior IDs and independently expected input bytes."""
PASTE = "one two α β\nγ literal $value;[x]"
KEYS = {'unicode': 'αβ', 'previous-tab': 'L', 'next-tab': 'R',
        'previous-pane': 'P', 'next-pane': 'N', 'tab-one': '1', 'tab-two': '2',
        'source-alive': 'Z', 'shift-enter': '\x1b[13;2u', 'ctrl-c': '\x03',
        'ctrl-v': '\x16', 'word-left': '\x1b[1;5D', 'word-right': '\x1b[1;5C',
        'delete-word': '\x17', 'delete-line': '\x15'}
CASES = ('source-ready', 'split-right', 'previous-pane', 'next-pane', 'zoom-pane', 'unzoom-pane',
         'broadcast-on', 'broadcast-off', 'close-right', 'split-down', 'close-down', 'new-tab', 'rename-tab', 'move-tab-left',
         'move-tab-right', 'tab-one', 'tab-two', 'previous-tab', 'next-tab', 'close-tab', 'source-alive',
         'font-larger', 'font-smaller', 'font-reset', 'fullscreen', 'restore-fullscreen',
         'unicode', 'shift-enter', 'ctrl-c', 'ctrl-v', 'word-left', 'word-right',
         'delete-word', 'delete-line', 'copy', 'paste', 'move-pane-window', 'image-transport',
         'agent-processing', 'agent-waiting', 'restart-close', 'restart-reopen', 'restart-clean-state', 'restart-input')
