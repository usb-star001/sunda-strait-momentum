"""Sandbox entrypoint for predicted-stocks-race-01 (program/v1, Python 3.13).

The make.fun sandbox is network-isolated with env_secrets: false. The only
scored artifact is PREDICTED.json, the bind-by-receipt file linking this
entry to the fresh predicted.gg agent that trades the live race. This
entrypoint copies it from the repository root (/bot) to /output.
The live strategy itself runs on the entrant's own machine: see bot.py.
"""

import os
import shutil
import sys


def main() -> int:
    bot_dir = os.environ.get("MAKEFUN_BOT_DIR", "/bot")
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(output_dir, exist_ok=True)
    src = os.path.join(bot_dir, "PREDICTED.json")
    dst = os.path.join(output_dir, "PREDICTED.json")
    try:
        shutil.copyfile(src, dst)
    except OSError as exc:
        print(f"PREDICTED.json could not be copied from {bot_dir}: {exc}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
