"""Quack connection setup shared by the dashboard and trusted ingestion clients."""

from __future__ import annotations

import os
import atexit
import hashlib
import logging
import re
from contextlib import contextmanager
from pathlib import Path
from threading import BoundedSemaphore, Lock
from urllib.parse import quote

import duckdb

DEFAULT_URI = "quack:127.0.0.1:9494"
LOG = logging.getLogger(__name__)


class QuackConnectionError(RuntimeError):
    """Connection failure with a safe stage and redacted driver diagnostic."""


def connection_detail(exc, credential="", uri=""):
    text = str(exc)
    for secret in sorted(
        {credential, credential.replace("'", "''"), quote(credential, safe=""), uri}
        - {""},
        key=len,
        reverse=True,
    ):
        text = text.replace(secret, "[redacted]")
    text = re.sub(r"(?i)(bearer\s+)\S+", r"\1[redacted]", text)
    return " | ".join(text.splitlines())[:4000]


class ReadConnectionPool:
    """Bounded, exclusive leases; a connection is never shared by two threads."""

    def __init__(self, size=4):
        self._slots = BoundedSemaphore(size)
        self._lock = Lock()
        self._idle = []
        self._generation = 0

    @contextmanager
    def connection(self):
        # Include credentials and extension configuration without retaining the token.
        key = (
            os.getpid(),
            os.environ.get("FLIGHT_QUACK_URL", DEFAULT_URI),
            hashlib.sha256(token().encode()).digest(),
            tuple(extension_config().items()),
        )
        with self._slots:
            db = None
            with self._lock:
                generation = self._generation
                while self._idle:
                    old_key, candidate = self._idle.pop()
                    if old_key == key:
                        db = candidate
                        break
                    candidate.close()
            if db is None:
                db = connect_remote()
            try:
                yield db
            except BaseException:
                # Do not reuse interrupted queries or broken transports.
                db.close()
                raise
            else:
                with self._lock:
                    if generation == self._generation:
                        self._idle.append((key, db))
                    else:
                        db.close()

    def close(self):
        with self._lock:
            self._generation += 1
            for _, db in self._idle:
                db.close()
            self._idle.clear()


read_pool = ReadConnectionPool()
atexit.register(read_pool.close)


def extension_config() -> dict[str, str]:
    directory = os.environ.get("DUCKDB_EXTENSION_DIRECTORY")
    return (
        {"extension_directory": str(Path(directory).expanduser())} if directory else {}
    )


def token() -> str:
    """Read server-side credentials; never include them in logs or Reflex state."""
    filename = os.environ.get("QUACK_TOKEN_FILE")
    if filename:
        raw = Path(filename).expanduser().read_bytes()
        encoding = (
            "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
        )
        value = raw.decode(encoding).strip()
    else:
        value = os.environ.get("QUACK_TOKEN", "").strip()
    if len(value) < 32:
        raise ValueError(
            "Set QUACK_TOKEN_FILE or QUACK_TOKEN to a random token of at least 32 characters."
        )
    return value


def sql_literal(value: str) -> str:
    # ATTACH does not support bound parameters. Escape its string literals.
    return "'" + value.replace("'", "''") + "'"


class _Reader:
    """Guard against accidental DML. The shared token still grants SQL access."""

    def __init__(self, db):
        self._db = db

    def execute(self, sql):
        statements = self._db.extract_statements(sql)
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise duckdb.Error("Expected a single SELECT on a reader")
        # Filter and aggregate views on the server before transferring results.
        return self._db.execute("FROM flights.query(?)", [sql])

    def close(self):
        self._db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def connect_remote(*, read_only: bool = True) -> duckdb.DuckDBPyConnection | _Reader:
    """Connect to the service; never fall back to the local database on failure.

    Quack 2 does not support READ_ONLY. Readers check the statement type locally.
    The token still grants trusted SQL access to the server.
    """
    uri = os.environ.get("FLIGHT_QUACK_URL", DEFAULT_URI)
    if not uri.startswith("quack:"):
        raise ValueError("FLIGHT_QUACK_URL must be a quack: URI.")
    credential, db = "", None
    stage = "reading Quack credentials"
    try:
        credential = token()
        stage = "initializing DuckDB client"
        LOG.info(
            "Quack: DuckDB %s; extension_directory=%s; read_only=%s",
            duckdb.__version__,
            repr(extension_config().get("extension_directory", "default")),
            read_only,
        )
        db = duckdb.connect(config=extension_config())
        # Extensions are installed during deployment, not on every connection.
        stage = "loading Quack extension"
        LOG.info("Quack: loading extension")
        db.execute("LOAD quack")
        options = f"TYPE quack, TOKEN {sql_literal(credential)}"
        if uri.split(":")[1] in ("127.0.0.1", "localhost"):
            options += ", DISABLE_SSL true"
        stage = "attaching remote Quack catalog"
        LOG.info("Quack: attaching remote catalog")
        db.execute(f"ATTACH {sql_literal(uri)} AS flights ({options})")
        stage = "selecting remote Quack catalog"
        db.execute("USE flights")
        return _Reader(db) if read_only else db
    except Exception as exc:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass
        # DuckDB parser/transport errors may echo the ATTACH SQL and its token.
        raise QuackConnectionError(
            f"Could not connect to the flight Quack service during {stage} "
            f"({type(exc).__name__}; DuckDB {duckdb.__version__}). "
            f"Detail: {connection_detail(exc, credential, uri)}"
        ) from None


def execute_remote(db, sql):
    """Run SQL on the server in the current transaction, including uncommitted reads."""
    return db.execute(
        "FROM quack_query_by_name('flights', ?, use_transaction := true)", [sql]
    )


@contextmanager
def transaction(db: duckdb.DuckDBPyConnection):
    """Group native writes and execute_remote calls. flights.query bypasses BEGIN."""
    db.execute("BEGIN")
    try:
        yield db
        db.execute("COMMIT")
    except BaseException:
        try:
            db.execute("ROLLBACK")
        except duckdb.Error:
            pass  # Preserve the original failure, including a lost connection.
        raise


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "check"))
    args = parser.parse_args()
    if args.action == "install":
        with duckdb.connect(config=extension_config()) as db:
            db.execute("INSTALL httpfs")
            db.execute("INSTALL quack")
            db.execute("LOAD quack")
        print(f"Quack extension installed for DuckDB {duckdb.__version__}")
    else:
        with connect_remote() as db:
            count = db.execute("SELECT count(*) FROM reports").fetchone()[0]
        print(f"Quack connection OK: {count:,} reports")


if __name__ == "__main__":
    main()
