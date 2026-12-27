"""Windows PostgreSQL to S3 exporter configuration."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re

from . import sync_flights

ROOT = Path(__file__).resolve().parents[3]
ENV_KEYS = {
    "PGHOST",
    "PGPORT",
    "PGDATABASE",
    "PGUSER",
    "PGPASSFILE",
    "PGSSLMODE",
    "PGSSLROOTCERT",
    "SYNC_BUCKET",
    "SYNC_PREFIX",
    "SYNC_PROFILE",
}
CONFIG_KEYS = ENV_KEYS | {"WINDOW_DAYS"}


class ConfigurationError(sync_flights.SourceDataError):
    """Safe diagnostic without configuration values or credentials."""


def read_config(path):
    """Read the existing PSD1 as literal data; never run PowerShell or evaluate it.

    Only the example's flat KEY = 'string' / integer format is supported.
    Reject expressions, interpolation, duplicate/unknown keys and malformed lines.
    """
    raw = path.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    lines = raw.decode(encoding).splitlines()
    data, opened, closed = {}, False, False
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if not opened and line == "@{":
            opened = True
            continue
        if opened and not closed and line == "}":
            closed = True
            continue
        match = re.fullmatch(
            r"([A-Z_]+)\s*=\s*('(?:[^']|'')*'|[0-9]+)\s*(?:#.*)?", line
        )
        if not opened or closed or not match:
            raise ConfigurationError(
                f"Unsupported configuration syntax at line {number}; use the example's literal values"
            )
        key, value = match.groups()
        if key not in CONFIG_KEYS or key in data:
            raise ConfigurationError(
                f"Unknown or duplicate configuration key at line {number}"
            )
        data[key] = (
            value[1:-1].replace("''", "'") if value.startswith("'") else int(value)
        )
    if not opened or not closed:
        raise ConfigurationError("Configuration must be enclosed in @{ and }")
    for key in ENV_KEYS:
        if key in data and not isinstance(data[key], str):
            raise ConfigurationError(f"{key} must be a single-quoted string")
    days = data.get("WINDOW_DAYS", 7)
    if not isinstance(days, int) or days < 1:
        raise ConfigurationError("WINDOW_DAYS must be a positive integer")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument(
        "--config", type=Path, default=ROOT / "deploy" / "postgres-sync.local.psd1"
    )
    args, forwarded = parser.parse_known_args(argv)
    if "--help" in forwarded or "-h" in forwarded:
        print(
            "Python launcher: --config PATH (default: deploy/postgres-sync.local.psd1)"
        )
        sync_flights.main(["--help"])
        return
    try:
        config = read_config(args.config)
        for key in ENV_KEYS:
            if key in config:
                os.environ[key] = str(config[key])
        # Match the original launcher's explicit settings rather than a stale DSN.
        os.environ.pop("SYNC_POSTGRES_DSN", None)
        log_directory = ROOT / "data" / "sync-logs"
        defaults = ["--log-file", str(log_directory / "sync.log")]
        if "WINDOW_DAYS" in config:
            defaults += ["--window-days", str(config["WINDOW_DAYS"])]
        sync_flights.main(defaults + forwarded)
    except (ConfigurationError, OSError, UnicodeError) as exc:
        message = (
            str(exc)
            if isinstance(exc, ConfigurationError)
            else f"Cannot read configuration ({type(exc).__name__}); check --config and file permissions"
        )
        parser.exit(1, message + "\n")


if __name__ == "__main__":
    main()
