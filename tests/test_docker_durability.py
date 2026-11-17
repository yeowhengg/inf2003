"""Opt-in failure checks: kill or freeze each database server and wait for its restart.

From the project root, after starting services and importing the exports:
RUN_DOCKER_CRASH_TESTS=1 python3 -m unittest discover -s tests -p 'test_docker_durability.py' -v

A killed database is unavailable for about a second; a frozen one for about a
minute, until the watchdog restarts it. Disease and observation records are
not changed: the checks write to their own temporary schema and collection and
remove them afterwards.
"""

import os
import subprocess
import sys
import time
import unittest
from uuid import uuid4

from test_docker_setup import ROOT, DockerTestCase

PSQL = ("exec", "-T", "postgres", "psql", "-U", "2003", "-d", "disease_wiki")
PSQL += ("-X", "-At", "-v", "ON_ERROR_STOP=1")


def progress(database, message):
    print(f"\n    [CRASH {database}] {message}", file=sys.stderr, flush=True)


@unittest.skipUnless(
    os.environ.get("RUN_DOCKER_CRASH_TESTS") == "1",
    "Set RUN_DOCKER_CRASH_TESTS=1 to crash and restart the Docker databases",
)
class DockerDurabilityTests(DockerTestCase):
    def signal(self, service, signal):
        """Signal the database server and wait until its container has restarted."""
        container = self.compose("ps", "-q", service).strip()
        self.assertTrue(container, f"{service} is not running; start the stack first")
        before, pid, image = self.docker(
            "inspect",
            "--format",
            "{{.State.StartedAt}} {{.State.Pid}} {{.Config.Image}}",
            container,
        ).split()
        # The signal comes from outside the container: one sent inside it does
        # not reach its first process, and Docker does not restart a container
        # stopped with `docker kill`.
        self.docker(
            *("run", "--rm", "--privileged", "--pid=host"),
            *("--entrypoint", "kill", image, signal, pid),
        )
        started = time.monotonic()
        while time.monotonic() - started < 120:
            now = self.docker("inspect", "--format", "{{.State.StartedAt}}", container)
            if now.strip() != before:
                return started
            time.sleep(0.2)
        if signal == "-STOP":  # Do not leave the database frozen.
            self.docker(
                *("run", "--rm", "--privileged", "--pid=host"),
                *("--entrypoint", "kill", image, "-CONT", pid),
            )
        self.fail(f"{service} was not restarted within 120 seconds")

    def crash(self, service):
        """SIGKILL the server; Docker's restart policy starts it again."""
        return self.signal(service, "-KILL")

    def answer(self, started, *command):
        """Retry a query until the restarted server answers; return its output."""
        while True:
            result = subprocess.run(
                ["docker", "compose", "-f", str(ROOT / "compose.yaml"), *command],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            if result.returncode == 0:
                return result.stdout.strip(), time.monotonic() - started
            if time.monotonic() - started > 120:
                self.fail(f"No answer 120 seconds after the crash:\n{result.stderr}")
            time.sleep(0.2)

    def test_postgresql_keeps_committed_work_and_drops_unfinished_work(self):
        table = f"durability_check_{uuid4().hex}.probe"
        schema = table.split(".")[0]
        self.compose(
            *PSQL,
            *("-c", f"CREATE SCHEMA {schema}"),
            *("-c", f"CREATE TABLE {table} (note text)"),
            *("-c", f"INSERT INTO {table} VALUES ('committed')"),
        )
        try:
            progress(
                "PostgreSQL",
                "Saved one committed row; leaving a second row uncommitted...",
            )
            unfinished = subprocess.Popen(
                ["docker", "compose", "-f", str(ROOT / "compose.yaml"), *PSQL, "-c"]
                + [
                    f"BEGIN; INSERT INTO {table} VALUES ('uncommitted'); SELECT pg_sleep(120)"
                ],
                cwd=ROOT,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            waiting = (
                "SELECT count(*) FROM pg_stat_activity"
                f" WHERE wait_event = 'PgSleep' AND query LIKE '%{schema}%'"
            )
            deadline = time.monotonic() + 30
            while self.compose(*PSQL, "-c", waiting).strip() != "1":
                self.assertLess(time.monotonic(), deadline, "Open transaction not seen")
                time.sleep(0.2)
            progress("PostgreSQL", "Killing the server process (SIGKILL)...")
            started = self.crash("postgres")
            unfinished.wait(timeout=30)
            rows, seconds = self.answer(
                started, *PSQL, "-c", f"SELECT string_agg(note, ',') FROM {table}"
            )
            self.assertEqual(rows, "committed")
            progress(
                "PostgreSQL",
                f"Docker restarted it; answering again after {seconds:.1f} s. Rows found: {rows!r}.",
            )
            self.check_wiki_serves_imported_data()
            progress(
                "PostgreSQL", "The wiki reads its data again without a backend restart."
            )
        finally:
            self.answer(time.monotonic(), *PSQL, "-c", f"DROP SCHEMA {schema} CASCADE")

    def test_mongodb_keeps_acknowledged_writes(self):
        name = "durability_check_" + uuid4().hex
        mongosh = ("exec", "-T", "mongo", "mongosh", "disease_wiki_test", "--quiet")
        collection = f"db.getCollection('{name}')"
        # The same acknowledgement the application requests for its own writes.
        self.compose(
            *mongosh,
            "--eval",
            f"{collection}.insertOne({{_id: 'acknowledged'}},"
            " {writeConcern: {w: 'majority', j: true}})",
        )
        try:
            progress("MongoDB", "Saved one journalled, acknowledged document.")
            progress("MongoDB", "Killing the server process (SIGKILL)...")
            started = self.crash("mongo")
            found, seconds = self.answer(
                started,
                *mongosh,
                "--eval",
                f"print({collection}.countDocuments({{_id: 'acknowledged'}}))",
            )
            self.assertEqual(found, "1")
            progress(
                "MongoDB",
                f"Docker restarted it; answering again after {seconds:.1f} s. Documents found: {found}.",
            )
            self.check_wiki_serves_imported_data()
            progress(
                "MongoDB",
                "The wiki reads its statistics again without a backend restart.",
            )
        finally:
            self.answer(time.monotonic(), *mongosh, "--eval", f"{collection}.drop()")

    def test_watchdog_restarts_a_hung_database(self):
        mongosh = ("exec", "-T", "mongo", "mongosh", "--quiet", "--eval", "1")
        for service, database, query in (
            ("postgres", "PostgreSQL", (*PSQL, "-c", "SELECT 1")),
            ("mongo", "MongoDB", mongosh),
        ):
            with self.subTest(service=service):
                progress(database, "Freezing the server process (SIGSTOP)...")
                # A frozen server keeps its container running, so Docker's restart
                # policy does nothing; only the failing health check shows it.
                started = self.signal(service, "-STOP")
                _, seconds = self.answer(started, *query)
                log = self.compose("logs", "--no-log-prefix", "--tail", "5", "watchdog")
                self.assertRegex(log, rf"Restarting unhealthy container \S*{service}")
                progress(
                    database,
                    f"The watchdog restarted it; answering again after {seconds:.1f} s.",
                )
                self.check_wiki_serves_imported_data()


if __name__ == "__main__":
    unittest.main()
