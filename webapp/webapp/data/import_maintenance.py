"""Import active maintenance marks from CSV through the running Quack service."""

import argparse
from pathlib import Path

from .maintenance import UTC_COLUMNS_SQL, from_utc_rows, read_csv, write_snapshot
from .quack import connect_remote, transaction


def import_maintenance(path: Path):
    rows = read_csv(path)
    with connect_remote(read_only=False) as db:

        def execute(sql):
            return db.execute("FROM flights.query(?)", [sql])

        # A dated CSV seeds/updates supplied IDs without deleting newer records.
        write_snapshot(execute, lambda: transaction(db), rows, reconcile=False)
        stored = from_utc_rows(
            execute(f"SELECT {UTC_COLUMNS_SQL} FROM maintenance").fetchall()
        )
        if not set(rows).issubset(set(stored)):
            raise ValueError("Maintenance import verification failed")
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    print(
        f"Imported and verified {import_maintenance(args.csv)} maintenance marks via Quack"
    )


if __name__ == "__main__":
    main()
