"""Stay idle until DaVinci Resolve opens, run the worker, and stop when it quits."""

import shutil
import subprocess
import sys
import time
from pathlib import Path
from .worker import resolve_process_running


def worker_executable():
    sibling = Path(sys.argv[0]).resolve().parent / "grokbot-davinci-worker"
    if sibling.is_file():
        return str(sibling)
    found = shutil.which("grokbot-davinci-worker")
    if found:
        return found
    raise SystemExit("grokbot-davinci-worker is not installed in this environment")


def main():
    command = [worker_executable(), *sys.argv[1:]]
    while True:
        if resolve_process_running():
            subprocess.run(command, check=False)
            time.sleep(1)
        else:
            time.sleep(2)


if __name__ == "__main__":
    main()
