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
}

fn trends_sql(s: &Selection, catalog: &Catalog) -> Result<String, ApiError> {
    if !(1..=6).contains(&s.engines.len())
        || !(1..=8).contains(&s.parameters.len())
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
        series.push(format!(
            "
            SELECT engine_id AS engine, {} AS parameter,
                   list(epoch(flight_datetime) ORDER BY flight_datetime, _report_rowid) AS times,
                   list({col} ORDER BY flight_datetime, _report_rowid) AS readings
            FROM constructor_reports
            WHERE aircraft_type = {} AND engine_id IN ({ids}) AND flight_phase = {}
              AND flight_datetime IS NOT NULL AND isfinite({col})
            GROUP BY engine_id",
            literal(id),
            literal(&s.family),
            literal(phase)
        ));
    }
    Ok(format!(
        "WITH series AS ({}), events AS (
        SELECT engine_id AS engine, epoch(maint_datetime) AS time, ata_code AS ata, reason
        FROM maintenance WHERE engine_id IN ({ids}) AND maint_datetime IS NOT NULL
    ) SELECT to_json({{
        series: coalesce((SELECT list(s) FROM series s), []),
        events: coalesce((SELECT list(e ORDER BY time) FROM events e), [])
    }})::VARCHAR",
        series.join(" UNION ALL ")
    ))
}

async fn load_catalog(app: &App) -> Result<Catalog, ApiError> {
    let json = query(app, include_str!("catalog.sql").into()).await?;
    let mut catalog: Catalog = serde_json::from_str(&json).map_err(|_| UNAVAILABLE)?;
    let registrations: std::collections::HashMap<String, String> = serde_json::from_str(
        include_str!("../../../webapp/webapp/data/aircraft_registry.json"),
    )
    .unwrap();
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
        ").unwrap();
        let json: String = db
            .query_row(include_str!("catalog.sql"), [], |row| row.get(0))
            .unwrap();
        let catalog: Catalog = serde_json::from_str(&json).unwrap();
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
            CREATE TABLE maintenance(engine_id VARCHAR, maint_datetime TIMESTAMP, ata_code VARCHAR, reason VARCHAR);
        ").unwrap();
        let catalog: Catalog = serde_json::from_str(
            r#"{
            "engines":[{"id":"42","family":"A320","model":"A320-200","aircraft_id":"123",
                "pos":1,"first_day":"2026-03-01","last_day":"2026-03-03","removed":false}],
            "parameters":[{"id":"EGTHDM@CRUISE","family":"A320"}]
        }"#,
        )
        .unwrap();
        let mut s = Selection {
            family: "A320".into(),
            engines: vec!["42".into()],
            parameters: vec!["EGTHDM@CRUISE".into()],
        };
        let sql = trends_sql(&s, &catalog).unwrap();
        let body: String = db.query_row(&sql, [], |row| row.get(0)).unwrap();
        let result: serde_json::Value = serde_json::from_str(&body).unwrap();
        assert_eq!(
            result["series"][0]["readings"],
            serde_json::json!([1.0, 3.0])
        );
        assert_eq!(result["events"], serde_json::json!([]));
        s.parameters[0] = "OTHER@CRUISE".into();
        assert_eq!(trends_sql(&s, &catalog), Err(INVALID));
    }
}
