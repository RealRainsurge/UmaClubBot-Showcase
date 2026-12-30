BEGIN;

CREATE TABLE club_provider_archive_notifications (
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    recipient_discord_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'claimed', 'sent', 'failed')),
    claim_token TEXT,
    claimed_at TIMESTAMPTZ,
    sent_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (club_id, recipient_discord_id)
);
CREATE INDEX idx_provider_archive_notifications_status
ON club_provider_archive_notifications(status, updated_at);

COMMIT;
