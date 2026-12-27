"""Download and verify the model, then embed the catalog at build time."""

import hashlib
import json
import os
import urllib.request
from pathlib import Path

from store import INSTALL

try:
    import numpy as np

    from store.data import CATALOG, MODEL_DIR, MODEL_REPO, REVISION, Encoder, catalog
except ImportError as error:
    raise SystemExit(f"{error}. {INSTALL}") from None


PINNED_FILES: dict[str, str] = {
    "model_optimized.onnx": "51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431",
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def download_pinned(filename: str, expected_sha256: str, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / filename

    if target.exists():
        actual = sha256_file(target)
        if actual == expected_sha256:
            print(f"[ok] {filename} already verified ({expected_sha256[:12]}...)")
            return target
        print(f"[warn] {filename} checksum mismatch, re-downloading...")

    url = f"https://huggingface.co/{MODEL_REPO}/resolve/{REVISION}/{filename}"
    tmp_path = dest_dir / f".{filename}.part"
    print(f"[fetch] {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "tarn-and-timber-fetch/1.0"})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=120) as resp, tmp_path.open("wb") as out:
        while chunk := resp.read(1 << 20):
            out.write(chunk)
            h.update(chunk)

    actual = h.hexdigest()
    if actual != expected_sha256:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"SHA-256 mismatch for {filename}: expected {expected_sha256}, got {actual}"
        )
    os.replace(tmp_path, target)
    print(f"[ok] {filename} verified ({target.stat().st_size:,} bytes)")
    return target


def main():
    for filename, digest in PINNED_FILES.items():
        download_pinned(filename, digest, MODEL_DIR)
    products = list(catalog())
    texts = [f"{p['name']} by {p['brand']}. {p['category_label']}. {p['description']} "
             + " ".join(p["materials"] + p["tags"]) for p in products]
    encoder = Encoder()
    vectors = [encoder.encode(texts[i:i+64]) for i in range(0, len(texts), 64)]
    documents = [json.dumps(p, separators=(",", ":")) for p in products]
    version = hashlib.sha256((REVISION + "".join(documents)).encode()).hexdigest()
    np.savez_compressed(CATALOG, documents=documents, vectors=np.vstack(vectors), version=version)
    print(f"Saved {len(products)} products and vectors to {CATALOG}.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"Model preparation failed ({error}). Check network and MODEL_DIR, then run python fetch_models.py") from None
