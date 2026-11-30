import os
import subprocess
import sys
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]


def run_check(**env_overrides):
    """Run `manage.py check` in a fresh process with a controlled environment."""
    env = {
        k: v for k, v in os.environ.items()
        if k not in ("SECRET_KEY", "DEBUG", "ALLOWED_HOSTS")
    }
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "manage.py", "check"],
        cwd=BASE_DIR, env=env, capture_output=True, text=True,
    )


class SettingsSafetyTests(unittest.TestCase):
    def test_missing_secret_key_stops_startup(self):
        result = run_check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SECRET_KEY", result.stderr)

    def test_secret_key_from_environment_is_accepted(self):
        result = run_check(SECRET_KEY="a-real-secret-key-set-by-the-environment-0123")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_debug_allows_local_development_without_a_key(self):
        result = run_check(DEBUG="true")
        self.assertEqual(result.returncode, 0, result.stderr)
