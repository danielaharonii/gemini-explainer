"""Command-line entry point that starts the Web API server.

Usage:
    python -m web_api [--host 127.0.0.1] [--port 5000]
"""

import argparse
import logging

from db import config, create_tables, engine
from web_api.app import create_app
from web_api.logging_setup import configure_logging

logger = logging.getLogger("web_api.server")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5000


def build_parser() -> argparse.ArgumentParser:
    """Define the command-line arguments of the server."""
    parser = argparse.ArgumentParser(prog="web_api", description="Run the Gemini Explainer Web API.")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"interface to listen on (default: {DEFAULT_HOST})")
    parser.add_argument("-p", "--port", type=int, default=DEFAULT_PORT, help=f"port (default: {DEFAULT_PORT})")
    parser.add_argument(
        "--skip-email-dns-check", action="store_true",
        help="only check the format of upload emails, without checking their domain with DNS",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logging")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Start the server and block until it is stopped (Ctrl+C)."""
    args = build_parser().parse_args(argv)
    configure_logging(config.logs_dir(), args.verbose)

    create_tables(engine)
    app = create_app(check_email_deliverability=not args.skip_email_dns_check)
    logger.info(
        "Web API starting on http://%s:%d (DB=%s, uploads=%s, outputs=%s)",
        args.host, args.port, config.db_path(), config.uploads_dir(), config.outputs_dir(),
    )
    app.run(host=args.host, port=args.port, debug=False)
    return 0
