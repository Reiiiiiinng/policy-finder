"""将独立 17 政策 Oracle 纳入 unittest 默认发现，仍执行同一冻结文件。"""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


class IndependentPolicyOracle(unittest.TestCase):
    def test_frozen_oracle_all_17_policies(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "oracle.json"
            completed = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "tests/v41_oracle_runner.py", "--output", str(output)],
                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=90, check=False)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            result = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(result["policyCoverage"], 17)
            self.assertEqual(result["failures"], [])
            self.assertEqual(result["oracleSha256"],
                             "a8051032d01ed7cdcbc0c0685ff8622adff2578772b2cad745957a2898a39c6c")


if __name__ == "__main__":
    unittest.main()
