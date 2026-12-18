"""UI labels follow user preferences. Export labels follow the fixed CSV contract."""


def ui_label(value: str) -> str:
    return value.strip().upper()


def export_label(value: str) -> str:
    return value.strip().upper()
