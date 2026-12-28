from __future__ import annotations

import logging
import queue
import threading
from collections import deque
from pathlib import Path
from typing import Callable

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel

logger = logging.getLogger("voice_engine")


class VoiceEngine:
    def __init__(
        self,
        model_path: str | Path,
        device: int | str | None = None,
        samplerate: int = 16000,
        blocksize: int = 320,
        silence_ms: int = 900,
        sensitivity: float = 1.0,
        max_utterance_s: float = 25.0,
        compute_type: str = "int8",
        on_level: Callable[[float], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_text: Callable[[str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.model_path = Path(model_path)
        self.device = device
        self.samplerate = samplerate
        self.blocksize = blocksize
        self.silence_ms = silence_ms
        self.sensitivity = sensitivity
        self.max_utterance_s = max_utterance_s
        self.compute_type = compute_type
        self.on_level = on_level
        self.on_status = on_status
        self.on_text = on_text
        self.on_error = on_error

        self._model: WhisperModel | None = None
        self._model_lock = threading.Lock()
        self._audio_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=200)
        self._speech_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=4)
        self._stream: sd.InputStream | None = None
        self._capture_thread: threading.Thread | None = None
        self._transcribe_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._running = False

        self._pre_roll: deque[np.ndarray] = deque(maxlen=6)
        self._chunks: list[np.ndarray] = []
        self._speech_samples = 0
        self._silence_samples = 0
        self._loud_streak = 0
        self._in_speech = False
        self._noise = 0.002

    def load_model(self) -> None:
        with self._model_lock:
            if self._model is None:
                self._emit_status("loading")
                self._model = WhisperModel(
                    str(self.model_path),
                    device="cpu",
                    compute_type=self.compute_type,
                    local_files_only=True,
                )
                self._emit_status("idle" if not self._running else "listening")

    @property
    def model_loaded(self) -> bool:
        return self._model is not None

    def _emit_status(self, status: str) -> None:
        if self.on_status:
            self.on_status(status)

    def _emit_error(self, message: str) -> None:
        logger.exception(message)
        if self.on_error:
            self.on_error(message)

    def _audio_callback(self, indata, frames, time_info, status) -> None:
        if status:
            logger.warning("Audio input status: %s", status)
        try:
            self._audio_queue.put_nowait(indata.reshape(-1).copy())
        except queue.Full:
            pass

    def _threshold(self) -> float:
        return max(self._noise * 4.0, 0.010) / max(0.25, self.sensitivity)

    def _reset_segment(self) -> None:
        self._chunks.clear()
        self._speech_samples = 0
        self._silence_samples = 0
        self._loud_streak = 0
        self._in_speech = False

    def _finalize_segment(self) -> None:
        if not self._chunks:
            self._reset_segment()
            return
        audio = np.concatenate(self._chunks)
        speech_samples = self._speech_samples
        self._reset_segment()
        if speech_samples < int(self.samplerate * 0.30):
            return
        try:
            self._speech_queue.put_nowait(audio.astype(np.float32, copy=False))
        except queue.Full:
            pass

    def _capture_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                chunk = self._audio_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            rms = float(np.sqrt(np.mean(chunk * chunk))) if chunk.size else 0.0
            if self.on_level:
                self.on_level(min(1.0, rms / 0.15))

            threshold = self._threshold()
            if not self._in_speech and rms < threshold * 2.5:
                self._noise = self._noise * 0.97 + rms * 0.03
                self._pre_roll.append(chunk)

            if rms > threshold:
                self._silence_samples = 0
                self._loud_streak += 1
                if not self._in_speech and self._loud_streak >= 2:
                    self._in_speech = True
                    self._chunks.extend(self._pre_roll)
                    self._speech_samples += sum(c.size for c in self._pre_roll)
                    self._emit_status("listening")
                if self._in_speech:
                    self._chunks.append(chunk)
                    self._speech_samples += chunk.size
            else:
                self._loud_streak = 0
                if self._in_speech:
                    self._chunks.append(chunk)
                    self._silence_samples += chunk.size
                    silence_limit = int(self.samplerate * self.silence_ms / 1000)
                    max_samples = int(self.samplerate * self.max_utterance_s)
                    total = sum(c.size for c in self._chunks)
                    if self._silence_samples >= silence_limit or total >= max_samples:
                        self._finalize_segment()
            if self._stop_event.is_set():
                break
        if self._in_speech:
            self._finalize_segment()

    def _transcribe_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                audio = self._speech_queue.get(timeout=0.2)
            except queue.Empty:
                continue
            if self._model is None:
                continue
            self._emit_status("transcribing")
            try:
                segments, _ = self._model.transcribe(
                    audio,
                    language="ta",
                    beam_size=5,
                    vad_filter=True,
                    vad_parameters={"min_silence_duration_ms": 250},
                    condition_on_previous_text=False,
                )
                text = " ".join(segment.text.strip() for segment in segments).strip()
                if text and self.on_text:
                    self.on_text(text)
            except Exception as exc:
                self._emit_error(f"Transcription failed: {exc}")
            finally:
                if self._running:
                    self._emit_status("listening")
        self._emit_status("idle")

    def start(self) -> None:
        if self._running:
            return
        self.load_model()
        self._stop_event.clear()
        self._running = True
        self._noise = 0.002
        self._pre_roll.clear()
        self._reset_segment()
        while not self._audio_queue.empty():
            self._audio_queue.get_nowait()
        while not self._speech_queue.empty():
            self._speech_queue.get_nowait()

        self._stream = sd.InputStream(
            samplerate=self.samplerate,
            channels=1,
            dtype="float32",
            blocksize=self.blocksize,
            device=self.device,
            callback=self._audio_callback,
        )
        self._stream.start()
        self._capture_thread = threading.Thread(target=self._capture_loop, daemon=True, name="mic-vad")
        self._transcribe_thread = threading.Thread(target=self._transcribe_loop, daemon=True, name="asr")
        self._capture_thread.start()
        self._transcribe_thread.start()
        self._emit_status("listening")

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._stop_event.set()
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        for thread in (self._capture_thread, self._transcribe_thread):
            if thread is not None:
                thread.join(timeout=3.0)
        self._capture_thread = None
        self._transcribe_thread = None
        if self.on_level:
            self.on_level(0.0)
        self._emit_status("idle")

    def transcribe_audio(self, audio: np.ndarray) -> str:
        self.load_model()
        assert self._model is not None
        segments, _ = self._model.transcribe(
            audio.astype(np.float32, copy=False),
            language="ta",
            beam_size=5,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()
