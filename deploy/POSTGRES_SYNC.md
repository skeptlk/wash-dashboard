# PostgreSQL → S3 → Quack

One Windows exporter reads PostgreSQL and publishes Parquet with ZSTD compression.
One Linux importer reads the same private S3 prefix and applies the data through
the local Quack service. Both commands run once and exit. Use Python 3.12+ x64.

## Exchange and recovery

Use a dedicated private prefix in Yandex Object Storage. Both accounts need
GetObject and permission to distinguish missing keys (ListBucket). The exporter
writes `batches/` and `ready/`. Only the importer writes `state.json`. Use a
trusted writer for this prefix, since a complete maintenance snapshot can remove
rows. Use the same parameter catalog on both machines.

1. Run the server command first. It creates `state.json` with a unique ticket,
   existing checkpoints and per-stream bootstrap times from Quack.
2. The exporter uploads `batches/<uuid>/maintenance.parquet`, then per-window
   `<index>/reports.parquet` and `<index>/onwing.parquet`. It publishes
   `ready/<ticket>.json` last with row counts, checksums and window metadata.
   An interrupted upload without a manifest is ignored. Bound the first batch
   with `--max-windows` to limit repeated work after interruptions.
3. The next importer invocation verifies each file before applying it. It commits
   maintenance and each window separately. On success it replaces `state.json`
   with the acknowledged batch ID, updated positions and a fresh ticket.
4. While a manifest is pending, regular export runs exit successfully without
   publishing another batch. A failed import retries the same batch, including
   previously committed windows. The merges and snapshot replacements are
   idempotent. Fix a missing or damaged file before retrying. Keep the state
   and pending batch available until acknowledgement. Uploaded objects remain
   in S3, including older manifests and unreferenced partial uploads.

## Linux importer

Run from the repository root as the account with access to the local Quack
token and S3 profile. Install the same pinned dependencies on both machines.
The existing Quack extension and service must be available on the server.

```bash
.venv/bin/python -m pip install -r deploy/requirements-sync.txt
set -a
. /etc/ecm/quack.env
set +a
export SYNC_BUCKET=ecm-data SYNC_PREFIX=sync/postgres/v1
export SYNC_PROFILE=yandex
.venv/bin/python deploy/import_postgres_sync.py
```

Omit SYNC_PROFILE for the default boto3 credentials chain. Repeat the importer
with this environment after a Windows export, then schedule it every five minutes.
One importer per prefix must use the same local lock file. Configure the service
account for `quack:127.0.0.1:9494` using the existing server environment.

## Source contract and pivot

The supplied `external_schema/schema.sql` describes the three measurement tables,
`ecmapp.no_data_report`, `s7_mdb.onwing_engine`, and the aircraft registry
`s7_mdb.aircraft(aircraft_id, aircraft_family, aircraft_type)`, and
`ecmapp.maintenance`. The read-only account needs SELECT on all seven tables.

Connections may use PostgreSQL directly or a pooler in session/transaction mode.
The client sends no custom startup `options`: some poolers reject
`default_transaction_read_only` or `statement_timeout` there. Each read transaction
instead applies `SET TRANSACTION ... READ ONLY`, `SET LOCAL statement_timeout` and
`SET LOCAL TIME ZONE 'UTC'`. Settings stay with that transaction even if a pooler
assigns a different backend next time. Automatic prepared statements are disabled
for compatibility with poolers without prepared-statement tracking. Statement-mode
pooling does not support the multi-statement snapshots this connector requires.

The operator confirmed that flight timestamps are UTC and `no_data_report` is
updated **after all three measurement tables have finished loading**. The connector
converts its `timestamptz` watermark using `AT TIME ZONE 'UTC'`, independent of
Windows/PostgreSQL session timezone. It processes TAKEOFF and CRUISE independently.
The parameter catalog is selected from `aircraft_family` first, falling back to
`aircraft_type` if the family is not recognized. Prefixes are `B737% → B737`,
`A319% / A320% / A321% → A320`, and `E170% / ERJ% → E170` (case-insensitive,
ignoring surrounding whitespace). The destination `aircraft_type` stores this
catalog family, so A319/A321 reports use the A320 parameters and dashboard group.
An exact `aircraft_id` match in the registry is required. Missing registry rows or
unsupported/empty family and type are warned once per aircraft and skipped without
advancing their checkpoints; the log includes a selected/skipped summary. These
aircraft will be retried on the next run after the registry or mapping is corrected.
Duplicate registry rows resolving to the same family do not duplicate streams;
conflicting mappings stop the run with the aircraft ID and conflicting families.
E170 CRUISE can be loaded even though the old snapshot only contained TAKEOFF.

`sync_parameters.json` records the parameter lists from the existing
`ecm/scripts/pivot_tables_{b737,a320,erj}.sql` exports. PostgreSQL performs the pivot:
`MAX(COALESCE(float_value, integer_value::double precision))` for each parameter,
with the union of engine-input and engine-output report keys. Aircraft measurements
join on exact aircraft, phase and timestamp and are repeated for each engine.
As with the original exports, aircraft-only timestamps do not invent engine reports;
`char_value` and parameters outside the checked-in catalog are not imported.
Add new numeric parameters to that catalog deliberately. The connector adds missing
DOUBLE columns, updates `report_parameters`, and refreshes `constructor_reports`
through the server. No service restart is needed for those schema changes; reload
the dashboard page to refresh an already-loaded parameter selector.

Engine IDs join on aircraft, position and `[install_datetime, removal_datetime)`.
Among intervals covering that report, the latest `install_datetime` wins. Future
installations are never assigned to historical reports. An absent match stays
NULL. Distinct engine IDs tied at the latest installation timestamp stop the batch;
the error includes aircraft, position, flight time, installation time and candidate
engine IDs. `deletion_flag` is retained as in
the previous export; it is not used as an undocumented filter. Each committed window
also refreshes that aircraft's `onwing` history from the same source snapshot.
Existing `n1_modifier` values and columns outside this import are preserved on
updates. New rows have NULL `n1_modifier`: its engine-configuration source was not
provided in `external_schema`.

## Progress, restarts and first catch-up

- `postgres_sync_state` in DuckDB holds a cursor and target per aircraft/type/phase.
  Each window atomically merges reports, history, parameter catalog and checkpoint.
- Report identity is `(aircraft_type, aircraft_id, engine_position, flight_phase,
  flight_datetime)`. `engine_id` is a value, not part of the identity. Repeating a
  window updates existing rows and does not append copies. Pre-existing duplicate
  snapshot keys are preserved, not silently removed.
- After acknowledgement, the next export resumes at the committed boundary.
  Boundary timestamps are intentionally included again. Even a lost commit response
  is safe: the next run reads the server checkpoint.
- On the first run, the start is the earlier of the two engine-position maxima for
  that aircraft/phase in DuckDB, minus 24 hours. If either engine position has no
  data, it starts at the earliest source engine report. No fleet-wide maximum is
  used. This fills the months of backlog without fetching all aircraft at once.
- Default windows cover seven days for one aircraft/phase. PostgreSQL uses its
  existing `(aircraft_id, flight_datetime)` indexes for range filtering; inspect
  production EXPLAIN if a window is slow. A query timeout is five minutes. At most
  20,001 pivoted rows are returned to the client; more than 20,000 causes a clean
  failure before writing. Reduce `--window-days` to 1 if needed. Quack sends at most
  250 rows per SQL statement within the window transaction.
- Unchanged completed watermarks perform no data import. Changed watermarks replay
  24 hours before the previous cursor, then catch up to the new watermark.
  A backwards watermark is an error.
- `--max-windows N` stops cleanly after N windows, useful for the first monitored
  catch-up. Subsequent scheduled invocations resume without that option.
- Older gaps, source deletions, and corrections that do not advance the watermark
  are not a change-data-capture feed. `--since 2026-01-01T00:00:00` explicitly replays
  source rows from a selected date, including history/engine mappings. It updates
  and inserts; it does not delete destination reports absent from the source.
  Remove `--since` from routine scheduling, or every run will repeat the replay.

A per-machine OS lock prevents overlapping Python runs and releases on process
exit/crash. Configure Task Scheduler to ignore new instances while one is running.
Use only one designated ingestion machine; this is not a distributed writer lock.
Other Parquet-backed dashboard pages continue to use their existing data sources.

## Maintenance synchronization

Each normal invocation also reconciles the complete active maintenance snapshot,
before flight windows, even when flight watermarks are unchanged or `--max-windows`
limits catch-up. Only `engine_id`, `maint_datetime`, `ata_code`, `id`, and `reason`
are stored. Rows with `deleted=true` are excluded; NULL deletion flags are treated
as active. IDs absent from the active snapshot are removed from DuckDB. The source
`id` is the primary key, so distinct actions at the same time remain distinct.

Maintenance is independent of `--aircraft`, `--since` and flight-window options.
The source currently contains about 5,000 records; a full snapshot avoids losing
corrections and deletions when nullable `mutation_time` is not maintained.
Changed rows are merged in batches of 250 and deletions are committed in the same
server transaction. Unchanged rows are not updated. `--dry-run` reads and validates
maintenance without creating tables or writing data.

`maint_datetime` is `TIMESTAMPTZ`, preserving the source instant. Explicit UTC
conversion keeps comparisons with UTC-naive reports independent of machine or
session timezone. For example, `03:00+0300` is `00:00 UTC`.

To seed the table from a CSV with the same connection environment:

```bash
PYTHONPATH=webapp python -m webapp.data.import_maintenance /path/to/maintenance.csv
```

The CSV importer validates the full file before writing and skips deleted rows.
It upserts supplied active IDs and verifies their stored values; it does not remove
newer IDs absent from the dated CSV. Subsequent PostgreSQL runs reconcile the full
active snapshot. Schedule both stages as described above.

## Windows exporter

Stop the old scheduled task while switching versions. Run from the checkout root.

```powershell
.\.venv-sync\Scripts\python.exe -m pip install -r deploy\requirements-sync.txt
```

For a new installation create the environment with `py -3.12 -m venv .venv-sync`
and copy `deploy/postgres-sync.example.psd1` to `deploy/postgres-sync.local.psd1`.
For an existing file retain PG* and WINDOW_DAYS. Remove SSH_HOST, SSH_LOCAL_PORT,
SSH_IDENTITY_FILE, FLIGHT_QUACK_URL, QUACK_TOKEN_FILE and DUCKDB_EXTENSION_DIRECTORY.
Add these fields inside the existing hashtable.

```powershell
    SYNC_BUCKET = 'ecm-data'
    SYNC_PREFIX = 'sync/postgres/v1'
    SYNC_PROFILE = 'yandex'
```

The Python launcher accepts single-quoted strings and integer literals, including
UTF-8/BOM and UTF-16. Use `--config` to select another file. The PowerShell
wrapper forwards its arguments to the same launcher. The task account needs
its own configured AWS profile. Keep credentials outside the checkout.

Store passwords in `PGPASSFILE` using
`host:port:database:user:password` format. Restrict the secrets directory to the
scheduled-task account. Adapt PostgreSQL TLS settings to the production certificate
policy (`verify-full` and `PGSSLROOTCERT` when available).

With the launcher's explicit PG* settings, Python reads `PGPASSFILE` directly and
passes the first matching password to the driver. UTF-8 (with or without BOM) and
UTF-16 are supported; the file is not rewritten. The first four fields must match
`PGHOST:PGPORT:PGDATABASE:PGUSER` (or use `*` wildcards). A pooler connection on 6432
must match that port in pgpass too. An unreadable file, missing match or empty
password produces an explicit error before connecting. No password is logged.
The configured file takes precedence over an inherited `PGPASSWORD`; only
`--ask-password` overrides it. Direct DSN-based clients or clients without an
explicit `PGPASSFILE` keep the driver's native credential lookup.

After server initialization, test a read and publish one window.

```powershell
.\.venv-sync\Scripts\python.exe deploy\run_postgres_sync.py --dry-run --max-windows 1
.\.venv-sync\Scripts\python.exe deploy\run_postgres_sync.py --max-windows 1
```

Run the importer again and check for `Acknowledged` and the matching batch ID.
For regular exports omit `--max-windows`. Logs rotate under `data\sync-logs`.
The read-only preview uses the last server state without publishing files.

## Diagnose PostgreSQL independently

Test the PostgreSQL credentials independently.

```powershell
.\.venv-sync\Scripts\python.exe deploy\run_postgres_sync.py --check-postgres
# Isolate password-file/environment issues by typing the password without echo:
.\.venv-sync\Scripts\python.exe deploy\run_postgres_sync.py --check-postgres --ask-password
```

These modes skip S3 and ingestion, and run only `SELECT 1`. The prompted
password is not saved. Diagnostics report whether PGPASSFILE can be read, whether
it has UTF-16/UTF-8 BOM, and whether its first four fields match the explicit PG*
settings. This is a file-format check, not verification of the password by the
server. The explicit Python file reader overrides `PGPASSWORD`; interactive
input overrides both. Colons and backslashes inside pgpass fields must be escaped
as `\:` and `\\`.

Connection failures also display the original driver message (including localized
messages), with known passwords and connection URIs masked. Query errors do not
print raw SQL details. Share the `PostgreSQL detail:` line to diagnose an unknown
error; no need to send the password or the password-file contents.

## Windows Task Scheduler (every 10 minutes)

Create a task under the same account used above:

1. Trigger: daily, repeat every **10 minutes**, duration **indefinitely**.
2. Action program: `C:\engine-wash\.venv-sync\Scripts\python.exe`.
3. Arguments: `"C:\engine-wash\deploy\run_postgres_sync.py"`.
4. Start in: `C:\engine-wash`.
5. Run whether the user is logged on or not, using the account with access to the
   password file, S3 profile and network. Test this exact execution mode manually.
6. Settings: **Do not start a new instance**; allow catch-up to run for longer than
   ten minutes. Disable a short execution-time limit; the Python script already
   limits each PostgreSQL query. Enable “Run task as soon as possible after a
   scheduled start is missed”. Keep the machine awake and network connected.

A long first run remains active while repeated triggers are ignored. If stopped,
the next invocation resumes from its last acknowledged window. Check Last Run Result
and the log after the first scheduled run.

References: [Quack protocol](https://duckdb.org/docs/current/quack/overview),
[psycopg transactions](https://www.psycopg.org/psycopg3/docs/basic/transactions.html),
[Windows task settings](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/new-scheduledtasksettingsset).
