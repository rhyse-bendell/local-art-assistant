"""Only one training run at a time on this PC, and no AI pictures while it has the graphics card."""

from PySide6.QtCore import QLockFile

from .. import paths


def training_lock() -> QLockFile:
    """Held by Training Studio for as long as a trainer runs. Freed by Windows if the program ends."""
    paths.runtime_dir().mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(paths.runtime_dir() / "training.lock"))
    lock.setStaleLockTime(0)       # a long run isn't a stale one
    return lock


def training_is_running() -> bool:
    lock = training_lock()
    if lock.tryLock(0):
        lock.unlock()
        return False
    return True
