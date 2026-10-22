"""Direct launcher for the PhD fish behavioral analysis workflow."""

from __future__ import annotations

import sys
from pathlib import Path

from fish_phd.wizard import run_wizard


def main() -> int:
    internal_dir = Path(".fish_phd_internal")
    export_dir = Path("FISH_PHD_RESULTS")
    if len(sys.argv) > 1:
        internal_dir = Path(sys.argv[1])
        if len(sys.argv) > 2:
            export_dir = Path(sys.argv[2])
    return run_wizard(internal_dir, export_path=export_dir)


if __name__ == "__main__":
    sys.exit(main())
