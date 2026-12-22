"""The real subject models on the drawn scene and a photo. Runs where setup has installed them:

    set FAERIE_SUBJECT_MODELS=<folder with the .onnx files>
"""

import os
import shutil
from pathlib import Path

import numpy as np
import pytest
from conftest import CAT
from PIL import Image
from scenes import fairy

from app.pipelines import subject

MODELS = os.environ.get("FAERIE_SUBJECT_MODELS")
pytestmark = pytest.mark.skipif(not MODELS, reason="needs the installed subject models (FAERIE_SUBJECT_MODELS)")


@pytest.fixture(autouse=True)
def installed(isolated_runtime):
    for kind in (subject.AUTO, subject.PERSON):
        file = subject.model(kind).file
        file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(MODELS) / file.name, file)
    subject._networks.clear()


def share(found, wanted):
    return ((found > 127) & (wanted > 127)).sum() / (wanted > 127).sum()


@pytest.mark.parametrize("kind", [subject.AUTO, subject.PERSON])
def test_figure_is_found_among_leaves(kind):
    photo, truth = fairy()
    found = subject.find(photo, kind)
    assert share(found, truth["person"]) > 0.95
    assert share(found, 255 - truth["all"]) < 0.05, "leaves are left out"
    assert share(found, truth["accessories"]) > 0.4, "at least part of the wings and staff"


def test_cat_is_found():
    found = subject.find(np.asarray(Image.open(CAT).convert("RGB")), subject.AUTO)
    assert 0.15 < (found > 127).mean() < 0.95


def test_a_damaged_model_is_refused():
    subject.model(subject.AUTO).file.write_bytes(b"not a model")
    with pytest.raises(subject.SubjectError, match="damaged"):
        subject.find(fairy()[0], subject.AUTO)
