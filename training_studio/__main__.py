"""python -m training_studio <project folder>"""

import sys

from shared.workspace import run

from .main_window import TrainingWindow

if __name__ == "__main__":
    sys.exit(run(TrainingWindow, "training_studio", "training"))
