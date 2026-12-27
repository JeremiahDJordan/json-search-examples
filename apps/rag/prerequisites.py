"""Startup checks for a direct run from the app directory."""
import os
import sys
from importlib.util import find_spec
from pathlib import Path

START = "Start the preview server and check CASSANDRA_CONTACT_POINTS. From the project root, run ./examples up cluster."
SETUP = "Run python app.py against the preview build with the JSON index and wait for /health to return 200."


def check():
    if sys.version_info < (3, 12):
        sys.exit("Use Python 3.12 or newer. Run python3.12 -m venv .venv and activate it.")
    for package in ("cassandra", "fastembed", "fastapi", "uvicorn", "httpx", "onnxruntime_genai"):
        if not find_spec(package):
            sys.exit(f"Missing {package}. Run python -m pip install --only-binary=:all: -r requirements.txt")
    root = Path(os.getenv("MODEL_DIR", "models"))
    if not Path("checksums.txt").exists():
        sys.exit("Run the command from the app directory. From the project root, run cd apps/rag")
    for line in Path("checksums.txt").read_text().splitlines():
        name = line.split()[1]
        if (name.startswith("bge/") or (root / "qwen").exists()) and not (root / name).is_file():
            sys.exit(f"Missing {name}. Run python fetch_models.py with the same MODEL_DIR.")


def test_library():
    from cassandra import DriverException
    from cassandra.cluster import NoHostAvailable
    from database import Library, connect

    try:
        library = Library(connect())
        if not library.imported():
            sys.exit(SETUP)
        return library
    except NoHostAvailable:
        sys.exit(START)
    except DriverException:
        sys.exit(SETUP)
