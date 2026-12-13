"""The Explainer service: finds pending uploads in the DB and explains them.

Run it with::

    python -m explainer.service

It runs until stopped (Ctrl+C). Every few seconds it asks the DB for uploads with
status ``pending``, explains each one, saves the result to ``outputs/<uid>.json``
and records every step in the DB:

    pending -> processing -> done     (finish_time is set)
                          -> failed   (finish_time and error_message are set)
"""

import argparse
import asyncio
import logging
import os
import sys
import threading
import time
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from db import Session, Upload, UploadStatus, config, create_tables, engine
from explainer.gemini_client import (
    DEFAULT_MODEL,
    MODEL_ENV_VAR,
    ExplanationError,
    GeminiExplainer,
    create_client,
    get_api_key,
    load_env_file,
)
from explainer.logging_setup import configure_logging
from explainer.pipeline import explain_to_file

logger = logging.getLogger("explainer.service")

DEFAULT_POLL_INTERVAL = 10.0


class ExplainerService:
    """Polls the DB for pending uploads and explains them.

    Args:
        explainer: Configured Gemini explainer, shared by all uploads (it caps
            the total number of concurrent API requests).
        session_factory: Creates DB sessions. Defaults to the shared DB.
        poll_interval: Seconds to sleep between checks.
    """

    def __init__(
        self,
        explainer: GeminiExplainer,
        session_factory: sessionmaker = Session,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
    ) -> None:
        self._explainer = explainer
        self._session_factory = session_factory
        self._poll_interval = poll_interval
        self._stop_requested = threading.Event()

    def find_pending_uploads(self) -> list[Upload]:
        """Uploads waiting to be processed, oldest first."""
        with self._session_factory() as session:
            query = (
                select(Upload)
                .where(Upload.status == UploadStatus.PENDING)
                .order_by(Upload.upload_time, Upload.id)
            )
            return list(session.scalars(query))

    def recover_interrupted_uploads(self) -> int:
        """Put uploads left in ``processing`` (e.g. the service was killed mid-way) back to ``pending``.

        Returns:
            How many uploads were recovered.
        """
        with self._session_factory() as session:
            result = session.execute(
                update(Upload)
                .where(Upload.status == UploadStatus.PROCESSING)
                .values(status=UploadStatus.PENDING),
                execution_options={"synchronize_session": False},
            )
            session.commit()
        if result.rowcount:
            logger.warning("Recovered %d upload(s) interrupted during processing", result.rowcount)
        return result.rowcount

    def _start_processing(self, upload: Upload) -> bool:
        """Move an upload from pending to processing. False if it is no longer pending."""
        with self._session_factory() as session:
            result = session.execute(
                update(Upload)
                .where(Upload.id == upload.id, Upload.status == UploadStatus.PENDING)
                .values(status=UploadStatus.PROCESSING),
                execution_options={"synchronize_session": False},
            )
            session.commit()
        return result.rowcount == 1

    def _finish(self, upload: Upload, error_message: str | None = None) -> None:
        """Mark an upload as done, or as failed with the given error."""
        with self._session_factory() as session:
            stored = session.get(Upload, upload.id)
            if stored is None:  # Deleted while being processed (e.g. its user was deleted).
                logger.warning("Upload uid=%s was deleted during processing", upload.uid.hex)
                return
            if error_message is None:
                stored.mark_done()
            else:
                stored.mark_failed(error_message)
            session.commit()

    async def process_upload(self, upload: Upload) -> bool:
        """Explain one upload, save its output and update its status. Returns whether it succeeded."""
        if not self._start_processing(upload):
            return False
        owner = f"user_id={upload.user_id}" if upload.user_id else "anonymous"
        logger.info("Processing upload uid=%s file='%s' (%s)", upload.uid.hex, upload.filename, owner)
        started = time.perf_counter()

        try:
            if not upload.upload_path.is_file():
                raise FileNotFoundError(f"Uploaded file not found: {upload.upload_path.name}")
            explanations = await explain_to_file(
                upload.upload_path,
                self._explainer,
                upload.output_path,
                presentation_name=Path(upload.filename).stem,
            )
            if explanations and all(explanation.error for explanation in explanations):
                raise ExplanationError(
                    f"All {len(explanations)} slide(s) failed. First error: {explanations[0].error}"
                )
        except Exception as error:  # A broken upload must never stop the service.
            message = f"{type(error).__name__}: {error}"
            logger.error("Failed upload uid=%s file='%s': %s", upload.uid.hex, upload.filename, message)
            self._finish(upload, error_message=message)
            return False

        self._finish(upload)
        failed_slides = sum(1 for explanation in explanations if explanation.error)
        logger.info(
            "Finished upload uid=%s in %.1fs: %d slide(s) explained, %d failed",
            upload.uid.hex, time.perf_counter() - started, len(explanations) - failed_slides, failed_slides,
        )
        return True

    async def run_once(self) -> int:
        """Process all pending uploads, concurrently.

        Returns:
            Number of uploads processed successfully.
        """
        pending = self.find_pending_uploads()
        if not pending:
            logger.debug("No pending uploads")
            return 0
        logger.info("Found %d pending upload(s)", len(pending))
        results = await asyncio.gather(*(self.process_upload(upload) for upload in pending))
        return sum(results)

    async def run_forever(self) -> None:
        """Check for pending uploads, sleep, repeat - until ``stop()`` is called."""
        logger.info("Explainer service started: interval=%.0fs", self._poll_interval)
        self.recover_interrupted_uploads()
        while not self._stop_requested.is_set():
            await self.run_once()
            # Waiting on the event (in a thread) lets stop() interrupt the sleep immediately.
            await asyncio.to_thread(self._stop_requested.wait, self._poll_interval)
        logger.info("Explainer service stopped")

    def stop(self) -> None:
        """Ask ``run_forever`` to finish after the current round."""
        self._stop_requested.set()


def build_parser() -> argparse.ArgumentParser:
    """Define the command-line arguments of the service."""
    parser = argparse.ArgumentParser(
        prog="explainer.service",
        description="Explain pending uploads from the DB with Gemini.",
    )
    parser.add_argument(
        "-i", "--interval", type=float, default=DEFAULT_POLL_INTERVAL,
        help=f"seconds to sleep between checks (default: {DEFAULT_POLL_INTERVAL:.0f})",
    )
    parser.add_argument("--once", action="store_true", help="process the pending uploads once and exit")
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
    load_env_file()

    try:
        explainer = GeminiExplainer(
            client=create_client(get_api_key()),
            model=args.model or os.environ.get(MODEL_ENV_VAR, DEFAULT_MODEL),
            timeout=args.timeout,
            max_concurrency=args.concurrency,
        )
    except ExplanationError as error:
        logger.error("%s", error)
        return 1

    create_tables(engine)
    logger.info("Using DB %s", config.db_path())
    service = ExplainerService(explainer, Session, args.interval)
    try:
        asyncio.run(service.run_once() if args.once else service.run_forever())
    except KeyboardInterrupt:
        logger.info("Explainer service stopped by user")
    return 0


if __name__ == "__main__":
    sys.exit(main())
