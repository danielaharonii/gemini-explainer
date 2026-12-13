"""Allows starting the Web API with ``python -m web_api``."""

import sys

from web_api.server import main

sys.exit(main())
