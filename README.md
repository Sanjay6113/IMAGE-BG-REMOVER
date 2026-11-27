# BG Remover

Offline Windows application that watches an Input folder, keeps all detected people, removes the room and visible green props, and saves full-size transparent PNGs to Output. Successfully processed originals are copied and verified in Archive before being removed from Input.

## Use

1. Run `BG-Remover-Setup.exe` from `installer-output` and launch BG Remover.
2. Choose separate, non-nested Input, Output, and Archive folders. The defaults are under `Pictures\BG Remover`.
3. Click **Start Watching**. Existing images and newly added files are processed while the window remains open.
4. Click **Stop** or close the window to finish the current image safely.

Supported inputs: JPEG, JFIF, PNG, BMP, and WebP. Outputs are transparent PNG files with the original canvas dimensions (after EXIF orientation). Hidden body parts behind green props are not reconstructed. A higher Green sensitivity removes more green, including possible green clothing.

Errors remain in Input and retry with backoff. Activity and counts are shown in the window. Settings and recovery records are stored in `%LOCALAPPDATA%\BG Remover`. Existing Green Remover folder settings are loaded on first launch.

## Build

On Windows x64 with Python 3.11 and Inno Setup, create a virtual environment with `python -m venv .venv`, install `requirements-build.txt` into it, then run `powershell -ExecutionPolicy Bypass -File .\build.ps1`. The build downloads and verifies the human segmentation ONNX model once, then bundles it inside an offline app and installer. `-SkipInstaller` builds only the portable application folder in `dist\BG Remover`.

## Third-party components

- U²-Net human segmentation model: https://github.com/xuebinqin/U-2-Net (Apache 2.0 source; pre-trained model distributed by rembg). The model checksum is verified against the value published in rembg's model definition.
- ONNX Runtime: https://github.com/microsoft/onnxruntime (MIT).
- Pillow: https://python-pillow.github.io/ (HPND).
- NumPy: https://numpy.org/ (BSD-3-Clause).
