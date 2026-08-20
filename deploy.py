#!/usr/bin/env python3
"""Copy main.py to the MicroPython device filesystem root via mpremote."""

import subprocess
import sys
from pathlib import Path

SOURCE = Path("./main.py")


def main():
    if not SOURCE.is_file():
        sys.exit(f"error: {SOURCE} not found")

    cmd = ["mpremote", "connect", "auto", "fs", "cp", str(SOURCE), ":main.py"]
    print(f"mpremote connect auto fs cp {SOURCE} :main.py")
    try:
        result = subprocess.run(cmd)
    except FileNotFoundError:
        sys.exit("error: mpremote not found on PATH (pip install mpremote)")

    if result.returncode != 0:
        sys.exit(result.returncode)
    print("copied main.py -> :main.py")


if __name__ == "__main__":
    main()
