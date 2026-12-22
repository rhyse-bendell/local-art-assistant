"""A stand-in that speaks the real trainer's --run_control protocol. It trains nothing.

It exists to test Training Studio's handling of starting, stopping, failing and closing, quickly and on any PC.
The real trainer is tested with: python -m training_studio.selftest
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lora_files import lora  # noqa: E402
from PIL import Image  # noqa: E402

parser = argparse.ArgumentParser()
for name in ("output_dir", "output_name", "dataset_config", "sample_prompts", "resume"):
    parser.add_argument(f"--{name}")
for name in ("max_train_steps", "save_every_n_steps", "network_dim"):
    parser.add_argument(f"--{name}", type=int)
args, _others = parser.parse_known_args()
mode = os.environ.get("FAKE_TRAINER", "")
out = Path(args.output_dir)
run = out / f"{args.output_name}_run"
prompts = json.loads(Path(args.sample_prompts).read_text("utf-8")) if args.sample_prompts else []
for prompt in prompts:
    print(f"prompt: {prompt['prompt']}", flush=True)
if mode == "bad start":
    raise ValueError("the photos could not be read")
(run / "commands" / "done").mkdir(parents=True)
(out / "sample").mkdir(exist_ok=True)
step = json.loads((Path(args.resume) / "train_state.json").read_text())["current_step"] if args.resume else 0
state = {"schema_version": 1, "pid": os.getpid(), "state": "starting", "loss": {"average": 0.1}, "error": None,
         "vram": [{"peak_allocated_mb": 7168}]}


def status(name, **more):
    state.update(more, state=name, updated_at=time.time(), speed={"eta_sec": args.max_train_steps - step},
                 progress={"global_step": step, "max_train_steps": args.max_train_steps})
    part = run / "status.tmp"
    part.write_text(json.dumps(state))
    for _attempt in range(50):
        try:
            part.replace(run / "status.json")
            return
        except PermissionError:      # Windows, while the window is reading it
            time.sleep(0.02)


def event(name, **more):
    with open(run / "events.jsonl", "a", encoding="utf-8") as file:
        file.write(json.dumps({"event": name, "step": step, **more}) + "\n")


def draw():
    files = []
    for index, _prompt in enumerate(prompts):
        files.append(f"{args.output_name}_{step:06}_{index:02}.png")
        Image.new("RGB", (64, 64), (step * 20 % 255, 80, 120)).save(out / "sample" / files[-1])
    event("samples_generated", dir=str(out / "sample"), files=files)


def save(name):
    event("checkpoint_saved", path=str(lora(out / f"{name}.safetensors", rank=args.network_dim + step)))


def end(name):
    status(name)
    event("run_end", state=name)
    sys.exit(name == "failed")


event("run_start")
if not args.resume:
    draw()
status("running")
while step < args.max_train_steps:
    time.sleep(0.15)
    step += 1
    status("running")
    for command in (run / "commands").glob("*.json"):
        assert json.loads(command.read_text("utf-8")) == {"command": "stop", "save": True, "save_state": True}
        save(f"{args.output_name}-step{step:08}")
        folder = out / f"{args.output_name}-step{step:08}-state"
        folder.mkdir()
        (folder / "train_state.json").write_text(json.dumps({"current_step": step}))
        event("state_saved", path=str(folder))
        command.replace(run / "commands" / "done" / command.name)
        end("stopped")
    if step == 3 and mode == "out of memory":
        print("torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 2.00 GiB")
        status("failed", error={"type": "OutOfMemoryError", "message": "CUDA out of memory."})
        sys.exit(1)
    if step % args.save_every_n_steps == 0:
        draw()
        save(f"{args.output_name}-step{step:08}")
save(args.output_name)
end("finished")
