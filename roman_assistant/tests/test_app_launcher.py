import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from controls.app_launcher import ApplicationLauncher, LaunchResult, parse_open_request
from core.assistant import Assistant


class FakeLLM:
    def __init__(self):
        self.calls = []

    def stream(self, query, **_kwargs):
        self.calls.append(query)
        yield "model answer"

    def extract_memories(self, *_args):
        return {"should_remember": False, "memories": []}

    def cancel(self):
        pass

    def close(self):
        pass


class FakeSpeech:
    def prepare(self):
        pass

    def speak(self, _text):
        pass

    def cancel(self):
        pass

    def close(self):
        pass


class AppLauncherTests(unittest.TestCase):
    def test_recognizes_direct_open_requests(self):
        self.assertEqual(parse_open_request("Roman, please open VS Code"), "VS Code")
        self.assertEqual(
            parse_open_request("Could you open the Roman assistant file?"),
            "Roman assistant file",
        )
        self.assertIsNone(parse_open_request("Can you explain how to open a file?"))
        self.assertEqual(parse_open_request("Open settings, bro!"), "settings")
        self.assertEqual(parse_open_request("In Google Chrome, open the first account."), "Google Chrome")

    def test_chatgpt_opens_in_default_browser(self):
        launcher = ApplicationLauncher()
        with patch("controls.app_launcher.webbrowser.open_new_tab", return_value=True) as opened:
            result = launcher.launch("open ChatGPT")
        opened.assert_called_once_with("https://chatgpt.com/")
        self.assertEqual(result, LaunchResult("Opening ChatGPT."))

    def test_google_opens_search_in_default_browser(self):
        launcher = ApplicationLauncher()
        with patch("controls.app_launcher.webbrowser.open_new_tab", return_value=True) as opened:
            result = launcher.launch("open Google")
        opened.assert_called_once_with("https://www.google.com/")
        self.assertEqual(result, LaunchResult("Opening Google."))

    def test_known_app_uses_direct_windows_open_without_shell_command(self):
        launcher = ApplicationLauncher()
        with patch.object(launcher, "_shell_open") as opened:
            result = launcher.launch("open VS Code")
        opened.assert_called_once_with("code.exe")
        self.assertEqual(result, LaunchResult("Opening VS Code."))

    def test_installed_app_is_matched_by_start_menu_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            start_menu = Path(tmp) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            start_menu.mkdir(parents=True)
            shortcut = start_menu / "Acme Editor.lnk"
            shortcut.touch()
            launcher = ApplicationLauncher()
            with patch.dict("controls.app_launcher.os.environ", {"APPDATA": tmp, "PROGRAMDATA": ""}):
                with patch.object(launcher, "_shell_open") as opened:
                    result = launcher.launch("open Acme Editor")
            self.assertEqual(Path(opened.call_args.args[0]), shortcut)
            self.assertEqual(result, LaunchResult("Opening Acme Editor."))

    def test_short_app_alias_falls_back_to_matching_installed_shortcut(self):
        with tempfile.TemporaryDirectory() as tmp:
            start_menu = Path(tmp) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            start_menu.mkdir(parents=True)
            shortcut = start_menu / "Google Chrome.lnk"
            shortcut.touch()
            launcher = ApplicationLauncher()
            with patch.dict("controls.app_launcher.os.environ", {"APPDATA": tmp, "PROGRAMDATA": ""}):
                with patch.object(launcher, "_shell_open", side_effect=[OSError("not on PATH"), None]) as opened:
                    result = launcher.launch("open Chrome")
            self.assertEqual(opened.call_count, 2)
            self.assertEqual(Path(opened.call_args.args[0]), shortcut)
            self.assertEqual(result, LaunchResult("Opening Chrome."))

    def test_brave_alias_handles_voice_transcription_as_braille(self):
        with tempfile.TemporaryDirectory() as tmp:
            start_menu = Path(tmp) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            start_menu.mkdir(parents=True)
            shortcut = start_menu / "Brave.lnk"
            shortcut.touch()
            launcher = ApplicationLauncher()
            with patch.dict("controls.app_launcher.os.environ", {"APPDATA": tmp, "PROGRAMDATA": ""}):
                with patch.object(launcher, "_shell_open", side_effect=[OSError("not on PATH"), None]) as opened:
                    result = launcher.launch("open Braille app")
            self.assertEqual(Path(opened.call_args.args[0]), shortcut)
            self.assertEqual(result, LaunchResult("Opening Brave."))

    def test_common_app_name_variant_matches_installed_shortcut(self):
        with tempfile.TemporaryDirectory() as tmp:
            start_menu = Path(tmp) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            start_menu.mkdir(parents=True)
            shortcut = start_menu / "Microsoft Word.lnk"
            shortcut.touch()
            launcher = ApplicationLauncher()
            with patch.dict("controls.app_launcher.os.environ", {"APPDATA": tmp, "PROGRAMDATA": ""}):
                with patch.object(launcher, "_shell_open", side_effect=[OSError("not on PATH"), None]) as opened:
                    result = launcher.launch("open my Word application")
            self.assertEqual(Path(opened.call_args.args[0]), shortcut)
            self.assertEqual(result, LaunchResult("Opening my Word application."))

    def test_project_file_request_opens_folder_in_vscode(self):
        launcher = ApplicationLauncher(workspace=Path(__file__).parents[1])
        with patch.object(launcher, "_open_in_editor", return_value=LaunchResult("Opened")) as opened:
            result = launcher.launch("open VS Code and open the Roman assistant file")
        opened.assert_called_once_with("VS Code", launcher.workspace)
        self.assertEqual(result, LaunchResult("Opened"))

    def test_finds_named_project_file_and_opens_it_in_editor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "project"
            project.mkdir()
            source = project / "assistant.py"
            source.write_text("# source", encoding="utf-8")
            launcher = ApplicationLauncher(workspace=project)
            with patch.object(launcher, "_open_in_editor", return_value=LaunchResult("Opened")) as opened:
                result = launcher.launch("open assistant file")
            opened.assert_called_once_with("VS Code", source)
            self.assertEqual(result, LaunchResult("Opened"))

    def test_arbitrary_document_is_resolved_only_inside_user_roots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            document = root / "notes.txt"
            document.write_text("hello", encoding="utf-8")
            launcher = ApplicationLauncher(workspace=root)
            with patch.object(launcher, "_shell_open") as opened:
                result = launcher.launch("open notes file")
            self.assertEqual(Path(opened.call_args.args[0]), document)
            self.assertEqual(result, LaunchResult("Opening notes.txt."))

    def test_explicit_absolute_file_path_can_be_opened(self):
        with tempfile.TemporaryDirectory() as tmp:
            document = Path(tmp) / "manual.pdf"
            document.touch()
            launcher = ApplicationLauncher(workspace=Path(tmp) / "different-root")
            with patch.object(launcher, "_shell_open") as opened:
                result = launcher.launch(f'open "{document}"')
            self.assertEqual(Path(opened.call_args.args[0]), document)
            self.assertEqual(result, LaunchResult("Opening manual.pdf."))

    def test_assistant_launch_request_bypasses_llm_and_saves_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            llm = FakeLLM()
            launcher = Mock()
            launcher.launch.return_value = LaunchResult("Opening VS Code.")
            assistant = Assistant(
                llm=llm,
                speech=FakeSpeech(),
                memory_root=Path(tmp) / "memory",
                memory_backend="json",
                app_launcher=launcher,
            )
            try:
                self.assertTrue(assistant.send_message("open VS Code"))
                for worker in tuple(assistant._workers):
                    worker.join(timeout=3)
                self.assertEqual(llm.calls, [])
                history = assistant.memory.recent_history
                self.assertEqual(history[-1], {"role": "assistant", "content": "Opening VS Code."})
                launcher.launch.assert_called_once_with("open VS Code")
            finally:
                assistant.shutdown()


if __name__ == "__main__":
    unittest.main()
