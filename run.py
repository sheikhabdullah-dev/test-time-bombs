"""Start test-time-bombs from a checkout, with nothing to install. The GitHub Action uses this file."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from test_time_bombs.cli import main

raise SystemExit(main())
