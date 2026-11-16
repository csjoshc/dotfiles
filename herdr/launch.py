import json
import os
import sys


def launch():
    argv = json.loads(os.environ.pop("DOTFILES_HERDR_ARGV"))
    if (not isinstance(argv, list) or not argv or not all(
            isinstance(arg, str) and "\0" not in arg for arg in argv) or not argv[0]):
        raise ValueError("invalid launch argv")
    os.execvpe(argv[0], argv, os.environ)


if __name__ == "__main__":
    try:
        launch()
    except (OSError, KeyError, ValueError) as error:
        print("herdr launch: " + type(error).__name__, file=sys.stderr)
        sys.exit(1)
