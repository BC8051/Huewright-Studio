"""Kept for the workflows that call it: builds the macOS RawPy wheel for this Mac's architecture.

Since 2.5 both Mac targets build RawPy from source (OpenMP and the deterministic X-Trans schedule); see
`scripts/build_rawpy_mac.py`. The receipt is `rawpy-wheel.json`."""
from argparse import ArgumentParser
from pathlib import Path

from build_rawpy_mac import build


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    build(parser.parse_args().directory)
