-- URA report content is rendered Discord text, not structured JSON.
-- Preserve any values written under the earlier JSONB contract while moving
-- the column to the same plain-text contract used by SQLite and the runtime.

BEGIN;

ALTER TABLE ura_reports
ALTER COLUMN content TYPE TEXT
USING CASE
    WHEN jsonb_typeof(content) = 'string' THEN content #>> '{}'
    ELSE content::text
END;

COMMIT;
