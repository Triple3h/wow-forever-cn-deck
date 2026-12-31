"""从 CHANGELOG.md 的最新版本同步运行时、打包版本和自更新摘要。"""

from __future__ import annotations

import argparse
import json
import re
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def latest_release(changelog: str) -> tuple[str, str]:
    sections = re.split(r"^## ", changelog, flags=re.MULTILINE)[1:]
    if not sections or sections[0].partition("\n")[0] != "未发布":
        raise ValueError("更新日志应以「## 未发布」开头")
    latest = None
    previous = None
    for section in sections[1:]:
        heading, _, body = section.partition("\n")
        match = re.fullmatch(r"(\d+\.\d+\.\d+) - (\d{4}-\d{2}-\d{2})", heading)
        if not match:
            raise ValueError(f"版本标题应为「## X.Y.Z - YYYY-MM-DD」：{heading}")
        version, day = match.groups()
        date.fromisoformat(day)
        number = tuple(map(int, version.split(".")))
        if previous is not None and number >= previous:
            raise ValueError(f"版本必须从新到旧排列且不能重复：{version}")
        previous = number
        if latest is None:
            summary = body.strip().partition("\n\n")[0].replace("\n", " ")
            if not summary or summary.startswith(("#", "- ")):
                raise ValueError(f"{version} 缺少用于自更新提示的摘要段落")
            latest = version, summary
    if latest is None:
        raise ValueError("更新日志中没有版本记录")
    return latest


def sync(root: Path, *, check: bool) -> int:
    version, notes = latest_release((root / "CHANGELOG.md").read_text(encoding="utf-8"))
    manifest = root / "version.json"
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    changes = {}
    if meta.get("version") != version or meta.get("notes") != notes:
        meta.update(version=version, notes=notes)
        changes[manifest] = json.dumps(meta, ensure_ascii=False, indent=2) + "\n"

    for path, field in ((root / "pyproject.toml", "version"),
                        (root / "src/wowdeck_cn/__init__.py", "__version__")):
        text = path.read_text(encoding="utf-8")
        updated, count = re.subn(rf'^{field} = "[^"]*"$', f'{field} = "{version}"', text, flags=re.MULTILINE)
        if count != 1:
            raise ValueError(f"{path} 中应有且仅有一个 {field} 字段")
        if updated != text:
            changes[path] = updated

    if check and changes:
        print("版本信息不同步，请运行 python3 scripts/sync_version.py")
        print(", ".join(str(path.relative_to(root)) for path in changes))
        return 1
    for path, text in changes.items():
        path.write_text(text, encoding="utf-8")
    print(f"v{version} 版本信息一致，修改了 {len(changes)} 个文件。")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只检查，不修改文件")
    args = parser.parse_args()
    try:
        raise SystemExit(sync(ROOT, check=args.check))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
