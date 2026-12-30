-- Allow a club to disable warnings while retaining the original quota columns.
-- When disabled, warning_quota stores pass_quota - 1 for compatibility and
-- application reads expose the effective warning threshold as pass_quota.

BEGIN;

ALTER TABLE guild_installations
ADD COLUMN warning_zone_enabled INTEGER NOT NULL DEFAULT 1
CHECK (warning_zone_enabled IN (0, 1));

COMMIT;
