"""Asks the installed trainer whether it accepts exactly what Training Studio sends it. Trains nothing."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from training_studio import datasets, sd_scripts  # noqa: E402
from training_studio.trainer import Environment, TrainingSettings  # noqa: E402

CHECK = """
import json, sys
sys.path.insert(0, ".")
import sdxl_train_network
from library import strategy_sdxl
args = sdxl_train_network.setup_parser().parse_args(json.loads(sys.argv[1]))
words = strategy_sdxl.SdxlTokenizeStrategy(None, args.tokenizer_cache_dir).tokenize("faer1_subject, forest")
import torch
print("CUDA build", torch.version.cuda, "cuDNN", torch.backends.cudnn.version())
print("lengths", [w.shape[-1] for w in words], args.optimizer_type, args.mixed_precision)
if args.optimizer_type == "AdamW8bit":
    import bitsandbytes
    print("bitsandbytes", bitsandbytes.__version__)
"""
folder = Path(tempfile.mkdtemp())
datasets.verify_version = lambda _folder: {"photos": [{"state": "train"}, {"state": "holdout"}]}
adapter = sd_scripts.SdScripts()
found = adapter._installed()
assert found, "The trainer isn't installed"
card = Environment(True, "", "", "a card", 12, 11, True)
adapter.build_config(folder, folder, folder / "model.safetensors", TrainingSettings(prompts=["a, b"]), card)
args = json.loads((folder / "trainer_arguments.json").read_text("utf-8"))
args += ["--output_name", "part1", "--tokenizer_cache_dir", str(found["tokenizers"]), "--resume", "state"]
done = subprocess.run([str(found["python"]), "-c", CHECK, json.dumps(args)], cwd=found["scripts"],
                      env=sd_scripts.environment_variables(), capture_output=True, text=True, encoding="utf-8")
print(done.stdout[-1500:], done.stderr[-3000:])
sys.exit(done.returncode or "lengths [77, 77]" not in done.stdout)
