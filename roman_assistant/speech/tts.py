"""Sentence-level Windows SAPI speech without interpolating text into commands."""

import os
import logging
import re
import subprocess
import threading
import time
from queue import Empty, Queue

logger = logging.getLogger(__name__)
_SECTION_PAUSE = "\u241e"
_HEADING_PAUSE_SECONDS = 0.45


class Speech:
    _POWERSHELL_SCRIPT = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$s.Rate = -1; "
        "$s.Speak($env:ROMAN_SPEECH_TEXT)"
    )

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._paused = threading.Event()
        self._cancelled = threading.Event()
        self._process = None
        self._paused_sentence = None
        self._stream_queue = None
        self._stream_thread = None

    def prepare(self) -> None:
        """Reset cancellation before a new assistant request begins."""
        self._cancelled.clear()
        self._paused.clear()
        self._paused_sentence = None

    @property
    def available(self) -> bool:
        return os.name == "nt"

    def pause(self) -> None:
        self._paused.set()
        with self._lock:
            process = self._process
            self._paused_sentence = getattr(self, "_current_sentence", None)
        if process and process.poll() is None:
            self._terminate(process)

    def resume(self) -> None:
        self._paused.clear()

    def cancel(self) -> None:
        self._cancelled.set()
        self._paused.clear()
        with self._lock:
            process = self._process
        if process and process.poll() is None:
            self._terminate(process)

    @staticmethod
    def _terminate(process) -> None:
        def stop_process() -> None:
            try:
                process.terminate()
                process.wait(timeout=0.75)
            except subprocess.TimeoutExpired:
                process.kill()
            except Exception:
                pass

        threading.Thread(target=stop_process, name="roman-stop-speech", daemon=True).start()

    @staticmethod
    def _sentences(text: str) -> list[str]:
        return [part.strip() for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()]

    @staticmethod
    def _speech_text(text: str) -> str:
        """Remove Markdown decoration while preserving the answer's wording."""

        text = re.sub(r"```([^\n`]*)\n?(.*?)```", r" Code example: \2 ", text, flags=re.DOTALL)
        text = re.sub(r"(?m)^\s*(?:(?:[-*_]\s*){3,}|={3,})\s*$", " ", text)
        text = re.sub(
            r"(?m)^[ \t]*#{1,6}[ \t]*(.+?)[ \t]*$",
            lambda match: f"{match.group(1).strip()}.{_SECTION_PAUSE}",
            text,
        )
        text = re.sub(r"(?m)^\s*>\s?", "", text)
        text = re.sub(r"(?m)^\s*(?:[-*+]\s+|\d+[.)]\s+)", "", text)
        text = re.sub(r"!?(?:\[([^\]]*)\])\([^)]+\)", r"\1", text)
        text = re.sub(r"[`*_~]", "", text)
        text = re.sub(r"\|", ", ", text)
        text = re.sub(r"={2,}", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    def speak(self, text: str) -> None:
        text = self._speech_text(text)
        sections = text.split(_SECTION_PAUSE)
        sentences = [
            (sentence, section_index < len(sections) - 1 and sentence_index == len(self._sentences(section)) - 1)
            for section_index, section in enumerate(sections)
            for sentence_index, sentence in enumerate(self._sentences(section))
        ]
        index = 0
        while index < len(sentences):
            sentence, pause_after = sentences[index]
            while self._paused.is_set() and not self._cancelled.is_set():
                time.sleep(0.1)
            if self._cancelled.is_set():
                return
            if os.name != "nt":
                index += 1
                continue
            env = os.environ.copy()
            env["ROMAN_SPEECH_TEXT"] = sentence
            with self._lock:
                self._current_sentence = sentence
            try:
                process = subprocess.Popen(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", self._POWERSHELL_SCRIPT],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception:
                logger.exception("Could not start Windows speech synthesis")
                return
            with self._lock:
                self._process = process
            while process.poll() is None and not self._cancelled.is_set() and not self._paused.is_set():
                self._cancelled.wait(0.05)
            if self._cancelled.is_set() or self._paused.is_set():
                self._terminate(process)
            with self._lock:
                if self._process is process:
                    self._process = None
                restart_sentence = self._paused_sentence == sentence
                if restart_sentence:
                    self._paused_sentence = None
            if self._cancelled.is_set():
                return
            if self._paused.is_set() or restart_sentence:
                # Resume by restarting the sentence that was cut off.
                continue
            result = process.poll()
            if result:
                logger.error("Speech synthesis exited with code %s", result)
            index += 1
            if pause_after and not self._wait_after_heading():
                return

    def _wait_after_heading(self) -> bool:
        deadline = time.monotonic() + _HEADING_PAUSE_SECONDS
        while time.monotonic() < deadline:
            if self._cancelled.is_set():
                return False
            while self._paused.is_set() and not self._cancelled.is_set():
                time.sleep(0.1)
            self._cancelled.wait(min(0.05, max(0.0, deadline - time.monotonic())))
        return not self._cancelled.is_set()

    def start_stream(self, on_state=None) -> None:
        """Start consuming response text while the model is still generating."""

        self.prepare()
        speech_queue: Queue[str | None] = Queue()
        self._stream_queue = speech_queue
        self._stream_state_callback = on_state
        worker = threading.Thread(
            target=self._consume_stream,
            args=(speech_queue,),
            name="roman-speech-stream",
            daemon=True,
        )
        self._stream_thread = worker
        worker.start()

    def enqueue_text(self, text: str) -> None:
        speech_queue = self._stream_queue
        if speech_queue is not None and text:
            speech_queue.put(text)

    def finish_stream(self, *, wait: bool = True) -> None:
        speech_queue, self._stream_queue = self._stream_queue, None
        worker = self._stream_thread
        if speech_queue is not None:
            speech_queue.put(None)
        if wait and worker is not None and worker is not threading.current_thread():
            worker.join()
            if self._stream_thread is worker:
                self._stream_thread = None
            self._stream_state_callback = None

    def _consume_stream(self, speech_queue: Queue[str | None]) -> None:
        pending = ""
        first_chunk = True
        last_text_at = time.monotonic()
        while not self._cancelled.is_set():
            try:
                chunk = speech_queue.get(timeout=0.1)
            except Empty:
                chunk = ""

            if chunk is None:
                self._speak_stream_chunk(pending)
                self._stream_state_callback = None
                return
            if chunk:
                if not pending and not first_chunk:
                    chunk = re.sub(r"^\s*[.!?]+\s*", "", chunk, count=1)
                pending += chunk
                last_text_at = time.monotonic()

            sentences = []
            while True:
                match = re.search(r"^\s*(.+?[.!?])(?:\s+|$)", pending, re.DOTALL)
                if not match:
                    break
                sentences.append(match.group(1).strip())
                pending = pending[match.end():]
            if sentences:
                self._speak_stream_chunk(" ".join(sentences))
                first_chunk = False
            elif first_chunk and len(pending.split()) >= 4:
                self._speak_stream_chunk(pending)
                pending = ""
                first_chunk = False
            elif pending and len(pending.split()) >= 8 and time.monotonic() - last_text_at >= 1.75:
                self._speak_stream_chunk(pending)
                pending = ""
                first_chunk = False
        self._stream_state_callback = None

    def _speak_stream_chunk(self, text: str) -> None:
        if not text.strip() or self._cancelled.is_set():
            return
        callback = self._stream_state_callback
        if callback:
            callback(True)
        try:
            self.speak(text)
        finally:
            if callback:
                callback(False)

    def close(self) -> None:
        self.cancel()
