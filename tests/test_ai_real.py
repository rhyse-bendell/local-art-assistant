"""Real AI checks (A17, A18). Run with: Run_Tests.bat --ai. Skipped unless a real engine and model are ready."""

import os

import pytest

from app import paths, styles
from app.backends.comfy_runtime import ComfyRuntime
from app.core.settings import DEFAULT_CHECKPOINT, Settings
from app.validate import _ai_run

pytestmark = pytest.mark.ai


@pytest.fixture(scope="module")
def runtime():
    os.environ.pop("FAERIE_ART_LAB_RUNTIME", None)  # use the real installation's settings
    settings = Settings.load()
    runtime = ComfyRuntime(settings)
    status = runtime.start()
    if not status.ready or settings.checkpoint != DEFAULT_CHECKPOINT:
        runtime.stop()
        pytest.skip(f"not run: GPU/model unavailable ({status.message})")
    yield runtime
    runtime.stop()


@pytest.mark.parametrize("style", [styles.OIL, styles.STENCIL])
def test_a17_a18_real_generation(runtime, style, monkeypatch):
    monkeypatch.delenv("FAERIE_ART_LAB_RUNTIME", raising=False)
    print(_ai_run(runtime, style, paths.runtime_dir() / "validation"))
