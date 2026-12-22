"""What a workspace tells the Hub that started it: one JSON object per line on standard output.

The project itself is passed on the command line, so a workspace also works without a Hub.
"""

import json
import sys

READY = "ready"        # the window is on screen
PROJECT = "project"    # this project folder is now open
CLOSED = "closed"      # everything was saved and the project was released

EXIT_NOT_OPENED = 3    # the project couldn't be opened, and the user has been told why

_PREFIX = "@hub "
_stream = None


def connect() -> None:
    """Reserve standard output for the Hub. Anything else that prints goes to the log instead."""
    global _stream
    _stream, sys.stdout = sys.stdout, sys.stderr


def send(event: str, value: str = "") -> None:
    if _stream is None:
        return
    try:
        _stream.write(_PREFIX + json.dumps({"event": event, "value": value}) + "\n")
        _stream.flush()
    except OSError:
        pass  # the Hub is gone; the workspace carries on


def parse(line: str) -> tuple[str, str] | None:
    if not line.startswith(_PREFIX):
        return None
    try:
        data = json.loads(line[len(_PREFIX):])
        return data["event"], data["value"]
    except (ValueError, KeyError, TypeError):
        return None


def let_hub_take_focus() -> None:
    """Windows only lets another program come to the front if the one in use agrees."""
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # any process
