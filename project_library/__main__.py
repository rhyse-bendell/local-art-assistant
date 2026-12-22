"""python -m project_library <project folder>"""

import sys

from shared.workspace import run

from .main_window import LibraryWindow

if __name__ == "__main__":
    sys.exit(run(LibraryWindow, "project_library", "library"))
