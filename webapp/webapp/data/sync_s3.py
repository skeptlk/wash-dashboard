"""One outstanding PostgreSQL export per S3 prefix, acknowledged by the importer."""

from datetime import datetime
import hashlib
import json
import logging
import os
from uuid import uuid4

import boto3
from botocore.exceptions import ClientError
import pyarrow as pa
import pyarrow.parquet as pq

from .maintenance import COLUMNS
from .sync_flights import HISTORY_COLUMNS, KEY, PARAMETERS, SourceDataError

LOG = logging.getLogger(__name__)


class Store:
    def __init__(self, client, bucket, prefix):
        self.client = client
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        if not bucket or not self.prefix:
            raise SourceDataError("Configure SYNC_BUCKET and a dedicated SYNC_PREFIX")

    @classmethod
    def from_env(cls):
        bucket = os.environ.get("SYNC_BUCKET")
        if not bucket:
            raise SourceDataError("Set SYNC_BUCKET for the S3 exchange")
        session = boto3.Session(profile_name=os.environ.get("SYNC_PROFILE") or None)
        client = session.client(
            "s3",
            endpoint_url="https://storage.yandexcloud.net",
            region_name="ru-central1",
        )
        return cls(client, bucket, os.environ.get("SYNC_PREFIX", "sync/postgres/v1"))

    def get(self, name):
        response = self.client.get_object(
            Bucket=self.bucket, Key=f"{self.prefix}/{name}"
        )
        with response["Body"] as body:
            return body.read()

    def put(self, name, data, **options):
        self.client.put_object(
            Bucket=self.bucket, Key=f"{self.prefix}/{name}", Body=data, **options
        )

    def read_json(self, name):
        try:
            return json.loads(self.get(name))
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "NoSuchKey":
                return None
            raise

    def write_json(self, name, value, **options):
        self.put(
            name, json.dumps(value).encode(), ContentType="application/json", **options
        )

    def put_table(self, name, rows, columns):
        table = (
            pa.Table.from_pylist(rows) if rows else pa.table({c: [] for c in columns})
        )
        output = pa.BufferOutputStream()
        pq.write_table(table, output, compression="zstd")
        data = output.getvalue().to_pybytes()
        self.put(name, data)
        return {"sha256": hashlib.sha256(data).hexdigest(), "rows": len(rows)}

    def read_table(self, name, info):
        data = self.get(name)
        if hashlib.sha256(data).hexdigest() != info["sha256"]:
            raise SourceDataError("Parquet checksum mismatch")
        table = pq.ParquetFile(pa.BufferReader(data)).read()
        if table.num_rows != info["rows"]:
            raise SourceDataError("Parquet row count mismatch")
        return table.to_pylist()


def stream_key(family, aircraft, phase):
    return json.dumps([family, aircraft.zfill(5), phase])


def manifest_key(state):
    return f"ready/{state['ticket']}.json"


class BatchWriter:
    def __init__(self, store, *, dry_run=False):
        self.store = store
        self.state = store.read_json("state.json")
        if self.state is None:
            raise SourceDataError("Run the server importer once to initialize S3 state")
        self.pending = (
            not dry_run and store.read_json(manifest_key(self.state)) is not None
        )
        self.directory = f"batches/{uuid4().hex}"

    def setup(self, *, dry_run=False):
        if not dry_run and self.pending:
            raise SourceDataError("Previous S3 batch is still pending")
        self.windows = []

    def checkpoint(self, family, aircraft, phase):
        item = self.state["streams"].get(stream_key(family, aircraft, phase))
        if item:
            return (
                datetime.fromisoformat(item[0]),
                datetime.fromisoformat(item[1]),
                item[2],
            )

    def bootstrap(self, family, aircraft, phase):
        value = self.state["bootstrap"].get(stream_key(family, aircraft, phase))
        return datetime.fromisoformat(value) if value else None

    def write_maintenance(self, rows):
        records = [dict(zip(COLUMNS, row, strict=True)) for row in rows]
        self.maintenance = self.store.put_table(
            f"{self.directory}/maintenance.parquet", records, COLUMNS
        )

    def write_window(self, family, aircraft, phase, end, target, records, history):
        base = f"{self.directory}/{len(self.windows)}"
        onwing = [dict(zip(HISTORY_COLUMNS, row, strict=True)) for row in history]
        self.windows.append(
            {
                "stream": [family, aircraft, phase],
                "end": end.isoformat(),
                "target": target.isoformat(),
                "reports": self.store.put_table(
                    f"{base}/reports.parquet", records, KEY
                ),
                "onwing": self.store.put_table(
                    f"{base}/onwing.parquet", onwing, HISTORY_COLUMNS
                ),
            }
        )

    def publish(self):
        manifest = {
            "directory": self.directory,
            "maintenance": self.maintenance,
            "windows": self.windows,
        }
        # A late exporter can only publish for its original ticket.
        self.store.write_json(manifest_key(self.state), manifest, IfNoneMatch="*")
        LOG.info("Published %s with %s windows", self.directory, len(self.windows))


def server_state(sink, acknowledged=None, previous=None):
    streams = {}
    for family, aircraft, phase, cursor, target, complete in sink.execute("""
        SELECT aircraft_type, aircraft_id, flight_phase, cursor_datetime,
               target_datetime, complete FROM postgres_sync_state
    """).fetchall():
        streams[stream_key(family, aircraft, phase)] = [
            cursor.isoformat(),
            target.isoformat(),
            complete,
        ]
    # Import only changes streams that also receive a checkpoint.
    bootstrap = previous["bootstrap"] if previous else initial_positions(sink)
    return {
        "ticket": uuid4().hex,
        "acknowledged": acknowledged,
        "streams": streams,
        "bootstrap": {k: v for k, v in bootstrap.items() if k not in streams},
    }


def initial_positions(sink):
    bootstrap = {}
    for family, aircraft, phase, start in sink.execute("""
        SELECT aircraft_type, aircraft_id, flight_phase, min(last_report)
        FROM (
            SELECT aircraft_type, aircraft_id, flight_phase, engine_position,
                   max(flight_datetime) AS last_report
            FROM reports WHERE engine_position IN (1, 2)
              AND aircraft_id IS NOT NULL AND flight_datetime IS NOT NULL
            GROUP BY aircraft_type, aircraft_id, flight_phase, engine_position
        ) GROUP BY aircraft_type, aircraft_id, flight_phase HAVING count(*) = 2
    """).fetchall():
        bootstrap[stream_key(family, aircraft, phase)] = start.isoformat()
    return bootstrap


def import_pending(store, sink):
    state = store.read_json("state.json")
    if state is None:
        sink.setup()
        store.write_json("state.json", server_state(sink), IfNoneMatch="*")
        LOG.info("Initialized export state from Quack")
        return
    batch = store.read_json(manifest_key(state))
    if batch is None:
        LOG.info("No batch pending")
        return

    directory = batch["directory"]
    windows = batch["windows"]
    marks = store.read_table(f"{directory}/maintenance.parquet", batch["maintenance"])
    sink.setup()
    sink.write_maintenance([tuple(row[c] for c in COLUMNS) for row in marks])
    for index, window in enumerate(windows):
        family, aircraft, phase = window["stream"]
        end = datetime.fromisoformat(window["end"])
        target = datetime.fromisoformat(window["target"])
        base = f"{directory}/{index}"
        reports = store.read_table(f"{base}/reports.parquet", window["reports"])
        history = store.read_table(f"{base}/onwing.parquet", window["onwing"])
        columns = set(KEY) | {"engine_id"}
        for parameters in PARAMETERS[family][phase].values():
            columns.update(p.lower() for p in parameters)
        for row in reports:
            if (
                not set(KEY) <= row.keys() <= columns
                or row["aircraft_type"] != family
                or row["flight_phase"] != phase
                or row["aircraft_id"] != aircraft.zfill(5)
                or row["flight_datetime"] > end
            ):
                raise SourceDataError("Report outside manifest scope")
        if end > target or any(
            str(row["aircraft_id"]).zfill(5) != aircraft.zfill(5) for row in history
        ):
            raise SourceDataError("Invalid manifest window or history")
        sink.write_window(
            family,
            aircraft,
            phase,
            end,
            target,
            reports,
            [tuple(row[c] for c in HISTORY_COLUMNS) for row in history],
        )
        LOG.info("Committed window %s/%s", index + 1, len(windows))

    # A failed acknowledgement leaves this exact immutable batch for replay.
    store.write_json("state.json", server_state(sink, directory, state))
    LOG.info("Acknowledged %s", directory)


def import_main(lock_file):
    from .quack import QuackConnectionError, connect_remote
    from .sync_flights import QuackSink, single_instance

    try:
        with single_instance(lock_file):
            store = Store.from_env()
            with connect_remote(read_only=False) as db:
                import_pending(store, QuackSink(db))
    except (QuackConnectionError, SourceDataError) as exc:
        LOG.error("Import stopped: %s", exc)
        raise SystemExit(1) from None
    except Exception as exc:
        LOG.error("Import failed (%s); retry with the same prefix", type(exc).__name__)
        raise SystemExit(1) from None
