CREATE TABLE club_snapshot_migrations (
    migration_key TEXT PRIMARY KEY,
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    source_database_sha256 TEXT NOT NULL,
    source_manifest_sha256 TEXT NOT NULL,
    protected_fingerprint TEXT NOT NULL,
    summary_json JSONB NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX idx_club_snapshot_migrations_club
ON club_snapshot_migrations(club_id, applied_at);
