#!/usr/bin/env python3
"""wow-forever-cn-deck 源码直启脚本（零依赖，SteamOS 原生 Python 3 可直接运行）。"""

import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from wowdeck_cn.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
