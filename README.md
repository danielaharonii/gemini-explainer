# Gemini Explainer

- **Name:** Daniel Aharoni
- **ID:** 211692488

Explains PowerPoint presentations slide by slide using Google's **Gemini** model.

The project was built in three stages:

1. **Explainer script** — reads a `.pptx` file, extracts the text of every slide, asks Gemini
   to explain each slide to a beginner software developer (all slides concurrently, with
   `asyncio`) and saves the explanations to a JSON file.
2. **Web system ("Sharing is Caring")** — the same capability as a service: a Flask **Web API**
   that accepts uploads, an **Explainer** service that processes them in the background, and a
   **Python client** package for developers.
3. **Database ("Going Pro")** — all the data about users and uploads is kept in an **SQLite**
   database, accessed through a **SQLAlchemy** ORM, instead of being encoded in file names.

## Contents

- [Architecture](#architecture)
- [Project structure](#project-structure)
- [Setup](#setup)
- [Running the system](#running-the-system)
- [Database](#database)
- [Web API reference](#web-api-reference)
- [Python client](#python-client)
- [Logs](#logs)
- [Command-line explainer (stage 1)](#command-line-explainer-stage-1)
- [Design decisions](#design-decisions)
- [Tests](#tests)
- [Questions for thought](#questions-for-thought)

## Architecture

```
                 HTTP                                       SQLite DB
 ┌────────────┐  POST /upload        ┌───────────┐  insert   ┌──────────┐  pending uploads  ┌─────────────┐
 │   Python   │ ───────────────────► │           │ ────────► │  users   │ ────────────────► │             │
 │   client   │  {uid}               │  Web API  │           │ uploads  │ ◄──────────────── │  Explainer  │ ──► Gemini
 │  (or any   │ ◄─────────────────── │  (Flask)  │ ◄──────── │          │  status updates   │  (service)  │
 │ HTTP tool) │  GET /status ...     │           │   read    └──────────┘                   │             │
 └────────────┘  GET /history ...    └───────────┘                                          └─────────────┘
                                          │  saves uploads/<uid>.pptx              reads it │
                                          └─────────── files ──── outputs/<uid>.json ◄──────┘ writes it
```

- The **Web API** and the **Explainer** are two separate programs. They are started separately,
  run independently and never import each other's code.
- They share the `db` package: the ORM classes and the connection to the one DB file. The DB is
  now the interface between them — the Web API inserts uploads, the Explainer finds the pending
  ones and updates their status.
- Files are still kept on disk, named only by UID: `uploads/<uid>.pptx` and `outputs/<uid>.json`.
  Everything else (filename, user, times, status, errors) is read from the DB.

## Project structure

```
gemini-explainer/
├── db/                           # Shared data layer
│   ├── models.py                 # ORM: User, Upload, UploadStatus
│   ├── session.py                # engine + Session factory (connects on import)
│   ├── config.py                 # location of the DB file and the data folders
│   ├── init_db.py                # creates (or resets) the DB       (python -m db.init_db)
│   └── gemini_explainer.db       # the DB file (created automatically, git-ignored)
├── explainer/                    # Component 1: the Explainer
│   ├── service.py                # takes pending uploads from the DB and explains them (python -m explainer.service)
│   ├── pipeline.py               # parse → explain slides concurrently → save JSON
│   ├── pptx_parser.py            # extracts slide text with python-pptx (incl. tables & groups)
│   ├── text_utils.py             # whitespace / formatting sanitization
│   ├── prompts.py                # prompt design
│   ├── gemini_client.py          # async Gemini wrapper: timeout, retries, 429 handling, concurrency cap
│   ├── logging_setup.py          # console + daily rotating log file
│   └── cli.py, __main__.py       # stage-1 command-line tool        (python -m explainer <file.pptx>)
├── web_api/                      # Component 2: the Web API (Flask)
│   ├── app.py                    # the endpoints                     (python -m web_api)
│   ├── emails.py                 # email validation
│   ├── files.py                  # saving uploaded files
│   ├── server.py, __main__.py    # starts the server
│   └── logging_setup.py          # console + daily rotating log file
├── client/                       # Component 3: the Python client, as an installable package
│   ├── pyproject.toml
│   └── src/explainer_client/     # ExplainerClient, Status, exceptions
├── tests/
├── demo/demo_presentation.pptx   # sample presentation used by the tests
├── scripts/create_demo_presentation.py
├── requirements.txt
└── pytest.ini
```

Created automatically at runtime (git-ignored): the DB file, `uploads/`, `outputs/`, `logs/`.

## Setup

Requires **Python 3.10+**.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt    # also installs the client package in editable mode
python -m db.init_db               # creates db/gemini_explainer.db with its tables
```

The Web API and the Explainer also create any missing tables when they start.
To start over with an empty DB: `python -m db.init_db --reset`.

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
python -m web_api                  # http://127.0.0.1:5000   (options: --host, --port, --skip-email-dns-check)
```

**Terminal 2 — the Explainer** (needs `GEMINI_API_KEY`):

```bash
python -m explainer.service        # checks the DB every 10s (options: --interval, --once, --model)
```

Both keep running until stopped with **Ctrl+C**. Now upload a presentation from Python:

```python
from explainer_client import ExplainerClient

with ExplainerClient("http://127.0.0.1:5000") as client:
    uid = client.upload("demo/demo_presentation.pptx", email="me@gmail.com")
    print(client.status(uid).status)                    # 'pending'
    status = client.wait_until_done(uid)                 # polls until 'done'
    print(status.explanation[0]["explanation"])
    print(client.status_by_filename("demo_presentation.pptx", "me@gmail.com").uid)
    for item in client.history("me@gmail.com"):
        print(item.uid, item.filename, item.status)
```

Or with any HTTP tool, e.g. `curl`:

```bash
curl -F "file=@demo/demo_presentation.pptx" -F "email=me@gmail.com" http://127.0.0.1:5000/upload
curl http://127.0.0.1:5000/status/<uid>
curl "http://127.0.0.1:5000/status?filename=demo_presentation.pptx&email=me@gmail.com"
curl "http://127.0.0.1:5000/history?email=me@gmail.com"
```

## Database

The DB file is `db/gemini_explainer.db`. Its path is resolved from the location of the code
(not the working directory), so every part of the system always uses the same file, however
and from wherever it is started. It can be opened with any SQLite viewer, e.g.
[DB Browser for SQLite](https://sqlitebrowser.org/).

```
users                                  uploads
┌──────────────┬───────────────┐       ┌───────────────┬────────────────────────────────────────┐
│ id           │ PK            │◄──┐   │ id            │ PK                                     │
│ email        │ unique, not   │   │   │ uid           │ UUID, unique, not null                 │
│              │ null, lower-  │   │   │ filename      │ original filename, not empty           │
│              │ case          │   │   │ upload_time   │ when the Web API received it, not null │
└──────────────┴───────────────┘   │   │ finish_time   │ when processing ended (done / failed)  │
                                   │   │ status        │ pending/processing/done/failed, indexed│
                                   │   │ error_message │ why it failed (only when failed)       │
                                   └───│ user_id       │ FK → users.id, ON DELETE CASCADE,      │
                                       │               │ null for anonymous uploads             │
                                       └───────────────┴────────────────────────────────────────┘
```

### Upload statuses

| Status | Meaning | `finish_time` | `error_message` |
|---|---|---|---|
| `pending` | Saved by the Web API, waiting for the Explainer | — | — |
| `processing` | The Explainer is working on it right now | — | — |
| `done` | Explained successfully; `outputs/<uid>.json` is ready | set | — |
| `failed` | Could not be explained (broken file, every slide failed, ...) | set | the reason |

`finish_time` is set exactly when an upload is finished — `done` or `failed` — and the DB
enforces this with a check constraint. A failed upload always stores its error message, so the
reason for a failure is visible in the status / history responses and in the DB itself, without
searching the logs.

### Constraints

- `users.email` — unique, not null, stored lowercase (so `Me@Gmail.com` and `me@gmail.com` are
  the same user), must look like an email.
- `uploads.uid` — unique, not null. `uploads.filename` — not null and not empty.
- `uploads.status` — not null, and only one of the four statuses (check constraint).
- `finish_time` is set if and only if the status is `done` or `failed`, and is never before
  `upload_time`. `error_message` is set if and only if the status is `failed`.
- `uploads.user_id` must point to an existing user. Deleting a user deletes all their uploads —
  both through the ORM (`cascade="all, delete-orphan"`) and in the DB itself (`ON DELETE CASCADE`;
  foreign keys are switched on for every SQLite connection).
- Primary keys are never set by the code — the DB auto-increments them.

### `Upload` properties

`upload_path`, `output_path` (paths computed from the UID), `is_anonymous`, `is_finished` and
`processing_time`, plus the methods `mark_processing()`, `mark_done()`, `mark_failed(error)` —
the only places that change the status, so `finish_time` and `error_message` are always set
together with it — and `load_explanation()`.

## Web API reference

### `POST /upload`

Upload a presentation as `multipart/form-data`: the file in a field named **`file`**, and an
optional **`email`** field. With an email, the upload is linked to that user (created on the
first upload); without one, the upload is anonymous.

| Response | When |
|---|---|
| `201` `{"uid": "3f2a…"}` | The file was saved and recorded in the DB with status `pending`. |
| `400` `{"error": "..."}` | No file, not a `.pptx` file, an empty file, or an invalid email. |
| `413` `{"error": "..."}` | The file is larger than 50 MB. |

**Email validation:** an email is accepted only if its format is valid, its domain really
exists and accepts email (a DNS check, with the
[`email-validator`](https://pypi.org/project/email-validator/) package), and it is not from a
disposable email service (checked against the
[`disposable-email-domains`](https://pypi.org/project/disposable-email-domains/) list).
The DNS check can be turned off with `python -m web_api --skip-email-dns-check`.

### `GET /status`

Either by UID — `GET /status/<uid>` or `GET /status?uid=<uid>` — or by filename and email —
`GET /status?filename=<name>&email=<email>`, which returns that user's **latest** upload with
that filename.

```json
{
  "uid": "3f2a9c…",
  "status": "done",
  "filename": "demo_presentation.pptx",
  "timestamp": "2026-12-13T09:40:05+00:00",
  "finish_time": "2026-12-13T09:40:09+00:00",
  "error": null,
  "explanation": [ { "slide_number": 1, "title": "...", "content": "...", "explanation": "...", "error": null } ]
}
```

| Case | HTTP code |
|---|---|
| Found (`pending`, `processing`, `done` or `failed`) | `200` — `explanation` is set only when `done`, `error` only when `failed` |
| No such upload | `404` — `status` is `"not found"` and all other fields are `null` |
| Neither a UID nor both filename and email given | `400` |

`timestamp` is the upload time. All times are in UTC, in ISO 8601 format.

### `GET /history?email=<email>` (also `GET /history/<email>`)

A summary of all the uploads of a user, newest first:

```json
[
  {"uid": "…", "status": "done", "filename": "lecture2.pptx", "timestamp": "…", "finish_time": "…", "error": null},
  {"uid": "…", "status": "failed", "filename": "lecture1.pptx", "timestamp": "…", "finish_time": "…", "error": "…"}
]
```

`400` if the email is missing or invalid, `404` if nothing was uploaded with this email.

### `GET /health`

Returns `{"status": "ok"}` — a quick way to check that the server is up.

## Python client

The client lives in `client/` as an installable package named **`gemini-explainer-client`**
(import name `explainer_client`). `pip install -r requirements.txt` installs it in editable mode;
to install it on its own: `cd client` and `pip install --editable .`

| Method | Returns | Raises |
|---|---|---|
| `upload(path, email=None)` | the UID (`str`) | `FileNotFoundError`; `ExplainerClientError` on an error response (e.g. invalid email) |
| `status(uid)` | a `Status` | `UploadNotFoundError` if the UID is unknown |
| `status_by_filename(filename, email)` | a `Status` of the latest such upload | `UploadNotFoundError` |
| `history(email)` | a list of `Status` (newest first, without explanations) | `UserNotFoundError`; `ExplainerClientError` for an invalid email |
| `wait_until_done(uid, timeout, poll_interval)` | the final `Status` | `UploadFailedError` if processing failed; `TimeoutError` |

`Status` has the properties `status`, `filename`, `timestamp` (a `datetime`), `explanation`,
`uid`, `finish_time` and `error`, and the methods `is_done()`, `is_pending()`, `is_processing()`,
`is_failed()` and `is_finished()`. All the exceptions inherit from `ExplainerClientError`, whose
`status_code` holds the HTTP status code (or `None` if the server could not be reached).

## Logs

Each component writes to its own log file, in its own sub-folder:

```
logs/
├── web_api/web_api.log        # Flask's request log + uploads, status and history requests
└── explainer/explainer.log    # every upload processed: before, after, failures
```

A new file is started every midnight (`TimedRotatingFileHandler`) and the last **5 days** are
kept. Every line includes the time, level, component and — wherever relevant — the upload's UID,
so one upload can be followed through both log files by searching for its UID.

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

### Database (stage 3)

- **A shared `db` package** — the ORM classes and the engine are the one piece of code both the
  Web API and the Explainer import. This is on purpose: the schema *is* the interface between
  them now (like the shared folders and filename format were in stage 2), so it is defined
  exactly once instead of being duplicated.
- **Generic column types** — only SQLAlchemy's generic ("CamelCase") types are used: `String`,
  `Text`, `DateTime`, `Uuid` and `Enum` (stored as text with a check constraint, not as a native
  enum). SQLAlchemy translates them to whatever each DB supports — e.g. `Uuid` becomes `CHAR(32)`
  in SQLite and a real `UUID` in PostgreSQL — unlike the uppercase SQL types (`VARCHAR`, `UUID`)
  which are tied to specific databases.
- **Times in UTC** — SQLite has no timezone support, so a small `UTCDateTime` type stores UTC and
  always returns timezone-aware values.
- **Pending uploads** are found with one indexed query on `status`. Before processing an upload,
  the Explainer moves it from `pending` to `processing` with a conditional `UPDATE ... WHERE
  status = 'pending'`, so the same upload is never processed twice — even with two Explainers.
  When the Explainer starts, uploads left in `processing` (if it was killed mid-way) go back to
  `pending`.
- **Done vs. failed** — an upload is `done` if at least one slide was explained (errors of single
  slides are kept in the output, per slide). If no slide could be explained (e.g. an invalid API
  key), or the file is missing or broken, the upload is `failed` with the reason in
  `error_message`. Failed uploads are not retried automatically.
- **The file is saved before the DB row is committed**, so the Explainer never sees a pending
  upload whose file isn't there yet. If the commit fails, the file is deleted.
- **Short sessions** — every DB operation opens a session in a `with` block (so it is always
  closed) and the Explainer never keeps a session open while waiting for Gemini.
- **SQLite settings** — foreign keys are switched on for every connection (SQLite has them off by
  default, and `ON DELETE CASCADE` needs them), and WAL mode lets the Web API read while the
  Explainer writes.

### Web system (stage 2)

- **Asynchronous design** — the Web API answers immediately with a UID, and the slow work runs
  separately in the Explainer (see [questions for thought](#questions-for-thought)).
- **Safe file names** — uploads are stored as `<uid>.pptx`, so user input never becomes part of a
  path. The original filename is cleaned (directory parts and characters invalid on Windows are
  removed; non-English names, e.g. Hebrew, are kept) and stored in the DB.
- **Atomic writes** — files are written under a temporary name and then renamed, so nobody ever
  reads a half-written upload or output.
- **Validation** — the Web API accepts only non-empty `.pptx` files up to 50 MB, and every error
  is returned as JSON (`{"error": ...}`), never as an HTML page.
- **Client vs. HTTP API** — the client hides HTTP details: it returns just the UID, parses the
  status into a `Status` object with real `datetime`s, and turns error responses into exceptions.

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

Every test gets its own temporary DB file and folders, so tests never touch the real DB.

**System test** — `tests/test_system.py` runs the whole system end to end:
start the Web API → start the Explainer → upload the demo presentation with the Python client
(with an email) → check its status until it is done → find it by filename + email and in the
user's history.

- `test_end_to_end_with_real_processes` starts the Web API and the Explainer as **two separate
  processes** (from a different working directory) and uses the real Gemini API. It needs
  `GEMINI_API_KEY` and is skipped without it.
- `test_end_to_end_with_fake_gemini` runs the same flow offline, with both components in
  background threads (pytest fixtures) and Gemini replaced by a fake.

**Component tests:**

| File | Covers |
|---|---|
| `test_models.py` | defaults, auto-increment IDs, every constraint, cascade delete (ORM and SQL), UTC times, `Upload` properties and status changes |
| `test_web_api.py` | upload (anonymous / with email, one user per email, invalid and disposable emails, bad files, file named by UID); status by UID and by filename + email (latest upload), all statuses, 400 / 404; history |
| `test_client.py` | every client method, errors raised as exceptions, `wait_until_done` on failure and timeout, Web API log file |
| `test_explainer_service.py` | pending uploads are processed and only them; status `processing` while working; `done` / `failed` with `finish_time` and `error_message`; output named by UID; recovery of interrupted uploads; Explainer log file |
| `test_cli.py`, `test_pipeline.py`, `test_gemini_client.py`, `test_pptx_parser.py`, `test_text_utils.py` | stage 1: CLI, parsing, sanitization, retries on 429, timeout, concurrency cap, per-slide errors |

The demo presentation includes an empty slide, messy whitespace, a table and grouped shapes.
To regenerate it: `python scripts/create_demo_presentation.py`.

## Questions for thought

### Stage 3

**Why allow uploads without an email?** Asking for an email is friction: someone who just wants
one presentation explained shouldn't have to identify themselves, and some people don't want to
share their email at all. Keeping the email optional keeps the system easy to try.

**How is the experience different?** An anonymous user must keep the UID — it is the only way to
get the result back, and if it is lost, the upload is lost. A user who gives an email can find
their latest upload by filename, see all their past uploads with `/history`, and (in the future)
could be notified by email when an explanation is ready.

**What does an anonymous upload look like in the DB?** A normal row in `uploads` whose `user_id` is
`NULL`, with no row in `users`.

**Which column types?** The generic ones (`String`, `DateTime`, `Uuid`...), not the uppercase
SQL-standard / vendor types — see [design decisions](#database-stage-3).

### Stage 2

**Why upload, then check status — instead of one request that returns the explanation?**
The straightforward alternative is a single request that uploads the file and waits for the
explanation in the response. The problem is that explaining a presentation calls a remote LLM and
can take tens of seconds or more. Holding an HTTP connection open that long is fragile (client,
proxy and server timeouts), and every waiting request ties up a server worker, so a few users
uploading at once could block everyone else. Splitting the work gives a fast, reliable API that
answers immediately, and lets the slow processing run separately — where it can be scaled,
restarted or rate-limited (important with the Gemini free tier) without affecting the API.

**Why a UID instead of the filename (or a timestamp)?**
Filenames are not unique: many users upload `lecture1.pptx`, and the same user can upload the
same file twice. Their uploads would overwrite each other, and one user could read another
user's results just by guessing a common filename. A timestamp doesn't solve it either: two
uploads can arrive in the same second, and timestamps are easy to guess. A random UUID is unique
in practice and unguessable, so it safely identifies exactly one upload.

**Why do the client and the Web API have different interfaces?**
They serve different users. The Web API speaks HTTP and JSON so that any language or tool can
use it. The Python client is for Python developers, so it speaks Python: it returns just the UID
(the only thing you need from an upload), raises exceptions instead of returning error codes, and
returns a `Status` object with a real `datetime` and helper methods instead of a raw dictionary.
`is_done()` is convenient because the first thing anyone does with a status is check whether the
explanation is ready — usually in a loop (which is exactly what `wait_until_done` does).
