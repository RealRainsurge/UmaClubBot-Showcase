BEGIN;

CREATE TABLE club_verification_applications (
    application_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    club_id BIGINT NOT NULL UNIQUE REFERENCES clubs(club_id) ON DELETE CASCADE,
    installation_id BIGINT NOT NULL UNIQUE
        REFERENCES guild_installations(installation_id) ON DELETE CASCADE,
    circle_id TEXT NOT NULL UNIQUE,
    intended_guild_id TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'flagged', 'verified', 'rejected',
                   'cancelled', 'ownership_review')
    ),
    created_by_discord_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    decided_at TIMESTAMPTZ,
    CHECK (length(circle_id) BETWEEN 1 AND 20),
    CHECK (length(intended_guild_id) BETWEEN 1 AND 32)
);

CREATE TABLE club_verification_attempts (
    attempt_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_id BIGINT NOT NULL
        REFERENCES club_verification_applications(application_id)
        ON DELETE CASCADE,
    applicant_discord_id TEXT NOT NULL,
    applicant_username TEXT NOT NULL,
    resolved_leader_viewer_id TEXT,
    verification_method TEXT CHECK (
        verification_method IS NULL OR verification_method IN (
            'discord_id', 'discord_username', 'flagged'
        )
    ),
    outcome TEXT NOT NULL CHECK (
        outcome IN ('verified', 'flagged', 'identity_mismatch',
                    'invalid_comment', 'provider_error', 'stale_application',
                    'guild_unavailable', 'rate_limited', 'rejected')
    ),
    provider_fetched_at TIMESTAMPTZ,
    attempted_at TIMESTAMPTZ NOT NULL,
    decision_at TIMESTAMPTZ,
    decided_by_discord_id TEXT,
    owner_dm_status TEXT CHECK (
        owner_dm_status IS NULL OR owner_dm_status IN (
            'pending', 'sent', 'failed', 'not_required'
        )
    ),
    failure_code TEXT
);
CREATE INDEX club_verification_attempt_applicant
ON club_verification_attempts(applicant_discord_id, attempted_at DESC);
CREATE INDEX club_verification_attempt_application
ON club_verification_attempts(application_id, attempted_at DESC);

CREATE TABLE club_verification_claims (
    application_id BIGINT PRIMARY KEY
        REFERENCES club_verification_applications(application_id)
        ON DELETE CASCADE,
    claim_token TEXT NOT NULL,
    claimed_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE club_ownership_reviews (
    review_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    club_id BIGINT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    installation_id BIGINT NOT NULL
        REFERENCES guild_installations(installation_id) ON DELETE CASCADE,
    previous_leader_viewer_id TEXT,
    detected_leader_viewer_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'verified', 'rejected', 'cancelled')
    ),
    detected_at TIMESTAMPTZ NOT NULL,
    resolved_at TIMESTAMPTZ,
    resolved_by_discord_id TEXT,
    notification_claim_token TEXT,
    notification_claimed_at TIMESTAMPTZ,
    owner_notified_at TIMESTAMPTZ,
    bot_owner_notified_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX one_pending_ownership_review
ON club_ownership_reviews(club_id) WHERE status = 'pending';

INSERT INTO club_verification_applications (
    club_id, installation_id, circle_id, intended_guild_id, status,
    created_by_discord_id, created_at, updated_at, decided_at
)
SELECT
    c.club_id,
    gi.installation_id,
    c.circle_id,
    gi.guild_id,
    CASE
        WHEN c.status = 'ownership_review'
          OR gi.status = 'ownership_review' THEN 'ownership_review'
        WHEN c.verified_at IS NOT NULL
          AND gi.verified_owner_discord_id IS NOT NULL THEN 'verified'
        ELSE 'pending'
    END,
    COALESCE(gi.verified_owner_discord_id, '0'),
    COALESCE(c.created_at, gi.created_at),
    GREATEST(c.updated_at, gi.updated_at),
    CASE
        WHEN c.verified_at IS NOT NULL
          AND gi.verified_owner_discord_id IS NOT NULL
          THEN COALESCE(gi.verified_at, c.verified_at)
        ELSE NULL
    END
FROM clubs AS c
JOIN guild_installations AS gi ON gi.club_id = c.club_id
WHERE c.circle_id IS NOT NULL;

COMMIT;
