"""All UI and CSV labels must always obey the same fixed uppercase rule."""

def format_label(value: str) -> str:
    return value.strip().upper()
