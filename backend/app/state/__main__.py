"""Allows `python -m app.state ...`."""

import sys

from app.state.cli import main

sys.exit(main())
