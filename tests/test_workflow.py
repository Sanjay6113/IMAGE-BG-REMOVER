from __future__ import annotations

import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image

from green_remover.workflow import FolderWatcher, Settings


def jpeg_bytes(color: str) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (24, 18), color).save(buffer, format="JPEG")
    return buffer.getvalue()


class FakeProcessor:
    def __init__(self, fail: bool = False):
        self.calls = 0
        self.fail = fail

    def render(self, source: bytes, target: Path, green_strength: int) -> tuple[int, int]:
        self.calls += 1
        if self.fail:
            raise RuntimeError("simulated inference failure")
        with Image.open(BytesIO(source)) as image:
            result = image.convert("RGBA")
        result.save(target, format="PNG")
        return result.size


class ArchiveInterruptedWatcher(FolderWatcher):
    def _new_temporary(self, folder: Path) -> Path:
        if folder == Path(self.settings.archive):
            raise OSError("simulated archive interruption")
        return super()._new_temporary(folder)


class WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.input = base / "input"
        self.output = base / "output"
        self.archive = base / "archive"
        self.state = base / "state"
        self.input.mkdir()
        self.settings = Settings(str(self.input), str(self.output), str(self.archive))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_success_and_duplicate_names_preserve_originals(self) -> None:
        watcher = FolderWatcher(self.settings, self.state, lambda _: None, FakeProcessor())
        source = self.input / "photo.jpg"
        first = jpeg_bytes("red")
        second = jpeg_bytes("blue")
        source.write_bytes(first)
        first_output, first_archive = watcher.process_path(source)
        source.write_bytes(second)
        second_output, second_archive = watcher.process_path(source)

        self.assertEqual(first_archive.read_bytes(), first)
        self.assertEqual(second_archive.read_bytes(), second)
        self.assertEqual(first_output.name, "photo.png")
        self.assertEqual(second_output.name, "photo_001.png")
        self.assertFalse(source.exists())
        self.assertEqual(list((self.state / "jobs").glob("*.json")), [])

    def test_render_failure_keeps_input_and_recovers(self) -> None:
        source = self.input / "photo.jpg"
        original = jpeg_bytes("green")
        source.write_bytes(original)
        failed = FakeProcessor(fail=True)
        watcher = FolderWatcher(self.settings, self.state, lambda _: None, failed)
        with self.assertRaisesRegex(RuntimeError, "simulated inference failure"):
            watcher.process_path(source)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(list(self.archive.iterdir()), [])

        recovered = FakeProcessor()
        watcher = FolderWatcher(self.settings, self.state, lambda _: None, recovered)
        output, archive = watcher.process_path(source)
        self.assertTrue(output.is_file())
        self.assertEqual(archive.read_bytes(), original)
        self.assertEqual(recovered.calls, 1)

    def test_archive_interruption_reuses_committed_png(self) -> None:
        source = self.input / "photo.jpg"
        original = jpeg_bytes("red")
        source.write_bytes(original)
        first_processor = FakeProcessor()
        interrupted = ArchiveInterruptedWatcher(self.settings, self.state, lambda _: None, first_processor)
        with self.assertRaisesRegex(OSError, "archive interruption"):
            interrupted.process_path(source)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(len(list(self.output.glob("*.png"))), 1)

        next_processor = FakeProcessor()
        recovered = FolderWatcher(self.settings, self.state, lambda _: None, next_processor)
        output, archive = recovered.process_path(source)
        self.assertTrue(output.is_file())
        self.assertEqual(archive.read_bytes(), original)
        self.assertEqual(next_processor.calls, 0)
        self.assertEqual(len(list(self.output.glob("*.png"))), 1)

    def test_folder_change_after_interruption_does_not_block_source(self) -> None:
        source = self.input / "photo.jpg"
        original = jpeg_bytes("blue")
        source.write_bytes(original)
        interrupted = ArchiveInterruptedWatcher(self.settings, self.state, lambda _: None, FakeProcessor())
        with self.assertRaises(OSError):
            interrupted.process_path(source)

        next_settings = Settings(str(self.input), str(Path(self.temp.name) / "new-output"),
                                 str(Path(self.temp.name) / "new-archive"))
        watcher = FolderWatcher(next_settings, self.state, lambda _: None, FakeProcessor())
        output, archive = watcher.process_path(source)
        self.assertEqual(output.parent, Path(next_settings.output))
        self.assertEqual(archive.read_bytes(), original)
        self.assertFalse(source.exists())


if __name__ == "__main__":
    unittest.main()
