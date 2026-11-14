"""Opt-in integration check for the running, imported Docker Compose stack.

From the project root, after starting services and importing the exports:
RUN_DOCKER_TESTS=1 python3 -m unittest discover -s tests -p 'test_docker_setup.py' -v

Only Python's standard library and the Docker CLI are needed on the host.
This test does not start/stop services or import/reset data.
"""

import os
from pathlib import Path
import subprocess
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]


class DockerTestCase(unittest.TestCase):
    """Docker CLI helpers shared by the opt-in Docker test files."""

    def docker(self, *arguments):
        try:
            result = subprocess.run(
                ["docker", *arguments],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=180,
            )
        except FileNotFoundError:
            self.fail("Docker CLI is unavailable; install/start Docker Desktop")
        except subprocess.TimeoutExpired:
            self.fail("Docker integration command exceeded 180 seconds")
        self.assertEqual(
            result.returncode,
            0,
            f"Docker command failed:\n{result.stdout}\n{result.stderr}",
        )
        return result.stdout

    def compose(self, *arguments):
        return self.docker("compose", "-f", str(ROOT / "compose.yaml"), *arguments)

    def check_wiki_serves_imported_data(self):
        # Exercise the running API from inside its container without assuming
        # a host port or requiring database ports to be published.
        self.compose(
            "exec",
            "-T",
            "backend",
            "python",
            "-c",
            textwrap.dedent("""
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
        """),
        )


@unittest.skipUnless(
    os.environ.get("RUN_DOCKER_TESTS") == "1",
    "Set RUN_DOCKER_TESTS=1 to test the running Docker setup",
)
class DockerSetupTests(DockerTestCase):
    def test_wiki_serves_imported_database_data(self):
        # Passing needs all three services: the backend answers, PostgreSQL
        # supplies the catalogue and MongoDB supplies the statistics.
        self.check_wiki_serves_imported_data()


if __name__ == "__main__":
    unittest.main()
