"""Skill-local entry point."""
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    from chat2flow.cli import main

    raise SystemExit(main())
