"""Source-checkout entry point. See skills/chat2flow for the standalone Skill."""
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent / "skills" / "chat2flow" / "scripts"))
    from chat2flow.cli import main

    raise SystemExit(main())
