#!/usr/bin/env python3
"""One command: python3 run.py   (Python 3.9+, no packages to install)."""
import os
import sys

from beat.server import serve

if __name__ == "__main__":
    serve(port=int(os.environ.get("PORT", sys.argv[1] if len(sys.argv) > 1 else 8000)))
