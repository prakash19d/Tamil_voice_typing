from __future__ import annotations

import json
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import sounddevice as sd

import model_setup
import text_tools
from voice_engine import VoiceEngine

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config.json"

DEFAULT_CONFIG = {
    "model": model_setup.DEFAULT_MODEL,
    "device": None,
    "hotkey": "<ctrl>+<alt>+t",
    "silence_ms": 900,
    "sensitivity": 1.0,
    "auto_insert": True,
    "minimize_while_dictating": True,
    "add_space": True,
    "restore_clipboard": True,
}

STATUS_LABELS = {
    "idle": "Ready",
    "loading": "Loading model...",
    "listening": "Listening...",
    "transcribing": "Transcribing...",
}


def load_config() -> dict:
    config = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.is_file():
        try:
            config.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    return config


def save_config(config: dict) -> None:
    try:
        CONFIG_FILE.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


class TamilVoiceTyper:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.config = load_config()
        self.events: queue.Queue[tuple] = queue.Queue()
        self.engine: VoiceEngine | None = None
        self.hotkey_listener = None
        self.active = False
        self.target_hwnd: int | None = None
        self.target_title = ""
        self.model_downloading = False

        self.root.title("Tamil Voice Typer - Offline")
        self.root.geometry("760x640")
        self.root.minsize(640, 540)
        self.root.configure(bg="#f4f6f9")

        self.status_var = tk.StringVar(value="Ready")
        self.hotkey_var = tk.StringVar(value=text_tools.normalize_hotkey(self.config["hotkey"]))
        self.target_var = tk.StringVar(value="No external window selected")
        self.info_var = tk.StringVar()
        self.model_var = tk.StringVar(value=self.config["model"])
        self.silence_var = tk.IntVar(value=int(self.config["silence_ms"]))
        self.sensitivity_var = tk.DoubleVar(value=float(self.config["sensitivity"]))
        self.auto_insert_var = tk.BooleanVar(value=bool(self.config["auto_insert"]))
        self.minimize_var = tk.BooleanVar(value=bool(self.config["minimize_while_dictating"]))
        self.add_space_var = tk.BooleanVar(value=bool(self.config["add_space"]))
        self.restore_clipboard_var = tk.BooleanVar(value=bool(self.config["restore_clipboard"]))

        self._build_ui()
        self._populate_devices()
        self._start_hotkey_listener()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(60, self._poll_events)

        if not model_setup.is_model_ready(model_setup.model_path(self.config["model"])):
            self.root.after(300, self._prompt_model_download)

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass

        header = tk.Frame(self.root, bg="#1f3a5f", height=58)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(
            header,
            text="தமிழ் குரல் எழுத்து  |  Tamil Voice Typer",
            fg="white",
            bg="#1f3a5f",
            font=("Nirmala UI", 14, "bold"),
        ).pack(side="left", padx=16)
        tk.Label(
            header,
            text="OFFLINE",
            fg="#b8f0c8",
            bg="#1f3a5f",
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right", padx=16)

        top = ttk.Frame(self.root, padding=(14, 12, 14, 6))
        top.pack(fill="x")

        status_row = ttk.Frame(top)
        status_row.pack(fill="x", pady=(0, 10))
        self.status_badge = tk.Label(
            status_row,
            textvariable=self.status_var,
            fg="#1f3a5f",
            bg="#dde8f5",
            font=("Segoe UI", 10, "bold"),
            width=18,
            anchor="center",
        )
        self.status_badge.pack(side="left")
        ttk.Label(status_row, text="Mic level:").pack(side="left", padx=(14, 6))
        self.level = ttk.Progressbar(status_row, length=180, maximum=100, value=0)
        self.level.pack(side="left")
        self.hotkey_label = ttk.Label(status_row, text=f"Hotkey: {self.hotkey_var.get()}")
        self.hotkey_label.pack(side="right")

        buttons = ttk.Frame(top)
        buttons.pack(fill="x", pady=(0, 8))
        self.toggle_btn = ttk.Button(buttons, text="Start Dictation", command=self.toggle_dictation, width=20)
        self.toggle_btn.pack(side="left")
        ttk.Button(buttons, text="Copy", command=self.copy_transcript, width=8).pack(side="left", padx=(8, 0))
        ttk.Button(buttons, text="Clear", command=self.clear_transcript, width=8).pack(side="left", padx=(6, 0))
        ttk.Button(buttons, text="Save .txt", command=self.save_transcript, width=10).pack(side="left", padx=(6, 0))
        ttk.Label(buttons, textvariable=self.target_var, foreground="#556575").pack(side="right")

        settings = ttk.LabelFrame(top, text="Settings", padding=(10, 8))
        settings.pack(fill="x")

        row1 = ttk.Frame(settings)
        row1.pack(fill="x", pady=2)
        ttk.Label(row1, text="Model:").pack(side="left")
        self.model_combo = ttk.Combobox(
            row1,
            textvariable=self.model_var,
            values=list(model_setup.MODEL_REPOS),
            state="readonly",
            width=10,
        )
        self.model_combo.pack(side="left", padx=(4, 12))
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_change)
        ttk.Button(row1, text="Download", command=self.download_selected_model, width=11).pack(side="left")
        ttk.Label(row1, text="Microphone:").pack(side="left", padx=(14, 4))
        self.device_combo = ttk.Combobox(row1, state="readonly", width=44)
        self.device_combo.pack(side="left", fill="x", expand=True)
        self.device_combo.bind("<<ComboboxSelected>>", self._on_device_change)

        row2 = ttk.Frame(settings)
        row2.pack(fill="x", pady=4)
        ttk.Checkbutton(
            row2,
            text="Type into focused app",
            variable=self.auto_insert_var,
            command=self._on_option_change,
        ).pack(side="left")
        ttk.Checkbutton(
            row2,
            text="Minimize while dictating",
            variable=self.minimize_var,
            command=self._on_option_change,
        ).pack(side="left", padx=(12, 0))
        ttk.Checkbutton(
            row2,
            text="Space after phrase",
            variable=self.add_space_var,
            command=self._on_option_change,
        ).pack(side="left", padx=(12, 0))
        ttk.Checkbutton(
            row2,
            text="Restore clipboard",
            variable=self.restore_clipboard_var,
            command=self._on_option_change,
        ).pack(side="left", padx=(12, 0))

        row3 = ttk.Frame(settings)
        row3.pack(fill="x", pady=2)
        ttk.Label(row3, text="Silence (ms):").pack(side="left")
        self.silence_scale = tk.Scale(
            row3,
            from_=400,
            to=2000,
            resolution=100,
            orient="horizontal",
            variable=self.silence_var,
            length=140,
            showvalue=True,
            command=lambda _: self._on_option_change(),
        )
        self.silence_scale.pack(side="left", padx=(4, 14))
        ttk.Label(row3, text="Sensitivity:").pack(side="left")
        self.sensitivity_scale = tk.Scale(
            row3,
            from_=0.5,
            to=2.0,
            resolution=0.1,
            orient="horizontal",
            variable=self.sensitivity_var,
            length=140,
            showvalue=True,
            command=lambda _: self._on_option_change(),
        )
        self.sensitivity_scale.pack(side="left", padx=(4, 14))
        ttk.Label(row3, text="Hotkey:").pack(side="left")
        self.hotkey_entry = ttk.Entry(row3, width=18)
        self.hotkey_entry.insert(0, self.hotkey_var.get())
        self.hotkey_entry.pack(side="left", padx=(4, 4))
        ttk.Button(row3, text="Apply", command=self._apply_hotkey, width=7).pack(side="left")

        editor_frame = ttk.LabelFrame(self.root, text="Transcript", padding=(8, 6))
        editor_frame.pack(fill="both", expand=True, padx=14, pady=(4, 8))
        self.text = tk.Text(
            editor_frame,
            wrap="word",
            font=("Nirmala UI", 12),
            bg="white",
            fg="#1a2433",
            relief="flat",
            undo=True,
            spacing1=3,
            spacing3=3,
        )
        scroll = ttk.Scrollbar(editor_frame, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        footer = ttk.Frame(self.root, padding=(14, 0, 14, 8))
        footer.pack(fill="x")
        ttk.Label(footer, textvariable=self.info_var, foreground="#556575").pack(side="left")
        ttk.Label(footer, text="Speak Tamil - text appears in your active app").pack(side="right")

        self._set_status("idle")
        self._update_info()

    def _populate_devices(self) -> None:
        devices = sd.query_devices()
        inputs = [
            (i, d["name"])
            for i, d in enumerate(devices)
            if d["max_input_channels"] > 0
        ]
        self.input_devices = inputs
        names = [f"{i}: {name}" for i, name in inputs]
        self.device_combo["values"] = names
        configured = self.config.get("device")
        selected = 0
        for idx, (device_id, _) in enumerate(inputs):
            if device_id == configured:
                selected = idx
                break
        self.device_combo.current(selected)

    def _set_status(self, status: str) -> None:
        self.status_var.set(STATUS_LABELS.get(status, status))
        colors = {
            "idle": ("#1f3a5f", "#dde8f5"),
            "loading": ("#7a4b00", "#fff0cc"),
            "listening": ("#0d6b32", "#d6f5df"),
            "transcribing": ("#7a3b00", "#ffe4cc"),
        }
        fg, bg = colors.get(status, ("#1f3a5f", "#dde8f5"))
        self.status_badge.configure(fg=fg, bg=bg)
        self.toggle_btn.configure(text="Stop Dictation" if self.active else "Start Dictation")

    def _update_info(self) -> None:
        path = model_setup.model_path(self.config["model"])
        state = "ready" if model_setup.is_model_ready(path) else "not downloaded"
        self.info_var.set(f"Model: {self.config['model']} ({state}) - {path}")

    def _prompt_model_download(self) -> None:
        answer = messagebox.askyesno(
            "Offline model needed",
            f"The '{self.config['model']}' Whisper model is not downloaded yet.\n\n"
            "Download it now (one-time setup, requires internet). After this, the app works completely offline.",
        )
        if answer:
            self.download_selected_model()

    def download_selected_model(self) -> None:
        if self.model_downloading or self.active:
            return
        name = self.model_var.get()
        self.model_downloading = True
        self._set_status("loading")
        self.info_var.set(f"Downloading '{name}' model... please wait")

        def worker() -> None:
            try:
                path = model_setup.download_model(name)
                self.events.put(("downloaded", str(path)))
            except Exception as exc:
                self.events.put(("error", f"Model download failed: {exc}"))
            finally:
                self.model_downloading = False

        threading.Thread(target=worker, daemon=True).start()

    def _start_hotkey_listener(self) -> None:
        self._stop_hotkey_listener()
        try:
            hotkey = text_tools.normalize_hotkey(self.config["hotkey"])
            self.hotkey_var.set(hotkey)
            from pynput import keyboard

            listener = keyboard.GlobalHotKeys({hotkey: self._on_hotkey_pressed})
            listener.start()
            self.hotkey_listener = listener
        except Exception as exc:
            self.hotkey_listener = None
            self.info_var.set(f"Hotkey unavailable: {exc}")

    def _stop_hotkey_listener(self) -> None:
        if self.hotkey_listener is not None:
            try:
                self.hotkey_listener.stop()
            except Exception:
                pass
            self.hotkey_listener = None

    def _on_hotkey_pressed(self) -> None:
        self.events.put(("toggle",))

    def _apply_hotkey(self) -> None:
        try:
            normalized = text_tools.normalize_hotkey(self.hotkey_entry.get())
        except ValueError as exc:
            messagebox.showerror("Invalid hotkey", str(exc))
            return
        self.config["hotkey"] = normalized
        self.hotkey_entry.delete(0, tk.END)
        self.hotkey_entry.insert(0, normalized)
        save_config(self.config)
        self._start_hotkey_listener()
        self.hotkey_label.configure(text=f"Hotkey: {normalized}")

    def _on_model_change(self, _event=None) -> None:
        self.config["model"] = self.model_var.get()
        save_config(self.config)
        self._update_info()
        if self.active:
            messagebox.showinfo("Restart needed", "Stop and start dictation to use the new model.")

    def _on_device_change(self, _event=None) -> None:
        selection = self.device_combo.current()
        if 0 <= selection < len(self.input_devices):
            self.config["device"] = self.input_devices[selection][0]
            save_config(self.config)

    def _on_option_change(self) -> None:
        self.config.update(
            {
                "silence_ms": int(self.silence_var.get()),
                "sensitivity": float(self.sensitivity_var.get()),
                "auto_insert": bool(self.auto_insert_var.get()),
                "minimize_while_dictating": bool(self.minimize_var.get()),
                "add_space": bool(self.add_space_var.get()),
                "restore_clipboard": bool(self.restore_clipboard_var.get()),
            }
        )
        save_config(self.config)

    def toggle_dictation(self) -> None:
        if self.active:
            self.stop_dictation()
        else:
            self.start_dictation()

    def start_dictation(self) -> None:
        if self.active or self.model_downloading:
            return
        name = self.config["model"]
        path = model_setup.model_path(name)
        if not model_setup.is_model_ready(path):
            self._prompt_model_download()
            return
        if not self.input_devices:
            messagebox.showerror("No microphone", "No input audio device was found.")
            return

        our_hwnd = text_tools.root_window(self.root.winfo_id())
        foreground = text_tools.get_foreground_window()
        if foreground and foreground != our_hwnd:
            self.target_hwnd = foreground
            self.target_title = text_tools.window_title(foreground) or "External window"
        else:
            self.target_hwnd = None
            self.target_title = "This window"
        self.target_var.set(f"Target: {self.target_title[:38]}")

        if self.config["auto_insert"] and self.config["minimize_while_dictating"] and self.target_hwnd:
            self.root.withdraw()
            text_tools.bring_to_front(self.target_hwnd)

        self.active = True
        self._set_status("loading")
        self.toggle_btn.configure(state="disabled")

        def worker() -> None:
            try:
                device = self.config["device"]
                engine = VoiceEngine(
                    model_path=path,
                    device=device,
                    silence_ms=int(self.config["silence_ms"]),
                    sensitivity=float(self.config["sensitivity"]),
                    on_level=lambda value: self.events.put(("level", value)),
                    on_status=lambda status: self.events.put(("status", status)),
                    on_text=lambda text: self.events.put(("text", text)),
                    on_error=lambda msg: self.events.put(("error", msg)),
                )
                engine.load_model()
                engine.start()
                self.events.put(("engine", engine))
            except Exception as exc:
                self.events.put(("error", f"Could not start dictation: {exc}"))
                self.events.put(("start_failed",))

        threading.Thread(target=worker, daemon=True).start()

    def stop_dictation(self) -> None:
        if not self.active:
            return
        self.active = False
        self.toggle_btn.configure(state="normal")
        self._set_status("idle")
        engine = self.engine
        self.engine = None
        if engine is not None:
            threading.Thread(target=engine.stop, daemon=True).start()
        if self.root.state() == "withdrawn":
            self.root.deiconify()
        if self.target_hwnd:
            text_tools.bring_to_front(self.target_hwnd)
        self.target_var.set("No external window selected")
        self.target_hwnd = None
        self.target_title = ""

    def _insert_text(self, text: str) -> None:
        suffix = " " if self.config["add_space"] else ""
        self.text.insert(tk.END, text + suffix)
        self.text.see(tk.END)
        if not self.config["auto_insert"]:
            return
        our_hwnd = text_tools.root_window(self.root.winfo_id())
        foreground = text_tools.get_foreground_window()
        if foreground == our_hwnd and self.target_hwnd:
            text_tools.bring_to_front(self.target_hwnd)
            foreground = text_tools.get_foreground_window()
        if foreground and foreground != our_hwnd:
            text_tools.paste_text(
                text + suffix,
                hwnd=foreground,
                restore_clipboard=bool(self.config["restore_clipboard"]),
            )

    def _poll_events(self) -> None:
        try:
            while True:
                kind, *payload = self.events.get_nowait()
                if kind == "level":
                    self.level["value"] = int(float(payload[0]) * 100)
                elif kind == "status":
                    if not self.active:
                        continue
                    self._set_status(payload[0])
                elif kind == "text":
                    if self.active:
                        self._insert_text(str(payload[0]))
                elif kind == "engine":
                    self.engine = payload[0]
                    self.toggle_btn.configure(state="normal")
                elif kind == "start_failed":
                    self.active = False
                    self.toggle_btn.configure(state="normal")
                    self._set_status("idle")
                    if self.root.state() == "withdrawn":
                        self.root.deiconify()
                elif kind == "downloaded":
                    self._update_info()
                    self._set_status("idle")
                    messagebox.showinfo("Model ready", f"Model downloaded to:\n{payload[0]}")
                elif kind == "error":
                    self._set_status("idle")
                    self.info_var.set(str(payload[0]))
                elif kind == "toggle":
                    self.toggle_dictation()
        except queue.Empty:
            pass
        self.root.after(60, self._poll_events)

    def copy_transcript(self) -> None:
        content = self.text.get("1.0", tk.END).strip()
        if content:
            self.root.clipboard_clear()
            self.root.clipboard_append(content)
            self.info_var.set("Transcript copied to clipboard")

    def clear_transcript(self) -> None:
        self.text.delete("1.0", tk.END)

    def save_transcript(self) -> None:
        content = self.text.get("1.0", tk.END).strip()
        if not content:
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Text files", "*.txt")],
            initialfile="tamil_transcript.txt",
        )
        if path:
            Path(path).write_text(content, encoding="utf-8")
            self.info_var.set(f"Saved to {path}")

    def on_close(self) -> None:
        self.active = False
        self._stop_hotkey_listener()
        if self.engine is not None:
            self.engine.stop()
        save_config(self.config)
        self.root.destroy()


def main() -> None:
    try:
        root = tk.Tk()
        TamilVoiceTyper(root)
        root.mainloop()
    except Exception as exc:
        import traceback

        details = traceback.format_exc()
        (BASE_DIR / "error.log").write_text(details, encoding="utf-8")
        try:
            messagebox.showerror("Tamil Voice Typer error", f"{exc}\n\nDetails saved to error.log")
        except Exception:
            pass


if __name__ == "__main__":
    main()
