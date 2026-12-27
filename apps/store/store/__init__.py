"""Tarn & Timber demo storefront."""

import os
import sys

if sys.version_info[:2] not in ((3, 11), (3, 12)):
    raise SystemExit("Use Python 3.12. Run python3.12 -m venv venv && . venv/bin/activate")

os.environ["ORT_DISABLE_TELEMETRY"] = "1"

INSTALL = "Install the shop packages with python -m pip install -r requirements.txt"
FETCH = "Missing or unreadable model files. Run python fetch_models.py"
