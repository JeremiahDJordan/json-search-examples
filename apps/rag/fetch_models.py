"""Run at image build time. No model discovery or network access at runtime."""
import hashlib
import os
import sys
from pathlib import Path

if sys.version_info < (3, 12):
    sys.exit("Use Python 3.12 or newer. Run python3.12 -m venv .venv and activate it.")
try:
    from huggingface_hub import hf_hub_download
except ImportError:
    sys.exit("Missing huggingface_hub. Run python -m pip install --only-binary=:all: -r requirements.txt")

ROOT = Path(os.getenv("MODEL_DIR", "models"))
MODELS = {
    "bge": ("Qdrant/bge-small-en-v1.5-onnx-Q", "aa8f8b060edb00e03bfdd08813a2949946c8ba55"),
    "qwen": ("litetune/qwen2.5-1.5b-instruct-onnx-genai", "115fbefb4b8cce653762a8de8492c677a155e5bc"),
}

for line in Path("checksums.txt").read_text().splitlines():
    expected, path = line.split()
    folder, name = path.split("/", 1)
    if folder == "qwen" and os.getenv("ANSWER_MODEL") == "none":
        continue
    repo, revision = MODELS[folder]
    try:
        file = hf_hub_download(repo, name, revision=revision, local_dir=ROOT / folder)
    except Exception as error:
        sys.exit(f"Cannot fetch {path} ({type(error).__name__}). Check the network and MODEL_DIR, then run python fetch_models.py.")
    with open(file, "rb") as data:
        if hashlib.file_digest(data, "sha256").hexdigest() != expected:
            sys.exit(f"Wrong checksum for {path}. Remove the file and run python fetch_models.py.")
    print(f"Verified {path}")
