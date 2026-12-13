"""Create the DB file and its tables.

Usage:
    python -m db.init_db            # create missing tables
    python -m db.init_db --reset    # delete all tables and data, then create them again
"""

import argparse
import sys

from db import config
from db.models import Base
from db.session import create_tables, engine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="db.init_db", description="Create the Gemini Explainer DB.")
    parser.add_argument("--reset", action="store_true", help="drop all tables (and their data) first")
    args = parser.parse_args(argv)

    if args.reset:
        Base.metadata.drop_all(engine)
        print("Dropped all tables")
    create_tables(engine)
    print(f"DB ready: {config.db_path()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
