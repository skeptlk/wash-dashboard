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

- `GET /api/catalog` refreshes the available engines and parameters. Aircraft
  model and registration refer to the latest report for each engine. Registrations
  come from the shared [registry](../webapp/webapp/data/aircraft_registry.json).
- `POST /api/trends` accepts a family, up to 6 engine IDs and up to 8
  `NAME@PHASE` parameters. It returns their full report history and maintenance
  events. The UI shows the last three months by default. Dates are inclusive in UTC.
- The line is a trailing mean of the last N non-null observations including the
  current flight. Changing the date range preserves earlier history for smoothing.
  Select a chart interval to zoom, drag the overview or choose All to reset.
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
