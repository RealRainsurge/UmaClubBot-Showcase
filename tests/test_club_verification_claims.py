"""An applicant cannot fan out concurrent verification attempts across clubs."""
from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Game import database, club_verification as verification
from test_atomic_carats import _concurrently


def check_claim_concurrency(test, fixture):
    now=datetime(2026,7,1,tzinfo=timezone.utc)
    applicant=str(8_000_000+fixture)
    first=verification.create_pending_application(str(fixture*2),str(fixture*2+1),applicant)
    second=verification.create_pending_application(str(fixture*2+2),str(fixture*2+3),applicant)
    apps=[first,second]
    ids=[item["application_id"] for item in apps]
    try:
        claims=_concurrently(lambda i: verification._acquire_claim(ids[i%2],now,applicant))
        test.assertEqual(sum(token is not None for token in claims),1)
        with database.database_connection() as conn:
            test.assertEqual(conn.execute("SELECT COUNT(*) FROM club_verification_claims WHERE applicant_discord_id=?",
                                         (applicant,)).fetchone()[0],1)
        winner_index=next(i for i,token in enumerate(claims) if token)
        verification._release_claim(ids[winner_index%2],claims[winner_index])
        token=verification._acquire_claim(ids[0],now,applicant)
        test.assertIsNotNone(token)
        other=verification._acquire_claim(ids[1],now,str(int(applicant)+1))
        test.assertIsNotNone(other)
        verification._release_claim(ids[0],token)
        verification._release_claim(ids[1],other)
        # Rejected requests are auditable but not another actual provider attempt.
        for _ in range(verification.MAX_ATTEMPTS_PER_WINDOW):
            verification._record_attempt(ids[0],applicant,"fixture","invalid_comment",now)
        test.assertTrue(verification._rate_limited(ids[1],applicant,now))
        denied_at=now+timedelta(minutes=14)
        for _ in range(verification.MAX_ATTEMPTS_PER_WINDOW):
            verification._record_attempt(ids[1],applicant,"fixture","rate_limited",denied_at)
        test.assertFalse(verification._rate_limited(ids[1],applicant,now+timedelta(minutes=16)))
    finally:
        with database.database_connection() as conn:
            for item in apps:
                conn.execute("DELETE FROM clubs WHERE club_id=?", (item["club_id"],))


class ClaimConcurrencyTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch=mock.patch.multiple(database,DATABASE_ENGINE="sqlite",
                                  DATABASE_PATH=str(Path(tmp.name)/"game.db"))
        patch.start()
        self.addCleanup(patch.stop)
        database.initialize_database()

    def test_claims_are_unique_by_applicant(self):
        check_claim_concurrency(self,98765)
