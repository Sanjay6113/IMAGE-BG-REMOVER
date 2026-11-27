"""Human segmentation and green prop removal."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps


MODEL_NAME = "u2net_human_seg.onnx"
SUPPORTED_EXTENSIONS = {".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".webp"}
MAX_PIXELS = 25_000_000


def bundled_model_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "models" / MODEL_NAME


class PersonProcessor:
    def __init__(self, model_path: Path | None = None):
        self.model_path = model_path or bundled_model_path()
        self._session: ort.InferenceSession | None = None

    def _load_session(self) -> ort.InferenceSession:
        if self._session is None:
            if not self.model_path.is_file():
                raise FileNotFoundError(f"Offline model is missing: {self.model_path}")
            options = ort.SessionOptions()
            options.intra_op_num_threads = min(4, __import__("os").cpu_count() or 1)
            options.inter_op_num_threads = 1
            self._session = ort.InferenceSession(
                str(self.model_path), sess_options=options, providers=["CPUExecutionProvider"]
            )
        return self._session

    @staticmethod
    def _infer(image: Image.Image, session: ort.InferenceSession) -> np.ndarray:
        resized = image.resize((320, 320), Image.Resampling.LANCZOS)
        pixels = np.asarray(resized, dtype=np.float32)
        pixels /= max(float(pixels.max()), 1.0)
        mean = np.array((0.485, 0.456, 0.406), dtype=np.float32)
        std = np.array((0.229, 0.224, 0.225), dtype=np.float32)
        tensor = ((pixels - mean) / std).transpose(2, 0, 1)[None, ...]
        output = session.run(None, {session.get_inputs()[0].name: tensor})[0]
        prediction = np.squeeze(output[0, 0]).astype(np.float32)
        low, high = float(prediction.min()), float(prediction.max())
        if high <= low:
            raise ValueError("No person detected")
        return (prediction - low) / (high - low)

    def render(self, source: bytes, target: Path, green_strength: int = 50) -> tuple[int, int]:
        if not 1 <= green_strength <= 100:
            raise ValueError("Green sensitivity must be between 1 and 100")
        from io import BytesIO

        with Image.open(BytesIO(source)) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise ValueError("Image exceeds the 25 megapixel safety limit")
            image = ImageOps.exif_transpose(opened).convert("RGB")

        session = self._load_session()
        prediction = self._infer(image, session)
        if np.count_nonzero(prediction > 0.5) < 100:
            raise ValueError("No person detected")

        matte = Image.fromarray(np.uint8(np.clip(prediction * 255, 0, 255)))
        matte = matte.resize(image.size, Image.Resampling.LANCZOS)
        # Small people become very small at 320px. Re-run around the detected
        # group so faces, hands, and feet get more model resolution.
        ys, xs = np.where(prediction > 0.5)
        x1, x2 = int(xs.min() * image.width / 320), int((xs.max() + 1) * image.width / 320)
        y1, y2 = int(ys.min() * image.height / 320), int((ys.max() + 1) * image.height / 320)
        box_w, box_h = x2 - x1, y2 - y1
        if box_w < image.width * 0.65 and box_h < image.height * 0.65:
            pad_x, pad_y = int(box_w * 0.4), int(box_h * 0.4)
            crop_box = (max(0, x1 - pad_x), max(0, y1 - pad_y),
                        min(image.width, x2 + pad_x), min(image.height, y2 + pad_y))
            crop = image.crop(crop_box)
            refined = self._infer(crop, session)
            if np.count_nonzero(refined > 0.5) >= 100:
                refined_matte = Image.fromarray(np.uint8(np.clip(refined * 255, 0, 255)))
                refined_matte = refined_matte.resize(crop.size, Image.Resampling.LANCZOS)
                # The crop has more detail than the whole-image pass. Replace its
                # coarse estimate; taking the maximum restores coarse background
                # false positives that the refined pass correctly rejected.
                matte.paste(refined_matte, crop_box[:2])
        alpha = np.asarray(matte, dtype=np.float32) / 255.0
        # Weak model confidence is background haze, especially after enlarging a
        # 320px mask to a full-size photo. Keep a soft transition at real edges.
        alpha = np.clip((alpha - 0.18) / 0.72, 0.0, 1.0)

        rgb = np.asarray(image, dtype=np.uint8)
        rgba = np.empty((image.height, image.width, 4), dtype=np.uint8)
        kept = 0
        lower = 35.0 - 0.34 * green_strength
        for top in range(0, image.height, 512):
            bottom = min(image.height, top + 512)
            block = rgb[top:bottom].astype(np.float32)
            red, green, blue = block[:, :, 0], block[:, :, 1], block[:, :, 2]
            excess = green - np.maximum(red, blue)
            transition = np.clip((excess - lower) / 20.0, 0.0, 1.0)
            green_removal = transition * transition * (3.0 - 2.0 * transition)
            block_alpha = alpha[top:bottom] * (1.0 - green_removal)
            kept += int(np.count_nonzero(block_alpha > 0.5))
            # Reduce green fringing on remaining semi-transparent edges.
            edge = (block_alpha > 0.0) & (block_alpha < 0.95) & (excess > 8)
            block[:, :, 1] = np.where(edge, np.minimum(green, np.maximum(red, blue) + 8), green)
            rgba[top:bottom, :, :3] = block.astype(np.uint8)
            rgba[top:bottom, :, 3] = np.uint8(np.rint(block_alpha * 255))
        if kept < max(100, image.width * image.height // 2000):
            raise ValueError("No usable person cutout detected")
        Image.fromarray(rgba).save(target, format="PNG", optimize=True)
        return image.size
