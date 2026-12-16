"""Skill-local entry point."""
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    # Isolated Python omits the script directory from the import path.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from chat2flow.cli import main

    raise SystemExit(main())
