"""Exercise the real model and watched-folder lifecycle with a supplied photo."""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from green_remover.workflow import FolderWatcher, Settings  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temporary:
        base = Path(temporary)
        incoming = base / "input"
        incoming.mkdir()
        watcher = FolderWatcher(Settings(str(incoming), str(base / "output"), str(base / "archive")),
                                base / "state", lambda event: print(event.kind, event.message, flush=True))
        watcher.start()
        shutil.copy2(args.image, incoming / args.image.name)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and list(incoming.iterdir()):
            time.sleep(0.5)
        watcher.stop()
        while watcher.is_alive():
            time.sleep(0.1)
        outputs = list((base / "output").glob("*.png"))
        archives = list((base / "archive").iterdir())
        assert not list(incoming.iterdir()), "Source was not archived"
        assert len(outputs) == len(archives) == 1, "Expected one output and one archive"
        assert archives[0].read_bytes() == args.image.read_bytes(), "Archive differs from source"
        with Image.open(outputs[0]) as result:
            assert result.mode == "RGBA", "Output is not transparent PNG"
            assert result.getextrema()[3][0] == 0, "Background is not transparent"
        print("End-to-end watcher smoke test passed")


if __name__ == "__main__":
    main()
