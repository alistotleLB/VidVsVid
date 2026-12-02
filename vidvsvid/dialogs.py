"""Every message the app shows (information, warning, error) goes through message(), which shows the app's own
dialog (about.MessageDialog): never a system message box."""


def message(parent, title, text, details=None, kind="info"):
    """Show a message with an OK button. details (e.g. raw FFmpeg output) stays folded behind "Show details".
    kind: "info", "warning" or "error"."""
    from . import about
    return about.message(parent, title, text, details, kind)
