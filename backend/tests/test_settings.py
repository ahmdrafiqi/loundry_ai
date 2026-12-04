import os
import subprocess
import sys
import unittest
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent

SETTINGS_PROBE = """
import os
from pathlib import Path
from app.config.settings import PROJECT_ROOT, settings

root = Path(os.environ["EXPECTED_PROJECT_ROOT"])
assert PROJECT_ROOT == root
env_file = Path(settings.model_config["env_file"])
assert env_file.is_absolute()
assert env_file == root / ".env"
assert settings.database_url == os.environ["DATABASE_URL"]
assert settings.jwt_secret_key.get_secret_value() == os.environ["JWT_SECRET_KEY"]
"""


class SettingsEnvironmentTests(unittest.TestCase):
    def test_environment_names_and_root_env_path_from_both_working_directories(self):
        test_env = os.environ.copy()
        test_env["PYTHONPATH"] = str(BACKEND_ROOT)
        test_env["EXPECTED_PROJECT_ROOT"] = str(PROJECT_ROOT)
        test_env["DATABASE_URL"] = "mysql+pymysql://test:test@127.0.0.1:3306/test_db"
        test_env["JWT_SECRET_KEY"] = "test-only-key-with-more-than-32-bytes"

        for working_directory in (PROJECT_ROOT, BACKEND_ROOT):
            with self.subTest(working_directory=working_directory.name):
                result = subprocess.run(
                    [sys.executable, "-c", SETTINGS_PROBE],
                    cwd=working_directory,
                    env=test_env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, "Settings probe failed")


if __name__ == "__main__":
    unittest.main()
