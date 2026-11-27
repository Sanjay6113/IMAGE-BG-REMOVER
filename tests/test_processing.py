from __future__ import annotations

import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from green_remover.processing import PersonProcessor


class FakeSession:
    def get_inputs(self):
        return [SimpleNamespace(name="input")]

    def run(self, _outputs, _inputs):
        mask = np.zeros((1, 1, 320, 320), dtype=np.float32)
        mask[:, :, 20:300, 20:300] = 1.0
        return [mask]


class RefinementSession(FakeSession):
    def __init__(self):
        self.calls = 0

    def run(self, _outputs, _inputs):
        self.calls += 1
        mask = np.zeros((1, 1, 320, 320), dtype=np.float32)
        mask[:, :, 100:220, 100:220] = 1.0
        if self.calls == 1:
            mask[:, :, 110:150, 220:245] = 0.7  # coarse false positive
        return [mask]


class ProcessingTests(unittest.TestCase):
    def test_green_prop_becomes_transparent_and_red_subject_stays(self) -> None:
        image = Image.new("RGB", (100, 100), "#c90000")
        image.paste("#73df70", (50, 0, 100, 100))
        source = BytesIO()
        image.save(source, format="PNG")
        processor = PersonProcessor()
        processor._session = FakeSession()

        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "result.png"
            self.assertEqual(processor.render(source.getvalue(), target), (100, 100))
            with Image.open(target) as result:
                self.assertEqual(result.mode, "RGBA")
                self.assertEqual(result.size, image.size)
                self.assertGreater(result.getpixel((30, 50))[3], 245)
                self.assertLess(result.getpixel((70, 50))[3], 10)

    def test_refinement_removes_coarse_background_false_positive(self) -> None:
        image = Image.new("RGB", (320, 320), "#c90000")
        source = BytesIO()
        image.save(source, format="PNG")
        processor = PersonProcessor()
        processor._session = RefinementSession()

        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "result.png"
            processor.render(source.getvalue(), target)
            with Image.open(target) as result:
                self.assertGreater(result.getpixel((160, 160))[3], 245)
                self.assertEqual(result.getpixel((232, 130))[3], 0)


if __name__ == "__main__":
    unittest.main()
