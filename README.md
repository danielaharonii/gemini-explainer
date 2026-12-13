# Gemini Explainer

- **Name:** Daniel Aharoni
- **ID:** 211692488

Explains PowerPoint presentations slide by slide using Google's **Gemini** model.

The project has two stages:

1. **Explainer script** — reads a `.pptx` file, extracts the text of every slide, asks Gemini
   to explain each slide to a beginner software developer (all slides concurrently, with
   `asyncio`) and saves the explanations to a JSON file.
2. **Web system ("Sharing is Caring")** — the same capability as a service: a Flask **Web API**
   that accepts uploads, an **Explainer** service that processes them in the background, and a
   **Python client** package for developers.

## Contents

- [Architecture](#architecture)
- [Project structure](#project-structure)
- [Setup](#setup)
- [Running the system](#running-the-system)
- [Web API reference](#web-api-reference)
- [Python client](#python-client)
- [Interfaces between the components](#interfaces-between-the-components)
- [Logs](#logs)
- [Command-line explainer (stage 1)](#command-line-explainer-stage-1)
- [Design decisions](#design-decisions)
- [Tests](#tests)
- [Questions for thought](#questions-for-thought)

## Architecture

```
                 HTTP                                   shared folders
 ┌────────────┐  POST /upload        ┌───────────┐  writes   ┌──────────┐  reads   ┌─────────────┐
 │   Python   │ ───────────────────► │           │ ────────► │ uploads/ │ ───────► │             │
 │   client   │  {uid}               │  Web API  │           └──────────┘          │  Explainer  │ ──► Gemini
 │  (or any   │ ◄─────────────────── │  (Flask)  │           ┌──────────┐  writes  │  (service)  │
 │ HTTP tool) │  GET /status/<uid>   │           │ ◄──────── │ outputs/ │ ◄─────── │             │
 └────────────┘ ───────────────────► └───────────┘   reads   └──────────┘          └─────────────┘
```

- The **Web API** and the **Explainer** are two completely separate programs. They are started
  separately, run independently, never import each other's code, and communicate **only**
  through the `uploads/` and `outputs/` folders.
- A user uploads a file and immediately gets a UID back. The Explainer picks the file up in the
  background (it scans every 10 seconds), and the user checks the status with the UID until it is
  `done`.

## Project structure

```
gemini-explainer/
├── explainer/                    # Component 1: the Explainer (stage 1 code + background service)
│   ├── service.py                # the service: watches uploads/, writes outputs/   (python -m explainer.service)
│   ├── pipeline.py               # parse → explain slides concurrently → save JSON
│   ├── pptx_parser.py            # extracts slide text with python-pptx (incl. tables & groups)
│   ├── text_utils.py             # whitespace / formatting sanitization
│   ├── prompts.py                # prompt design
│   ├── gemini_client.py          # async Gemini wrapper: timeout, retries, 429 handling, concurrency cap
│   ├── config.py                 # shared folder locations
│   ├── logging_setup.py          # console + daily rotating log file
│   ├── cli.py, __main__.py       # stage-1 command-line tool        (python -m explainer <file.pptx>)
├── web_api/                      # Component 2: the Web API (Flask)
│   ├── app.py                    # the endpoints                     (python -m web_api)
│   ├── storage.py                # saving uploads, finding them by UID, reading outputs
│   ├── server.py, __main__.py    # starts the server
│   ├── config.py                 # shared folder locations
│   └── logging_setup.py          # console + daily rotating log file
├── client/                       # Component 3: the Python client, as an installable package
│   ├── pyproject.toml
│   └── src/explainer_client/     # ExplainerClient, Status, exceptions
├── tests/                        # unit, component and system tests
├── demo/demo_presentation.pptx   # sample presentation used by the tests
├── scripts/create_demo_presentation.py
├── requirements.txt
└── pytest.ini
```

Created automatically at runtime (git-ignored): `uploads/`, `outputs/`, `logs/`.

## Setup

Requires **Python 3.10+**.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt    # also installs the client package in editable mode
```

### Gemini API key

1. Sign in to [Google AI Studio](https://aistudio.google.com/) and create an API key.
2. Put it in your environment — **never** in the code:

```bash
export GEMINI_API_KEY="your-api-key"          # macOS / Linux
$env:GEMINI_API_KEY="your-api-key"            # Windows PowerShell
```

Alternatively, copy `.env.example` to `.env` and put the key there. `.env` is git-ignored.

## Running the system

Open **two terminals** in the project folder (with the virtual environment activated).

**Terminal 1 — the Web API:**

```bash
python -m web_api                  # http://127.0.0.1:5000   (options: --host, --port)
```

**Terminal 2 — the Explainer** (needs `GEMINI_API_KEY`):

```bash
python -m explainer.service        # scans uploads/ every 10s (options: --interval, --once, --model)
```

Both keep running until stopped with **Ctrl+C**. Now upload a presentation from Python:

```python
from explainer_client import ExplainerClient

with ExplainerClient("http://127.0.0.1:5000") as client:
    uid = client.upload("demo/demo_presentation.pptx")
    print(client.status(uid).status)          # 'pending'
    status = client.wait_until_done(uid)       # polls until 'done'
    print(status.explanation[0]["explanation"])
```

Or with any HTTP tool, e.g. `curl`:

```bash
curl -F "file=@demo/demo_presentation.pptx" http://127.0.0.1:5000/upload
curl http://127.0.0.1:5000/status/<uid>
```

## Web API reference

### `POST /upload`

Upload a presentation as `multipart/form-data`, in a field named **`file`**.

| Response | When |
|---|---|
| `201` `{"uid": "3f2a…"}` | The file was saved. |
| `400` `{"error": "..."}` | No file attached, not a `.pptx` file, or an empty file. |
| `413` `{"error": "..."}` | The file is larger than 50 MB. |

### `GET /status/<uid>` (also `GET /status?uid=<uid>`)

```json
{
  "status": "done",
  "filename": "demo_presentation.pptx",
  "timestamp": "2026-12-13T09:40:05+00:00",
  "explanation": [ { "slide_number": 1, "title": "...", "content": "...", "explanation": "...", "error": null } ]
}
```

| `status` | HTTP code | `explanation` |
|---|---|---|
| `"done"` — the upload has been processed | `200` | the parsed output JSON |
| `"pending"` — not processed yet (no output file) | `200` | `null` |
| `"not found"` — no upload with this UID | `404` | `null` (and `filename` / `timestamp` are `null`) |

`timestamp` is the upload time in UTC, in ISO 8601 format.

### `GET /health`

Returns `{"status": "ok"}` — a quick way to check that the server is up.

## Python client

The client lives in `client/` as an installable package named **`gemini-explainer-client`**
(import name `explainer_client`). `pip install -r requirements.txt` installs it in editable mode;
to install it on its own:

```bash
cd client
pip install --editable .
```

| Method | Returns | Raises |
|---|---|---|
| `upload(path)` | the UID (`str`) | `FileNotFoundError` if the file doesn't exist; `ExplainerClientError` on an error response |
| `status(uid)` | a `Status` object | `UploadNotFoundError` if the UID is unknown; `ExplainerClientError` on other errors |
| `wait_until_done(uid, timeout, poll_interval)` | the final `Status` | `TimeoutError` if not done in time |

`Status` has the properties `status`, `filename`, `timestamp` (a `datetime`) and `explanation`,
and the methods `is_done()` and `is_pending()`. `ExplainerClientError.status_code` holds the HTTP
status code of a failed request (or `None` if the server could not be reached).

## Interfaces between the components

These are the only things the components agree on. Changing one means changing both sides.

| Interface | Value |
|---|---|
| Upload endpoint | `POST /upload`, form field `file` → `{"uid": ...}` |
| Status endpoint | `GET /status/<uid>` → `{status, filename, timestamp, explanation}` |
| UID format | 32 lowercase hex characters (`uuid4().hex`) |
| Upload file name | `uploads/<timestamp>_<uid>_<original filename>` |
| Output file name | `outputs/<timestamp>_<uid>_<original filename without extension>.json` |
| Timestamp format | `YYYYMMDDTHHMMSSZ` (UTC), e.g. `20261213T094005Z` |
| Folder locations | `<project>/uploads`, `<project>/outputs`, `<project>/logs` |
| Folder overrides | env vars `GEMINI_EXPLAINER_UPLOADS_DIR`, `GEMINI_EXPLAINER_OUTPUTS_DIR`, `GEMINI_EXPLAINER_LOGS_DIR` |

- The default folders are resolved from the location of the code, not from the current working
  directory, so both components use the same folders no matter where they are started from.
- Because the components don't import each other, each one has its own small `config.py` with the
  same folder definitions.
- Files are written under a temporary name (starting with `.`) and then renamed. This way the
  Explainer never reads a half-uploaded file, and the Web API never reads a half-written output.

## Logs

Each component writes to its own log file, in its own sub-folder:

```
logs/
├── web_api/web_api.log        # Flask's request log + upload/status events
└── explainer/explainer.log    # every upload processed: before, after, errors
```

A new file is started every midnight (`TimedRotatingFileHandler`) and the last **5 days** are
kept. Logs also appear in the terminal. Every line includes the time, level, component and —
wherever relevant — the upload's UID, so one upload can be followed through both log files with a
simple search for its UID. Example from the Explainer:

```
2026-12-13 11:40:10 INFO [explainer.service] Processing upload uid=b7258e86… file='lecture.pptx' (32.3 KB, uploaded 2026-12-13T09:40:10+00:00)
2026-12-13 11:40:11 INFO [explainer.service] Finished upload uid=b7258e86… in 0.3s: 5 slide(s) explained, 0 failed -> 20261213T094010Z_b7258e86…_lecture.json
```

## Command-line explainer (stage 1)

The original script still works on a single file:

```bash
python -m explainer demo/demo_presentation.pptx
```

This writes `demo/demo_presentation.json` and prints its path.

```
usage: explainer [-h] [-o OUTPUT_DIR] [-m MODEL] [-t TIMEOUT] [-c CONCURRENCY] [-r RETRIES] [-v] pptx_path

  pptx_path                 path to the .pptx presentation
  -o, --output-dir DIR      folder for the output JSON (default: next to the presentation)
  -m, --model MODEL         Gemini model name (default: $GEMINI_MODEL or gemini-3.5-flash-lite)
  -t, --timeout SECONDS     timeout for a single API request (default: 60)
  -c, --concurrency N       maximum number of concurrent API requests (default: 5)
  -r, --retries N           retries per slide on timeouts, 429s and server errors (default: 3)
  -v, --verbose             show debug logging
```

The output is a JSON list with one entry per slide that contains text, in slide order:

```json
[
  {
    "slide_number": 3,
    "title": "Introduction to Recursion",
    "content": "A function that calls itself.\nBase case and recursive case.",
    "explanation": "Recursion is when a function solves a problem by calling itself ...",
    "error": null
  }
]
```

If a slide fails (after retries), its `explanation` is `null` and `error` says why.
The rest of the presentation is still processed.

## Design decisions

### Web system (stage 2)

- **Only new files are processed** — an upload is "new" exactly when its output file doesn't
  exist yet. This needs no extra state, survives restarts of the Explainer, and naturally avoids
  processing old uploads again and again. A file that can't be processed at all (e.g. a corrupt
  `.pptx`) is logged and skipped for the rest of the run, so it isn't retried every 10 seconds.
- **Concurrent processing** — all new uploads found in a scan are processed concurrently; the
  shared Gemini wrapper still caps the total number of requests in flight.
- **Unique, recoverable file names** — the stored name is `<timestamp>_<uid>_<original name>`.
  Since the timestamp and UID contain no underscores, the original name is recovered exactly,
  even if it contains underscores itself.
- **Safe file names** — directory parts are stripped from uploaded names (no path traversal) and
  characters that are invalid on Windows are removed; non-English names (e.g. Hebrew) are kept.
- **Validation** — the Web API accepts only non-empty `.pptx` files up to 50 MB, and every error
  is returned as JSON (`{"error": ...}`), never as an HTML page. UIDs are validated before
  searching, so input like `*` can't match other users' files.
- **Client vs. HTTP API** — the client hides HTTP details: it returns just the UID, parses the
  status into a `Status` object with a real `datetime`, and turns error responses into exceptions.

### Explainer core (stage 1)

- **Asynchronous execution** — every slide becomes a coroutine and they run together with
  `asyncio.gather`, using the SDK's async client (`client.aio.models.generate_content`).
- **Rate limits** — the Gemini free tier limits requests per minute and per day
  (see [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)). An
  `asyncio.Semaphore` caps the number of requests in flight (`--concurrency`), and HTTP 429
  responses are retried with exponential backoff (2s, 4s, 8s…). Server errors (5xx) and timeouts
  are retried the same way; other client errors (e.g. 400 / invalid key) are not.
- **Timeout** — every request is wrapped in `asyncio.wait_for` (`--timeout`).
- **Per-slide error handling** — a failing slide is logged and recorded in the JSON with
  its error; it never crashes the whole run.
- **Text extraction** — text is collected from text boxes and placeholders, from
  **tables** and from **grouped shapes**. Slides without text are skipped.
- **Sanitization** — Unicode normalization (non-breaking spaces etc.), removal of
  zero-width characters, PowerPoint's vertical-tab line breaks converted to newlines,
  repeated spaces/tabs collapsed, empty lines removed.
- **Prompt design** — a system instruction sets the role (a patient teaching assistant),
  audience (beginner developer), depth (plain language, define jargon, a short example) and
  length (~150–250 words). The per-slide prompt adds the presentation name and slide number as
  context, and the slide title and content.
- **SDK** — the assignment mentions `google-generativeai`; Google has since deprecated that
  package in favour of the official [`google-genai`](https://pypi.org/project/google-genai/) SDK,
  which is what this project uses. Likewise, the `gemini-pro` model has been retired, so the
  default is `gemini-3.5-flash-lite` (override with `--model` or `GEMINI_MODEL`).
- **Testability** — the Gemini client is injected into `GeminiExplainer`, so tests can replace
  it with a fake and run offline.

## Tests

```bash
pytest
```

**System test** — `tests/test_system.py` runs the whole system end to end:
start the Web API → start the Explainer → upload the demo presentation with the Python client →
check its status with the client until it is done.

- `test_end_to_end_with_real_processes` starts the Web API and the Explainer as **two separate
  processes** (from a different working directory) and uses the real Gemini API. It needs
  `GEMINI_API_KEY` and is skipped without it.
- `test_end_to_end_with_fake_gemini` runs the same flow offline, with both components in
  background threads (pytest fixtures) and Gemini replaced by a fake.

**Component tests** (fixtures run the Web API and the Explainer for each test):

| File | Covers |
|---|---|
| `test_web_api.py` | upload returns a UID; the file is saved with timestamp, UID and original name; invalid / empty / non-pptx uploads are rejected; `pending` right after upload; `done` with the parsed JSON; `404` for unknown UIDs |
| `test_client.py` | upload returns the UID; status returns a `Status` object; errors raise exceptions (unknown UID, rejected file, server down); `wait_until_done` timeout; Web API log file |
| `test_explainer_service.py` | new uploads are processed; **only new files are processed**; broken uploads are skipped and not retried; temporary files are ignored; output naming matches the Web API; Explainer log file |
| `test_cli.py`, `test_pipeline.py`, `test_gemini_client.py`, `test_pptx_parser.py`, `test_text_utils.py` | stage 1: CLI, parsing, sanitization, retries on 429, timeout, concurrency cap, per-slide errors |

The demo presentation includes an empty slide, messy whitespace, a table and grouped shapes.
To regenerate it: `python scripts/create_demo_presentation.py`.

## Questions for thought

**1. Why upload, then check status — instead of one request that returns the explanation?**
The straightforward alternative is a single request that uploads the file and waits for the
explanation in the response. The problem is that explaining a presentation calls a remote LLM and
can take tens of seconds or more. Holding an HTTP connection open that long is fragile (client,
proxy and server timeouts), and every waiting request ties up a server worker, so a few users
uploading at once could block everyone else. Splitting the work gives a fast, reliable API that
answers immediately, and lets the slow processing run separately — where it can be scaled,
restarted or rate-limited (important with the Gemini free tier) without affecting the API.

**2. Why a UID instead of the filename (or a timestamp)?**
Filenames are not unique: many users upload `lecture1.pptx`, and the same user can upload the
same file twice. Their uploads would overwrite each other, and one user could read another
user's results just by guessing a common filename. A timestamp doesn't solve it either: two
uploads can arrive in the same second, and timestamps are easy to guess. A random UUID is unique
in practice and unguessable, so it safely identifies exactly one upload.

**3. Why do the client and the Web API have different interfaces?**
They serve different users. The Web API speaks HTTP and JSON so that any language or tool can
use it. The Python client is for Python developers, so it speaks Python: it returns just the UID
(the only thing you need from an upload), raises exceptions instead of returning error codes, and
returns a `Status` object with a real `datetime` and helper methods instead of a raw dictionary.
`is_done()` is convenient because the first thing anyone does with a status is check whether the
explanation is ready — usually in a loop (which is exactly what `wait_until_done` does).
