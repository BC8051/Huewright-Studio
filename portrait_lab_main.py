"""Entry point for the packaged ToneRelay Portrait Lab (research test build)."""
import multiprocessing
import sys

from portrait_lab.__main__ import main

if __name__ == '__main__':
    multiprocessing.freeze_support()
    sys.exit(main())
