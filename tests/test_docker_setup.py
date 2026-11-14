"""Opt-in integration checks for the running, imported Docker Compose stack.

From the project root, after starting services and importing the exports:
RUN_DOCKER_TESTS=1 python3 -m unittest discover -s tests -p 'test_docker_setup.py' -v

Only Python's standard library and the Docker CLI are needed on the host.
Database probes run in the existing image, use unique temporary test objects,
and clean them up. These tests do not start/stop services or import/reset data.
"""

import json
import os
from pathlib import Path
import subprocess
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    os.environ.get("RUN_DOCKER_TESTS") == "1",
    "Set RUN_DOCKER_TESTS=1 to test the running Docker setup",
)
class DockerSetupTests(unittest.TestCase):
    def docker(self, *arguments):
        try:
            result = subprocess.run(
                ["docker", *arguments], cwd=ROOT, capture_output=True,
                text=True, timeout=180,
            )
        except FileNotFoundError:
            self.fail("Docker CLI is unavailable; install/start Docker Desktop")
        except subprocess.TimeoutExpired:
            self.fail("Docker integration command exceeded 180 seconds")
        self.assertEqual(
            result.returncode, 0,
            f"Docker command failed:\n{result.stdout}\n{result.stderr}",
        )
        return result.stdout

    def compose(self, *arguments):
        return self.docker("compose", "-f", str(ROOT / "compose.yaml"), *arguments)

    def test_services_are_healthy_and_bootstrap_completed(self):
        output = self.compose("ps", "--all", "--format", "json").strip()
        # Compose versions emit either a JSON array or one object per line.
        rows = json.loads(output) if output.startswith("[") else [
            json.loads(line) for line in output.splitlines() if line.strip()
        ]
        services = {row["Service"]: row for row in rows}
        databases = {"postgres-primary", "postgres-replica", "mongo1", "mongo2", "mongo3"}
        bootstrap = {"postgres-replication-init", "mongo-replication-init"}
        expected = databases | bootstrap | {"backend"}
        self.assertFalse(
            expected - services.keys(),
            f"Missing services: {sorted(expected - services.keys())}. Run docker compose up first.",
        )
        names = sorted(expected)
        states = self.docker(
            "inspect", "--format", "{{json .State}}",
            *(services[name]["ID"] for name in names),
        ).splitlines()
        self.assertEqual(len(states), len(names))
        for name, raw in zip(names, states):
            with self.subTest(service=name):
                state = json.loads(raw)
                if name in bootstrap:
                    self.assertEqual(state["Status"], "exited")
                    self.assertEqual(state["ExitCode"], 0)
                else:
                    self.assertEqual(state["Status"], "running")
                    if name in databases:
                        self.assertEqual(state.get("Health", {}).get("Status"), "healthy")

    def test_wiki_serves_imported_database_data(self):
        # Exercise the running API from inside its container without assuming
        # a host port or requiring database ports to be published.
        self.compose("exec", "-T", "backend", "python", "-c", textwrap.dedent("""
            import json
            from urllib.request import urlopen

            def get(path):
                with urlopen('http://127.0.0.1:7777' + path, timeout=30) as response:
                    assert response.status == 200
                    return json.load(response)

            with urlopen('http://127.0.0.1:7777/wiki', timeout=30) as response:
                assert response.status == 200
                assert b'<html' in response.read().lower()
            catalogue = get('/api/diseases')
            assert catalogue['total'] > 0, 'Import the supplied data before testing'
            assert catalogue['items'], 'Catalogue has no disease records'
            disease = catalogue['items'][0]
            path = '/api/diseases/' + str(disease['disease_id'])
            assert get(path)['doid'] == disease['doid']
            assert get(path + '/metadata')['available'], 'MongoDB is unavailable'
            assert isinstance(get('/api/diseases/pending-cleanup')['items'], list)
        """))

    def verify_replication(self, function):
        # Share the existing real-engine checks with the standalone CLI, so
        # replication assertions and cleanup do not diverge between entrypoints.
        self.compose(
            "run", "--rm", "--no-deps", "-T", "data-import", "python", "-c",
            "import sys; sys.path.insert(0, '/setup'); "
            f"from verify_replication import {function}; {function}()",
        )

    def test_postgresql_replication_and_read_only_standby(self):
        self.verify_replication("verify_postgres")

    def test_mongodb_replication_and_read_only_secondaries(self):
        self.verify_replication("verify_mongo")


if __name__ == "__main__":
    unittest.main()
