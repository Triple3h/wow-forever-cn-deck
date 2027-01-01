"""Steam Deck 《魔兽世界：无限》（国服）一条龙自动安装与优化工具箱."""

from pathlib import Path

__version__ = "0.5.0"


def get_repo_root() -> Path:
    """返回项目根目录（支持源码直接运行和 editable 安装）。"""
    return Path(__file__).resolve().parents[2]
