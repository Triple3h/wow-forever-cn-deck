import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from wowdeck_cn import get_repo_root


class TestRelease(unittest.TestCase):
    def test_sync_release_from_changelog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = ["scripts/sync_version.py", "src/wowdeck_cn/__init__.py", "version.json", "pyproject.toml"]
            for name in files:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(get_repo_root() / name, root / name)

            def run(*args):
                return subprocess.run(
                    [sys.executable, "scripts/sync_version.py", *args],
                    cwd=root, capture_output=True, text=True,
                )

            log = root / "CHANGELOG.md"
            log.write_text(
                "# 更新日志\n\n## 未发布\n\n- 开发中\n\n## 1.10.0 - 2027-02-01\n\n"
                "更新摘要。\n\n- 详细说明\n\n## 1.9.0 - 2027-01-20\n\n上一版。\n",
                encoding="utf-8",
            )
            old = {name: (root / name).read_bytes() for name in files}
            self.assertEqual(run("--check").returncode, 1)
            self.assertEqual({name: (root / name).read_bytes() for name in files}, old)
            self.assertEqual(run().returncode, 0)
            meta = json.loads((root / "version.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["version"], "1.10.0")
            self.assertEqual(meta["notes"], "更新摘要。")
            self.assertEqual(meta["repo"], json.loads(old["version.json"])["repo"])
            self.assertIn('version = "1.10.0"', (root / "pyproject.toml").read_text(encoding="utf-8"))
            self.assertIn('__version__ = "1.10.0"', (root / "src/wowdeck_cn/__init__.py").read_text(encoding="utf-8"))
            self.assertEqual(run("--check").returncode, 0)

            log.write_text(log.read_text(encoding="utf-8").replace("1.9.0", "1.10.0"), encoding="utf-8")
            self.assertNotEqual(run().returncode, 0)
