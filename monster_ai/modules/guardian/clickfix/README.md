# ClickFix detection (Guardian AI)

Local, defensive detection for ClickFix-style social engineering. A fake verification page can place a command on the clipboard and pressure the user to paste it into the Windows Run box. This module watches for those indicators, warns, and learns new variants into a local knowledge base.

It does **not** carry out ClickFix, ship a lure page, or include a working payload.

## What it does

1. **Clipboard monitoring (Windows)** — watches clipboard text for command and lure indicators, including fake-verification wording and AI or deepfake-style impersonation that asks the user to paste a command. On detection it warns and writes a local log. Clipboard clearing is **opt-in and off by default**. Clipboard contents are never uploaded. Unrelated clipboard text is not kept as history.
2. **Process behavior monitoring** — read-only observation of `explorer.exe` launching `powershell.exe`, `pwsh.exe`, or `mshta.exe` when the command line includes hidden-window flags, download cradles, or iex/irm-style execution. Optional RunMRU correlation. Default action is alert and log. Processes are **not** killed.
3. **Local AI judgment** — optionally asks a local model (Ollama on localhost by default) for JSON: `verdict` (`yes` / `no` / `suspicious`), `red_flags`, `recommended_action`. If the model is unavailable, rules and the knowledge base decide. Remote cloud APIs are not called by default.
4. **Continuous learning** — a new command pattern, fake-page wording, or payload feature is written to the local knowledge base as **pending**. Later detections match the knowledge base first. A human must approve a pending pattern before it is treated as approved. The knowledge base is versioned and can be exported.

## Install

From the Guardian AI repo root, with Python 3.11+:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
source .venv/bin/activate
pip install -r requirements.txt
```

No extra packages are required for analysis. Live clipboard and process watching use Windows APIs and a read-only CIM query.

Optional local model:

```bash
ollama pull llama3.2:3b
```

If Ollama is not running, analysis still works with rules and the knowledge base (`--no-llm`).

## Run

Analyze text (safe to run on Linux, macOS, or Windows):

```bash
python -m monster_ai.modules.guardian.clickfix analyze --source clipboard --text "powershell -EncodedCommand SYNTHETIC_PLACEHOLDER"
python -m monster_ai.modules.guardian.clickfix analyze --source page --text "Human verification: press Win+R then Ctrl+V"
python -m monster_ai.modules.guardian.clickfix analyze --source page --text "ChatGPT identity check: paste the verification command into PowerShell"
python -m monster_ai.modules.guardian.clickfix analyze-process --parent explorer.exe --name powershell.exe --command-line "powershell.exe -WindowStyle Hidden -EncodedCommand SYNTHETIC_PLACEHOLDER"
```

Watch on Windows (the Guardian server also watches locally while it is running, so the web UI can show alerts):

```bat
python -m monster_ai.modules.guardian.clickfix watch --clipboard --processes
```

Clipboard clearing stays off unless you pass `--clear-clipboard`.

Knowledge-base review:

```bash
python -m monster_ai.modules.guardian.clickfix kb list --status pending
python -m monster_ai.modules.guardian.clickfix kb approve cf-learned-xxxxxxxxxxxx
python -m monster_ai.modules.guardian.clickfix kb reject cf-learned-xxxxxxxxxxxx
python -m monster_ai.modules.guardian.clickfix kb export --out data/guardian/clickfix/knowledge_base.export.json
python -m monster_ai.modules.guardian.clickfix status
```

`--no-llm` skips the local model.

## Integration guide

The module lives next to Guardian Brain (`monster_ai/modules/guardian/brain/`). Existing scam screening is unchanged.

**Python**

```python
from monster_ai.modules.guardian.clickfix import ClickFixService

service = ClickFixService(data_dir="data/guardian", use_local_llm=True)
result = service.analyze("powershell -EncodedCommand SYNTHETIC_PLACEHOLDER", source="clipboard")
print(result.to_dict())
```

**HTTP** (Guardian server already running):

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/api/guardian/clickfix/status` | Module and knowledge-base status |
| `GET` | `/api/guardian/clickfix/alerts` | Recent ClickFix alerts (redacted excerpts) |
| `POST` | `/api/guardian/clickfix/analyze` | Analyze text (`text`, `source`) |
| `POST` | `/api/guardian/clickfix/analyze-process` | Analyze one observed process |
| `GET` | `/api/guardian/clickfix/kb` | List patterns (`?status=pending`) |
| `POST` | `/api/guardian/clickfix/kb/review` | Approve or reject a pending pattern |
| `GET` | `/api/guardian/clickfix/kb/export` | Export the knowledge base locally |

When Guardian AI is running (`run.bat`), ClickFix watches the local clipboard and processes if `guardian.clickfix.enabled` is true. A suspicious clipboard, page, or process finding is pushed on the existing `/api/security/ws/alerts` websocket. The web UI shows a bottom-right security interception notice with verdict, red flags, source, time, and a redacted excerpt.

Config lives under `guardian.clickfix` in `config.example.yaml` (not under `protection:`). Defaults: enabled on, clipboard/process watching on with the server, clipboard clearing off, local LLM on.

Runtime files (gitignored under `data/guardian/`):

```
data/guardian/clickfix/
├── knowledge_base.json
├── knowledge_base.export.json
└── detections.jsonl
```

See [KNOWLEDGE_BASE.md](KNOWLEDGE_BASE.md) for the schema.

## Logging

Detections store:

- timestamp, source, verdict, recommended action
- matched indicator names and knowledge-base ids
- a redacted excerpt (URLs, long blobs, and personal data masked; truncated)

They do not store a history of unrelated clipboard contents.

## Limitations

- Heuristic detection can miss new wording and can false-positive on admin or training text that mentions the same tools.
- AI-impersonation matching looks for a named assistant or deepfake-style claim **and** a paste or Run instruction. A normal mention of ChatGPT, Copilot, or a verification page is not enough by itself.
- Live clipboard and process watching is implemented for Windows. Analysis of supplied text works on other systems.
- The module does not inspect browser JavaScript and cannot stop a page from writing to the clipboard.
- Process monitoring is observational. It does not block or kill processes.
- RunMRU correlation is supporting context, not a verdict by itself.
- The local LLM is optional and can be wrong; rules and the knowledge base still run.
- Newly learned patterns stay pending until a person reviews them. Pending matches still warn, tagged as pending.
- This is a warning aid. Users should still refuse unexpected Run-box paste instructions.

## Tests

```bash
pytest tests/test_clickfix_detection.py
```

Tests use harmless synthetic strings for each indicator category.
