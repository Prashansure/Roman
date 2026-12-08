# Roman

Roman is a local Windows desktop AI assistant. It provides a Tkinter chat
window, optional microphone input, local speech-to-text, a local Ollama model,
text-to-speech, conversation history, and long-term memory.

Roman is designed to work offline after its Python packages, Whisper model,
Ollama model, and Windows audio components are available. User conversations
and memories are stored on the local computer; Roman does not require a cloud
AI API.

## What Roman can do

- Chat with the local Ollama model `llama3.2:3b`.
- Accept typed messages from the chat box.
- Record microphone input and transcribe it with Faster-Whisper.
- Read streamed answers aloud with Windows speech synthesis.
- Save conversation history locally and restore it after a restart.
- Remember stable user facts, preferences, projects, and important facts.
- Retrieve only relevant memories instead of sending the entire memory store to
  Ollama.
- Use explicit `/remember`, `/memory list`, and `/forget` commands.
- Answer identity questions using the stored user profile rather than guessing.
- Open selected Windows applications, settings, websites, and user files through
  the controlled application launcher.
- Cancel an active response, pause speech, start a new conversation, and close
  cleanly.

Roman does not use a cloud vector database or embeddings. SQLite FTS5 and
deterministic token matching are used for relevant local retrieval.

## How the project works

The main flow is:

```text
Windows / Tkinter UI
        |
        v
Assistant coordinator
        |
        +--> typed message --------------------+
        |                                       |
        +--> microphone -> WAV -> Whisper ------+
                                                v
                                      command / identity / app routing
                                                |
                                                v
                                  memory retrieval + prompt limits
                                                |
                                                v
                                    Ollama llama3.2:3b response stream
                                                |
                          +---------------------+---------------------+
                          |                                           |
                    save conversation                         Windows speech
                          |                                           |
                          +---------------------+---------------------+
                                                |
                                                v
                                  optional durable-memory extraction
```

### Startup flow

1. `main.py` creates a Windows single-instance guard. A second Roman window is
   refused instead of opening a duplicate assistant.
2. Tkinter creates the main window.
3. `Assistant` creates the configured memory backend, Ollama client, Whisper
   transcriber, speech engine, and application launcher.
4. `RomanWindow` builds the sidebar, chat area, composer, controls, settings
   dialogs, and event polling.
5. Roman starts Ollama preparation in a background thread. If Ollama is already
   available, Roman uses it. If it is not available and the local executable can
   be found, Roman attempts to start `ollama serve`.
6. The UI becomes available while background services finish preparing.

### Typed-message flow

When the user presses Enter or the send button:

1. The UI passes the text to `Assistant.send_message()`.
2. Empty text is ignored.
3. Exact memory commands are handled locally and do not call Ollama.
4. Normal text is saved as a user message before the model is called. If that
   save fails, the request is not sent.
5. Explicitly stated user names are saved after the user message succeeds.
6. Roman checks for a supported local application/file request and for a direct
   identity answer such as the user's name.
7. Otherwise, relevant facts and relevant recent messages are retrieved.
8. History, memory, the system prompt, and the current query are bounded by the
   configured character limits.
9. Ollama streams the answer token by token to the UI and speech queue.
10. The complete assistant answer is saved to conversation history.
11. For eligible turns, Roman makes a second Ollama call that extracts only
    stable user information. Greetings and short questions skip this extra call.

### Voice-message flow

1. The Voice button or `C` starts `Microphone` recording.
2. Audio is captured as a temporary WAV file.
3. Stopping the recording starts a worker thread for transcription.
4. `Transcriber` loads Faster-Whisper on first use and transcribes the WAV file.
   CUDA/float16 is used when configured and available; the implementation can
   fall back to CPU/int8 when CUDA is unavailable.
5. The temporary WAV file is removed after processing.
6. The transcript follows the same command, identity, memory, Ollama, history,
   and speech flow as a typed message.

### Cancellation and shutdown

Roman uses worker threads so the Tkinter window remains responsive. A shared
cancellation event stops an active request, streaming speech, and transcription
work where the underlying library allows it. Closing the window stops the
microphone, cancels Ollama, closes speech resources, unloads Whisper, closes the
memory backend, and releases the single-instance guard.

## Requirements

Roman currently targets Windows and Python 3.12. The most important rule is to
use the same Python interpreter for installation, testing, and running Roman.
If VS Code shows Python 3.12 but an existing terminal reports another version,
close that terminal and open a new one, or use the full interpreter path.

Required local components:

- Python 3.12
- Ollama for Windows
- Ollama model `llama3.2:3b`
- A working microphone for voice input
- Windows speech support for text-to-speech
- NVIDIA CUDA support is recommended for faster Whisper transcription, but CPU
  fallback is supported

## Installation

Open PowerShell in this folder:

```powershell
python --version
python -m pip install -r requirements.txt
```

The current released `faster-whisper` package and PyAV 19 can be incompatible:
Faster-Whisper 1.2.1 passes an argument that PyAV 19 removed. Install the
compatible PyAV version in the same Python environment:

```powershell
python -m pip install --force-reinstall "av==18.1.0"
```

Verify the important packages:

```powershell
python -c "import faster_whisper, ollama, pyaudio; print('Roman voice and Ollama packages OK')"
```

If `python --version` prints Python 3.12 but the import fails, the package was
installed into a different Python. Use the exact interpreter path instead, for
example:

```powershell
& "C:\Users\prash\AppData\Local\Programs\Python\Python312\python.exe" -m pip install -r requirements.txt
& "C:\Users\prash\AppData\Local\Programs\Python\Python312\python.exe" -m pip install --force-reinstall "av==18.1.0"
```

## Ollama setup

Install Ollama for Windows, then make sure the required model exists:

```powershell
ollama list
ollama pull llama3.2:3b
```

Roman normally tries to prepare a local Ollama server automatically. For a
manual check, run this in a separate terminal and leave it open:

```powershell
ollama serve
```

The default local endpoint is `http://127.0.0.1:11434`. If Roman reports
`WinError 10060`, `WinError 10061`, or “couldn't reach the local model”, Ollama
is not responding at that endpoint. Check that Ollama is running, that the
model is installed, and that port 11434 is not blocked or occupied by a broken
second Ollama process.

## Starting Roman

From the project folder:

```powershell
python main.py
```

The included `Start Roman.bat` also starts `main.py`, but it uses the `python`
available on Windows PATH. When multiple Python versions are installed, the
explicit interpreter command is safer:

```powershell
& "C:\Users\prash\AppData\Local\Programs\Python\Python312\python.exe" ".\main.py"
```

Roman prevents two simultaneous instances. If the UI says Roman is already
running, close the existing window before starting another copy.

## User interface and controls

### Sidebar

- **New conversation** starts a new local session.
- **Conversation history** shows saved sessions and allows opening, renaming,
  and deleting them.
- **Settings** changes appearance preferences such as text size and reduced
  motion.
- **Voice settings** selects the microphone and speech options exposed by the
  UI.
- **Model information** shows the configured local model/runtime information.

### Keyboard controls

| Control | Action |
| --- | --- |
| Enter | Send the current message |
| Shift+Enter | Insert a newline |
| `C` | Start or stop microphone recording |
| Voice button | Start or stop microphone recording |
| `A` | Resume speech |
| `B` | Pause speech |
| `E` or Escape | Cancel generation or speech |
| Ctrl+N | Start a new conversation |
| Ctrl+Shift+M | Toggle microphone recording |
| Window close button | Shut down Roman |

The keyboard handler ignores Control and Alt shortcuts while allowing the
NumLock state on Windows. The UI thread owns Tkinter widgets; worker threads
publish events through the thread-safe event queue instead of updating widgets
directly.

## Memory system

### Active backend

The current configuration uses SQLite:

```python
# config/settings.py
MEMORY_BACKEND = "sqlite"
SQLITE_MEMORY_PATH = BASE_DIR / "memory" / "roman_memory.sqlite3"
```

The configured SQLite database must contain the validated migration manifest.
Roman refuses an invalid or unvalidated configured database instead of silently
creating a replacement or silently switching backends.

The SQLite database contains:

- `memory_facts`: structured facts with stable IDs, category, subject,
  property, fact text, timestamps, source, import time, active state, and
  provenance fields.
- `conversation_sessions` and `conversation_messages`: local conversation
  history with stable session/message IDs.
- FTS5 tables for fact and conversation search.
- `schema_meta`: the schema version.
- `migration_sources`: source hashes, imported time, and expected counts used to
  validate migration integrity.

Facts that are no longer active are preserved for provenance and conflict
history. They are excluded from normal retrieval rather than physically erased.

### Legacy JSON data

The original file-backed data remains available in:

- `memory/memory.json`: user, assistant, preference, project, and important-fact
  data.
- `memory/conversations/YYYY-MM-DD.json`: dated conversation entries.

The JSON backend is still implemented and can be selected explicitly with
`MEMORY_BACKEND = "json"`. The current live setting is SQLite, so do not change
the setting casually without backing up and validating the target data.

JSON writes use an in-process lock and atomic temporary-file replacement. If
`memory.json` is malformed, Roman preserves it as a timestamped
`memory.corrupt.*.json` file and creates a clean default structure.

### What is remembered

Roman is intended to remember durable information such as:

- The user's name or explicit identity information.
- Stable preferences.
- Ongoing projects.
- Important long-term facts explicitly supplied by the user.

Roman should not remember greetings, ordinary questions, temporary conversation,
assistant guesses, or facts inferred without evidence. The extraction filter
rejects common junk such as `undefined`, assistant identity claims, questions,
and “forget/delete” requests.

### Retrieval and prompt limits

Memory retrieval is bounded and relevant rather than dumping the full database
into every prompt. The current limits in `config/settings.py` are:

| Setting | Current value | Meaning |
| --- | ---: | --- |
| `MEMORY_MAX_FACTS` | 8 | Maximum retrieved long-term facts |
| `MEMORY_MAX_MESSAGES` | 6 | Maximum relevant conversation messages |
| `MEMORY_MAX_RECENT_MESSAGES` | 12 | Recent-history candidates considered |
| `MEMORY_MAX_FACT_CHARS` | 500 | Maximum size of one fact |
| `MEMORY_MAX_MESSAGE_CHARS` | 1000 | Maximum size of one retrieved message |
| `MEMORY_MAX_CONTEXT_CHARS` | 6000 | Maximum rendered memory context |
| `MEMORY_MAX_PROMPT_CHARS` | 16000 | Total character budget |

The prompt budget is character-based, not token-based. It includes the fixed
system prompt, retrieved memory, selected history, and the current query.
History is trimmed before the current query is removed. This is a practical
limit until a tokenizer is chosen and maintained for the configured model.

SQLite uses FTS5 search for relevant facts/messages. JSON retrieval uses the
same deterministic token-ranking concepts over the JSON representation.

## Explicit memory commands

Memory changes are intentionally explicit. An ordinary message cannot delete a
memory or silently supersede one.

### Remember a fact

```text
/remember category=user key=name value=Prashan
/remember category=projects key=name value=Roman
/remember category=preferences key=theme value=dark
```

The command requires all three fields: `category`, `key`, and `value`.
Duplicates are reported instead of inserted again. Conflicts are retained and
reported instead of being silently overwritten.

### List memories

```text
/memory list
/memory list category=projects
```

The response includes each active memory's exact ID, category, key, and value.

### Forget one memory

First search by key if necessary:

```text
/forget key=name
```

If more than one candidate is possible, Roman asks for an exact ID and deletes
nothing. Delete only the selected record:

```text
/forget id=<exact-memory-id>
```

`/forget confirm id=<exact-memory-id>` is also accepted. A normal sentence such
as “forget my project” is not treated as a deletion command.

## Identity behavior

Roman has two separate identities:

- Roman's configured assistant name is `Roman`.
- The user's name is stored separately under the user profile.

If the user explicitly says “My name is Prashan”, Roman saves that name after
successfully saving the user message. When asked “What is my name?”, Roman uses
the authoritative user profile fact. Assistant messages, old guesses, and
assistant-name facts are not treated as evidence about the user.

## Conversation persistence

Every accepted user message is saved before an Ollama request is sent. The
assistant answer is saved after generation completes. This prevents a failed
history write from being mistaken for a successful request and preserves the
conversation across restarts.

The JSON conversation format is a list of entries similar to:

```json
{
  "timestamp": "2026-11-20T12:34:56+05:30",
  "role": "user",
  "content": "My name is Prashan.",
  "session_id": "a-stable-session-id"
}
```

SQLite stores the same logical roles in normalized session/message tables and
also keeps source and import metadata when records came from JSON.

## Migration and validation tools

The migration tools are separate from normal chat operation.

### Read-only validation

The command defaults to a dry run and does not modify JSON files:

```powershell
python -m memory.migrate_json `
  --memory memory/memory.json `
  --conversations memory/conversations `
  --database memory/roman_memory.validation.sqlite3
```

The validator checks JSON shape, malformed entries, proposed fact/message
counts, deterministic IDs, and source hashes.

### Apply migration

Applying requires the explicit `--apply` flag and a separate target database:

```powershell
python -m memory.migrate_json `
  --memory memory/memory.json `
  --conversations memory/conversations `
  --database memory/roman_memory.new.sqlite3 `
  --apply
```

Before any real migration:

1. Copy `memory/memory.json` and the complete `memory/conversations/` directory
   to a dated backup folder.
2. Record SHA-256 hashes and source fact/message counts.
3. Run the dry-run validator and review all issues.
4. Apply to a new SQLite path, never directly over a JSON file.
5. Check SQLite integrity, schema version, FTS counts, IDs, source hashes, and
   expected record counts.
6. Re-run the migration to confirm it is idempotent.
7. Keep the original JSON files unchanged until the new database has been
   reviewed and backed up.

An import is transactional. A failed import rolls back the target database, and
the same source can be safely retried after the failure is understood.

## Important files and folders

### Application entry and configuration

| File | Purpose |
| --- | --- |
| `main.py` | Starts the Tkinter window, single-instance guard, assistant, and background Ollama preparation. |
| `Start Roman.bat` | Windows launcher that changes to the Roman folder and runs `main.py` with the PATH-selected Python. |
| `config/settings.py` | Central settings: backend, database path, prompt limits, Whisper, Ollama, microphone, colors, fonts, and window size. |
| `config/roman_ui_preferences.json` | User interface preferences saved by the UI, such as text size and reduced motion. |
| `requirements.txt` | Python package requirements, including Faster-Whisper, Ollama, PyAudio, Pillow, and CUDA runtime packages. |

### User interface

| File | Purpose |
| --- | --- |
| `ui/main_window.py` | Builds the complete Tkinter UI, renders Markdown/code, handles sidebar actions, displays states/events, and connects controls to `Assistant`. |
| `assets/roman_logo.png` | Roman logo used in the window. |
| `assets/roman_desktop_icon_upright.ico` | Windows application icon. |

### Core orchestration

| File | Purpose |
| --- | --- |
| `core/assistant.py` | Main coordinator for text, voice, memory commands, identity answers, prompt preparation, Ollama streaming, speech, cancellation, and shutdown. |
| `core/state.py` | Defines assistant states and the thread-safe event queue used by worker threads and Tkinter. |
| `core/json_io.py` | Provides atomic JSON writes and the process-wide JSON write lock. |
| `core/instance_guard.py` | Prevents two Roman instances from running at the same time on Windows. |
| `core/__init__.py` | Marks the core folder as a Python package. |

### Local model and audio

| File | Purpose |
| --- | --- |
| `llm/ollama_client.py` | Builds the system prompt, checks/starts local Ollama, verifies the model, streams answers, retries connection errors, supports cancellation, and performs optional memory extraction. |
| `audio/microphone.py` | Lists input devices, records microphone samples to temporary WAV files, and stops/closes recording safely. |
| `audio/whisper.py` | Lazy-loads Faster-Whisper, chooses CUDA or CPU settings, transcribes WAV files, and unloads the model during shutdown. |
| `speech/tts.py` | Queues streamed text, splits it into speech-sized pieces, launches Windows speech synthesis, and supports pause/resume/cancel. |
| `controls/keyboard.py` | Binds keyboard shortcuts and protects text input from shortcut interception. |
| `controls/app_launcher.py` | Recognizes safe application, website, settings, and file-opening requests and uses Windows shell APIs without executing arbitrary scripts. |

### Memory and persistence

| File | Purpose |
| --- | --- |
| `memory/memory_manager.py` | Legacy JSON memory and dated conversation manager. Handles loading, validation, atomic writes, recent history, duplicate checks, name persistence, and corruption recovery. |
| `memory/backend_adapter.py` | Common interface used by the assistant for JSON or validated SQLite, bounded retrieval, memory commands, conversation persistence, and backend errors. |
| `memory/commands.py` | Strict parser/executor for `/remember`, `/memory list`, and `/forget`. |
| `memory/identity.py` | Extracts explicit names, answers identity questions, and filters unsafe or transient extracted facts. |
| `memory/retrieval.py` | Deterministic JSON retrieval, SQLite-compatible result types, relevance ranking, clipping, history selection, and character-budget enforcement. |
| `memory/sqlite_backend.py` | SQLite schema, transactions, stable IDs, deduplication, conflict preservation, FTS5 search, conversation storage, and migration integrity checks. |
| `memory/migration_validator.py` | Read-only inspection of JSON memory/conversation sources, proposed records, counts, issues, and hashes. |
| `memory/migrate_json.py` | Explicit dry-run/apply migration command with validation, source preservation checks, and idempotent transactional import. |
| `memory/shadow_compare.py` | Compares JSON and SQLite retrieval results using isolated synthetic data. |
| `memory/memory.json` | Legacy JSON long-term memory source. Keep it backed up and unchanged during migration review. |
| `memory/conversations/` | Legacy dated conversation history. |
| `memory/roman_memory.sqlite3` | Current validated SQLite memory and conversation database. |

### Tests

The `tests/` folder covers the main reliability and integration paths:

| File | Coverage |
| --- | --- |
| `test_app_launcher.py` | Safe application/file request parsing and launch behavior. |
| `test_ollama_autostart.py` | Local Ollama readiness, model checks, startup, and failure behavior. |
| `test_identity_consistency.py` | User/assistant identity separation and extraction filtering. |
| `test_phase1_foundation.py` | JSON safety, persistence, timestamps, commands, and prompt budgeting. |
| `test_phase2_runtime.py` | Runtime controls, dependency-related paths, cancellation, and keyboard behavior. |
| `test_phase2_reliability.py` | Phase 2 assistant and persistence reliability. |
| `test_phase3_memory_backend.py` | SQLite schema, FTS5, CRUD, duplicates, conflicts, malformed input, and transactions. |
| `test_phase3_acceptance.py` | Migration/backend acceptance behavior and storage preservation. |
| `test_phase3_integration_prep.py` | Adapter, feature flags, retrieval budgets, commands, errors, and shadow comparison. |
| `test_phase3_assistant_integration.py` | Assistant integration with fake LLM/storage and command routing. |
| `test_streaming_speech.py` | Streamed answer and speech queue behavior. |

Run all tests from the `roman_assistant` folder:

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

## Troubleshooting

### `No module named 'faster_whisper'`

Roman is running with a Python interpreter different from the one where
Faster-Whisper was installed. Check:

```powershell
python --version
python -c "import faster_whisper; print('faster-whisper OK')"
```

Install into that exact interpreter or run Roman with the interpreter that has
the package.

### `open() got an unexpected keyword argument 'metadata_errors'`

This is the Faster-Whisper/PyAV compatibility problem. Use:

```powershell
python -m pip install --force-reinstall "av==18.1.0"
```

### `Couldn't reach the local model`, `WinError 10060`, or `WinError 10061`

Ollama is not responding. Check:

```powershell
ollama list
Invoke-WebRequest http://127.0.0.1:11434/api/tags
```

Start Ollama with `ollama serve`, confirm `llama3.2:3b` is installed, and make
sure another process is not occupying or blocking port 11434.

### Model-not-installed message

Install the configured model once:

```powershell
ollama pull llama3.2:3b
```

### `Microphone unavailable` or `No module named 'pyaudio'`

Check the package in the same Python environment:

```powershell
python -c "import pyaudio; print('PyAudio OK')"
```

Use Voice settings to select the correct input device. The default configured
device index is `1`; hardware numbering can differ between computers.

### `Transcription failed`

Check the entire voice chain in order:

1. PyAudio imports successfully.
2. The selected microphone is available.
3. Faster-Whisper imports successfully.
4. PyAV is below version 19 for Faster-Whisper 1.2.1.
5. The Whisper model can load with the configured CUDA/CPU settings.

### Memory backend error

The configured SQLite backend requires a valid database and migration manifest.
Do not delete the database or switch backends blindly. Back up the JSON files,
run the read-only validator, inspect the target database integrity, and only
then change `MEMORY_BACKEND`.

### Corrupt JSON

Roman preserves a malformed `memory.json` as a timestamped
`memory.corrupt.*.json` file before creating a clean default file. Keep the
recovery copy and inspect it before restoring anything.

## Safety and data-preservation rules

- Back up `memory/memory.json`, `memory/conversations/`, and the SQLite database
  before migration or manual repair.
- Never use `--apply` until the dry-run report, hashes, counts, and target path
  have been reviewed.
- Do not replace JSON source files with a database file.
- Do not delete superseded SQLite facts if provenance is needed.
- Use exact memory IDs for forgetting; ambiguous requests must not delete data.
- Keep Ollama, Whisper, and Roman on compatible versions in the same Python
  environment.
- Do not commit local databases, personal memory, conversation history, or
  backup files unless that is an intentional project decision.

## Current configuration summary

The current `config/settings.py` uses:

```text
Memory backend:       SQLite
SQLite path:          memory/roman_memory.sqlite3
Ollama model:         llama3.2:3b
Ollama keep-alive:    30m
Whisper model:        base
Whisper device:       cuda
Whisper compute type: float16
Microphone index:     1
Prompt budget:        16,000 characters
Recent-history limit: 12 messages
```

The values can be changed in `config/settings.py`, but backend and prompt
changes should be tested with the full test suite before normal use.
