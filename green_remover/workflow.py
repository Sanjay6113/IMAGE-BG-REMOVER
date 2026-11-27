"""Safe, resumable folder processing. Only top-level image files are watched."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from PIL import Image

from .processing import PersonProcessor, SUPPORTED_EXTENSIONS


@dataclass
class Settings:
    input: str
    output: str
    archive: str
    green_strength: int = 50


@dataclass
class Event:
    message: str
    kind: str = "info"  # info, processed, error, stopped


def _is_within(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath((str(path), str(root))).lower() == str(root).lower()
    except ValueError:
        return False


def validate_settings(settings: Settings) -> Settings:
    if not 1 <= settings.green_strength <= 100:
        raise ValueError("Green sensitivity must be from 1 to 100")
    if not all((settings.input.strip(), settings.output.strip(), settings.archive.strip())):
        raise ValueError("Choose Input, Output, and Archive folders")
    folders = [Path(p).expanduser().resolve() for p in (settings.input, settings.output, settings.archive)]
    if not folders[0].is_dir():
        raise ValueError("Input folder does not exist")
    for index, folder in enumerate(folders):
        for other in folders[index + 1 :]:
            if _is_within(folder, other) or _is_within(other, folder):
                raise ValueError("Input, Output, and Archive must be separate, non-nested folders")
    for folder in folders[1:]:
        folder.mkdir(parents=True, exist_ok=True)
    return Settings(*(str(folder) for folder in folders), green_strength=settings.green_strength)


def _exclusive_read(path: Path) -> bytes:
    """Reject files still held open by a copier or editor on Windows."""
    if os.name != "nt":
        return path.read_bytes()
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel.CreateFileW
    create_file.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong,
                            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
    create_file.restype = ctypes.c_void_p
    handle = create_file(str(path), 0x80000000, 0, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_last_error(), f"File is still in use: {path.name}")
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY)
    except Exception:
        kernel.CloseHandle(ctypes.c_void_p(handle))
        raise
    with os.fdopen(descriptor, "rb") as source:
        return source.read()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unique_path(folder: Path, stem: str, suffix: str) -> Path:
    candidate = folder / (stem + suffix)
    sequence = 1
    while candidate.exists():
        candidate = folder / f"{stem}_{sequence:03d}{suffix}"
        sequence += 1
    return candidate


def _atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + os.urandom(4).hex() + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class FolderWatcher:
    def __init__(self, settings: Settings, state_directory: Path,
                 emit: Callable[[Event], None], processor: PersonProcessor | None = None):
        self.settings = validate_settings(settings)
        self.state_directory = state_directory
        self.jobs = state_directory / "jobs"
        self.jobs.mkdir(parents=True, exist_ok=True)
        self.emit = emit
        self.processor = processor or PersonProcessor()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._observed: dict[Path, tuple[int, int, float]] = {}
        self._retry: dict[Path, tuple[tuple[int, int], int, float]] = {}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            raise RuntimeError("Watcher is already running")
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="BGRemoverWatcher", daemon=False)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def is_alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _run(self) -> None:
        self.emit(Event("Watching Input folder"))
        self._recover_completed_jobs()
        while not self._stop.is_set():
            try:
                self.scan_once()
            except (OSError, PermissionError) as error:
                self.emit(Event(f"Input scan failed: {error}", "error"))
            self._stop.wait(1.0)
        self.emit(Event("Stopped after current image", "stopped"))

    def _recover_completed_jobs(self) -> None:
        for journal in self.jobs.glob("*.json"):
            try:
                record = json.loads(journal.read_text(encoding="utf-8"))
                if Path(record["source"]).exists():
                    continue
                output, archive = Path(record["output"]), Path(record["archive"])
                if (output.is_file() and archive.is_file()
                        and record.get("output_hash") == _hash_file(output)
                        and record["source_hash"] == _hash_file(archive)):
                    journal.unlink()
            except (OSError, ValueError, KeyError, TypeError):
                self.emit(Event(f"Could not inspect recovery record {journal.name}", "error"))

    def scan_once(self) -> None:
        now = time.monotonic()
        found: set[Path] = set()
        for path in Path(self.settings.input).iterdir():
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            found.add(path)
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            signature = (stat.st_size, stat.st_mtime_ns)
            previous = self._observed.get(path)
            if previous is None or previous[:2] != signature:
                self._observed[path] = (*signature, now)
                self._retry.pop(path, None)
                continue
            if now - previous[2] < 2.0:
                continue
            retry = self._retry.get(path)
            if retry and retry[0] == signature and now < retry[2]:
                continue
            if self._stop.is_set():
                break
            try:
                self.emit(Event(f"Processing {path.name}", "processing"))
                output, archive = self.process_path(path)
                self._retry.pop(path, None)
                self._observed.pop(path, None)
                self.emit(Event(f"Processed {path.name} -> {output.name}; original -> {archive.name}", "processed"))
            except FileNotFoundError:
                self._observed.pop(path, None)
            except Exception as error:
                count = retry[1] + 1 if retry and retry[0] == signature else 1
                delay = min(300, 2 ** min(count, 8))
                self._retry[path] = (signature, count, now + delay)
                self.emit(Event(f"Failed {path.name}: {error} (retry in {delay}s)", "error"))
        for path in set(self._observed) - found:
            self._observed.pop(path, None)
            self._retry.pop(path, None)

    def process_path(self, path: Path) -> tuple[Path, Path]:
        path = path.resolve()
        if path.parent != Path(self.settings.input):
            raise ValueError("Source is outside Input")
        source = _exclusive_read(path)
        source_hash = _sha256(source)
        job_key = "\0".join((str(path).lower(), source_hash,
                             self.settings.output.lower(), self.settings.archive.lower()))
        job_id = hashlib.sha256(job_key.encode("utf-8")).hexdigest()
        journal = self.jobs / f"{job_id}.json"
        if journal.exists():
            record = json.loads(journal.read_text(encoding="utf-8"))
            if record.get("source_hash") != source_hash or record.get("source") != str(path):
                raise ValueError("Recovery record does not match source")
        else:
            record = {
                "source": str(path), "source_hash": source_hash,
                "output": str(_unique_path(Path(self.settings.output), path.stem, ".png")),
                "archive": str(_unique_path(Path(self.settings.archive), path.stem, path.suffix)),
                "output_hash": "", "stage": "rendering",
            }
            _atomic_json(journal, record)

        output, archive = Path(record["output"]), Path(record["archive"])
        if not _is_within(output, Path(self.settings.output)) or not _is_within(archive, Path(self.settings.archive)):
            raise ValueError("Recovery record contains an invalid destination")

        output_valid = (output.is_file() and bool(record["output_hash"])
                        and _hash_file(output) == record["output_hash"])
        if not output_valid:
            if output.exists():
                output = _unique_path(Path(self.settings.output), path.stem, ".png")
                record["output"] = str(output)
                record["output_hash"] = ""
                _atomic_json(journal, record)
            temporary = self._new_temporary(output.parent)
            try:
                self.processor.render(source, temporary, self.settings.green_strength)
                with Image.open(temporary) as result:
                    result.verify()
                if _sha256(_exclusive_read(path)) != source_hash:
                    raise OSError("Source changed during processing")
                record["output_hash"] = _hash_file(temporary)
                _atomic_json(journal, record)
                if output.exists():
                    output = _unique_path(Path(self.settings.output), path.stem, ".png")
                    record["output"] = str(output)
                    _atomic_json(journal, record)
                os.rename(temporary, output)
                record["stage"] = "output_committed"
                _atomic_json(journal, record)
            finally:
                temporary.unlink(missing_ok=True)

        if archive.is_file() and _hash_file(archive) != source_hash:
            archive = _unique_path(Path(self.settings.archive), path.stem, path.suffix)
            record["archive"] = str(archive)
            _atomic_json(journal, record)
        if not archive.is_file():
            if _sha256(_exclusive_read(path)) != source_hash:
                raise OSError("Source changed before archiving")
            temporary = self._new_temporary(archive.parent)
            try:
                with temporary.open("wb") as destination:
                    destination.write(source)
                    destination.flush()
                    os.fsync(destination.fileno())
                if _hash_file(temporary) != source_hash:
                    raise OSError("Archive copy verification failed")
                if _sha256(_exclusive_read(path)) != source_hash:
                    raise OSError("Source changed before archive commit")
                if archive.exists():
                    archive = _unique_path(Path(self.settings.archive), path.stem, path.suffix)
                    record["archive"] = str(archive)
                    _atomic_json(journal, record)
                os.rename(temporary, archive)
                source_stat = path.stat()
                os.utime(archive, ns=(source_stat.st_atime_ns, source_stat.st_mtime_ns))
                record["stage"] = "archive_committed"
                _atomic_json(journal, record)
            finally:
                temporary.unlink(missing_ok=True)
        if _hash_file(archive) != source_hash or _hash_file(output) != record["output_hash"]:
            raise OSError("Output or archive failed final verification")
        if _sha256(_exclusive_read(path)) != source_hash:
            raise OSError("Source changed before removal")
        path.unlink()
        journal.unlink(missing_ok=True)
        return output, archive

    @staticmethod
    def _new_temporary(folder: Path) -> Path:
        descriptor, name = tempfile.mkstemp(prefix=".bg-remover-", suffix=".tmp", dir=folder)
        os.close(descriptor)
        return Path(name)
