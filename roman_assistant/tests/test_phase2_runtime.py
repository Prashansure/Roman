import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from audio.whisper import Transcriber
from controls.keyboard import bind_controls
from core.assistant import Assistant
from llm.ollama_client import OllamaClient, should_extract_memories


class _Speech:
    def prepare(self):
        pass

    def speak(self, _text):
        pass

    def cancel(self):
        pass

    def close(self):
        pass


class _LLM:
    def __init__(self):
        self.extraction_calls = 0

    def stream(self, *_args, **_kwargs):
        yield "answer"

    def extract_memories(self, *_args):
        self.extraction_calls += 1
        return {"should_remember": False, "memories": []}

    def cancel(self):
        pass

    def close(self):
        pass


class _Transcriber:
    notice = ""

    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class Phase2RuntimeTests(unittest.TestCase):
    @staticmethod
    def _wait(assistant: Assistant) -> None:
        for worker in tuple(assistant._workers):
            worker.join(timeout=3)

    def test_memory_extraction_skips_greetings_and_short_questions(self):
        self.assertFalse(should_extract_memories("Hello Roman!"))
        self.assertFalse(should_extract_memories("What time is it?"))
        self.assertTrue(should_extract_memories("I like tea"))

        with tempfile.TemporaryDirectory() as tmp:
            llm = _LLM()
            assistant = Assistant(
                llm=llm,
                speech=_Speech(),
                transcriber=_Transcriber(),
                memory_root=Path(tmp) / "memory",
                memory_backend="json",
            )
            try:
                self.assertTrue(assistant.send_message("hello"))
                self._wait(assistant)
                self.assertEqual(llm.extraction_calls, 0)
                self.assertTrue(assistant.send_message("I like tea"))
                self._wait(assistant)
                self.assertEqual(llm.extraction_calls, 1)
            finally:
                assistant.shutdown()

    def test_assistant_releases_whisper_on_shutdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            transcriber = _Transcriber()
            assistant = Assistant(
                llm=_LLM(),
                speech=_Speech(),
                transcriber=transcriber,
                memory_root=Path(tmp) / "memory",
                memory_backend="json",
            )
            assistant.shutdown()
            self.assertTrue(transcriber.closed)

    def test_ollama_requests_include_keep_alive(self):
        class Response:
            def __iter__(self):
                return iter([{"message": {"content": "ok"}}])

            def close(self):
                pass

        class Client:
            def __init__(self):
                self.calls = []

            def chat(self, **kwargs):
                self.calls.append(kwargs)
                if kwargs.get("format") == "json":
                    return {"message": {"content": '{"should_remember": false, "memories": []}'}}
                return Response()

        client = Client()
        ollama = OllamaClient()
        ollama._client = client
        self.assertEqual(ollama.ask("hello"), "ok")
        ollama.extract_memories("hello", "ok")
        self.assertEqual(len(client.calls), 2)
        self.assertTrue(all(call["keep_alive"] for call in client.calls))

    def test_whisper_unload_releases_model_and_native_handles(self):
        class Resource:
            def __init__(self):
                self.closed = False

            def close(self):
                self.closed = True

        class Model(Resource):
            pass

        transcriber = Transcriber()
        model = Model()
        resource = Resource()
        transcriber._model = model
        transcriber._dll_directories = [resource]
        transcriber.active_device = "cpu"
        transcriber.active_compute_type = "int8"
        transcriber.unload()
        self.assertIsNone(transcriber._model)
        self.assertIsNone(transcriber.active_device)
        self.assertTrue(model.closed)
        self.assertTrue(resource.closed)

    def test_keyboard_shortcuts_still_work_with_numlock_but_not_alt(self):
        class Root:
            def __init__(self):
                self.bindings = {}

            def bind(self, sequence, callback):
                self.bindings[sequence] = callback

            def focus_get(self):
                return object()

        root = Root()
        calls = []
        bind_controls(root, {"c": lambda: calls.append("c")}, object())
        root.bindings["<KeyPress-c>"](SimpleNamespace(state=0x8))
        root.bindings["<KeyPress-c>"](SimpleNamespace(state=0x20000))
        self.assertEqual(calls, ["c"])


if __name__ == "__main__":
    unittest.main()
