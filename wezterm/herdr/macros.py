import sys
from pathlib import Path


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "herdr"))
    from herdr_commands import main as dispatch

    dispatch()


if __name__ == "__main__":
    main()
