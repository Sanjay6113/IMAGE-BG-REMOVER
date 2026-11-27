"""Fetch and verify the model at build time. The installed app never downloads."""

from __future__ import annotations

import hashlib
import shutil
import urllib.request
from pathlib import Path


URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net_human_seg.onnx"
EXPECTED_MD5 = "c09ddc2e0104f800e3e1bb4652583d1f"
TARGET = Path(__file__).resolve().parent.parent / "models" / "u2net_human_seg.onnx"


def md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    if TARGET.is_file() and md5(TARGET) == EXPECTED_MD5:
        print(f"Model verified: {TARGET}")
        return
    temporary = TARGET.with_suffix(".download")
    print("Downloading human segmentation model for offline packaging…", flush=True)
    try:
        with urllib.request.urlopen(URL, timeout=60) as response, temporary.open("wb") as output:
            shutil.copyfileobj(response, output, length=1024 * 1024)
        actual = md5(temporary)
        if actual != EXPECTED_MD5:
            raise RuntimeError(f"Model checksum mismatch: {actual}")
        temporary.replace(TARGET)
        print(f"Model verified: {TARGET}")
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
