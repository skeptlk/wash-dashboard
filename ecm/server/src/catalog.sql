WITH latest AS (
    SELECT aircraft_type AS family, engine_id AS id,
           arg_max(aircraft_id, flight_datetime) AS aircraft_id,
           arg_max(engine_position, flight_datetime) AS pos,
           min(flight_datetime)::DATE AS first_day,
           max(flight_datetime)::DATE AS last_day
    FROM reports
    WHERE engine_id IS NOT NULL AND flight_datetime IS NOT NULL
    GROUP BY family, id
), history AS (
    SELECT engine_id AS id, max(install_datetime) AS installed, max(removal_datetime) AS removed
    FROM onwing WHERE deletion_flag IS DISTINCT FROM 'YES'
    GROUP BY engine_id
), engines AS (
    SELECT family, id, aircraft_id, pos, first_day, last_day,
           coalesce(aircraft_type, family) AS model,
           coalesce(removed >= installed AND removed::DATE >= last_day, false) AS removed
    FROM latest LEFT JOIN aircraft USING (aircraft_id) LEFT JOIN history USING (id)
), parameters AS (
    SELECT DISTINCT aircraft_type AS family, upper(column_name) || '@' || upper(flight_phase) AS id,
           d.description
    FROM report_parameters p
    LEFT JOIN parameter_descriptions d ON d.code = upper(p.column_name)
    WHERE NOT starts_with(lower(column_name), 'pip_')
)
SELECT to_json({
    engines: (SELECT list(e ORDER BY model, aircraft_id, pos, id) FROM engines e),
    parameters: (SELECT list(p ORDER BY family, id) FROM parameters p),
    ata_codes: (SELECT coalesce(list({code: ata_code, description: description, group_name: group_name}
                                    ORDER BY ata_code), [])
                FROM ata_codes WHERE operator = 'S7')
})::VARCHAR
