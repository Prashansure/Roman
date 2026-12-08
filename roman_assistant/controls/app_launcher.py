"""Fast, allow-listed Windows app, file, folder, and Settings launcher."""

from __future__ import annotations

import ctypes
import logging
import os
import re
import subprocess
import threading
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path


_OPEN_REQUEST = re.compile(
    r"^\s*(?:(?:roman)[,:\s]+)?(?:please\s+)?(?:(?:can|could)\s+you\s+)?"
    r"(?:open|launch|start)\s+(?:the\s+)?(.+?)\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_SAFE_APP_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._+-]{0,63}$")
_BLOCKED_FILE_TYPES = {
    ".appx", ".bat", ".cmd", ".com", ".exe", ".hta", ".jar", ".js", ".jse",
    ".lnk", ".msi", ".msp", ".ps1", ".py", ".pyc", ".pyw", ".reg", ".scr",
    ".vbe", ".vbs", ".wsf",
}
_CODE_FILE_TYPES = {".py", ".pyw", ".js", ".ts", ".tsx", ".jsx", ".html", ".css", ".json", ".md", ".txt", ".toml", ".yaml", ".yml"}
_SKIP_SEARCH_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", "memory", "conversations", "backups", "models", ".cache"}
logger = logging.getLogger(__name__)

_APPS = {
    "notepad": "notepad.exe",
    "note pad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "task manager": "taskmgr.exe",
    "chrome": "chrome.exe",
    "chrome browser": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "firefox": "firefox.exe",
    "brave": "brave.exe",
    "brave browser": "brave.exe",
    # Faster-Whisper can transcribe “Brave” as “Braille”; treat that as the same app.
    "braille": "brave.exe",
    "braille browser": "brave.exe",
    "vs code": "code.exe",
    "vscode": "code.exe",
    "code": "code.exe",
    "visual studio code": "code.exe",
    "spotify": "spotify.exe",
    "word": "winword.exe",
    "microsoft word": "winword.exe",
    "excel": "excel.exe",
    "microsoft excel": "excel.exe",
}

_SETTINGS = {
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "display settings": "ms-settings:display",
    "sound settings": "ms-settings:sound",
    "bluetooth settings": "ms-settings:bluetooth",
    "wifi settings": "ms-settings:network-wifi",
    "wi-fi settings": "ms-settings:network-wifi",
    "network settings": "ms-settings:network",
    "personalization settings": "ms-settings:personalization",
    "privacy settings": "ms-settings:privacy",
    "notification settings": "ms-settings:notifications",
    "windows update": "ms-settings:windowsupdate",
    "update settings": "ms-settings:windowsupdate",
    "installed apps": "ms-settings:appsfeatures",
    "apps settings": "ms-settings:appsfeatures",
    "storage settings": "ms-settings:storagesense",
    "camera settings": "ms-settings:privacy-webcam",
    "microphone settings": "ms-settings:privacy-microphone",
    "app settings": "ms-settings:appsfeatures",
    "app permissions": "ms-settings:privacy",
    "control panel": "control.exe",
    "narrator settings": "ms-settings:easeofaccess-narrator",
}


@dataclass(frozen=True)
class LaunchResult:
    response: str


def parse_open_request(text: str) -> str | None:
    """Extract a plain target from a direct open/launch request."""

    if not isinstance(text, str):
        return None
    in_app = re.fullmatch(
        r"\s*in\s+([^,]+),\s*(?:please\s+)?open\s+.+?[.!?]*\s*",
        text,
        flags=re.IGNORECASE,
    )
    if in_app:
        app_name = " ".join(in_app.group(1).casefold().split())
        if app_name in _APPS or app_name in {"google chrome", "chatgpt", "chat gpt"}:
            return in_app.group(1).strip()
    match = _OPEN_REQUEST.fullmatch(text)
    if not match:
        return None
    target = match.group(1).strip().strip("\"'").strip(" \t.,!?;:")
    target = re.sub(
        r"(?:[,\s]+(?:for me|please|now|bro))[.!?,;:]*$",
        "",
        target,
        flags=re.IGNORECASE,
    ).strip()
    return target or None


class ApplicationLauncher:
    """Launch only explicit app targets, safe user files, and known Settings pages."""

    def __init__(self, workspace: Path | None = None) -> None:
        self.workspace = (workspace or Path(__file__).resolve().parents[1]).resolve()
        self.home = Path.home().resolve()

    def launch(self, text: str) -> LaunchResult | None:
        target = parse_open_request(text)
        if target is None:
            return None
        # Common compound request: open an editor and a project/file in it.
        editor_match = re.fullmatch(
            r"(.+?)\s+and\s+(?:open\s+)?(?:the\s+)?(.+?)\s+(?:file|folder|project)",
            target,
            flags=re.IGNORECASE,
        )
        if editor_match and self._is_editor(editor_match.group(1)):
            editor = editor_match.group(1).strip()
            requested = editor_match.group(2).strip()
            path = self._resolve_user_path(requested)
            if path is None and self._is_roman_project(requested):
                path = self.workspace
            if path is not None:
                return self._open_in_editor(editor, path)
            return LaunchResult(f"I couldn't find {requested} in your project or user files.")

        normalized = self._normalize_path_name(target)
        display_target = "Brave" if normalized in {"braille", "braille browser"} else target

        if normalized == "google":
            try:
                if not webbrowser.open_new_tab("https://www.google.com/"):
                    return LaunchResult("I couldn't open Google in your browser.")
                return LaunchResult("Opening Google.")
            except Exception as exc:
                return LaunchResult(f"I couldn't open Google: {exc}")

        if normalized in {"chatgpt", "chat gpt"}:
            try:
                if not webbrowser.open_new_tab("https://chatgpt.com/"):
                    return LaunchResult("I couldn't open ChatGPT in your browser.")
                return LaunchResult("Opening ChatGPT.")
            except Exception as exc:
                return LaunchResult(f"I couldn't open ChatGPT: {exc}")

        if normalized in _SETTINGS:
            try:
                self._shell_open(_SETTINGS[normalized])
                return LaunchResult(f"Opening {target}.")
            except Exception as exc:
                return LaunchResult(f"I couldn't open {target}: {exc}")

        app = _APPS.get(normalized)
        if app:
            try:
                if app == "notepad.exe":
                    self._open_notepad_small()
                else:
                    self._shell_open(app)
                return LaunchResult(f"Opening {display_target}.")
            except Exception as exc:
                # Executable aliases such as chrome.exe and code.exe are not
                # always on PATH. Retry using the app's installed Start menu entry.
                shortcut = self._find_start_menu_shortcut(target)
                if shortcut is not None:
                    try:
                        self._shell_open(str(shortcut))
                        return LaunchResult(f"Opening {display_target}.")
                    except Exception as shortcut_exc:
                        exc = shortcut_exc
                return LaunchResult(f"I couldn't open {display_target}: {exc}")

        file_request = bool(
            re.search(r"\b(?:file|folder|document|project)\b", target, flags=re.IGNORECASE)
            or re.search(r"[\\/]", target)
            or re.search(r"\.[a-z0-9]{1,8}$", target, flags=re.IGNORECASE)
        )
        if file_request:
            path = self.workspace if self._is_roman_project(target) else self._resolve_user_path(target)
            if path is None:
                path = self._find_named_user_path(target)
            if path is not None:
                return self._open_user_path(path)

        shortcut = self._find_start_menu_shortcut(target)
        if shortcut is not None:
            try:
                self._shell_open(str(shortcut))
                return LaunchResult(f"Opening {target}.")
            except Exception as exc:
                return LaunchResult(f"I couldn't open {target}: {exc}")

        path = self.workspace if self._is_roman_project(target) else self._resolve_user_path(target)
        if path is None:
            path = self._find_named_user_path(target)
        if path is not None:
            return self._open_user_path(path)

        # Let Windows resolve an explicitly named installed app by its registered
        # executable name. This is a direct ShellExecute call, never a shell command.
        if _SAFE_APP_NAME.fullmatch(target) and len(target.split()) <= 4:
            executable = target if target.casefold().endswith(".exe") else f"{target}.exe"
            try:
                self._shell_open(executable)
                return LaunchResult(f"Opening {target}.")
            except Exception:
                return LaunchResult(f"I couldn't find an installed app or user file named {target}.")
        return None

    def _open_user_path(self, path: Path) -> LaunchResult:
        if path.is_file() and path.suffix.casefold() in _BLOCKED_FILE_TYPES:
            if path.suffix.casefold() in _CODE_FILE_TYPES:
                return self._open_in_editor("VS Code", path)
            return LaunchResult("For safety, Roman won't run executable or script files from chat.")
        try:
            self._shell_open(str(path))
            return LaunchResult(f"Opening {path.name}.")
        except Exception as exc:
            return LaunchResult(f"I couldn't open {path.name}: {exc}")

    @staticmethod
    def _is_editor(name: str) -> bool:
        return " ".join(name.casefold().split()) in {"vs code", "visual studio code", "vscode"}

    @staticmethod
    def _is_roman_project(name: str) -> bool:
        normalized = " ".join(name.casefold().replace("_", " ").split())
        normalized = re.sub(r"\b(?:file|folder|project)\b", " ", normalized)
        return " ".join(normalized.split()) in {
            "roman", "roman assistant", "roman project", "the roman assistant"
        }

    def _open_in_editor(self, editor: str, path: Path) -> LaunchResult:
        try:
            if os.name != "nt":
                raise OSError("application launching is only available on Windows")
            executable = _APPS.get("vs code", "code.exe")
            subprocess.Popen([executable, str(path)], close_fds=True)
            return LaunchResult(f"Opening {path.name} in {editor}.")
        except Exception as exc:
            return LaunchResult(f"I couldn't open {path.name} in {editor}: {exc}")

    def _find_named_user_path(self, target: str) -> Path | None:
        """Find a filename/folder in likely user locations without scanning a drive."""
        wanted = self._normalize_path_name(target)
        if not wanted:
            return None
        roots = [self.workspace, Path.cwd(), self.home / "Desktop", self.home / "Documents", self.home / "Downloads"]
        visited: set[Path] = set()
        examined = 0
        for root in roots:
            try:
                root = root.resolve()
                if root in visited or not root.is_dir():
                    continue
                visited.add(root)
                for current, dirs, files in os.walk(root):
                    dirs[:] = [name for name in dirs if name.casefold() not in _SKIP_SEARCH_DIRS]
                    current_path = Path(current)
                    for name in (*dirs, *files):
                        examined += 1
                        if examined > 2500:
                            return None
                        if self._normalize_path_name(Path(name).stem) == wanted:
                            candidate = (current_path / name).resolve()
                            if candidate.is_relative_to(self.workspace) or candidate.is_relative_to(self.home):
                                return candidate
            except (OSError, ValueError):
                continue
        return None

    def _find_start_menu_shortcut(self, target: str) -> Path | None:
        """Resolve an installed app by its Start menu name, without invoking a shell."""
        wanted = self._normalize_path_name(target)
        if not wanted:
            return None
        wanted_tokens = set(wanted.split())
        aliases = {
            "chrome": {"chrome", "google chrome", "chrome browser"},
            "google chrome": {"chrome", "google chrome", "chrome browser"},
            "chrome browser": {"chrome", "google chrome", "chrome browser"},
            "edge": {"edge", "microsoft edge", "edge browser"},
            "microsoft edge": {"edge", "microsoft edge", "edge browser"},
            "firefox": {"firefox", "mozilla firefox"},
            "brave": {"brave", "brave browser", "braille", "braille browser"},
            "brave browser": {"brave", "brave browser", "braille", "braille browser"},
            "braille": {"brave", "brave browser", "braille", "braille browser"},
            "braille browser": {"brave", "brave browser", "braille", "braille browser"},
            "vs code": {"vs code", "vscode", "visual studio code"},
            "vscode": {"vs code", "vscode", "visual studio code"},
            "visual studio code": {"vs code", "vscode", "visual studio code"},
            "word": {"word", "microsoft word"},
            "microsoft word": {"word", "microsoft word"},
            "excel": {"excel", "microsoft excel"},
            "microsoft excel": {"excel", "microsoft excel"},
            "notepad": {"notepad", "note pad"},
            "note pad": {"notepad", "note pad"},
            "calculator": {"calculator", "calc", "windows calculator"},
            "calc": {"calculator", "calc", "windows calculator"},
        }
        candidate_names = {
            self._normalize_path_name(alias)
            for alias in aliases.get(wanted, {wanted})
        }
        appdata = os.environ.get("APPDATA")
        program_data = os.environ.get("PROGRAMDATA")
        roots = []
        if appdata:
            roots.append(Path(appdata) / "Microsoft/Windows/Start Menu/Programs")
        if program_data:
            roots.append(Path(program_data) / "Microsoft/Windows/Start Menu/Programs")
        examined = 0
        matches: list[tuple[int, Path]] = []
        for root in roots:
            if not root.is_dir():
                continue
            try:
                for current, dirs, files in os.walk(root):
                    dirs[:] = dirs[:]
                    for name in files:
                        if not name.casefold().endswith((".lnk", ".appref-ms")):
                            continue
                        examined += 1
                        if examined > 1200:
                            return None
                        shortcut_name = self._normalize_path_name(Path(name).stem)
                        shortcut_tokens = set(shortcut_name.split())
                        if shortcut_name in candidate_names:
                            return (Path(current) / name).resolve()
                        # Let short names such as "Chrome" match a Start menu
                        # entry called "Google Chrome" or "Microsoft Word".
                        if wanted_tokens and wanted_tokens <= shortcut_tokens:
                            matches.append((len(shortcut_tokens - wanted_tokens), (Path(current) / name).resolve()))
            except OSError:
                continue
        return min(matches, key=lambda item: item[0])[1] if matches else None

    @staticmethod
    def _normalize_path_name(name: str) -> str:
        name = re.sub(r"\.[a-z0-9]{1,8}$", "", name, flags=re.IGNORECASE)
        name = re.sub(
            r"\b(?:the|a|an|my|app|application|browser|file|folder|document|project|named|called)\b",
            " ",
            name,
            flags=re.IGNORECASE,
        )
        return " ".join(re.sub(r"[^a-z0-9]+", " ", name.casefold()).split())

    def _resolve_user_path(self, target: str) -> Path | None:
        cleaned = target.strip().strip("\"'")
        candidates: list[Path] = []
        try:
            path = Path(cleaned).expanduser()
            if path.is_absolute():
                candidates.append(path.resolve())
            else:
                candidates.extend(((self.workspace / path).resolve(), (Path.cwd() / path).resolve()))
        except (OSError, ValueError):
            return None

        explicit_absolute = Path(cleaned).expanduser().is_absolute()
        for candidate in candidates:
            if not candidate.exists():
                continue
            if not explicit_absolute and not (
                candidate.is_relative_to(self.workspace) or candidate.is_relative_to(self.home)
            ):
                continue
            if candidate.is_file() or candidate.is_dir():
                return candidate
        return None

    @staticmethod
    def _shell_open(target: str) -> None:
        if os.name != "nt":
            raise OSError("application launching is only available on Windows")

        class ShellExecuteInfo(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.c_ulong),
                ("fMask", ctypes.c_ulong),
                ("hwnd", ctypes.c_void_p),
                ("lpVerb", ctypes.c_wchar_p),
                ("lpFile", ctypes.c_wchar_p),
                ("lpParameters", ctypes.c_wchar_p),
                ("lpDirectory", ctypes.c_wchar_p),
                ("nShow", ctypes.c_int),
                ("hInstApp", ctypes.c_void_p),
                ("lpIDList", ctypes.c_void_p),
                ("lpClass", ctypes.c_wchar_p),
                ("hkeyClass", ctypes.c_void_p),
                ("dwHotKey", ctypes.c_ulong),
                ("hIcon", ctypes.c_void_p),
                ("hProcess", ctypes.c_void_p),
            ]

        ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        ole32.CoInitializeEx.restype = ctypes.c_long
        com_result = ole32.CoInitializeEx(None, 0x2)  # COM apartment for shell APIs.
        com_initialized = com_result in (0, 1)
        process_handle = None
        try:
            info = ShellExecuteInfo()
            info.cbSize = ctypes.sizeof(info)
            info.fMask = 0x40  # SEE_MASK_NOCLOSEPROCESS
            info.lpVerb = "open"
            info.lpFile = target
            info.nShow = 1  # SW_SHOWNORMAL
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            execute = shell32.ShellExecuteExW
            execute.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
            execute.restype = ctypes.c_int
            if not execute(ctypes.byref(info)):
                error_code = ctypes.get_last_error()
                raise OSError(error_code, f"Windows could not open {target}")
            process_handle = info.hProcess
            if process_handle:
                get_pid = ctypes.WinDLL("kernel32", use_last_error=True).GetProcessId
                get_pid.argtypes = [ctypes.c_void_p]
                get_pid.restype = ctypes.c_ulong
                process_id = get_pid(process_handle)
                if process_id:
                    threading.Thread(
                        target=ApplicationLauncher._focus_process_window,
                        args=(process_id,),
                        name="roman-open-app-focus",
                        daemon=True,
                    ).start()
        finally:
            if process_handle:
                close_handle = ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle
                close_handle.argtypes = [ctypes.c_void_p]
                close_handle.restype = ctypes.c_int
                close_handle(process_handle)
            if com_initialized:
                ole32.CoUninitialize()

    @staticmethod
    def _focus_process_window(process_id: int) -> None:
        """Raise the launched app after its window appears, without blocking Roman."""
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            callback_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
            enum_windows = user32.EnumWindows
            enum_windows.argtypes = [callback_type, ctypes.c_void_p]
            enum_windows.restype = ctypes.c_bool
            get_pid = user32.GetWindowThreadProcessId
            get_pid.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
            get_pid.restype = ctypes.c_ulong
            is_visible = user32.IsWindowVisible
            show_window = user32.ShowWindow
            set_foreground = user32.SetForegroundWindow
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                found: list[int] = []

                @callback_type
                def visit(hwnd, _lparam):
                    owner = ctypes.c_ulong()
                    get_pid(hwnd, ctypes.byref(owner))
                    if owner.value == process_id and is_visible(hwnd):
                        found.append(hwnd)
                        return False
                    return True

                enum_windows(visit, None)
                if found:
                    show_window(found[0], 9)  # SW_RESTORE
                    set_foreground(found[0])
                    return
                time.sleep(0.05)
        except Exception:
            logger.debug("Could not bring the opened application to the foreground", exc_info=True)

    @staticmethod
    def _open_notepad_small() -> None:
        if os.name != "nt":
            raise OSError("Notepad is only available on Windows")
        process = subprocess.Popen(["notepad.exe"], close_fds=True)
        threading.Thread(
            target=ApplicationLauncher._resize_window,
            args=(process.pid, 840, 600),
            name="roman-notepad-window",
            daemon=True,
        ).start()

    @staticmethod
    def _resize_window(process_id: int, width: int, height: int) -> None:
        """Resize a newly opened Notepad window asynchronously."""

        try:
            user32 = ctypes.windll.user32
            enum_windows = user32.EnumWindows
            enum_windows.argtypes = [ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p), ctypes.c_void_p]
            enum_windows.restype = ctypes.c_bool
            get_pid = user32.GetWindowThreadProcessId
            get_title = user32.GetWindowTextW
            is_visible = user32.IsWindowVisible
            move_window = user32.MoveWindow
            screen_width = user32.GetSystemMetrics(0)
            screen_height = user32.GetSystemMetrics(1)
            left = max(0, (screen_width - width) // 2)
            top = max(0, (screen_height - height) // 2)

            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                found: list[int] = []

                @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
                def visit(hwnd, _lparam):
                    owner = ctypes.c_ulong()
                    get_pid(hwnd, ctypes.byref(owner))
                    title = ctypes.create_unicode_buffer(256)
                    get_title(hwnd, title, len(title))
                    if is_visible(hwnd) and (owner.value == process_id or "notepad" in title.value.casefold()):
                        found.append(hwnd)
                        return False
                    return True

                enum_windows(visit, None)
                if found:
                    move_window(found[0], left, top, width, height, True)
                    user32.SetForegroundWindow(found[0])
                    return
                time.sleep(0.05)
        except Exception:
            # Launch remains successful if Windows declines window positioning.
            return
