"""Python launcher S3 export configuration without a Windows shell."""

from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

from webapp.data import sync_client as client


def test_existing_configuration_can_be_reused():
    config = client.read_config(client.ROOT / "deploy/postgres-sync.example.psd1")
    assert config["SYNC_BUCKET"] == "ecm-data"
    assert config["WINDOW_DAYS"] == 7
    assert config["PGPASSFILE"] == r"C:\engine-wash-secrets\pgpass.conf"


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_windows_encoding_and_literal_paths(tmp_path, encoding):
    path = tmp_path / "config.psd1"
    path.write_text(
        "@{\n# comment\nPGUSER = 'O''Brien' # comment\nPGPASSFILE = 'C:\\a b\\пароль.conf'\n}\n",
        encoding=encoding,
    )
    assert client.read_config(path) == {
        "PGUSER": "O'Brien",
        "PGPASSFILE": "C:\\a b\\пароль.conf",
    }


@pytest.mark.parametrize(
    "body",
    [
        "PGHOST = $(Invoke-Expression 'secret')",
        "PGHOST = 'first'\nPGHOST = 'secret'",
        "UNKNOWN = 'secret'",
        "SSH_LOCAL_PORT = 65536",
        "WINDOW_DAYS = 0",
        "PGUSER = 123",
        "SSH_HOST = '-secret'",
        "PGHOST = 'secret'; Invoke-Expression 'command'",
    ],
)
def test_rejects_expressions_and_invalid_settings_without_echoing_values(
    tmp_path, body
):
    path = tmp_path / "config.psd1"
    path.write_text("@{\n" + body + "\n}\n")
    with pytest.raises(client.ConfigurationError) as error:
        client.read_config(path)
    assert "secret" not in str(error.value)


def test_launcher_sets_environment_and_passes_python_flags(tmp_path, monkeypatch):
    config = tmp_path / "existing.psd1"
    config.write_text(
        "@{\nPGHOST = 'test.internal'\nWINDOW_DAYS = 2\nSYNC_PROFILE = 'yandex'\n}\n"
    )
    monkeypatch.setenv("SYNC_POSTGRES_DSN", "stale")
    monkeypatch.setenv("PGHOST", "original")
    monkeypatch.setenv("SYNC_PROFILE", "old")
    monkeypatch.setattr(client, "ROOT", tmp_path)
    call = Mock()
    monkeypatch.setattr(client.sync_flights, "main", call)
    client.main(["--config", str(config), "--dry-run", "--max-windows", "1"])
    assert client.os.environ["PGHOST"] == "test.internal"
    assert "SYNC_POSTGRES_DSN" not in client.os.environ
    args, kwargs = call.call_args
    assert args[0] == [
        "--log-file",
        str(tmp_path / "data/sync-logs/sync.log"),
        "--window-days",
        "2",
        "--dry-run",
        "--max-windows",
        "1",
    ]
    assert not kwargs


def test_help_does_not_require_configuration(monkeypatch):
    read = Mock(side_effect=AssertionError("should not read"))
    monkeypatch.setattr(client, "read_config", read)
    with pytest.raises(SystemExit) as result:
        client.main(["--help"])
    assert result.value.code == 0


def test_launcher_file_runs_help_from_another_directory(tmp_path):
    import sys

    script = Path(__file__).resolve().parents[2] / "deploy/run_postgres_sync.py"
    result = subprocess.run(
        [sys.executable, str(script), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "--config" in result.stdout and "--dry-run" in result.stdout


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        ("fe_sendauth: no password supplied", "No password supplied"),
        ("password authentication failed", "Password authentication failed"),
        ("server does not support SSL, but SSL was required", "does not support SSL"),
        ("could not translate host name", "Host name resolution failed"),
        ("connection refused", "TCP connection refused"),
        ("connection timeout expired", "unreachable or timed out"),
        ("no pg_hba.conf entry", "Server access rules"),
        ('database "secret" does not exist', "Check PGDATABASE"),
        ('role "secret" does not exist', "Check PGUSER"),
        ("unrecognized issue", "Unclassified PostgreSQL error"),
    ],
)
def test_postgres_hint_never_echoes_driver_secrets(detail, expected):
    error = RuntimeError(detail + " postgresql://user:secret@host/db password=secret")
    hint = client.sync_flights.postgres_error_hint(error)
    assert expected in hint
    assert "secret" not in hint
    assert "postgresql://" not in hint


def test_failed_postgres_connection_reports_stage_without_opening_s3(
    tmp_path, monkeypatch, caplog
):
    import sys
    from types import SimpleNamespace

    class OperationalError(Exception):
        sqlstate = "28P01"

    def fail(*args, **kwargs):
        raise OperationalError("password authentication failed; password=secret")

    monkeypatch.setitem(
        sys.modules, "psycopg", SimpleNamespace(connect=fail, Error=OperationalError)
    )
    export = Mock()
    monkeypatch.setattr(client.sync_flights, "export_batch", export)
    with pytest.raises(SystemExit) as result:
        client.sync_flights.main(
            ["--dry-run", "--lock-file", str(tmp_path / "sync.lock")]
        )
    assert result.value.code == 1
    assert "PostgreSQL connection" in caplog.text
    assert "Password authentication failed" in caplog.text
    assert "SQLSTATE=28P01" in caplog.text
    assert "secret" not in caplog.text
    export.assert_not_called()
