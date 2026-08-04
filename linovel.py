#!/usr/bin/env python3
"""Source-tree launcher; application code lives in src/ebookhack/."""

import os
import sys


ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, 'src'))

from ebookhack.cli import main  # noqa: E402


if __name__ == '__main__':
    main()
