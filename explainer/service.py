"""The Explainer service: watches the uploads folder and explains new presentations.

Run it with::

    python -m explainer.service

It runs until stopped (Ctrl+C). Every few seconds it scans the uploads folder,
explains every presentation that has no output yet, and writes the result to the
outputs folder, where the Web API picks it up.

Shared-folder interface (must match the Web API):
    upload:  uploads/<timestamp>_<uid>_<original filename>.pptx
    output:  outputs/<timestamp>_<uid>_<original filename stem>.json
An upload is "new" exactly when its output file does not exist yet.
"""

import argparse
import asyncio
import logging
import os
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from explainer import config
from explainer.gemini_client import (
    DEFAULT_MODEL,
    MODEL_ENV_VAR,
    ExplanationError,
    GeminiExplainer,
    create_client,
    get_api_key,
)
from explainer.logging_setup import configure_logging
from explainer.pipeline import explain_to_file

logger = logging.getLogger("explainer.service")

DEFAULT_POLL_INTERVAL = 10.0
UPLOAD_SUFFIX = ".pptx"
TIMESTAMP_FORMAT = "%Y%m%dT%H%M%SZ"
TEMP_FILE_PREFIX = "."


@dataclass(frozen=True)
class Upload:
    """An uploaded presentation, as described by its file name."""

    path: Path
    uid: str
    timestamp: datetime | None
    original_name: str


def parse_upload(path: Path) -> Upload:
    """Split ``<timestamp>_<uid>_<original name>`` into its parts.

    Files that don't follow the format (e.g. dropped in by hand) are still
    processed; their whole name is used as the original name.
    """
    parts = path.name.split("_", 2)
    if len(parts) == 3:
        timestamp_text, uid, original_name = parts
        try:
            timestamp = datetime.strptime(timestamp_text, TIMESTAMP_FORMAT).replace(tzinfo=timezone.utc)
            return Upload(path=path, uid=uid, timestamp=timestamp, original_name=original_name)
        except ValueError:
            pass
    return Upload(path=path, uid="-", timestamp=None, original_name=path.name)


class ExplainerService:
    """Polls the uploads folder and explains every new presentation.

    Args:
        explainer: Configured Gemini explainer, shared by all uploads (it caps
            the total number of concurrent API requests).
        uploads_dir: Folder the Web API saves uploads to.
        outputs_dir: Folder to write the explanation JSON files to.
        poll_interval: Seconds to sleep between scans.
    """

    def __init__(
        self,
        explainer: GeminiExplainer,
        uploads_dir: Path,
        outputs_dir: Path,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
    ) -> None:
        self._explainer = explainer
        self._uploads_dir = uploads_dir
        self._outputs_dir = outputs_dir
        self._poll_interval = poll_interval
        self._failed: set[Path] = set()
        self._stop_requested = threading.Event()

    def output_path_for(self, upload_path: Path) -> Path:
        """Where the explanation of an upload is (or will be) saved."""
        return self._outputs_dir / f"{upload_path.stem}.json"

    def find_new_uploads(self) -> list[Path]:
        """Uploads that have no output yet, oldest first.

        Skips files still being written (temporary names), non-.pptx files, and
        uploads that already failed in this run, so a broken file isn't retried forever.
        """
        if not self._uploads_dir.is_dir():
            return []
        candidates = (
            path for path in self._uploads_dir.iterdir()
            if path.is_file()
            and path.suffix.lower() == UPLOAD_SUFFIX
            and not path.name.startswith(TEMP_FILE_PREFIX)
        )
        return sorted(
            path for path in candidates
            if path not in self._failed and not self.output_path_for(path).exists()
        )

    async def process_upload(self, upload_path: Path) -> bool:
        """Explain one upload and save its output. Returns whether it succeeded."""
        upload = parse_upload(upload_path)
        size_kb = upload_path.stat().st_size / 1024
        logger.info(
            "Processing upload uid=%s file='%s' (%.1f KB, uploaded %s)",
            upload.uid, upload.original_name, size_kb,
            upload.timestamp.isoformat() if upload.timestamp else "unknown",
        )
        started = time.perf_counter()
        try:
            explanations = await explain_to_file(
                upload_path,
                self._explainer,
                self.output_path_for(upload_path),
                presentation_name=Path(upload.original_name).stem,
            )
        except Exception:  # A broken upload must never stop the service.
            self._failed.add(upload_path)
            logger.exception("Failed to process upload uid=%s file='%s' - skipping it", upload.uid, upload.original_name)
            return False

        failed_slides = sum(1 for explanation in explanations if explanation.error)
        logger.info(
            "Finished upload uid=%s in %.1fs: %d slide(s) explained, %d failed -> %s",
            upload.uid, time.perf_counter() - started,
            len(explanations) - failed_slides, failed_slides, self.output_path_for(upload_path).name,
        )
        return True

    async def run_once(self) -> int:
        """Run a single scan. New uploads are processed concurrently.

        Returns:
            Number of uploads processed successfully.
        """
        new_uploads = self.find_new_uploads()
        if not new_uploads:
            logger.debug("No new uploads")
            return 0
        logger.info("Found %d new upload(s)", len(new_uploads))
        results = await asyncio.gather(*(self.process_upload(path) for path in new_uploads))
        return sum(results)

    async def run_forever(self) -> None:
        """Scan, sleep, repeat - until ``stop()`` is called."""
        logger.info(
            "Explainer service started: uploads=%s outputs=%s interval=%.0fs",
            self._uploads_dir, self._outputs_dir, self._poll_interval,
        )
        self._uploads_dir.mkdir(parents=True, exist_ok=True)
        self._outputs_dir.mkdir(parents=True, exist_ok=True)
        while not self._stop_requested.is_set():
            await self.run_once()
            # Waiting on the event (in a thread) lets stop() interrupt the sleep immediately.
            await asyncio.to_thread(self._stop_requested.wait, self._poll_interval)
        logger.info("Explainer service stopped")

    def stop(self) -> None:
        """Ask ``run_forever`` to finish after the current scan."""
        self._stop_requested.set()


def build_parser() -> argparse.ArgumentParser:
    """Define the command-line arguments of the service."""
    parser = argparse.ArgumentParser(
        prog="explainer.service",
        description="Watch the uploads folder and explain new presentations with Gemini.",
    )
    parser.add_argument(
        "-i", "--interval", type=float, default=DEFAULT_POLL_INTERVAL,
        help=f"seconds to sleep between scans (default: {DEFAULT_POLL_INTERVAL:.0f})",
    )
    parser.add_argument("--once", action="store_true", help="run a single scan and exit")
    parser.add_argument(
        "-m", "--model", default=None,
        help=f"Gemini model name (default: ${MODEL_ENV_VAR} or {DEFAULT_MODEL})",
    )
    parser.add_argument("-t", "--timeout", type=float, default=60.0, help="timeout per API request, in seconds")
    parser.add_argument("-c", "--concurrency", type=int, default=5, help="maximum concurrent API requests")
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logging")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point of the Explainer service. Returns a process exit code."""
    args = build_parser().parse_args(argv)
    configure_logging(config.logs_dir(), args.verbose)

    config.load_env_file()

    model = args.model or os.environ.get(MODEL_ENV_VAR, DEFAULT_MODEL)
    try:
        explainer = GeminiExplainer(
            client=create_client(get_api_key()),
            model=model,
            timeout=args.timeout,
            max_concurrency=args.concurrency,
        )
    except ExplanationError as error:
        logger.error("%s", error)
        return 1

    service = ExplainerService(explainer, config.uploads_dir(), config.outputs_dir(), args.interval)
    try:
        asyncio.run(service.run_once() if args.once else service.run_forever())
    except KeyboardInterrupt:
        logger.info("Explainer service stopped by user")
    return 0


if __name__ == "__main__":
    sys.exit(main())
