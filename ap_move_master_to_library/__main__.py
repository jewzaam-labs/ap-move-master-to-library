"""
Entry point for python -m ap_move_master_to_library.
"""

import sys

from .move_calibration import main

if __name__ == "__main__":
    sys.exit(main())
