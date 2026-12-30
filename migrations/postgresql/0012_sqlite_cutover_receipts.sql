BEGIN;

ALTER TABLE processed_reward_reports
ADD COLUMN IF NOT EXISTS source_club_id BIGINT NOT NULL DEFAULT 1
    REFERENCES clubs(club_id);

CREATE TABLE sqlite_postgresql_cutovers (
    cutover_id TEXT PRIMARY KEY,
    source_database_sha256 TEXT NOT NULL UNIQUE,
    source_schema_version INTEGER NOT NULL,
    target_schema_version INTEGER NOT NULL,
    reconciliation_json JSONB NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMIT;
