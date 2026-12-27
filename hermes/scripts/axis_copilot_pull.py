"""Daily Copilot Money pull. Runs as a no-agent Hermes cron job, which posts whatever it prints.

It runs the installed copy of `axis.copilot` in ~/.axis/copilot/app, never a checkout. A good run
prints nothing. Install steps: README.md.
"""

import os
import subprocess
import sys
from pathlib import Path

APP = Path.home() / ".axis/copilot/app"
VAULT = Path.home() / "Axis-Vault"
TIMEOUT_S = 2100  # longer than the pull's own limits together


def main() -> int:
    env = {**os.environ, "AXIS_DATA_DIR": os.environ.get("AXIS_DATA_DIR") or str(VAULT)}
    try:
        done = subprocess.run(
            [sys.executable, "-m", "axis.copilot", "--scheduled"],
            cwd=APP,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        print(f"The Copilot pull did not run ({type(error).__name__}).")
        return 0
    if done.returncode:
        # An unexpected error can quote private data, so its text is not posted.
        print(f"The Copilot pull crashed (exit code {done.returncode}). Run it by hand to see why.")
    elif done.stdout.strip():
        print(done.stdout.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
