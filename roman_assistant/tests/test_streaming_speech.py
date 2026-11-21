import tempfile
import threading
import unittest
from pathlib import Path

from core.assistant import Assistant
from memory.memory_manager import MemoryManager
from speech.tts import Speech


class StreamingSpeech:
    def __init__(self):
        self.chunks = []
        self.started = False
        self.finished = False
        self.states = []

    def prepare(self):
        pass

    def start_stream(self, on_state=None):
        self.started = True
        self.on_state = on_state

    def enqueue_text(self, text):
        self.chunks.append(text)

    def finish_stream(self, *, wait=True):
        self.finished = True

    def speak(self, text):
        self.chunks.append(text)

    def cancel(self):
        pass

    def close(self):
        pass


class StreamingLLM:
    def __init__(self, speech):
        self.speech = speech
        self.speech_received_before_generation_finished = False

    def stream(self, *_args, **_kwargs):
        yield "The answer is four. "
        self.speech_received_before_generation_finished = bool(self.speech.chunks)
        yield "This sentence arrives afterward."

    def extract_memories(self, *_args):
        return {"should_remember": False, "memories": []}

    def cancel(self):
        pass

    close = cancel


class StreamingSpeechTests(unittest.TestCase):
    def test_assistant_queues_voice_during_text_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            speech = StreamingSpeech()
            llm = StreamingLLM(speech)
            assistant = Assistant(
                memory=MemoryManager(Path(tmp) / "memory"),
                llm=llm,
                speech=speech,
            )
            try:
                self.assertTrue(assistant.send_message("Tell me a short answer."))
                for worker in tuple(assistant._workers):
                    worker.join(timeout=3)
                    self.assertFalse(worker.is_alive())
                self.assertTrue(llm.speech_received_before_generation_finished)
                self.assertEqual(speech.chunks, ["The answer is four. ", "This sentence arrives afterward."])
                self.assertTrue(speech.finished)
            finally:
                assistant.shutdown()

    def test_speech_worker_flushes_first_phrase_before_end_of_stream(self):
        speech = Speech()
        spoken = []
        first_phrase = threading.Event()
        speech.speak = lambda text: (spoken.append(text), first_phrase.set())
        speech.start_stream()
        speech.enqueue_text("The first useful phrase has now appeared")
        self.assertTrue(first_phrase.wait(timeout=2), "speech waited for the full response")
        speech.enqueue_text(". The second sentence follows.")
        speech.finish_stream(wait=True)
        self.assertGreaterEqual(len(spoken), 2)
        self.assertIn("The first useful phrase", spoken[0])

    def test_speech_text_removes_markdown_decorations_without_summarizing(self):
        text = """====================
## Data Types
Here are the basic data types.
- **int**: whole numbers
- `double`: decimal numbers
"""
        spoken = Speech._speech_text(text)
        self.assertNotIn("====", spoken)
        self.assertNotIn("**", spoken)
        self.assertNotIn("##", spoken)
        self.assertIn("Data Types", spoken)
        self.assertIn("int: whole numbers", spoken)
        self.assertIn("double: decimal numbers", spoken)

    def test_speech_uses_slightly_slower_rate_and_pauses_after_headings(self):
        speech = Speech()
        spoken = speech._speech_text("## Syntax\nJava uses classes.\n")
        sections = spoken.split("\u241e")
        self.assertEqual(sections[0].strip(), "Syntax.")
        self.assertIn("Java uses classes.", sections[1])
        self.assertIn("$s.Rate = -1;", speech._POWERSHELL_SCRIPT)


if __name__ == "__main__":
    unittest.main()
