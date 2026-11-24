"""Launch Unstuck. See README.md for setup."""

import multiprocessing
import sys

from app.main import main

if __name__ == "__main__":
    # Required for the process-sampler helper in frozen (PyInstaller) builds.
    multiprocessing.freeze_support()
    sys.exit(main())
