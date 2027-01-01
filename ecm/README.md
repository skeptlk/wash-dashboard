# ECM App: Engine condition monitoring

UI in Svelte JS + SvelteKit, Vite for build, no auth for now (will use nginx basic auth)

[shadcn-svelte](https://www.shadcn-svelte.com) components live in
`ui/src/lib/shared/ui`. Use the Nova preset from the documentation and standard component props.
The global font is Geist, including chart axes. Add components from `ui/`
with `pnpm exec shadcn-svelte add <component>`.

Feature-sliced design for ui project structure

μPlot for charts (https://github.com/leeoniya/uplot)

Goal: minimal bundle and extremely fast page load and rendering 

Server in Rust + Tokio


Quack database

Design reference is in FigCraft '/Users/bogdan-korzh/Documents/ArtCraft/Agents/FigCraft/ECM Design.figcraft'

## Local development

Use the repository's Node and pnpm versions from `ui/package.json`, stable Rust
and DuckDB 2.0.1 with the Quack extension. The Rust client downloads the matching
DuckDB library on first build. The extension must be installed for the same user.
From the repository root, install it once with the existing Python environment.

```sh
PYTHONPATH=webapp .venv/bin/python -m webapp.data.quack install
```

The API connects directly to the remote `/quack` endpoint using a token.
No SSH tunnel is required. In the repository root `.env`, set
`FLIGHT_QUACK_URL=quack:your-host:443` with the actual host and port.
The Quack client adds `/quack` automatically. Keep `QUACK_TOKEN` or
`QUACK_TOKEN_FILE` in the API environment only.

Start the API from the repository root in the first terminal.

```sh
set -a
. ./.env
set +a
cargo run --manifest-path ecm/server/Cargo.toml
```

Start the UI in a separate terminal without Quack credentials.

```sh
cd ecm/ui
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1
```

Open [ECM](http://127.0.0.1:5173/). Vite proxies `/api` to the Rust server on
`127.0.0.1:3031`. Both paths must be behind authentication before exposing them
outside localhost. No deployment adapter or nginx configuration is included yet.

## Trends

Parameter descriptions come from the Quack table `parameter_descriptions`.
To populate a new database or refresh the dictionary, use the API environment
from the repository root and run

```sh
PYTHONPATH=webapp .venv/bin/python -m webapp.data.import_parameter_descriptions /path/to/parameter_list.csv
```

The importer matches `parameter_name` to the codes in `report_parameters` and
stores `param_description` once per code. The same description applies across
families and phases. Codes without a match remain available. Reload the page
after updating the dictionary.

Import the S7 `AtaCodeColorOperator` export before starting the API on a new
database. Run the same command to refresh the dictionary.

```sh
PYTHONPATH=webapp .venv/bin/python -m webapp.data.import_ata_codes /path/to/AtaCodeColorOperator.csv
```

The importer upserts descriptions and colors in `ata_codes`, keyed by operator
and code. The [group mapping](../webapp/webapp/data/import_ata_codes.py) is
specific to S7 and maintained separately from the CSV. Assign new codes to a
group there before importing. The maintenance snapshot is unchanged.

- `GET /api/catalog` refreshes the available engines, parameters and S7 ATA
  descriptions and groups. Aircraft
  model and registration refer to the latest report for each engine. Registrations
  come from the shared [registry](../webapp/webapp/data/aircraft_registry.json).
- `POST /api/trends` accepts `family`, up to 6 `engines`, up to 8 `parameters`
  (`NAME@PHASE`), inclusive `start` and `end` (UTC days since 1970-01-01),
  smoothing `window` (1 to 1000), `events` (include maintenance) and `onwing`
  (include removals and installations). With either flag set, an empty
  parameter list requests only the corresponding events.
- Enable maintenance markers in trend settings to choose among seven color-coded
  groups. Engine Wash, Fan, APU, Group Requests, VBV and VSV, and EGT and ITT
  have individual filters. Other includes the remaining categories and unknown
  or missing codes. All groups start selected. The client filters cached events
  before grouping nearby markers. Hover a marker for its description, group
  and recorded reason.
- The UI always shows engine removal and installation markers.
  These dates come from non-deleted onwing records. The markers use the
  registration and engine position at the event, independent of flight dates.
- The UI starts at three months. The page caches loaded intervals by family,
  engine and parameter, including empty results. Each event type has its own coverage.
  Changing filters requests only missing intervals. Reload the page to refresh.
  The overview spans the engine history and draws the loaded interval around
  the current selection. Select a chart interval to zoom, drag the overview
  or choose All to reset.
- The line is a trailing mean of the last N non-null observations including the
  current flight. The server returns the first N-1 means in `prefix` so the
  left edge includes earlier history without sending earlier reports. The client
  computes the remaining means. When N changes, `prefix_only: true` refreshes
  just those means. uPlot uses independent Float64Array views of each series.
- To include removed engines in the picker, enable the option in trend settings.
  An engine is considered removed when its most recent recorded removal is at or
  after its latest installation and no report day follows that removal.

## Checks

```sh
cd ecm/server
cargo test
cargo clippy --all-targets -- -D warnings
cd ../ui
pnpm check && pnpm lint && pnpm test && pnpm build
```
