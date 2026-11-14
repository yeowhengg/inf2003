"""Read routing between primaries and replicas, without real databases."""

from contextlib import contextmanager
from itertools import repeat
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from bson import Timestamp
from pymongo import ReadPreference

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from database import db as database, observations


class Standby:
    """Session answering each (pg_is_in_recovery, replay position) check in turn."""

    def __init__(self, answers):
        self.answers = iter(answers)
        self.checks = 0
        self.closed = False

    def execute(self, statement):
        self.checks += 1
        answer = next(self.answers)
        return SimpleNamespace(one=lambda: answer)

    def rollback(self):
        pass

    def close(self):
        self.closed = True


class PostgresReadRoutingTests(unittest.TestCase):
    def setUp(self):
        self.sessions = []
        self.answers = repeat((True, "0/10"))
        for name, value in (
            ("REPLICA_ENABLED", True),
            ("ReadSessionLocal", self.open_session),
            ("REPLICA_CATCH_UP_SECONDS", 0.1),
            ("_last_write_lsn", 0x20),
            ("_replica_retry_at", 0.0),
            ("_replica_lagging", False),
        ):
            patcher = patch.object(database, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def open_session(self):
        self.sessions.append(Standby(self.answers))
        return self.sessions[-1]

    def test_lagging_standby_delays_only_the_first_read(self):
        started = time.monotonic()
        self.assertIsNone(database._caught_up_replica_session())
        self.assertGreaterEqual(time.monotonic() - started, 0.1)
        self.assertGreater(self.sessions[0].checks, 1)

        self.assertIsNone(database._caught_up_replica_session())
        self.assertEqual(self.sessions[1].checks, 1)
        self.assertTrue(all(session.closed for session in self.sessions))

    def test_standby_is_used_again_once_it_catches_up(self):
        self.assertIsNone(database._caught_up_replica_session())
        self.answers = repeat((True, "0/20"))
        self.assertIs(database._caught_up_replica_session(), self.sessions[1])
        self.assertFalse(database._replica_lagging)
        self.assertFalse(self.sessions[1].closed)

    def test_promoted_server_is_not_read_as_a_standby(self):
        # A promoted server still reports the position it had replayed.
        self.answers = repeat((False, "0/FF"))
        self.assertIsNone(database._caught_up_replica_session())
        self.assertTrue(self.sessions[0].closed)
        # It is not asked again until the retry interval has passed.
        self.assertIsNone(database._caught_up_replica_session())
        self.assertEqual(len(self.sessions), 1)


class MongoReadRoutingTests(unittest.TestCase):
    WRITTEN = Timestamp(100, 1)

    def preference(self, members):
        client = MagicMock()
        client.admin.command.return_value = {"members": members}
        collection = client.__getitem__.return_value.__getitem__.return_value

        @contextmanager
        def connected():
            yield client

        with patch.object(observations, "_client", connected), patch.object(
            observations, "_last_write", (self.WRITTEN, {"clusterTime": self.WRITTEN})
        ):
            with observations._reader() as (_, session):
                self.assertIs(
                    session, client.start_session.return_value.__enter__.return_value
                )
        return collection.with_options.call_args.kwargs["read_preference"]

    @staticmethod
    def member(state, seconds, health=1):
        return {
            "state": state,
            "health": health,
            "optime": {"ts": Timestamp(seconds, 1)},
        }

    def test_secondaries_are_read_once_they_have_the_last_write(self):
        members = [self.member(1, 100), self.member(2, 100), self.member(2, 101)]
        self.assertEqual(self.preference(members), ReadPreference.SECONDARY_PREFERRED)

    def test_primary_is_read_while_a_secondary_is_behind(self):
        members = [self.member(1, 100), self.member(2, 100), self.member(2, 99)]
        self.assertEqual(self.preference(members), ReadPreference.PRIMARY_PREFERRED)

    def test_members_that_cannot_serve_reads_are_ignored(self):
        members = [
            self.member(1, 100),
            self.member(2, 100),
            self.member(8, 50, health=0),  # Down.
            self.member(3, 50),  # Recovering.
        ]
        self.assertEqual(self.preference(members), ReadPreference.SECONDARY_PREFERRED)


class OfflineMongoTests(unittest.TestCase):
    def test_empty_uri_reports_not_configured_without_pymongo(self):
        missing = {
            name: None for name in sys.modules if name.split(".")[0] == "pymongo"
        }
        with patch.dict(os.environ, {"MONGODB_URI": ""}), patch.dict(
            sys.modules, {**missing, "pymongo": None}
        ):
            self.assertEqual(
                observations.get_quality("DOID:1"),
                {"available": False, "message": observations.OFFLINE},
            )
            with observations._collection() as collection:
                self.assertIsNone(collection)


if __name__ == "__main__":
    unittest.main()
