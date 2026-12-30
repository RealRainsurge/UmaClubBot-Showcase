CREATE TABLE scenario_link_notices (
    notice_id TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    acknowledged_at TEXT,
    delivery_attempted_at TEXT,
    delivery_result TEXT
);

CREATE INDEX scenario_link_notices_pending_user
ON scenario_link_notices(user_id, acknowledged_at);
CREATE INDEX scenario_link_notices_pending_delivery
ON scenario_link_notices(created_at)
WHERE acknowledged_at IS NULL AND delivery_attempted_at IS NULL;
