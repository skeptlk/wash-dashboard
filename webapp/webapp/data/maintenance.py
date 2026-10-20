"""Maintenance source contract shared by CSV import and PostgreSQL sync."""

import csv
import re
from datetime import datetime, timezone
from pathlib import Path

from .quack import sql_literal

COLUMNS = ("engine_id", "maint_datetime", "ata_code", "id", "reason")
UTC_COLUMNS_SQL = "engine_id, maint_datetime AT TIME ZONE 'UTC', ata_code, id, reason"
CREATE_SQL = """CREATE TABLE IF NOT EXISTS maintenance (
    engine_id VARCHAR,
    maint_datetime TIMESTAMPTZ,
    ata_code VARCHAR,
    id INTEGER PRIMARY KEY,
    reason VARCHAR
)"""


def validate_rows(rows):
    """Keep source IDs and distinct actions, normalizing only aware instants."""
    result, ids = [], set()
    for engine, dt, ata, source_id, reason in rows:
        if isinstance(source_id, bool) or not isinstance(source_id, int):
            raise ValueError("Maintenance id must be an integer")
        if source_id in ids:
            raise ValueError(f"Duplicate maintenance id: {source_id}")
        if dt is not None:
            if not isinstance(dt, datetime) or dt.utcoffset() is None:
                raise ValueError(f"Maintenance {source_id}: timestamp needs an offset")
            dt = dt.astimezone(timezone.utc)
        ids.add(source_id)
        result.append((engine, dt, ata, source_id, reason))
    return result


def from_utc_rows(rows):
    """Restore awareness after an explicit SQL AT TIME ZONE 'UTC' projection."""
    return [
        (
            engine,
            dt.replace(tzinfo=timezone.utc) if dt is not None else None,
            ata,
            source_id,
            reason,
        )
        for engine, dt, ata, source_id, reason in rows
    ]


def read_csv(path: Path):
    """Read the selected fields; deleted source rows are not active marks."""
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if missing := set(COLUMNS) - set(reader.fieldnames or []):
            raise ValueError(f"Missing maintenance columns: {sorted(missing)}")
        for row in reader:
            deleted = (row.get("deleted") or "").strip().lower()
            if deleted not in ("", "false", "true", "f", "t", "0", "1"):
                raise ValueError(f"Invalid deleted flag at CSV line {reader.line_num}")
            if deleted in ("true", "t", "1"):
                continue
            dt = row["maint_datetime"]
            rows.append(
                (
                    row["engine_id"] or None,
                    datetime.fromisoformat(
                        re.sub(r"\s+([+-]\d{2}:?\d{2})$", r"\1", dt.strip())
                    )
                    if dt
                    else None,
                    row["ata_code"] or None,
                    int(row["id"]),
                    row["reason"] or None,
                )
            )
    return validate_rows(rows)


def _literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, datetime):
        return "TIMESTAMPTZ " + sql_literal(value.isoformat())
    if isinstance(value, int):
        return str(value)
    return sql_literal(value)


def write_snapshot(execute, atomic, rows, *, reconcile=True):
    """Atomically merge active rows and remove IDs absent from a full snapshot.

    DDL precedes Quack's server-side DML transaction. Unchanged rows are not
    updated; batches bound SQL size. The caller must supply a complete snapshot
    for reconciliation, never a flight/aircraft-filtered subset.
    """
    rows = validate_rows(rows)
    execute(CREATE_SQL)
    names = ",".join(COLUMNS)
    changed = " OR ".join(
        f"t.{col} IS DISTINCT FROM s.{col}" for col in COLUMNS if col != "id"
    )
    updates = ",".join(f"{col}=s.{col}" for col in COLUMNS if col != "id")
    with atomic():
        for offset in range(0, len(rows), 250):
            values = ",".join(
                "(" + ",".join(map(_literal, row)) + ")"
                for row in rows[offset : offset + 250]
            )
            execute(f"""MERGE INTO maintenance t
                USING (VALUES {values}) s({names}) ON t.id=s.id
                WHEN MATCHED AND ({changed}) THEN UPDATE SET {updates}
                WHEN NOT MATCHED THEN INSERT ({names})
                    VALUES ({",".join("s." + c for c in COLUMNS)})""")
        if reconcile:
            ids = ",".join(str(row[3]) for row in rows)
            execute(
                "DELETE FROM maintenance" + (f" WHERE id NOT IN ({ids})" if ids else "")
            )
    return len(rows)
