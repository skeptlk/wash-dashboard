"""Maintenance import identity, UTC conversion and atomic reconciliation."""

from contextlib import contextmanager
import csv
from datetime import datetime, timezone

import duckdb
import pytest

from webapp.data.maintenance import (
    COLUMNS,
    UTC_COLUMNS_SQL,
    from_utc_rows,
    read_csv,
    validate_rows,
    write_snapshot,
)


@pytest.fixture
def target():
    with duckdb.connect() as db:

        @contextmanager
        def atomic():
            db.execute("BEGIN")
            try:
                yield
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

        yield db, atomic


def mark(source_id=1, reason="O'Brien\nПромывка"):
    return (
        "00101",
        datetime(2026, 10, 20, tzinfo=timezone.utc),
        "330",
        source_id,
        reason,
    )


def test_csv_selected_fields_and_utc(tmp_path):
    path = tmp_path / "maintenance.csv"
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=[*COLUMNS, "deleted", "author"])
        writer.writeheader()
        for source_id, deleted in ((1, "false"), (2, "true"), (3, "")):
            writer.writerow(
                dict(
                    engine_id="00101",
                    maint_datetime="2026-10-20 03:00:00.000 +0300",
                    ata_code="330",
                    id=source_id,
                    reason="O'Brien\nПромывка",
                    deleted=deleted,
                    author="not imported",
                )
            )
    assert read_csv(path) == [mark(1), mark(3)]
    with path.open("a") as out:
        out.write("00101,2026-10-20 03:00:00,330,4,,false,\n")
    with pytest.raises(ValueError, match="needs an offset"):
        read_csv(path)


def test_snapshot_repeat_correction_deletion_and_distinct_actions(target):
    db, atomic = target
    rows = [mark(1), mark(2)]
    for _ in range(2):
        write_snapshot(db.execute, atomic, rows)
    assert db.execute("SELECT count(*) FROM maintenance").fetchone() == (2,)
    assert [r[0] for r in db.execute("DESCRIBE maintenance").fetchall()] == list(
        COLUMNS
    )
    # Corrections replace values by ID; omitted IDs (including deleted) disappear.
    rows = [mark(2, "corrected"), (None, None, None, 3, None)]
    write_snapshot(db.execute, atomic, rows)
    assert set(
        from_utc_rows(
            db.execute(f"SELECT {UTC_COLUMNS_SQL} FROM maintenance").fetchall()
        )
    ) == set(rows)
    # A CSV seed does not remove IDs introduced by subsequent live sync.
    write_snapshot(db.execute, atomic, [mark(4)], reconcile=False)
    assert db.execute("SELECT count(*) FROM maintenance").fetchone() == (3,)
    write_snapshot(db.execute, atomic, [])
    assert db.execute("SELECT count(*) FROM maintenance").fetchone() == (0,)


def test_failure_rolls_back_prior_batches(target):
    db, atomic = target
    write_snapshot(db.execute, atomic, [mark(1)])
    batches = 0

    def fail(sql):
        nonlocal batches
        if sql.startswith("MERGE"):
            batches += 1
            if batches == 2:
                raise RuntimeError("interrupted")
        return db.execute(sql)

    with pytest.raises(RuntimeError):
        write_snapshot(fail, atomic, [mark(i, "changed") for i in range(1, 252)])
    assert from_utc_rows(
        db.execute(f"SELECT {UTC_COLUMNS_SQL} FROM maintenance").fetchall()
    ) == [mark(1)]
    with pytest.raises(ValueError, match="Duplicate"):
        validate_rows([mark(1), mark(1)])
