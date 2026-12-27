@{
    PGHOST = 'postgres.internal.example'
    PGPORT = '5432'
    PGDATABASE = 'production'
    PGUSER = 'ecm_readonly'
    # Password in libpq pgpass format; use the task account's file, with restricted ACLs.
    PGPASSFILE = 'C:\engine-wash-secrets\pgpass.conf'
    PGSSLMODE = 'require'
    SYNC_BUCKET = 'ecm-data'
    SYNC_PREFIX = 'sync/postgres/v1'
    SYNC_PROFILE = 'yandex'
    WINDOW_DAYS = 7
}
