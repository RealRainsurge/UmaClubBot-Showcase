BEGIN;

CREATE TABLE ura_report_delivery_claims (
    club_id BIGINT NOT NULL,
    report_key TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    message_id TEXT,
    claimed_at TIMESTAMPTZ NOT NULL,
    delivered_at TIMESTAMPTZ,
    PRIMARY KEY (club_id, report_key),
    FOREIGN KEY (club_id, report_key)
        REFERENCES ura_reports(club_id, report_key)
        ON DELETE CASCADE
);

COMMIT;
