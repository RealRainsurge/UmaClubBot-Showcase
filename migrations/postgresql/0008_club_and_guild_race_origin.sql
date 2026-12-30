BEGIN;

ALTER TABLE challenges ADD COLUMN IF NOT EXISTS installation_id BIGINT
    REFERENCES guild_installations(installation_id);
ALTER TABLE challenges ADD COLUMN IF NOT EXISTS guild_id TEXT;

ALTER TABLE races ADD COLUMN IF NOT EXISTS installation_id BIGINT
    REFERENCES guild_installations(installation_id);
ALTER TABLE races ADD COLUMN IF NOT EXISTS guild_id TEXT;

CREATE INDEX IF NOT EXISTS idx_challenges_origin_status
ON challenges(club_id, guild_id, status, challenge_id);
CREATE INDEX IF NOT EXISTS idx_races_origin_status
ON races(club_id, guild_id, status, race_id);

COMMIT;
