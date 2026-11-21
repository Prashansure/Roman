import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.assistant import Assistant
from memory.backend_adapter import MemoryBackendAdapter
from memory.commands import MemoryCommandProcessor
from memory.memory_manager import MemoryManager
from memory.retrieval import RetrievalLimits, bound_history


class _FakeLLM:
    def __init__(self) -> None:
        self.calls = []

    def stream(self, query, history=None, memory="", cancel_event=None):
        self.calls.append((query, list(history or []), memory))
        yield "local response"

    def extract_memories(self, *_args):
        return {"should_remember": False, "memories": []}

    def cancel(self):
        pass

    def close(self):
        pass


class _FakeSpeech:
    def prepare(self):
        pass

    def speak(self, _text):
        pass

    def cancel(self):
        pass

    def close(self):
        pass


class Phase1FoundationTests(unittest.TestCase):
    def test_legacy_manager_supports_explicit_user_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = MemoryManager(Path(tmp) / "memory")
            result = manager.remember_user_name("Prashan")
            self.assertEqual(result.action, "inserted")
            self.assertEqual(manager.memory["user"]["name"], "Prashan")
            restarted = MemoryManager(Path(tmp) / "memory")
            self.assertEqual(restarted.memory["user"]["name"], "Prashan")

    def test_failed_user_history_write_does_not_mutate_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = MemoryManager(Path(tmp) / "memory")
            llm = _FakeLLM()
            assistant = Assistant(memory=manager, llm=llm, speech=_FakeSpeech())
            try:
                with patch.object(manager, "add_user_message", return_value=False), patch.object(
                    manager, "remember_user_name", wraps=manager.remember_user_name
                ) as remember:
                    self.assertFalse(assistant.send_message("My name is NewName"))
                    remember.assert_not_called()
                self.assertNotIn("name", manager.memory["user"])
                self.assertEqual(llm.calls, [])
            finally:
                assistant.shutdown()

    def test_malformed_conversation_timestamps_are_sortable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "memory"
            conversations = root / "conversations"
            conversations.mkdir(parents=True)
            (conversations / "2026-01-01.json").write_text(
                json.dumps([
                    {"session_id": "bad", "role": "user", "content": "old", "timestamp": None},
                    {"session_id": "number", "role": "user", "content": "middle", "timestamp": 4},
                    {"session_id": "good", "role": "user", "content": "new", "timestamp": "2026-01-02T00:00:00+00:00"},
                ]),
                encoding="utf-8",
            )
            manager = MemoryManager(root)
            conversations = manager.list_conversations()
            self.assertEqual({row["id"] for row in conversations}, {"bad", "number", "good"})
            self.assertEqual(conversations[0]["id"], "good")

    def test_tiny_prompt_budget_returns_no_ellipsis_and_never_exceeds_budget(self):
        limits = RetrievalLimits(max_recent_messages=5, max_total_prompt_chars=20)
        history = [{"role": "user", "content": "a long previous message"}]
        self.assertEqual(bound_history(history, "", "query", limits=limits), [])

        with tempfile.TemporaryDirectory() as tmp:
            adapter = MemoryBackendAdapter(
                root=Path(tmp) / "memory",
                backend_name="json",
                limits=RetrievalLimits(
                    max_recent_messages=5,
                    max_memory_context_chars=200,
                    max_total_prompt_chars=80,
                ),
            )
            adapter.update_memories({
                "should_remember": True,
                "memories": [{"category": "projects", "key": "project", "value": "A" * 180}],
            })
            prepared = adapter.prepare_prompt(
                "project",
                history=[{"role": "user", "content": "B" * 80}],
            )
            history_cost = sum(len(row["role"]) + len(row["content"]) + 16 for row in prepared.history)
            self.assertLessEqual(len(prepared.memory_context) + len("project") + history_cost, 80)
            self.assertNotIn("…", prepared.history[0]["content"] if prepared.history else "")

    def test_command_prefix_is_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = MemoryBackendAdapter(root=Path(tmp) / "memory", backend_name="json")
            processor = MemoryCommandProcessor(adapter)
            result = processor.handle('/remembering category=user key=name value=wrong')
            self.assertFalse(result.handled)

    def test_json_memory_rolls_back_in_memory_state_when_write_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = MemoryManager(Path(tmp) / "memory")
            before = json.loads(json.dumps(manager.memory))
            with patch.object(manager, "_write_json", side_effect=OSError("disk full")):
                self.assertEqual(
                    manager.update_memories({
                        "should_remember": True,
                        "memories": [{"category": "projects", "key": "x", "value": "y"}],
                    }),
                    0,
                )
            self.assertEqual(manager.memory, before)


if __name__ == "__main__":
    unittest.main()
