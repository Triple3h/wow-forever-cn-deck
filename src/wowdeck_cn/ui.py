"""双模交互层：SteamOS 桌面默认 Zenity 图形向导，终端/SSH 自动回退中文交互菜单。"""

from __future__ import annotations

import subprocess
import sys
from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, Optional, Tuple

from wowdeck_cn.env import has_zenity


MenuChoice = Tuple[str, str, str]  # (key, title, description)


class UIAdapter(ABC):
    mode_name: str = "base"

    @abstractmethod
    def info(self, title: str, message: str) -> None:
        ...

    @abstractmethod
    def warn(self, title: str, message: str) -> None:
        ...

    @abstractmethod
    def error(self, title: str, message: str) -> None:
        ...

    @abstractmethod
    def log(self, message: str) -> None:
        ...

    @abstractmethod
    def confirm(self, title: str, message: str, default: bool = True) -> bool:
        ...

    @abstractmethod
    def choose(self, title: str, prompt: str, choices: List[MenuChoice]) -> Optional[str]:
        ...

    @abstractmethod
    def pick_directory(self, title: str, initial: Optional[Path] = None) -> Optional[Path]:
        ...

    @abstractmethod
    def pick_file(self, title: str, initial: Optional[Path] = None, pattern: str = "*.zip") -> Optional[Path]:
        ...

    @abstractmethod
    def prompt_text(
        self,
        title: str,
        prompt: str,
        default: str = "",
        hide_text: bool = False,
    ) -> Optional[str]:
        ...


class TerminalUI(UIAdapter):
    mode_name = "tui"

    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    RED = "\033[31m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RESET = "\033[0m"

    def _use_color(self) -> bool:
        return sys.stdout.isatty()

    def _c(self, code: str, text: str) -> str:
        if not self._use_color():
            return text
        return f"{code}{text}{self.RESET}"

    def info(self, title: str, message: str) -> None:
        print("\n" + self._c(self.BOLD + self.GREEN, f"=== {title} ==="))
        print(message)

    def warn(self, title: str, message: str) -> None:
        print("\n" + self._c(self.BOLD + self.YELLOW, f"[提示] {title}"))
        print(message)

    def error(self, title: str, message: str) -> None:
        print("\n" + self._c(self.BOLD + self.RED, f"[错误] {title}"), file=sys.stderr)
        print(message, file=sys.stderr)

    def log(self, message: str) -> None:
        print(self._c(self.CYAN, "  -> ") + message, flush=True)

    def confirm(self, title: str, message: str, default: bool = True) -> bool:
        hint = "Y/n" if default else "y/N"
        print("\n" + self._c(self.BOLD, title))
        print(message)
        try:
            ans = input(f"请确认 [{hint}]: ").strip().lower()
        except EOFError:
            return default
        if not ans:
            return default
        return ans in ("y", "yes", "1", "是")

    def choose(self, title: str, prompt: str, choices: List[MenuChoice]) -> Optional[str]:
        print("\n" + self._c(self.BOLD + self.CYAN, f"╔══ {title} ══╗"))
        print(prompt)
        for idx, (_, label, desc) in enumerate(choices, start=1):
            desc_text = f" - {self._c(self.DIM, desc)}" if desc else ""
            print(f"  {self._c(self.BOLD, str(idx))}. {label}{desc_text}")
        print(f"  {self._c(self.BOLD, '0')}. 返回 / 退出")

        while True:
            try:
                raw = input("请输入序号: ").strip()
            except (EOFError, KeyboardInterrupt):
                return None
            if raw in ("0", "q", "Q", ""):
                return None
            if raw.isdigit():
                idx = int(raw)
                if 1 <= idx <= len(choices):
                    return choices[idx - 1][0]
            print(self._c(self.YELLOW, "无效序号，请重新输入。"))

    def pick_directory(self, title: str, initial: Optional[Path] = None) -> Optional[Path]:
        print(f"\n{title}")
        default_hint = f" (回车默认: {initial})" if initial else ""
        try:
            raw = input(f"请输入目录路径{default_hint}: ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if not raw:
            return initial
        return Path(raw).expanduser()

    def pick_file(self, title: str, initial: Optional[Path] = None, pattern: str = "*.zip") -> Optional[Path]:
        print(f"\n{title} ({pattern})")
        try:
            raw = input("请输入文件完整路径（留空取消）: ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if not raw:
            return None
        return Path(raw).expanduser()

    def prompt_text(
        self,
        title: str,
        prompt: str,
        default: str = "",
        hide_text: bool = False,
    ) -> Optional[str]:
        import getpass

        print(f"\n{self._c(self.BOLD, title)}")
        hint = f" (回车默认: {default})" if default else ""
        try:
            if hide_text:
                raw = getpass.getpass(f"{prompt}{hint}: ").strip()
            else:
                raw = input(f"{prompt}{hint}: ").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        return raw if raw else default


class ZenityUI(UIAdapter):
    mode_name = "zenity"

    def _run(self, args: List[str]) -> Tuple[int, str]:
        proc = subprocess.run(
            ["zenity", *args],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode, proc.stdout.strip()

    def info(self, title: str, message: str) -> None:
        self._run(["--info", f"--title={title}", "--width=560", f"--text={message}"])

    def warn(self, title: str, message: str) -> None:
        self._run(["--warning", f"--title={title}", "--width=560", f"--text={message}"])

    def error(self, title: str, message: str) -> None:
        self._run(["--error", f"--title={title}", "--width=560", f"--text={message}"])

    def log(self, message: str) -> None:
        print(f"[wowdeck-cn] {message}", flush=True)

    def confirm(self, title: str, message: str, default: bool = True) -> bool:
        code, _ = self._run(["--question", f"--title={title}", "--width=520", f"--text={message}"])
        return code == 0

    def choose(self, title: str, prompt: str, choices: List[MenuChoice]) -> Optional[str]:
        args = [
            "--list",
            "--radiolist",
            f"--title={title}",
            f"--text={prompt}",
            "--width=720",
            "--height=460",
            "--hide-column=2",
            "--print-column=2",
            "--column=选",
            "--column=ID",
            "--column=功能 / 选项",
            "--column=说明",
        ]
        for idx, (key, label, desc) in enumerate(choices):
            args.extend(["TRUE" if idx == 0 else "FALSE", key, label, desc])
        code, out = self._run(args)
        if code != 0 or not out:
            return None
        return out.splitlines()[0].strip()

    def pick_directory(self, title: str, initial: Optional[Path] = None) -> Optional[Path]:
        args = ["--file-selection", "--directory", f"--title={title}"]
        if initial and initial.exists():
            args.append(f"--filename={str(initial).rstrip('/')}/")
        code, out = self._run(args)
        if code != 0 or not out:
            return None
        return Path(out)

    def pick_file(self, title: str, initial: Optional[Path] = None, pattern: str = "*.zip") -> Optional[Path]:
        args = ["--file-selection", f"--title={title}", f"--file-filter={pattern} | {pattern}"]
        if initial and initial.exists():
            args.append(f"--filename={str(initial).rstrip('/')}/")
        code, out = self._run(args)
        if code != 0 or not out:
            return None
        return Path(out)

    def prompt_text(
        self,
        title: str,
        prompt: str,
        default: str = "",
        hide_text: bool = False,
    ) -> Optional[str]:
        args = ["--entry", f"--title={title}", f"--text={prompt}", "--width=540"]
        if default:
            args.append(f"--entry-text={default}")
        if hide_text:
            args.append("--hide-text")
        code, out = self._run(args)
        if code != 0:
            return None
        return out.strip()


def create_ui(mode: str = "auto") -> UIAdapter:
    if mode == "zenity":
        return ZenityUI()
    if mode == "tui":
        return TerminalUI()
    return ZenityUI() if has_zenity() else TerminalUI()
