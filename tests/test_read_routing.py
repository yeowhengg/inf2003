"""Read routing between primaries and replicas, without real databases."""

from contextlib import contextmanager
from itertools import repeat
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from bson import Timestamp
from pymongo import ReadPreference
from pymongo.errors import ServerSelectionTimeoutError
from sqlalchemy.exc import OperationalError

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
from database import db as database, observations

OLD, NEW = 7001, 7002  # System identifiers of a primary before and after a wipe.


class Standby:
    """Session answering each (in recovery, replay position, cluster) check in turn."""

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
        self.primary = (OLD, 0x20)
        self.primary_checks = 0
        self.answers = repeat((True, "0/10", OLD))
        for name, value in (
            ("REPLICA_ENABLED", True),
            ("ReadSessionLocal", self.open_session),
            ("REPLICA_CATCH_UP_SECONDS", 0.1),
            ("_last_write", (OLD, 0x20)),
            ("_primary_position", self.primary_position),
            ("_replica_retry_at", 0.0),
            ("_replica_lagging", False),
        ):
            patcher = patch.object(database, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def open_session(self):
        self.sessions.append(Standby(self.answers))
        return self.sessions[-1]

    def primary_position(self):
        self.primary_checks += 1
        if self.primary is None:
            raise OperationalError("SELECT", {}, Exception("primary is down"))
        return self.primary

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
        self.answers = repeat((True, "0/20", OLD))
        self.assertIs(database._caught_up_replica_session(), self.sessions[1])
        self.assertFalse(database._replica_lagging)
        self.assertFalse(self.sessions[1].closed)

    def test_promoted_server_is_not_read_as_a_standby(self):
        # A promoted server still reports the position it had replayed.
        self.answers = repeat((False, "0/FF", OLD))
        self.assertIsNone(database._caught_up_replica_session())
        self.assertTrue(self.sessions[0].closed)
        # It is not asked again until the retry interval has passed.
        self.assertIsNone(database._caught_up_replica_session())
        self.assertEqual(len(self.sessions), 1)

    def test_standby_is_used_after_the_primary_is_reinitialised(self):
        # WAL positions restart on a new primary, so the standby recloned from
        # it never reaches the position of a commit made on the old one.
        self.primary = (NEW, 0x08)
        self.answers = repeat((True, "0/08", NEW))
        self.assertIs(database._caught_up_replica_session(), self.sessions[0])
        self.assertEqual(database._last_write, (NEW, 0))
        # The primary is asked once, not on every read.
        self.assertIs(database._caught_up_replica_session(), self.sessions[1])
        self.assertEqual(self.primary_checks, 1)

    def test_standby_of_a_replaced_primary_is_not_read(self):
        # The last commit went to the new primary; the standby still has the old data.
        database._last_write = (NEW, 0x08)
        self.primary = (NEW, 0x08)
        self.answers = repeat((True, "0/FF", OLD))
        self.assertIsNone(database._caught_up_replica_session())
        self.assertTrue(self.sessions[0].closed)
        self.assertIsNone(database._caught_up_replica_session())
        self.assertEqual(len(self.sessions), 1)

    def test_unknown_write_position_is_looked_up_again(self):
        database._record_write(None, database._UNKNOWN)
        self.primary = None
        self.assertIsNone(database._caught_up_replica_session())
        self.assertEqual(self.sessions, [])

        self.primary = (OLD, 0x10)
        self.assertIs(database._caught_up_replica_session(), self.sessions[0])
        self.assertEqual(database._last_write, (OLD, 0x10))

    def test_commits_on_a_new_primary_replace_the_old_position(self):
        database._record_write(OLD, 0x10)  # An older position on the same primary.
        self.assertEqual(database._last_write, (OLD, 0x20))
        database._record_write(NEW, 0x08)
        self.assertEqual(database._last_write, (NEW, 0x08))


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

    def test_unknown_write_position_is_looked_up_again(self):
        client = MagicMock()
        collection = client.__getitem__.return_value.__getitem__.return_value

        @contextmanager
        def connected():
            yield client

        def read():
            with observations._reader() as (reading, session):
                return reading, session

        with patch.object(observations, "_client", connected), patch.object(
            observations, "_last_write", None
        ):
            # The lookup after a write finds no primary.
            client.admin.command.side_effect = ServerSelectionTimeoutError("down")
            observations._remember_write(client)
            self.assertIs(observations._last_write, observations._UNKNOWN)
            with self.assertRaises(ServerSelectionTimeoutError):
                read()

            # A primary is back: its position is recorded and secondaries are read.
            client.admin.command.side_effect = lambda command, **options: (
                {
                    "setName": "rs0",
                    "lastWrite": {"opTime": {"ts": self.WRITTEN}},
                    "$clusterTime": {"clusterTime": self.WRITTEN},
                }
                if command == "hello"
                else {"members": [self.member(1, 100), self.member(2, 100)]}
            )
            reading, session = read()
            self.assertEqual(observations._last_write[0], self.WRITTEN)
            self.assertIs(reading, collection.with_options.return_value)
            self.assertIsNotNone(session)
            self.assertEqual(
                collection.with_options.call_args.kwargs["read_preference"],
                ReadPreference.SECONDARY_PREFERRED,
            )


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

    def test_backend_starts_without_pymongo(self):
        code = (
            "import sys; sys.modules['pymongo'] = sys.modules['bson'] = None; "
            "import main; print('started')"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=BACKEND,
            env={**os.environ, "MONGODB_URI": ""},
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.stdout.strip(), "started", result.stderr)


if __name__ == "__main__":
    unittest.main()
