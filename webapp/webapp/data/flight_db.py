"""Constructor reads through Quack, with explicit file mode for offline use."""

from __future__ import annotations

import os
from html import escape
from contextlib import contextmanager
from pathlib import Path
from textwrap import wrap

import duckdb
import pandas as pd

from .aircraft_registry import AIRCRAFT_REG
from .quack import read_pool, sql_literal

DEFAULT_DATABASE = Path(__file__).resolve().parents[3] / "data" / "flights.duckdb"
META_COLUMNS = {
    "aircraft_type",
    "aircraft_id",
    "engine_position",
    "engine_id",
    "flight_datetime",
    "flight_phase",
    "n1_modifier",
}


def database_path() -> Path:
    return (
        Path(os.environ.get("FLIGHT_DATABASE_PATH", str(DEFAULT_DATABASE)))
        .expanduser()
        .resolve()
    )


def quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class _RemoteReader:
    def __init__(self, db):
        self.db = db

    def execute(self, sql):
        # Querying a remote view directly can pull the entire table to the
        # client before filtering. Execute the complete SQL on the server.
        return self.db.execute("FROM flights.query(?)", [sql])


@contextmanager
def connect(path: Path | None = None):
    # An explicit path is reserved for offline tools/tests. Remote failures must
    # never silently open another database or compete with the service's lock.
    mode = os.environ.get("FLIGHT_DATABASE_MODE", "quack")
    if path is None and mode == "quack":
        with read_pool.connection() as db:
            yield _RemoteReader(db)
        return
    if path is None and mode != "file":
        raise ValueError("FLIGHT_DATABASE_MODE must be quack or file.")
    path = path or database_path()
    if not path.is_file():
        raise FileNotFoundError(
            "Flight database is not available. Run the flight-data migration first "
            "(see webapp/README.md)."
        )
    db = duckdb.connect(str(path), read_only=True)
    try:
        db.execute("""
            CREATE TEMP VIEW constructor_reports AS
            SELECT rowid AS _report_rowid, * FROM reports
        """)
        yield db
    finally:
        db.close()


def engine_options(path: Path | None = None) -> list[dict]:
    with connect(path) as db:
        rows = db.execute("""
            WITH engines AS (
                SELECT aircraft_type, engine_id,
                    arg_max(aircraft_id, flight_datetime) AS aircraft_id,
                    arg_max(engine_position, flight_datetime) AS engine_position
                FROM reports WHERE engine_id IS NOT NULL AND flight_datetime IS NOT NULL
                GROUP BY aircraft_type, engine_id
            )
            SELECT e.aircraft_type, e.engine_id, e.aircraft_id, e.engine_position,
                coalesce(a.aircraft_type, e.aircraft_type)
            FROM engines e LEFT JOIN aircraft a USING (aircraft_id)
            ORDER BY e.aircraft_type, e.engine_id
        """).fetchall()
    return [
        {
            "id": eid,
            "aircraft_type": family,
            "key": f"{family}:{eid}",
            "aircraft_model": model,
            "label": f"{eid}: {model} {AIRCRAFT_REG.get(aid, aid) or ''}",
            "registration": AIRCRAFT_REG.get(aid, aid) or "?",
            "position": str(pos) if pos is not None else "?",
        }
        for family, eid, aid, pos, model in rows
    ]


def parameter_catalog(aircraft_type: str, path: Path | None = None) -> list[dict]:
    with connect(path) as db:
        rows = db.execute(
            f"""
            SELECT DISTINCT upper(flight_phase), column_name FROM report_parameters
            WHERE aircraft_type = {sql_literal(aircraft_type)}
              AND NOT starts_with(lower(column_name), 'pip_')
            ORDER BY 1 DESC, column_name
        """,
        ).fetchall()
    return [
        {
            "id": f"{col.upper()}@{phase}",
            "name": col.upper(),
            "phase": phase,
            "column": col,
        }
        for phase, col in rows
    ]


def date_bounds(aircraft_type: str, engine_id: str, path: Path | None = None):
    with connect(path) as db:
        return db.execute(
            f"""
            SELECT min(flight_datetime), max(flight_datetime) FROM reports
            WHERE aircraft_type = {sql_literal(aircraft_type)} AND engine_id = {sql_literal(engine_id)}
        """,
        ).fetchone()


def read_trends(
    aircraft_type: str,
    engine_id: str,
    parameter_ids: list[str],
    start: str,
    end: str,
    window: int = 26,
    path: Path | None = None,
    *,
    catalog: list[dict] | None = None,
):
    """Filter in SQL, keeping trailing history before clipping the date window.

    The end date includes the entire selected day. Null readings do not count
    towards the rolling window, matching the EGT page's trailing mean.
    Events more than one calendar month before the engine's full report history
    are hidden, independent
    of the selected parameter and date window.
    """
    lo = pd.Timestamp(start) if start else None
    hi = pd.Timestamp(end) + pd.Timedelta(days=1) if end else None
    if lo is not None and hi is not None and lo >= hi:
        raise ValueError("Start date must be on or before end date.")
    if not 1 <= window <= 1000:
        raise ValueError("Smooth window must be between 1 and 1000.")
    catalog = {
        e["id"]: e
        for e in (
            parameter_catalog(aircraft_type, path) if catalog is None else catalog
        )
    }
    if any(pid not in catalog for pid in parameter_ids):
        raise ValueError("Unknown chart parameter.")
    series = []
    upper = (
        f"AND flight_datetime < TIMESTAMP_NS {sql_literal(hi.isoformat())}"
        if hi is not None
        else ""
    )
    lower = (
        f"WHERE flight_datetime >= TIMESTAMP_NS {sql_literal(lo.isoformat())}"
        if lo is not None
        else ""
    )
    with connect(path) as db:
        for pid in parameter_ids:
            entry = catalog[pid]
            column = quote_identifier(entry["column"])
            frame = db.execute(
                f"""
                SELECT * FROM (
                    SELECT flight_datetime, {column} AS value,
                        avg({column}) OVER (
                            ORDER BY flight_datetime, _report_rowid ROWS BETWEEN {window - 1} PRECEDING
                            AND CURRENT ROW
                        ) AS smoothed
                    FROM constructor_reports
                    WHERE aircraft_type = {sql_literal(aircraft_type)}
                      AND engine_id = {sql_literal(engine_id)}
                      AND flight_phase = {sql_literal(entry["phase"])}
                      AND {column} IS NOT NULL AND flight_datetime IS NOT NULL
                      {upper}
                ) {lower} ORDER BY flight_datetime
            """,
            ).fetchdf()
            series.append((entry, frame))
        history = db.execute(
            f"""
            SELECT install_datetime, removal_datetime, reason_for_removal,
                (SELECT min(flight_datetime) - INTERVAL '1 month' FROM reports
                 WHERE aircraft_type = {sql_literal(aircraft_type)}
                   AND engine_id = {sql_literal(engine_id)}) AS earliest_event
            FROM onwing WHERE engine_id = {sql_literal(engine_id)}
        """,
        ).fetchall()
    events = [
        (dt, kind, reason)
        for installed, removed, removal_reason, earliest in history
        for dt, kind, reason in (
            (installed, "Install", None),
            (removed, "Removal", removal_reason),
        )
        if dt is not None and earliest is not None and dt >= earliest
        and (lo is None or lo <= dt) and (hi is None or dt < hi)
    ]
    return series, sorted(set(events), key=lambda e: e[0])


def read_egt_predictions(aircraft_type, engine_id, start, end, *, catalog, path=None):
    """Run the shared EGT model on full raw history, then clip visible dates."""
    from enginewash import FlightPhase, FlightRecord, predict_egt_failure_enhanced

    from .egt_model import DEFAULT_MODEL_PARAMS
    from .egt_params import DEGT_CRUISE_ID, EGTHDM_TAKEOFF_ID

    available = {entry["id"] for entry in catalog}
    if EGTHDM_TAKEOFF_ID not in available:
        return []
    ids = [pid for pid in (EGTHDM_TAKEOFF_ID, DEGT_CRUISE_ID) if pid in available]
    series, _ = read_trends(
        aircraft_type, engine_id, ids, "", "", 1, path, catalog=catalog
    )
    records = {
        entry["id"]: [
            FlightRecord(
                engine_id=engine_id,
                flight_datetime=point.flight_datetime,
                parameter_name=entry["name"],
                flight_phase=FlightPhase(entry["phase"]),
                float_value=float(point.value),
            )
            for point in frame.itertuples()
        ]
        for entry, frame in series
    }
    predictions = predict_egt_failure_enhanced(
        engine_id,
        records[EGTHDM_TAKEOFF_ID],
        records.get(DEGT_CRUISE_ID, []),
        **DEFAULT_MODEL_PARAMS,
    )
    lo = pd.Timestamp(start) if start else None
    hi = pd.Timestamp(end) + pd.Timedelta(days=1) if end else None
    return [
        (dt, value) for dt, value in predictions
        if (lo is None or dt >= lo) and (hi is None or dt < hi)
    ]


def read_maintenance(aircraft_type, engine_id, start, end, path=None, *, ata_codes=()):
    """One compact mark set per engine/range, shared by all Constructor rows.

    Match the EGT page's 60-day leading grace and clip to the last report.
    All filtering happens on the server. Compare explicitly in UTC regardless
    of the Quack server's session timezone.
    """
    bounds = []
    if ata_codes:
        bounds.append("m.ata_code IN (" + ", ".join(sql_literal(code) for code in ata_codes) + ")")
    if start:
        lo = pd.Timestamp(start).date().isoformat()
        bounds.append(f"m.maint_datetime >= TIMESTAMPTZ {sql_literal(lo + ' 00:00:00+00')}")
    if end:
        hi = (pd.Timestamp(end) + pd.Timedelta(days=1)).date().isoformat()
        bounds.append(f"m.maint_datetime < TIMESTAMPTZ {sql_literal(hi + ' 00:00:00+00')}")
    filters = "".join(f" AND {bound}" for bound in bounds)
    with connect(path) as db:
        rows = db.execute(f"""
            WITH bounds AS (
                SELECT min(flight_datetime)::TIMESTAMP AS lo,
                       max(flight_datetime)::TIMESTAMP AS hi
                FROM reports
                WHERE aircraft_type={sql_literal(aircraft_type)}
                  AND engine_id={sql_literal(engine_id)}
            )
            SELECT epoch_ms(m.maint_datetime), m.ata_code, m.reason
            FROM maintenance m CROSS JOIN bounds b
            WHERE m.engine_id={sql_literal(engine_id)}
              AND m.maint_datetime >= ((b.lo - INTERVAL 60 DAY) AT TIME ZONE 'UTC')
              AND m.maint_datetime <= (b.hi AT TIME ZONE 'UTC')
              {filters}
            ORDER BY m.maint_datetime, m.id
        """).fetchall()
    # Combine coincident actions of the same code; different codes get separate
    # colored markers, vertically staggered by the browser overlay.
    grouped = {}
    for dt, ata, reason in rows:
        grouped.setdefault((dt, ata), []).append((ata, reason or ""))
    customdata = []
    for (dt, _), actions in grouped.items():
        timestamp = pd.Timestamp(dt, unit="ms", tz="UTC").isoformat()
        labels = []
        for ata, reason in actions:
            lines = [
                escape(line)
                for paragraph in reason.splitlines()
                for line in (wrap(paragraph, width=58) or [""])
            ]
            labels.append("<br>".join([
                f"<b>ATA {escape(ata)}</b>" if ata else "<b>Maintenance</b>",
                *lines,
            ]))
        customdata.append([
            "<br><br>".join(labels),
            f"Engine ID: {engine_id}\nDatetime: {timestamp}\nReason: "
            + "\n\n".join(reason for _, reason in actions),
        ])
    return {
        "x": [dt for dt, _ in grouped],
        "codes": [ata for _, ata in grouped],
        "customdata": customdata,
    }
