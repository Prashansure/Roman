import unittest
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, patch

from llm.ollama_client import OllamaClient


class OllamaAutoStartTests(unittest.TestCase):
    def test_first_connection_refusal_retries_before_returning_answer(self):
        response = [{"message": {"content": "Hello there."}}]
        chat = Mock(side_effect=[OSError("[WinError 10061] connection refused"), response])
        client = OllamaClient()
        client._client = SimpleNamespace(chat=chat)
        with patch.object(client, "ensure_server_ready") as ensure:
            self.assertEqual(list(client.stream("hey man")), ["Hello there."])
        self.assertEqual(chat.call_count, 2)
        self.assertEqual(ensure.call_count, 2)  # initial readiness check plus retry check

    def test_stream_connection_refusal_retries_if_no_text_was_received(self):
        class FailedResponse:
            closed = False

            def __iter__(self):
                return self

            def __next__(self):
                raise ConnectionError("connection refused")

            def close(self):
                self.closed = True

        failed = FailedResponse()
        successful = [{"message": {"content": "Ready."}}]
        chat = Mock(side_effect=[failed, successful])
        client = OllamaClient()
        client._client = SimpleNamespace(chat=chat)
        with patch.object(client, "ensure_server_ready"):
            self.assertEqual(list(client.stream("hey man")), ["Ready."])
        self.assertTrue(failed.closed)
        self.assertEqual(chat.call_count, 2)

    def test_uses_existing_server_without_starting_another(self):
        client = OllamaClient()
        with patch.object(client, "_read_server_models", return_value=["llama3.2:3b"]):
            with patch("llm.ollama_client.subprocess.Popen") as start:
                client.ensure_server_ready()
        start.assert_not_called()

    def test_starts_ollama_and_waits_for_configured_model(self):
        client = OllamaClient()
        process = Mock()
        process.poll.return_value = None
        with patch.object(client, "_read_server_models", side_effect=[None, ["llama3.2:3b"]]):
            with patch.object(client, "_ollama_executable", return_value=r"C:\Ollama\ollama.exe"):
                with patch("llm.ollama_client.subprocess.Popen", return_value=process) as start:
                    with patch("llm.ollama_client.time.sleep"):
                        client.ensure_server_ready(startup_timeout=1)
        start.assert_called_once()
        self.assertEqual(start.call_args.args[0], [r"C:\Ollama\ollama.exe", "serve"])
        self.assertEqual(start.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(start.call_args.kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(start.call_args.kwargs["stderr"], subprocess.DEVNULL)

    def test_missing_configured_model_reports_pull_command_without_downloading(self):
        client = OllamaClient()
        with patch.object(client, "_read_server_models", return_value=["llama3.1:8b"]):
            with patch("llm.ollama_client.subprocess.Popen") as start:
                with self.assertRaisesRegex(RuntimeError, r"ollama pull llama3.2:3b"):
                    client.ensure_server_ready()
        start.assert_not_called()

    def test_unavailable_server_without_ollama_program_explains_recovery(self):
        client = OllamaClient()
        with patch.object(client, "_read_server_models", return_value=None):
            with patch.object(client, "_ollama_executable", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "Ollama isn't running"):
                    client.ensure_server_ready()

    def test_background_start_reports_startup_error_without_blocking_caller(self):
        client = OllamaClient()
        reported = []
        with patch.object(client, "ensure_server_ready", side_effect=RuntimeError("server test error")):
            with self.assertLogs("llm.ollama_client", level="WARNING"):
                client.start_server_background(on_error=reported.append)
                client._server_start_thread.join(timeout=1)
        self.assertEqual([str(error) for error in reported], ["server test error"])

    def test_exited_server_process_reports_exit_code(self):
        client = OllamaClient()
        process = Mock()
        process.poll.return_value = 1
        with patch.object(client, "_read_server_models", side_effect=[None, None]):
            with patch.object(client, "_ollama_executable", return_value=r"C:\Ollama\ollama.exe"):
                with patch("llm.ollama_client.subprocess.Popen", return_value=process):
                    with patch("llm.ollama_client.time.sleep"):
                        with self.assertRaisesRegex(RuntimeError, r"exited during startup \(code 1\)"):
                            client.ensure_server_ready(startup_timeout=1)

    def test_does_not_start_local_server_for_remote_host(self):
        client = OllamaClient()
        with patch.dict("os.environ", {"OLLAMA_HOST": "http://10.0.0.4:11434"}):
            with patch.object(client, "_read_server_models", return_value=None):
                with patch.object(client, "_ollama_executable", return_value=r"C:\Ollama\ollama.exe"):
                    with patch("llm.ollama_client.subprocess.Popen") as start:
                        with self.assertRaisesRegex(RuntimeError, "remote host"):
                            client.ensure_server_ready()
        start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
