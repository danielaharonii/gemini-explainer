# Gemini Explainer

Explains PowerPoint presentations slide by slide using Google's **Gemini** model.

- **Name:** Daniel Aharoni
- **ID:** 211692488

The script reads a `.pptx` file, extracts the text of every slide, asks Gemini to explain
each slide to a beginner software developer (all slides concurrently, with `asyncio`), and
saves the explanations to a JSON file with the same name as the presentation.

```
lecture3.pptx  ──►  extract text  ──►  build prompts  ──►  Gemini (async)  ──►  lecture3.json
```

## Project structure

```
gemini-explainer/
├── explainer/
│   ├── __main__.py          # `python -m explainer` entry point
│   ├── cli.py               # argparse command-line interface
│   ├── pipeline.py          # end-to-end flow: parse → explain concurrently → save JSON
│   ├── pptx_parser.py       # extracts slide text with python-pptx (incl. tables & groups)
│   ├── text_utils.py        # whitespace / formatting sanitization
│   ├── prompts.py           # prompt design (system instruction + per-slide prompt)
│   └── gemini_client.py     # async Gemini wrapper: timeout, retries, 429 handling, concurrency cap
├── tests/
│   ├── test_system.py       # system tests: run the script on the demo presentation
│   ├── test_pipeline.py     # pipeline tests (fake Gemini)
│   ├── test_gemini_client.py# retries, timeout, rate limiting, concurrency
│   ├── test_pptx_parser.py  # text extraction & skipping empty slides
│   └── test_text_utils.py   # sanitization
├── demo/
│   └── demo_presentation.pptx
├── scripts/
│   └── create_demo_presentation.py   # regenerates the demo presentation
├── requirements.txt
├── .env.example
└── pytest.ini
```

## Setup

Requires **Python 3.10+**.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Gemini API key

1. Sign in to [Google AI Studio](https://aistudio.google.com/) and create an API key.
2. Put it in your environment — **never** in the code:

```bash
export GEMINI_API_KEY="your-api-key"          # macOS / Linux
$env:GEMINI_API_KEY="your-api-key"            # Windows PowerShell
```

Alternatively, copy `.env.example` to `.env` and put the key there. `.env` is git-ignored.

## Usage

Run from the project root:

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

### Output format

A JSON list with one entry per slide that contains text, in slide order:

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

- `tests/test_system.py::test_script_creates_json_with_real_gemini` — the system test: runs the
  script as a separate process on the demo presentation (relative path) against the **real**
  Gemini API and verifies the JSON is created. It needs `GEMINI_API_KEY` and is skipped without it.
- `tests/test_system.py::test_cli_creates_json_with_fake_gemini` — the same end-to-end flow
  in-process with Gemini faked, so it always runs.
- The other tests cover parsing, sanitization, retries on 429, timeout, the concurrency cap,
  and per-slide error handling.

The demo presentation includes an empty slide, messy whitespace, a table and grouped shapes.
To regenerate it: `python scripts/create_demo_presentation.py`.
