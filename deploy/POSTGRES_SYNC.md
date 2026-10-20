# PostgreSQL → Quack: Windows 10 ingestion

`webapp.data.sync_flights` runs once and exits. Schedule it every ten minutes on
one designated Windows machine. It reads PostgreSQL using a read-only session,
and writes to the existing Quack service; it never opens the server's database
file. Python 3.12+ x64 is required. No Reflex, DVC or pandas installation is needed.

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
- An interrupted run resumes its captured target from the last committed boundary.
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
active snapshot. No new scheduling task is required.

## Python-only launcher (no PowerShell script execution)

Run `deploy/run_postgres_sync.py` directly with Python. It sets the package path,
loads configuration, opens the optional SSH tunnel, and calls the same ingestion
module. It does not invoke PowerShell or require changing its execution policy.
The already-configured `deploy/postgres-sync.local.psd1` is reused as a data file:
the Python reader accepts the example's flat, single-quoted strings and integer
values, including comments, UTF-8/BOM and UTF-16. It does not evaluate expressions
or variable interpolation. No additional Python dependencies are needed.

From the existing checkout on Windows:

```powershell
.\.venv-sync\Scripts\python.exe deploy\run_postgres_sync.py --dry-run --max-windows 1
```

An alternate config is selected with `--config C:\path\postgres-sync.local.psd1`.
All ingestion options (`--since`, `--aircraft`, `--window-days`, etc.) are forwarded;
explicit command-line options override config defaults. The existing OS lock is
acquired before SSH starts. The former `.ps1` launcher remains available for
existing installations but is not needed for these instructions.

## Install and verify

Place this repository at, for example, `C:\engine-wash`. In PowerShell:

```powershell
Set-Location C:\engine-wash
py -3.12 -m venv .venv-sync
.\.venv-sync\Scripts\python.exe -m pip install -r deploy\requirements-sync.txt
Copy-Item deploy\postgres-sync.example.psd1 deploy\postgres-sync.local.psd1
```

Edit the local configuration with the actual PostgreSQL host/database/account,
Quack token path and SSH destination/key. Store passwords in `PGPASSFILE` using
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

The optional wrapper tunnel uses Windows OpenSSH, key authentication and an existing
trusted `known_hosts` entry. Run SSH interactively once as the scheduled-task account
to validate the host and key; do not disable host-key verification. If the key is
passphrase-protected, provide an SSH agent available to that account. The wrapper
opens `127.0.0.1:19494 → server 127.0.0.1:9494`, then stops only its own SSH process.
Set `SSH_HOST = ''` to use an already-managed tunnel/endpoint.

Install Quack once **as the scheduled-task account**, using the same extension path
as the configuration (DuckDB 1.5.6 must match the server):

```powershell
$env:PYTHONPATH = 'C:\engine-wash\webapp'
$env:DUCKDB_EXTENSION_DIRECTORY = 'C:\engine-wash-secrets\duckdb-extensions'
.\.venv-sync\Scripts\python.exe -m webapp.data.quack install

# Read-only preview: validates source SQL, engine joins and representative windows.
.\.venv-sync\Scripts\python.exe deploy\run_postgres_sync.py --dry-run --max-windows 3

# First bounded import; subsequent invocations resume from its committed cursor.
.\.venv-sync\Scripts\python.exe deploy\run_postgres_sync.py --max-windows 10
# Full catch-up / normal recurring run:
.\.venv-sync\Scripts\python.exe deploy\run_postgres_sync.py
```

The commands above launch Python directly; no PowerShell script execution is
required. Logs rotate under `data\sync-logs\sync.log`; SSH errors are separate.
Exit 0 means success, unchanged state, or a requested window budget reached. Exit 1
means failure; previously committed windows remain safe. Driver error SQL and
credentials are not logged. Connection logs identify the PostgreSQL/Quack stage.
Quack logs include the local DuckDB version and extension directory, and distinguish
token reading, client initialization, extension loading, catalog attachment and
catalog selection. Failures preserve the original driver detail with the supplied
token, its SQL-escaped/URL-encoded forms and endpoint URI masked. Windows token
files may be UTF-8 (with/without BOM) or UTF-16. A failure during Quack connection
happens before the connector reads `onwing` or source reports.
Recognized PostgreSQL errors explain missing/rejected passwords, DNS, TCP, SSL,
server access rules, or missing database/user, and include SQLSTATE when available.
Unclassified errors require checking PostgreSQL server logs for application
`engine-wash-sync` at the failure time. Validation errors include an actionable
explanation; for connection errors also check SSH/Quack logs and configured paths.

For direct Python use, set standard libpq `PGHOST`, `PGDATABASE`, `PGUSER`,
`PGPASSFILE`, etc., or `SYNC_POSTGRES_DSN`. Quack uses the existing
`FLIGHT_QUACK_URL`, `QUACK_TOKEN_FILE` and `DUCKDB_EXTENSION_DIRECTORY` variables.
`python -m webapp.data.sync_flights --help` lists filtering and replay options.

## Diagnose PostgreSQL independently

If the connection fails before Quack is opened, test PostgreSQL alone:

```powershell
.\.venv-sync\Scripts\python.exe deploy\run_postgres_sync.py --check-postgres
# Isolate password-file/environment issues by typing the password without echo:
.\.venv-sync\Scripts\python.exe deploy\run_postgres_sync.py --check-postgres --ask-password
```

These modes skip SSH/Quack and ingestion, and run only `SELECT 1`. The prompted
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
   secrets, SSH key/agent and network. Test this exact execution mode manually.
6. Settings: **Do not start a new instance**; allow catch-up to run for longer than
   ten minutes. Disable a short execution-time limit; the Python script already
   limits each PostgreSQL query. Enable “Run task as soon as possible after a
   scheduled start is missed”. Keep the machine awake and network connected.

A long first run remains active while repeated triggers are ignored. If stopped,
the next invocation resumes from its last committed window. Check Last Run Result
and the log after the first scheduled run.

References: [Quack protocol](https://duckdb.org/docs/current/quack/overview),
[psycopg transactions](https://www.psycopg.org/psycopg3/docs/basic/transactions.html),
[Windows task settings](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/new-scheduledtasksettingsset).
