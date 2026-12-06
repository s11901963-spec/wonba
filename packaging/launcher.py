"""WONBA desktop app: a double-click starts the local engine and opens its window in the browser.

Any arguments are passed to the normal command line (for example ``WONBA chat`` or
``WONBA serve --port 8800``); with none it runs ``serve``.
"""
import multiprocessing
import sys

from wonba.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main(sys.argv[1:] or ["serve"]))
