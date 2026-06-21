#!/usr/bin/env python3
"""Entry point for running LinkSentinel as a script: ``python main.py [PATH ...]``."""
import sys

from linksentinel.cli import main

if __name__ == "__main__":
    sys.exit(main())
