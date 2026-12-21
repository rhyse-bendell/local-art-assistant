"""Used by the setup scripts to record choices: python -m app.setup_tool --help"""

import argparse
import sys
from pathlib import Path

from .backends.comfy_runtime import find_installation
from .core.health import folder_writable
from .core.metadata import now_iso
from .core.settings import Settings


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Record Faerie Art Lab settings")
    parser.add_argument("--projects-root")
    parser.add_argument("--comfy-dir")
    parser.add_argument("--accept-model-license", action="store_true")
    parser.add_argument("--print", dest="show", choices=["projects-root", "checkpoints-dir"])
    args = parser.parse_args(argv)
    settings = Settings.load()
    if args.projects_root:
        settings.projects_root = str(Path(args.projects_root).expanduser().absolute())
    if args.comfy_dir:
        if not find_installation(args.comfy_dir):
            print(f"No usable ComfyUI was found in {args.comfy_dir}. Pick the folder that contains "
                  "'python_embeded' and 'ComfyUI'.", file=sys.stderr)
            return 1
        settings.comfy_dir = str(Path(args.comfy_dir).absolute())
    if args.accept_model_license:
        settings.model_license_accepted = now_iso()
    if not folder_writable(Path(settings.projects_root)):
        print(f"The projects folder can't be written to: {settings.projects_root}", file=sys.stderr)
        return 1
    settings.save()
    if args.show == "projects-root":
        print(settings.projects_root)
    elif args.show == "checkpoints-dir":
        install = find_installation(settings.comfy_dir, settings.comfy_python)
        if install is None:
            return 2
        print(install.checkpoints_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
