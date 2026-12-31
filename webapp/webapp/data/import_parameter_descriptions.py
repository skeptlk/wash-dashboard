"""Import the ECM parameter dictionary through Quack."""

import argparse
import csv
from pathlib import Path

from .quack import connect_remote, execute_remote, sql_literal, transaction

CREATE_SQL = """CREATE TABLE IF NOT EXISTS parameter_descriptions (
    code VARCHAR PRIMARY KEY,
    description VARCHAR NOT NULL
)"""


def read_descriptions(path: Path) -> dict[str, str]:
    descriptions = {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        for row in reader:
            code = (row.get("parameter_name") or "").strip().upper()
            text = (row.get("param_description") or "").strip()
            if not code or not text:
                raise ValueError(
                    f"Missing parameter_name or param_description at line {reader.line_num}"
                )
            if descriptions.setdefault(code, text) != text:
                raise ValueError(f"Conflicting descriptions for {code}")
    if not descriptions:
        raise ValueError("Empty parameter dictionary")
    return descriptions


def import_descriptions(path: Path) -> int:
    descriptions = read_descriptions(path)
    with connect_remote(read_only=False) as db:
        execute_remote(db, CREATE_SQL)
        with transaction(db):
            codes = execute_remote(
                db, "SELECT DISTINCT upper(column_name) FROM report_parameters"
            )
            rows = {
                code: descriptions[code]
                for (code,) in codes.fetchall()
                if code in descriptions
            }
            if not rows:
                raise ValueError("No matching parameter codes")
            values = ",".join(
                f"({sql_literal(code)}, {sql_literal(text)})"
                for code, text in rows.items()
            )
            execute_remote(
                db,
                f"""INSERT INTO parameter_descriptions (code, description)
                VALUES {values} ON CONFLICT (code) DO UPDATE SET description = excluded.description""",
            )
            stored = execute_remote(
                db, "SELECT code, description FROM parameter_descriptions"
            )
            if not rows.items() <= dict(stored.fetchall()).items():
                raise ValueError("Parameter import verification failed")
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    print(
        f"Imported {import_descriptions(parser.parse_args().csv)} parameter descriptions"
    )
