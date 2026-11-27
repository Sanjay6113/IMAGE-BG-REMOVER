"""Small Windows desktop interface for the folder watcher."""

from __future__ import annotations

import json
import os
import queue
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from .workflow import Event, FolderWatcher, Settings, _atomic_json, validate_settings


APP_DATA = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "BG Remover"
SETTINGS_PATH = APP_DATA / "settings.json"
LEGACY_SETTINGS_PATH = APP_DATA.parent / "Green Remover" / "settings.json"


def _default_settings() -> Settings:
    base = Path.home() / "Pictures" / "BG Remover"
    return Settings(str(base / "Input"), str(base / "Output"), str(base / "Archive"))


def _load_settings() -> Settings:
    try:
        path = SETTINGS_PATH if SETTINGS_PATH.is_file() else LEGACY_SETTINGS_PATH
        data = json.loads(path.read_text(encoding="utf-8"))
        return Settings(str(data["input"]), str(data["output"]), str(data["archive"]),
                        max(1, min(100, int(data.get("green_strength", 50)))))
    except (OSError, ValueError, TypeError, KeyError):
        return _default_settings()


class BGRemoverApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title("BG Remover")
        self.root.geometry("760x550")
        self.root.minsize(680, 480)
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.events: queue.Queue[Event] = queue.Queue()
        self.watcher: FolderWatcher | None = None
        self.closing = False
        self.processed = 0
        self.failed = 0
        settings = _load_settings()
        self.input_var = tk.StringVar(value=settings.input)
        self.output_var = tk.StringVar(value=settings.output)
        self.archive_var = tk.StringVar(value=settings.archive)
        self.strength_var = tk.DoubleVar(value=settings.green_strength)
        self.status_var = tk.StringVar(value="Idle")
        self.count_var = tk.StringVar(value="Processed: 0    Failed: 0")
        self._build()
        self.root.after(100, self._drain_events)

    def _build(self) -> None:
        style = ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        frame = ttk.Frame(self.root, padding=20)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(8, weight=1)

        ttk.Label(frame, text="BG Remover", font=("Segoe UI", 20, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 5)
        )
        ttk.Label(frame, text="Keep people, remove the room and visible green props. Output is a transparent PNG.",
                  wraplength=680).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 16))

        for row, label, variable in ((2, "Input", self.input_var),
                                     (3, "Output", self.output_var),
                                     (4, "Archive", self.archive_var)):
            ttk.Label(frame, text=label, width=9).grid(row=row, column=0, sticky="w", pady=5)
            ttk.Entry(frame, textvariable=variable).grid(row=row, column=1, sticky="ew", padx=(0, 8), pady=5)
            ttk.Button(frame, text="Browse…", command=lambda v=variable: self._browse(v)).grid(
                row=row, column=2, pady=5
            )

        sensitivity = ttk.Frame(frame)
        sensitivity.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(17, 6))
        sensitivity.columnconfigure(1, weight=1)
        ttk.Label(sensitivity, text="Green sensitivity").grid(row=0, column=0, sticky="w")
        ttk.Scale(sensitivity, from_=1, to=100, variable=self.strength_var,
                  command=self._show_strength).grid(row=0, column=1, sticky="ew", padx=12)
        self.strength_label = ttk.Label(sensitivity, text=str(self.strength_var.get()), width=4)
        self.strength_label.grid(row=0, column=2, sticky="e")
        ttk.Label(frame, text="Higher values remove more green and may affect green clothing.",
                  foreground="#555555").grid(row=6, column=0, columnspan=3, sticky="w")

        controls = ttk.Frame(frame)
        controls.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(17, 12))
        self.start_button = ttk.Button(controls, text="Start Watching", command=self._start)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(controls, text="Stop", command=self._stop, state="disabled")
        self.stop_button.pack(side="left", padx=(8, 0))
        ttk.Button(controls, text="Open Output", command=self._open_output).pack(side="left", padx=(8, 0))

        log_frame = ttk.LabelFrame(frame, text="Activity", padding=8)
        log_frame.grid(row=8, column=0, columnspan=3, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log = scrolledtext.ScrolledText(log_frame, state="disabled", wrap="word", font=("Consolas", 10))
        self.log.grid(row=0, column=0, sticky="nsew")
        ttk.Label(frame, textvariable=self.status_var).grid(row=9, column=0, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(frame, textvariable=self.count_var).grid(row=9, column=2, sticky="e", pady=(10, 0))

    def _show_strength(self, value: str) -> None:
        self.strength_label.configure(text=str(round(float(value))))

    def _browse(self, variable: tk.StringVar) -> None:
        selection = filedialog.askdirectory(initialdir=variable.get() or str(Path.home()))
        if selection:
            variable.set(selection)

    def _start(self) -> None:
        try:
            proposed = Settings(self.input_var.get(), self.output_var.get(), self.archive_var.get(),
                                round(self.strength_var.get()))
            # The app's default Input is created on first use; custom missing Inputs are reported.
            default_input = Path(_default_settings().input)
            if Path(proposed.input).expanduser() == default_input:
                default_input.mkdir(parents=True, exist_ok=True)
            settings = validate_settings(proposed)
            _atomic_json(SETTINGS_PATH, settings.__dict__)
            self.watcher = FolderWatcher(settings, APP_DATA, self.events.put)
            self.watcher.start()
        except Exception as error:
            messagebox.showerror("Cannot start", str(error))
            return
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.status_var.set("Watching")

    def _stop(self) -> None:
        if self.watcher:
            self.watcher.stop()
            self.stop_button.configure(state="disabled")
            self.status_var.set("Stopping after current image…")

    def _close(self) -> None:
        self.closing = True
        if self.watcher and self.watcher.is_alive():
            self._stop()
            self.root.after(100, self._finish_close)
        else:
            self.root.destroy()

    def _finish_close(self) -> None:
        if self.watcher and self.watcher.is_alive():
            self.root.after(100, self._finish_close)
        else:
            self.root.destroy()

    def _open_output(self) -> None:
        path = Path(self.output_var.get()).expanduser()
        if path.is_dir():
            os.startfile(path)
        else:
            messagebox.showinfo("Output folder", "The Output folder does not exist yet. Start watching to create it.")

    def _drain_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                self._log(event.message)
                if event.kind == "processed":
                    self.processed += 1
                    self.status_var.set("Watching")
                elif event.kind == "error":
                    self.failed += 1
                    self.status_var.set("Watching — check Activity")
                elif event.kind == "processing":
                    self.status_var.set("Processing image…")
                elif event.kind == "stopped":
                    self.status_var.set("Stopped")
                    if not self.closing:
                        self.start_button.configure(state="normal")
                self.count_var.set(f"Processed: {self.processed}    Failed: {self.failed}")
        except queue.Empty:
            pass
        if not self.closing:
            self.root.after(100, self._drain_events)

    def _log(self, message: str) -> None:
        from datetime import datetime
        self.log.configure(state="normal")
        self.log.insert("end", f"{datetime.now():%H:%M:%S}  {message}\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    mutex = None
    if os.name == "nt":
        import ctypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        kernel.CreateMutexW.restype = ctypes.c_void_p
        mutex = kernel.CreateMutexW(None, 0, "Local\\GreenRemoverWatcher")
        if not mutex:
            raise OSError(ctypes.get_last_error(), "Could not start BG Remover")
        if ctypes.get_last_error() == 183:
            dialog = tk.Tk()
            dialog.withdraw()
            messagebox.showinfo("BG Remover", "BG Remover is already running.")
            dialog.destroy()
            kernel.CloseHandle(ctypes.c_void_p(mutex))
            return
    try:
        BGRemoverApp().run()
    finally:
        if mutex is not None:
            kernel.CloseHandle(ctypes.c_void_p(mutex))


if __name__ == "__main__":
    main()
