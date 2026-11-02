"""Project shared agent states onto the verified originating Wave block."""

from runtime import load_identity, validate_identity

BADGES = {
    "waiting": ("circle-question", "#f9e2af", "30"),
    "error": ("triangle-exclamation", "#f38ba8", "20"),
    "done": ("circle-check", "#a6e3a1", "10"),
}


def notify(client, state, block=None):
    """Publish a targeted badge without adding desktop toasts or focus changes."""
    state = "done" if state == "ready" else state
    if state not in {*BADGES, "processing", "idle", "clear"}:
        raise ValueError("invalid Wave notification state")
    identity = load_identity(client, block)
    validate_identity(client, identity)
    args = ["-b", "block:" + identity.block, "badge"]
    if state in BADGES:
        icon, color, priority = BADGES[state]
        args.extend([icon, "--color", color, "--priority", priority])
    else:
        args.append("--clear")
    client.command(*args)
