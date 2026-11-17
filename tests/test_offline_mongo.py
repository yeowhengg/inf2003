"""The backend works without MongoDB or PyMongo while MONGODB_URI is empty."""

import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
from database import observations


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
