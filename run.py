#!/usr/bin/env python
"""JARVIS Root Execution Script."""
import sys
import io
from pathlib import Path

# Force UTF-8 stdout/stderr on Windows for full Hindi & Unicode character support
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.main import main

if __name__ == "__main__":
    main()
