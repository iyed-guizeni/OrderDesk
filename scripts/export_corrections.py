"""Export corrected reviews as candidate end-to-end eval cases (never into the curated ondyna.jsonl)."""

import argparse
from pathlib import Path

from orderdesk.config import load_settings
from orderdesk.db.connection import connect
from orderdesk.evals_export import write_candidates

DEFAULT_OUTPUT = Path("evals/e2e/candidates.jsonl")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    settings = load_settings()
    with connect(settings.database_url) as conn:
        count = write_candidates(conn, settings.tenant_id, args.output)
    print(f"Wrote {count} candidate case(s) to {args.output}")


if __name__ == "__main__":
    main()
