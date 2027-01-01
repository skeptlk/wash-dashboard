use axum::{
    Json, Router,
    extract::State,
    http::{StatusCode, header},
    routing::{get, post},
};
use duckdb::Connection;
use serde::{Deserialize, Serialize};
use std::{env, fs, sync::Arc};
use tokio::sync::Mutex;

#[derive(Default)]
struct App {
    db: Arc<Mutex<Option<Connection>>>,
    catalog: Mutex<Option<Catalog>>,
}
type ApiError = (StatusCode, &'static str);
const REGISTRATIONS: &str = include_str!("../../../webapp/webapp/data/aircraft_registry.json");
const UNAVAILABLE: ApiError = (StatusCode::SERVICE_UNAVAILABLE, "Quack недоступен");
const INVALID: ApiError = (StatusCode::BAD_REQUEST, "Проверьте двигатели и параметры");

fn literal(value: &str) -> String {
    format!("'{}'", value.replace('\'', "''"))
}

fn connect() -> Result<Connection, ApiError> {
    let token = match env::var("QUACK_TOKEN_FILE") {
        Ok(path) => fs::read_to_string(path),
        Err(_) => env::var("QUACK_TOKEN").map_err(std::io::Error::other),
    }
    .map_err(|_| UNAVAILABLE)?;
    let token = token.trim_start_matches('\u{feff}').trim();
    let uri = env::var("FLIGHT_QUACK_URL").unwrap_or_else(|_| "quack:127.0.0.1:9494".into());
    if !uri.starts_with("quack:") || token.len() < 32 {
        return Err(UNAVAILABLE);
    }
    let local = matches!(uri.split(':').nth(1), Some("127.0.0.1" | "localhost"));
    let db = Connection::open_in_memory().map_err(|_| UNAVAILABLE)?;
    if let Ok(dir) = env::var("DUCKDB_EXTENSION_DIRECTORY") {
        db.execute("SET extension_directory = ?", [dir])
            .map_err(|_| UNAVAILABLE)?;
    }
    // ATTACH diagnostics may contain the token.
    db.execute_batch(&format!(
        "LOAD quack; ATTACH {} AS flights (TYPE quack, TOKEN {}{});",
        literal(&uri),
        literal(token),
        if local { ", DISABLE_SSL true" } else { "" }
    ))
    .map_err(|_| UNAVAILABLE)?;
    Ok(db)
}

async fn query(app: &App, sql: String) -> Result<String, ApiError> {
    let mut slot = app.db.clone().lock_owned().await;
    tokio::task::spawn_blocking(move || {
        if slot.is_none() {
            *slot = Some(connect()?);
        }
        let result =
            slot.as_ref()
                .unwrap()
                .query_row("SELECT * FROM flights.query(?)", [sql], |row| {
                    row.get::<_, String>(0)
                });
        result.map_err(|_| {
            *slot = None;
            UNAVAILABLE
        })
    })
    .await
    .map_err(|_| UNAVAILABLE)?
}

#[derive(Deserialize, Serialize)]
struct Catalog {
    engines: Vec<Engine>,
    parameters: Vec<Parameter>,
    ata_codes: Vec<AtaCode>,
}

#[derive(Deserialize, Serialize)]
struct AtaCode {
    code: String,
    description: String,
    group_name: String,
}

#[derive(Deserialize, Serialize)]
struct Engine {
    family: String,
    model: String,
    id: String,
    #[serde(rename(serialize = "registration"))]
    aircraft_id: String,
    pos: u8,
    first_day: String,
    last_day: String,
    removed: bool,
}

#[derive(Deserialize, Serialize)]
struct Parameter {
    family: String,
    id: String,
    description: Option<String>,
}

#[derive(Deserialize)]
struct Selection {
    family: String,
    engines: Vec<String>,
    parameters: Vec<String>,
    start: i32,
    end: i32,
    window: u16,
    events: bool,
    #[serde(default)]
    onwing: bool,
    #[serde(default)]
    prefix_only: bool,
}

fn trends_sql(s: &Selection, catalog: &Catalog) -> Result<String, ApiError> {
    if !(1..=6).contains(&s.engines.len())
        || s.parameters.len() > 8
        || (s.parameters.is_empty() && !s.events && !s.onwing)
        || s.start > s.end
        // Keep UTC midnights within DuckDB TIMESTAMP_NS.
        || s.start < -106751
        || s.end >= 106751
        || !(1..=1000).contains(&s.window)
        || !s.engines.iter().all(|id| {
            catalog
                .engines
                .iter()
                .any(|e| e.family == s.family && e.id == *id)
        })
    {
        return Err(INVALID);
    }
    let ids = s
        .engines
        .iter()
        .map(|id| literal(id))
        .collect::<Vec<_>>()
        .join(",");
    let start = i64::from(s.start) * 86400;
    let end = (i64::from(s.end) + 1) * 86400;
    let previous = s.window - 1;
    let raw = if s.prefix_only {
        ""
    } else {
        "list(epoch(flight_datetime) ORDER BY flight_datetime, _report_rowid) AS times,
         list(reading ORDER BY flight_datetime, _report_rowid) AS readings,"
    };
    let mut series = Vec::new();
    for id in &s.parameters {
        if !catalog
            .parameters
            .iter()
            .any(|p| p.family == s.family && p.id == *id)
        {
            return Err(INVALID);
        }
        let (name, phase) = id.split_once('@').ok_or(INVALID)?;
        let col = format!("\"{}\"", name.replace('"', "\"\""));
        // Only the first window - 1 means need history before the requested interval.
        series.push(format!(
            "
            SELECT engine_id AS engine, {} AS parameter, {raw}
                   list(mean ORDER BY flight_datetime, _report_rowid)[:{previous}] AS prefix
            FROM (
                SELECT engine_id, flight_datetime, _report_rowid, {col} AS reading,
                       avg({col}) OVER (PARTITION BY engine_id ORDER BY flight_datetime, _report_rowid
                           ROWS BETWEEN {previous} PRECEDING AND CURRENT ROW) AS mean
                FROM constructor_reports
                WHERE aircraft_type = {} AND engine_id IN ({ids}) AND flight_phase = {}
                  AND flight_datetime < make_timestamp({end}::BIGINT * 1000000) AND isfinite({col})
                QUALIFY flight_datetime >= make_timestamp({start}::BIGINT * 1000000)
            ) GROUP BY engine_id",
            literal(id),
            literal(&s.family),
            literal(phase)
        ));
    }
    let series = if series.is_empty() {
        "[]".into()
    } else {
        format!(
            "coalesce((SELECT list(s) FROM ({}) s), [])",
            series.join(" UNION ALL ")
        )
    };
    let mut events = Vec::new();
    if s.events {
        events.push(format!(
            "SELECT engine_id AS engine, epoch(maint_datetime) AS time,
                    'maintenance' AS kind, ata_code AS ata, reason
             FROM maintenance WHERE engine_id IN ({ids})
               AND maint_datetime >= to_timestamp({start}) AND maint_datetime < to_timestamp({end})"
        ));
    }
    if s.onwing {
        events.push(format!(
            "SELECT DISTINCT engine_id AS engine, epoch(t) AS time, kind, engine_position AS pos,
                    coalesce(json_extract_string({}, '/' || aircraft_id), aircraft_id) AS registration,
                    CASE WHEN kind = 'removed' THEN reason_for_removal END AS reason
             FROM onwing, LATERAL (VALUES ('removed', removal_datetime), ('installed', install_datetime)) v(kind, t)
             WHERE engine_id IN ({ids}) AND deletion_flag IS DISTINCT FROM 'YES'
               AND t >= make_timestamp({start}::BIGINT * 1000000)
               AND t < make_timestamp({end}::BIGINT * 1000000)",
            literal(REGISTRATIONS)
        ));
    }
    let events = if events.is_empty() {
        "[]".into()
    } else {
        format!(
            "coalesce((SELECT list(e ORDER BY time, kind, engine) FROM ({}) e), [])",
            events.join(" UNION ALL BY NAME ")
        )
    };
    Ok(format!(
        "SELECT to_json({{series: {series}, events: {events}}})::VARCHAR"
    ))
}

async fn load_catalog(app: &App) -> Result<Catalog, ApiError> {
    let json = query(app, include_str!("catalog.sql").into()).await?;
    let mut catalog: Catalog = serde_json::from_str(&json).map_err(|_| UNAVAILABLE)?;
    let registrations: std::collections::HashMap<String, String> =
        serde_json::from_str(REGISTRATIONS).unwrap();
    for engine in &mut catalog.engines {
        if let Some(reg) = registrations.get(&engine.aircraft_id) {
            engine.aircraft_id.clone_from(reg);
        }
    }
    Ok(catalog)
}

fn json(body: String) -> impl axum::response::IntoResponse {
    (
        [
            (header::CONTENT_TYPE, "application/json"),
            (header::CACHE_CONTROL, "no-store"),
        ],
        body,
    )
}

async fn catalog(
    State(app): State<Arc<App>>,
) -> Result<impl axum::response::IntoResponse, ApiError> {
    let latest = load_catalog(&app).await?;
    let body = serde_json::to_string(&latest).unwrap();
    *app.catalog.lock().await = Some(latest);
    Ok(json(body))
}

async fn trends(
    State(app): State<Arc<App>>,
    Json(selection): Json<Selection>,
) -> Result<impl axum::response::IntoResponse, ApiError> {
    let sql = {
        let mut current = app.catalog.lock().await;
        if current.is_none() {
            *current = Some(load_catalog(&app).await?);
        }
        trends_sql(&selection, current.as_ref().unwrap())?
    };
    Ok(json(query(&app, sql).await?))
}

#[tokio::main]
async fn main() {
    let app = Router::new()
        .route("/api/catalog", get(catalog))
        .route("/api/trends", post(trends))
        .with_state(Arc::new(App::default()));
    let socket = tokio::net::TcpListener::bind("127.0.0.1:3031")
        .await
        .unwrap();
    println!("ECM API http://127.0.0.1:3031");
    axum::serve(socket, app).await.unwrap();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn catalog_keeps_parameters_without_a_description() {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch("
            CREATE TABLE reports AS SELECT 'A320' aircraft_type, '42' engine_id,
                '123' aircraft_id, 1 engine_position, TIMESTAMP '2026-03-01' flight_datetime;
            CREATE TABLE aircraft (aircraft_id VARCHAR, aircraft_type VARCHAR);
            CREATE TABLE onwing (engine_id VARCHAR, install_datetime TIMESTAMP,
                removal_datetime TIMESTAMP, deletion_flag VARCHAR);
            CREATE TABLE report_parameters AS FROM (VALUES
                ('A320', 'CRUISE', 'brat'), ('A320', 'TAKEOFF', 'brat'),
                ('A320', 'TAKEOFF', 'other'), ('A320', 'TAKEOFF', 'pip_hidden')
            ) p(aircraft_type, flight_phase, column_name);
            CREATE TABLE parameter_descriptions AS SELECT 'BRAT' AS code, 'BLEED RATIO' AS description;
            CREATE TABLE ata_codes AS FROM (VALUES
                ('S7', '330', 'Water wash', 'Промывки'),
                ('X', '330', 'Other', 'Other')
            ) a(operator, ata_code, description, group_name);
        ").unwrap();
        let json: String = db
            .query_row(include_str!("catalog.sql"), [], |row| row.get(0))
            .unwrap();
        let catalog: Catalog = serde_json::from_str(&json).unwrap();
        assert_eq!(catalog.ata_codes.len(), 1);
        assert_eq!(catalog.ata_codes[0].code, "330");
        assert_eq!(catalog.ata_codes[0].description, "Water wash");
        assert_eq!(catalog.ata_codes[0].group_name, "Промывки");
        let params = &catalog.parameters;
        assert_eq!(params.len(), 3);
        assert_eq!(params[0].description.as_deref(), Some("BLEED RATIO"));
        assert_eq!(params[1].description, params[0].description);
        assert_eq!(params[2].id, "OTHER@TAKEOFF");
        assert_eq!(params[2].description, None);
    }

    #[test]
    fn only_selected_non_null_readings_in_time_order() {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch("
            CREATE TABLE constructor_reports AS FROM (VALUES
                (1, 'A320', '42', 'CRUISE', TIMESTAMP '2026-03-02', 3.0),
                (2, 'A320', '42', 'TAKEOFF',TIMESTAMP '2026-03-02', 9.0),
                (3, 'A320', '42', 'CRUISE', TIMESTAMP '2026-03-01', 1.0),
                (4, 'A320', '42', 'CRUISE', TIMESTAMP '2026-03-03', NULL)
            ) r(_report_rowid, aircraft_type, engine_id, flight_phase, flight_datetime, egthdm);
            CREATE TABLE maintenance(engine_id VARCHAR, maint_datetime TIMESTAMPTZ, ata_code VARCHAR, reason VARCHAR);
            CREATE TABLE onwing AS FROM (VALUES
                ('42','03494',1,TIMESTAMP '2026-02-01',TIMESTAMP '2026-03-02 01:00','NO','Shop visit'),
                ('42','03446',2,TIMESTAMP '2026-03-02 05:00',NULL,'NO',NULL),
                ('42','03446',2,TIMESTAMP '2026-03-02 05:00',NULL,'NO',NULL),
                ('42','03446',2,TIMESTAMP '2026-03-02 04:00',NULL,'YES',NULL),
                ('43','03446',2,TIMESTAMP '2026-03-02 03:00',NULL,'NO',NULL)
            ) o(engine_id, aircraft_id, engine_position, install_datetime, removal_datetime,
                deletion_flag, reason_for_removal);
            INSERT INTO maintenance VALUES
                ('42','2026-03-01 23:59:59+00','1',NULL),
                ('42','2026-03-02 00:00:00+00','2',NULL),
                ('42','2026-03-03 00:00:00+00','3',NULL);
        ").unwrap();
        let catalog: Catalog = serde_json::from_str(
            r#"{
            "engines":[{"id":"42","family":"A320","model":"A320-200","aircraft_id":"123",
                "pos":1,"first_day":"2026-03-01","last_day":"2026-03-03","removed":false}],
            "parameters":[{"id":"EGTHDM@CRUISE","family":"A320"}],
            "ata_codes":[]
        }"#,
        )
        .unwrap();
        let mut s = Selection {
            family: "A320".into(),
            engines: vec!["42".into()],
            parameters: vec!["EGTHDM@CRUISE".into()],
            start: 20513, // 2026-03-01 UTC
            end: 20515,
            window: 2,
            events: false,
            onwing: false,
            prefix_only: false,
        };
        let run = |selection: &Selection| {
            let sql = trends_sql(selection, &catalog).unwrap();
            let body: String = db.query_row(&sql, [], |row| row.get(0)).unwrap();
            serde_json::from_str::<serde_json::Value>(&body).unwrap()
        };
        let result = run(&s);
        assert_eq!(
            result["series"][0]["readings"],
            serde_json::json!([1.0, 3.0])
        );
        assert_eq!(result["events"], serde_json::json!([]));
        s.start = 20514;
        s.end = s.start;
        s.events = true;
        let result = run(&s);
        assert_eq!(result["series"][0]["readings"], serde_json::json!([3.0]));
        assert_eq!(result["series"][0]["prefix"], serde_json::json!([2.0]));
        assert_eq!(result["events"].as_array().unwrap().len(), 1);
        assert_eq!(result["events"][0]["ata"], "2");

        s.prefix_only = true;
        let prefix = run(&s);
        assert!(prefix["series"][0].get("times").is_none());
        assert!(prefix["series"][0].get("readings").is_none());
        assert_eq!(prefix["series"][0]["prefix"], serde_json::json!([2.0]));
        s.parameters.clear();
        assert_eq!(run(&s)["series"], serde_json::json!([]));
        s.onwing = true;
        let combined = run(&s);
        assert_eq!(combined["events"].as_array().unwrap().len(), 3);
        assert_eq!(combined["events"][0]["kind"], "maintenance");
        s.events = false;
        let moves = run(&s);
        let moves = moves["events"].as_array().unwrap();
        assert_eq!(moves.len(), 2);
        assert_eq!(moves[0]["kind"], "removed");
        assert_eq!(moves[0]["registration"], "RA-73420");
        assert_eq!(moves[0]["reason"], "Shop visit");
        assert_eq!(moves[1]["kind"], "installed");
        assert_eq!(moves[1]["registration"], "RA-73418");
        assert_eq!(moves[1]["pos"], 2);
        s.parameters.push("OTHER@CRUISE".into());
        assert_eq!(trends_sql(&s, &catalog), Err(INVALID));
        s.parameters.clear();
        s.end -= 1;
        assert_eq!(trends_sql(&s, &catalog), Err(INVALID));
    }
}
