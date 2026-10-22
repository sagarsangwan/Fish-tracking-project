import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CommandLineTests(unittest.TestCase):
    def test_init_and_status_are_available_through_module_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "results"
            initialized = subprocess.run(
                [sys.executable, "-m", "fish_phd", "init", str(project)],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(initialized.returncode, 0, initialized.stderr)
            status = subprocess.run(
                [sys.executable, "-m", "fish_phd", "status", str(project)],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(status.returncode, 0, status.stderr)
            payload = json.loads(status.stdout)
            self.assertEqual(payload["experimental_design"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
