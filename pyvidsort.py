"""Compatibility launcher for the original two-path copy command."""

import sys

from pyvidsort.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:], legacy=True))
