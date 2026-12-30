# Local validation

**December 30, 2026 — audited source and independently sanitized source**

| Check | Result |
| --- | --- |
| Audited local feature candidate | 346/346 tests passed |
| Independent sanitized snapshot | 346/346 tests passed |
| Actual disposable PostgreSQL | 16.16, localhost only |
| SQLite, migration contract, Python compilation | Passed |
| Committable recognizable-secret scan | Passed |

The tested candidate includes guarded Discord gateway-resume readiness recovery, the automatic Global scenario-link catalogue, selective Pal/Group resets, durable scenario notifications, acknowledgement race-entry gates, exact account recovery, and the full historical encounter overhaul. Tests verify every outfit race, 147 matchup dispatch records, both results, stable title keys and all historical raid combinations. Tests include concurrent balance mutation, race settlement and cancellation, stale account/preview rejection, provider failure/retry, delivery claims, and private notification ownership.

The full suite ran against synthetic fixtures and disposable databases. No production deployment, actual Discord message, real user record or real provider credential was used. The offline race demo uses actual engine output with fixed seeds, and actual Discord embed payloads from the synthetic state. It does not claim to be a production screenshot.

From the repository root:

```bash
python -m pip install -r requirements.lock
python scripts/verify_release.py
```

Use the documented `TEST_POSTGRES_DATABASE_URL` for a dedicated disposable local database to exercise the PostgreSQL integration tests. Never use a production database.
