-- Split club-management commands from game-play commands without disrupting
-- existing installations. Existing game commands stay in the prior bot channel
-- until an owner selects a different game channel.

ALTER TABLE guild_installations
    ADD COLUMN IF NOT EXISTS game_channel_id TEXT;

UPDATE guild_installations
SET game_channel_id = bot_channel_id
WHERE game_channel_id IS NULL;
