"""Command-line interface for the Gemini explainer."""

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

from explainer.gemini_client import (
    DEFAULT_MODEL,
    MODEL_ENV_VAR,
    ExplanationError,
    GeminiExplainer,
    create_client,
    get_api_key,
)
from explainer.pipeline import explain_presentation

logger = logging.getLogger("explainer")


def _positive_number(value: str) -> float:
    """argparse type: a number greater than zero."""
    number = float(value)
    if number <= 0:
        raise argparse.ArgumentTypeError(f"must be greater than 0, got {value}")
    return number


def _positive_int(value: str) -> int:
    """argparse type: an integer greater than zero."""
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError(f"must be greater than 0, got {value}")
    return number


def build_parser() -> argparse.ArgumentParser:
    """Define the command-line arguments."""
    parser = argparse.ArgumentParser(
        prog="explainer",
        description="Explain every slide of a PowerPoint presentation using Google's Gemini.",
    )
    parser.add_argument("pptx_path", type=Path, help="path to the .pptx presentation")
    parser.add_argument(
        "-o", "--output-dir", type=Path, default=None,
        help="folder for the output JSON (default: next to the presentation)",
    )
    parser.add_argument(
        "-m", "--model", default=os.environ.get(MODEL_ENV_VAR, DEFAULT_MODEL),
        help=f"Gemini model name (default: ${MODEL_ENV_VAR} or {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "-t", "--timeout", type=_positive_number, default=60.0,
        help="timeout for a single API request, in seconds (default: 60)",
    )
    parser.add_argument(
        "-c", "--concurrency", type=_positive_int, default=5,
        help="maximum number of concurrent API requests (default: 5)",
    )
    parser.add_argument(
        "-r", "--retries", type=int, default=3,
        help="retries per slide on timeouts, rate limits (429) and server errors (default: 3)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logging")
    return parser


def configure_logging(verbose: bool) -> None:
    """Log to stderr; keep third-party HTTP chatter out unless --verbose."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-8s %(message)s",
        datefmt="%H:%M:%S",
    )
    if not verbose:
        for noisy in ("httpx", "httpcore", "google_genai"):
            logging.getLogger(noisy).setLevel(logging.WARNING)


def _load_dotenv() -> None:
    """Load variables from a local .env file, if python-dotenv is installed."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


def main(argv: list[str] | None = None) -> int:
    """Entry point. Returns a process exit code."""
    args = build_parser().parse_args(argv)
    configure_logging(args.verbose)
    _load_dotenv()

    try:
        explainer = GeminiExplainer(
            client=create_client(get_api_key()),
            model=args.model,
            timeout=args.timeout,
            max_concurrency=args.concurrency,
            max_retries=args.retries,
        )
        output_path = asyncio.run(explain_presentation(args.pptx_path, explainer, args.output_dir))
    except (FileNotFoundError, ValueError, ExplanationError) as error:
        logger.error("%s", error)
        return 1

    print(output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
