"""`python -m taskplan`: the same entry point as the `tp` script."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
