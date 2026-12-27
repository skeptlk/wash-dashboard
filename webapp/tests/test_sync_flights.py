"""Ingestion regressions: source pivot, replay, checkpoints and real Quack writes."""

from contextlib import contextmanager
from datetime import datetime as DT, timedelta
import os
from pathlib import Path
import re

import duckdb
import pytest

from webapp.data import sync_flights as syncer


class LocalSink(syncer.QuackSink):
    def execute(self, sql):
        return self.db.execute(sql)

    @contextmanager
    def atomic(self):
        self.db.execute("BEGIN")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise


def create_target(db):
    db.execute("""CREATE TABLE reports (
        aircraft_type VARCHAR, aircraft_id VARCHAR, engine_position BIGINT,
        flight_phase VARCHAR, flight_datetime TIMESTAMP_NS, engine_id VARCHAR,
        egthdm DOUBLE, n1_modifier DOUBLE)""")
    db.execute(
        "CREATE TABLE report_parameters (aircraft_type VARCHAR, flight_phase VARCHAR, column_name VARCHAR)"
    )
    schema = Path(__file__).resolve().parents[2] / "external_schema/schema.sql"
    history_sql = (
        schema.read_text().split("CREATE TABLE s7_mdb.onwing_engine")[1].split(";")[0]
    )
    db.execute("CREATE TABLE onwing" + history_sql)
    db.execute("CREATE TABLE import_sources (imported_at TIMESTAMP)")


@pytest.fixture
def sink():
    with duckdb.connect() as db:
        create_target(db)
        yield LocalSink(db)


def report(dt, pos=1, engine="new", value=10):
    return dict(
        aircraft_type="B737",
        aircraft_id="00123",
        engine_position=pos,
        flight_phase="TAKEOFF",
        flight_datetime=dt,
        engine_id=engine,
        egthdm=value,
    )


def history():
    return [
        (
            "00123",
            1,
            DT(2025, 1, 1),
            "new",
            "B737",
            "CFM",
            None,
            None,
            None,
            None,
            None,
            None,
            0,
            None,
            None,
            "reason ' quoted",
        )
    ]


class Source:
    target = DT(2025, 1, 25)
    fail_at = None

    def __init__(self):
        self.calls = []
        self.marks = []

    def maintenance(self):
        return self.marks

    def watermarks(self):
        return [("B737", "00123", "TAKEOFF", self.target)]

    def earliest(self, *args):
        return DT(2025, 1, 1)

    def window(self, family, aircraft, phase, start, end):
        self.calls.append((start, end))
        if self.fail_at == len(self.calls):
            raise RuntimeError("source unavailable")
        return [report(start), report(end)] if start < end else [report(end)], history()


def test_backlog_restart_and_unchanged_watermark(sink):
    source = Source()
    source.fail_at = 3
    with pytest.raises(RuntimeError):
        syncer.sync(source, sink)
    checkpoint = sink.checkpoint("B737", "00123", "TAKEOFF")
    assert checkpoint == (DT(2025, 1, 15), source.target, False)
    before = sink.execute("SELECT count(*) FROM reports").fetchone()[0]
    source.fail_at = None
    source.calls.clear()
    syncer.sync(source, sink)
    assert source.calls[0][0] == checkpoint[0]
    assert sink.checkpoint("B737", "00123", "TAKEOFF") == (
        source.target,
        source.target,
        True,
    )
    assert sink.execute("SELECT count(*) FROM reports").fetchone()[0] == before + 2
    source.calls.clear()
    assert syncer.sync(source, sink) == 0
    assert source.calls == []
    assert (
        sink.execute("SELECT count(*) FROM reports").fetchone()
        == sink.execute(
            "SELECT count(*) FROM (SELECT DISTINCT aircraft_type,aircraft_id,engine_position,flight_phase,flight_datetime FROM reports)"
        ).fetchone()
    )


def test_atomic_write_rollback_and_nullable_engine(sink):
    sink.setup()
    sink.ensure_parameters("B737", "TAKEOFF")
    target = DT(2025, 1, 1)
    sink.write_window(
        "B737",
        "00123",
        "TAKEOFF",
        target,
        target,
        [report(target, engine=None)],
        history(),
    )
    sink.execute("UPDATE reports SET n1_modifier=1.2")
    sink.write_window(
        "B737",
        "00123",
        "TAKEOFF",
        target,
        target,
        [report(target, engine="updated", value=30)],
        history(),
    )
    assert sink.execute(
        "SELECT engine_id, egthdm, n1_modifier FROM reports"
    ).fetchall() == [("updated", 30, 1.2)]
    original = sink.execute

    def fail(sql):
        if sql.startswith("INSERT INTO postgres_sync_state"):
            raise RuntimeError("disconnect before checkpoint")
        return original(sql)

    sink.execute = fail
    with pytest.raises(RuntimeError):
        sink.write_window(
            "B737",
            "00123",
            "TAKEOFF",
            target + timedelta(days=1),
            target,
            [report(target, value=999)],
            [],
        )
    sink.execute = original
    assert sink.execute("SELECT egthdm FROM reports").fetchall() == [(30,)]
    assert sink.execute("SELECT count(*) FROM onwing").fetchone()[0] == 1
    assert sink.checkpoint("B737", "00123", "TAKEOFF")[0] == target


def test_bootstrap_uses_slowest_engine_and_replay_preserves_extra_columns(sink):
    sink.setup()
    sink.ensure_parameters("B737", "TAKEOFF")
    dt = DT(2025, 1, 10)
    sink.write_window(
        "B737",
        "00123",
        "TAKEOFF",
        dt,
        dt,
        [report(dt), report(dt - timedelta(days=5), pos=2)],
        history(),
    )
    assert sink.bootstrap("B737", "00123", "TAKEOFF") == dt - timedelta(days=5)
    assert sink.bootstrap("B737", "00456", "TAKEOFF") is None
    source = Source()
    syncer.sync(source, sink, since=DT(2025, 1, 1), max_windows=1)
    assert source.calls == [(DT(2025, 1, 1), DT(2025, 1, 8))]
    assert sink.checkpoint("B737", "00123", "TAKEOFF")[2] is False


def test_regression_of_watermark_does_not_write(sink):
    source = Source()
    syncer.sync(source, sink)
    source.target -= timedelta(days=1)
    with pytest.raises(ValueError, match="backwards"):
        syncer.sync(source, sink)


def test_dry_run_does_not_create_tables_or_change_reports(sink):
    source = Source()
    tables = sink.execute("SHOW TABLES").fetchall()
    assert syncer.sync(source, sink, dry_run=True, max_windows=1) == 2
    assert sink.execute("SHOW TABLES").fetchall() == tables
    assert sink.execute("SELECT count(*) FROM reports").fetchone()[0] == 0


def test_maintenance_refresh_without_new_flights_and_dry_run(sink):
    from datetime import timezone

    source = Source()
    dt = DT(2025, 1, 1, tzinfo=timezone.utc)
    source.marks = [("new", dt, "330", 1, "wash"), ("new", dt, "340", 2, "other")]
    syncer.sync(source, sink)
    source.marks = [("new", dt, "330", 1, "corrected")]
    syncer.sync(source, sink, dry_run=True)
    assert sink.execute("SELECT count(*) FROM maintenance").fetchone() == (2,)
    assert syncer.sync(source, sink) == 0
    assert sink.execute("SELECT id, reason FROM maintenance").fetchall() == [(1, "corrected")]


def test_new_watermark_overlap_and_same_time_engine_keys(sink):
    source = Source()
    syncer.sync(source, sink)
    old_target = source.target
    source.target += timedelta(days=3)
    source.calls.clear()
    syncer.sync(source, sink)
    assert source.calls == [(old_target - timedelta(days=1), source.target)]
    sink.write_window(
        "B737",
        "00123",
        "TAKEOFF",
        source.target,
        source.target,
        [report(source.target, 1), report(source.target, 2, engine=None)],
        history(),
    )
    assert (
        sink.execute(
            "SELECT count(*) FROM reports WHERE flight_datetime="
            + syncer.literal(source.target)
        ).fetchone()[0]
        == 2
    )
    assert sink.execute("SELECT count(*) FROM report_parameters").fetchone()[0] == 41


@pytest.mark.parametrize(
    "family, aircraft_type, expected",
    [
        ("A320", "A321-200", "A320"),
        ("Airbus", "A319", "A320"),
        ("", "A321-200", "A320"),
        (" b737 ", "unknown", "B737"),
        ("E170", "ERJ170", "E170"),
        (None, "ERJ170", "E170"),
        ("A320", "B737", "A320"),  # Recognized family takes priority.
        ("A350", "A350-900", None),
        ("", "", None),
    ],
)
def test_aircraft_registry_family_resolution(family, aircraft_type, expected):
    assert syncer.aircraft_family(family, aircraft_type) == expected


@pytest.fixture
def registry_source(monkeypatch):
    # Execute the production watermark SQL using the supplied schema locally.
    with duckdb.connect() as db:
        db.execute("CREATE SCHEMA s7_mdb; CREATE SCHEMA ecmapp")
        schema = Path(__file__).resolve().parents[2] / "external_schema/schema.sql"
        db.execute(schema.read_text().replace("USING btree", "").replace("serial4", "INTEGER"))

        @contextmanager
        def cursor(connection):
            yield connection

        monkeypatch.setattr(syncer, "postgres_read_cursor", cursor)
        yield db, syncer.PostgresSource(db)


def test_maintenance_source_active_rows_utc_and_selected_fields(registry_source):
    db, source = registry_source
    db.execute("""INSERT INTO ecmapp.maintenance
        (engine_id, maint_datetime, ata_code, id, reason, deleted) VALUES
        ('new', '2025-01-01 03:00:00+03', '330', 1, 'wash', false),
        ('new', '2025-01-01 03:00:00+03', '340', 2, 'deleted', true),
        ('new', NULL, NULL, 3, NULL, NULL)""")
    rows = source.maintenance()
    assert [r[3] for r in rows] == [1, 3]
    assert rows[0][1].isoformat() == "2025-01-01T00:00:00+00:00"
    assert rows[1] == ("new", None, None, 3, None)


def test_registry_watermarks_skip_missing_and_deduplicate(registry_source, caplog):
    db, source = registry_source
    db.execute("""INSERT INTO s7_mdb.aircraft
        (aircraft_id, aircraft_family, aircraft_type, aircraft_operator, aircraft_owner)
        VALUES ('02064','A320','A321-200','S7','S7'),
               ('02064','A320','A321-200','S7','S7'),
               ('02064','A320','A321','S7','S7'),
               ('02373','Airbus','A319','S7','S7'),
               ('99999','A350','A350-900','S7','S7'),
               ('88888','','','S7','S7');
        INSERT INTO ecmapp.no_data_report
        SELECT aircraft, phase, TIMESTAMPTZ '2026-10-11 18:00:00+03'
        FROM (VALUES ('02064'),('02373'),('07629'),('99999'),('88888')) a(aircraft),
             (VALUES ('TAKEOFF'),('CRUISE')) p(phase);
        INSERT INTO ecmapp.no_data_report VALUES
            ('02064','TAKEOFF','2026-10-10 00:00:00+00'),
            ('02373','CLIMB','2026-10-11 00:00:00+00'),
            ('00000','TAKEOFF',NULL);
    """)
    with caplog.at_level("INFO"):
        streams = source.watermarks()
    assert streams == [
        ("A320", aircraft, phase, DT(2026, 10, 11, 15))
        for aircraft in ("02064", "02373")
        for phase in ("CRUISE", "TAKEOFF")
    ]
    warnings = [r.message for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 3
    assert any("07629" in w and "no matching aircraft_id" in w for w in warnings)
    assert any("99999" in w and "aircraft_family='A350'" in w for w in warnings)
    assert any("88888" in w and "aircraft_type=''" in w for w in warnings)
    assert all("checkpoint unchanged" in w for w in warnings)
    assert "2 aircraft, 4 streams selected; 3 aircraft skipped" in caplog.text


def test_conflicting_registry_families_stop_before_import(registry_source):
    db, source = registry_source
    db.execute("""INSERT INTO s7_mdb.aircraft
        (aircraft_id, aircraft_family, aircraft_type, aircraft_operator, aircraft_owner)
        VALUES ('02064','A320','A321-200','S7','S7'),
               ('02064','B737','B737-800','S7','S7');
        INSERT INTO ecmapp.no_data_report VALUES
            ('02064','TAKEOFF','2026-10-11 00:00:00+00');
    """)
    with pytest.raises(
        syncer.SourceDataError, match="Ambiguous aircraft family.*02064"
    ):
        source.watermarks()


def test_source_sql_pivot_matches_exports_and_engine_boundaries():
    # The query uses shared PostgreSQL/DuckDB SQL. Execute against the supplied
    # source DDL locally; this does not replace a real PostgreSQL integration test.
    with duckdb.connect() as db:
        db.execute("CREATE SCHEMA s7_mdb; CREATE SCHEMA ecmapp")
        schema = Path(__file__).resolve().parents[2] / "external_schema/schema.sql"
        db.execute(schema.read_text().replace("USING btree", "").replace("serial4", "INTEGER"))
        db.execute("""INSERT INTO s7_mdb.engine_input VALUES
            ('00123',1,'TAKEOFF','2025-01-02','ZPCN12',42,NULL,NULL),
            ('00123',2,'TAKEOFF','2025-01-03','ZPCN12',NULL,55,NULL),
            ('00123',2,'TAKEOFF','2025-01-03','ZPCN12',NULL,54,NULL);
            INSERT INTO s7_mdb.engine_raw_output VALUES
            ('00123',1,'TAKEOFF','2025-01-02','EGTHDM',999,10,NULL),
            ('00123',1,'TAKEOFF','2025-01-04','EGTHDM',NULL,20,NULL),
            ('00123',1,'CRUISE','2025-01-02','EGTHDM',NULL,666,NULL),
            ('00456',1,'TAKEOFF','2025-01-02','EGTHDM',NULL,777,NULL);
            INSERT INTO s7_mdb.aircraft_input VALUES
            ('00123','TAKEOFF','2025-01-02','ZALT',100,NULL,NULL),
            ('00123','TAKEOFF','2025-01-05','ZALT',200,NULL,NULL);
            INSERT INTO s7_mdb.onwing_engine
            (aircraft_id,engine_position,install_datetime,engine_id,aircraft_family,engine_family,removal_datetime,number_removals)
            VALUES ('00123',1,'2024-01-01','old','B737','CFM','2025-01-02',0),
                   ('00123',1,'2025-01-02','new','B737','CFM',NULL,0)
        """)
        sql = re.sub(r"%\((\w+)\)s", r"$\1", syncer.report_query("B737", "TAKEOFF"))
        params = dict(
            aircraft="00123", phase="TAKEOFF", start=DT(2025, 1, 2), end=DT(2025, 1, 4)
        )
        result = db.execute(sql, params)
        cols = [r[0] for r in result.description]
        records = syncer.prepare_rows("B737", cols, result.fetchall())
        assert len(records) == 3  # includes input-only, output-only and null engine ID
        assert records[0]["engine_id"] == "new"
        assert records[0]["egthdm"] == 10  # float precedes integer
        assert records[0]["zalt"] == 100
        assert records[1]["engine_id"] is None and records[1]["zpcn12"] == 55
        assert records[2]["egthdm"] == 20
        db.execute("""INSERT INTO s7_mdb.onwing_engine
            (aircraft_id,engine_position,install_datetime,engine_id,aircraft_family,engine_family,number_removals)
            VALUES ('00123',1,'2025-01-01','overlap','B737','CFM',0)""")
        result = db.execute(sql, params)
        assert (
            syncer.prepare_rows("B737", cols, result.fetchall())[0]["engine_id"]
            == "new"
        )
        db.execute("""INSERT INTO s7_mdb.onwing_engine
            (aircraft_id,engine_position,install_datetime,engine_id,aircraft_family,engine_family,number_removals)
            VALUES ('00123',1,'2025-01-03','newest','B737','CFM',0),
                   ('00123',1,'2025-01-05','future','B737','CFM',0)""")
        result = db.execute(sql, params)
        records = syncer.prepare_rows("B737", cols, result.fetchall())
        assert records[0]["engine_id"] == "new"
        assert records[2]["engine_id"] == "newest"
        assert "_install_datetime" not in records[2]
        db.execute("""INSERT INTO s7_mdb.onwing_engine
            (aircraft_id,engine_position,install_datetime,engine_id,aircraft_family,engine_family,number_removals)
            VALUES ('00123',1,'2025-01-03','conflict','B737','CFM',0)""")
        result = db.execute(sql, params)
        with pytest.raises(
            ValueError, match="Ambiguous latest onwing installation"
        ) as caught:
            syncer.prepare_rows("B737", cols, result.fetchall())
        assert "aircraft=00123" in str(caught.value) and "position=1" in str(
            caught.value
        )
        assert "2025-01-03" in str(caught.value)
        assert "conflict" in str(caught.value) and "newest" in str(caught.value)
        for family, phases in syncer.PARAMETERS.items():
            for phase in phases:
                query = re.sub(
                    r"%\((\w+)\)s", r"$\1", syncer.report_query(family, phase)
                )
                db.execute(query, {**params, "phase": phase}).fetchall()


def test_local_lock_releases_after_failure(tmp_path):
    path = tmp_path / "sync.lock"
    with pytest.raises(RuntimeError):
        with syncer.single_instance(path):
            with pytest.raises(OSError):
                with syncer.single_instance(path):
                    pass
            raise RuntimeError("crash")
    with syncer.single_instance(path):
        pass


@pytest.fixture
def remote_sink(tmp_path, monkeypatch):
    import secrets
    import socket
    import subprocess
    import sys
    import time

    if os.environ.get("RUN_QUACK_TESTS") != "1":
        pytest.skip("Set RUN_QUACK_TESTS=1 for actual Quack transport")
    path = tmp_path / "sync.duckdb"
    with duckdb.connect(str(path)) as db:
        create_target(db)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    uri = f"quack:127.0.0.1:{port}"
    for key, val in dict(
        FLIGHT_DATABASE_PATH=str(path),
        FLIGHT_QUACK_URL=uri,
        QUACK_LISTEN_URI=uri,
        QUACK_TOKEN=secrets.token_hex(32),
    ).items():
        monkeypatch.setenv(key, val)
    monkeypatch.delenv("QUACK_TOKEN_FILE", raising=False)
    with (tmp_path / "quack.log").open("w+") as log:
        proc = subprocess.Popen(
            [sys.executable, "-m", "webapp.data.quack_server"], stdout=log, stderr=log
        )
        try:
            deadline = time.monotonic() + 15
            while True:
                log.seek(0)
                if "Flight database ready" in log.read():
                    break
                if proc.poll() is not None or time.monotonic() > deadline:
                    pytest.fail("Quack server failed to start")
                time.sleep(0.05)
            from webapp.data.quack import connect_remote
            with connect_remote(read_only=False) as db:
                yield syncer.QuackSink(db)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def test_actual_quack_schema_merge_replay_and_transaction(remote_sink):
    from webapp.data.flight_db import read_trends

    sink = remote_sink
    source = Source()
    from datetime import timezone
    source.marks = [("new", DT(2025, 1, 1, tzinfo=timezone.utc), "330", 1, "wash ' quoted")]
    assert syncer.sync(source, sink, dry_run=True, max_windows=1) == 2
    assert sink.execute("SELECT count(*) FROM reports").fetchone()[0] == 0
    syncer.sync(source, sink, max_windows=1)
    assert sink.execute(
        "SELECT id, maint_datetime AT TIME ZONE 'UTC', reason FROM maintenance"
    ).fetchall() == [(1, DT(2025, 1, 1), "wash ' quoted")]
    first = sink.checkpoint("B737", "00123", "TAKEOFF")
    assert first == (DT(2025, 1, 8), source.target, False)
    syncer.sync(source, sink)
    assert sink.execute("SELECT count(*) FROM reports").fetchone()[0] == 5
    assert syncer.sync(source, sink) == 0
    source.marks = []
    assert syncer.sync(source, sink) == 0
    assert sink.execute("SELECT count(*) FROM maintenance").fetchone() == (0,)
    syncer.sync(source, sink, since=DT(2025, 1, 1))
    assert sink.execute("SELECT count(*) FROM reports").fetchone()[0] == 5
    series, _ = read_trends("B737", "new", ["EGTHDM@TAKEOFF"], "", "")
    assert len(series[0][1]) == 5
    original = sink.execute

    def fail(sql):
        if sql.startswith("INSERT INTO postgres_sync_state"):
            raise RuntimeError("injected failure")
        return original(sql)

    sink.execute = fail
    with pytest.raises(RuntimeError):
        sink.write_window(
            "B737",
            "00123",
            "TAKEOFF",
            source.target,
            source.target,
            [report(source.target, value=999)],
            [],
        )
    sink.execute = original
    assert sink.execute("SELECT max(egthdm) FROM reports").fetchone()[0] == 10
    assert sink.execute("SELECT count(*) FROM onwing").fetchone()[0] == 1


@pytest.fixture
def exchange(monkeypatch):
    from io import BytesIO
    from botocore.exceptions import ClientError
    from webapp.data.sync_s3 import Store

    class Objects:
        def __init__(self):
            self.files = {}

        def put_object(self, *, Key, Body, IfNoneMatch=None, **options):
            if IfNoneMatch == "*" and Key in self.files:
                raise FileExistsError(Key)
            self.files[Key] = Body

        def get_object(self, *, Key, **options):
            if Key not in self.files:
                raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
            return {"Body": BytesIO(self.files[Key])}

    store = Store(Objects(), "test", "sync")
    monkeypatch.setattr(Store, "from_env", lambda: store)
    return store


def test_s3_partial_export_and_lost_ack(exchange, sink, monkeypatch):
    from datetime import timezone
    from webapp.data.sync_s3 import import_pending

    source = Source()
    source.marks = [("new", DT(2025, 1, 1, tzinfo=timezone.utc), "330", 1, "wash")]
    import_pending(exchange, sink)
    initial = exchange.client.files.copy()
    syncer.export_batch(source, dry_run=True, max_windows=1)
    assert exchange.client.files == initial
    source.fail_at = 3
    with pytest.raises(RuntimeError):
        syncer.export_batch(source, dry_run=False)
    import_pending(exchange, sink)
    assert sink.checkpoint("B737", "00123", "TAKEOFF") is None
    syncer.export_batch(source, dry_run=False, max_windows=2)
    published = exchange.client.files.copy()
    syncer.export_batch(source, dry_run=False)
    assert exchange.client.files == published
    with monkeypatch.context() as patch:
        def fail_ack(*args, **kwargs):
            raise OSError("offline")

        patch.setattr(exchange, "write_json", fail_ack)
        with pytest.raises(OSError):
            import_pending(exchange, sink)
    import_pending(exchange, sink)
    assert sink.execute("SELECT count(*) FROM reports").fetchone() == (3,)
    assert sink.execute("SELECT count(*) FROM maintenance").fetchone() == (1,)
    assert sink.checkpoint("B737", "00123", "TAKEOFF")[0] == DT(2025, 1, 15)
    source.marks = []
    syncer.export_batch(source, dry_run=False)
    assert source.calls[-2][0] == DT(2025, 1, 15)
    import_pending(exchange, sink)
    assert sink.execute("SELECT count(*) FROM maintenance").fetchone() == (0,)
    assert sink.execute("SELECT count(*) FROM reports").fetchone() == (5,)


def test_s3_corrupt_snapshot_preserves_checkpoint(exchange, sink):
    from webapp.data.sync_s3 import import_pending

    source = Source()
    syncer.sync(source, sink, max_windows=1)
    import_pending(exchange, sink)
    syncer.export_batch(source, dry_run=False, max_windows=1)
    assert source.calls[-1][0] == DT(2025, 1, 8)
    key = next(k for k in exchange.client.files if k.endswith("/reports.parquet"))
    exchange.client.files[key] = b"bad"
    with pytest.raises(syncer.SourceDataError, match="checksum"):
        import_pending(exchange, sink)
    assert sink.checkpoint("B737", "00123", "TAKEOFF")[0] == DT(2025, 1, 8)


def test_s3_to_quack(exchange, remote_sink):
    from webapp.data.sync_s3 import import_pending

    import_pending(exchange, remote_sink)
    syncer.export_batch(Source(), dry_run=False, max_windows=1)
    import_pending(exchange, remote_sink)
    assert remote_sink.execute("SELECT count(*) FROM reports").fetchone() == (2,)
    assert remote_sink.execute("SELECT count(*) FROM onwing").fetchone() == (1,)


def test_s3_first_export_empty_window_and_concurrent_publish(exchange, sink):
    from webapp.data.sync_s3 import BatchWriter, import_pending

    sink.execute("""INSERT INTO reports VALUES
        ('B737','00123',1,'TAKEOFF','2025-01-07','old',NULL,NULL),
        ('B737','00123',2,'TAKEOFF','2025-01-05','old',NULL,NULL)""")
    import_pending(exchange, sink)
    expected_start = DT(2025, 1, 4)

    class Empty(Source):
        def window(self, family, aircraft, phase, start, end):
            assert start == expected_start
            return [], []

    first = BatchWriter(exchange)
    other = BatchWriter(exchange)
    for batch in (first, other):
        syncer.sync(Empty(), batch, max_windows=1)
    first.publish()
    with pytest.raises(FileExistsError):
        other.publish()
    import_pending(exchange, sink)
    assert exchange.read_json("state.json")["acknowledged"] == first.directory
    assert sink.checkpoint("B737", "00123", "TAKEOFF")[0] == DT(2025, 1, 11)
    assert sink.execute("SELECT count(*) FROM reports").fetchone() == (2,)
