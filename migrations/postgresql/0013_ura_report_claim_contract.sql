BEGIN;

ALTER TABLE ura_report_delivery_claims
ADD COLUMN claim_token TEXT;

UPDATE ura_report_delivery_claims
SET claim_token = CONCAT(
    'legacy-postgresql-claim:',
    club_id,
    ':',
    report_key,
    ':',
    COALESCE(channel_id, ''),
    ':',
    COALESCE(message_id, '')
)
WHERE claim_token IS NULL;

ALTER TABLE ura_report_delivery_claims
ALTER COLUMN claim_token SET NOT NULL;

ALTER TABLE ura_report_delivery_claims
ALTER COLUMN channel_id DROP NOT NULL;

COMMIT;
