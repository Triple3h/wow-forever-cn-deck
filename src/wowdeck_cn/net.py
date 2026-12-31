"""国内 GitHub 镜像自动测速、自定义鉴权镜像支持与容错下载器（零第三方依赖）。"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from wowdeck_cn import __version__


USER_AGENT = f"wow-forever-cn-deck/{__version__} (+https://github.com/Triple3h/wow-forever-cn-deck)"


@dataclass(frozen=True)
class MirrorConfig:
    id: str
    name: str
    github_prefix: str
    api_base: str = "https://api.github.com"
    auth_token: str = ""
    auth_header: str = "Authorization"
    auth_scheme: str = "Bearer"
    manifest_url: str = ""
    is_custom: bool = False

    def build_headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers: Dict[str, str] = {"User-Agent": USER_AGENT}
        if extra:
            headers.update(extra)
        token = self.auth_token.strip()
        if token and self.github_prefix.strip():
            header_name = self.auth_header.strip() or "Authorization"
            scheme = self.auth_scheme.strip()
            headers[header_name] = f"{scheme} {token}" if scheme else token
        return headers


def load_mirrors(manifest_path: Path) -> Tuple[List[MirrorConfig], str, int]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    mirrors = [
        MirrorConfig(
            id=item["id"],
            name=item["name"],
            github_prefix=item.get("github_prefix", ""),
            api_base=item.get("api_base", "https://api.github.com"),
            auth_token=item.get("auth_token", ""),
            auth_header=item.get("auth_header", "Authorization"),
            auth_scheme=item.get("auth_scheme", "Bearer"),
            manifest_url=item.get("manifest_url", ""),
            is_custom=bool(item.get("is_custom", False)),
        )
        for item in data["mirrors"]
    ]
    probe_url = data.get(
        "probe_url",
        "https://raw.githubusercontent.com/GloriousEggroll/proton-ge-custom/master/README.md",
    )
    timeout_sec = int(data.get("timeout_sec", 6))
    return mirrors, probe_url, timeout_sec


def rewrite_github_url(url: str, mirror: MirrorConfig) -> str:
    """仅对 GitHub 下载/原始内容链接应用加速前缀，不改动战网等其他域名。"""
    prefix = mirror.github_prefix.strip()
    if not prefix:
        return url
    if url.startswith(prefix):
        return url
    if url.startswith("https://github.com/") or url.startswith("https://raw.githubusercontent.com/"):
        normalized = prefix if prefix.endswith("/") else prefix + "/"
        return normalized + url
    return url


def _probe_single_mirror(mirror: MirrorConfig, probe_url: str, timeout_sec: int) -> Tuple[MirrorConfig, Optional[float]]:
    target = rewrite_github_url(probe_url, mirror)
    headers = mirror.build_headers()
    req = urllib.request.Request(target, headers=headers, method="HEAD")
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            if 200 <= resp.status < 400:
                return mirror, time.monotonic() - start
    except Exception:
        # 部分反代不支持 HEAD，回退 GET 首字节测速
        try:
            get_req = urllib.request.Request(
                target, headers=mirror.build_headers({"Range": "bytes=0-63"})
            )
            with urllib.request.urlopen(get_req, timeout=timeout_sec) as resp:
                resp.read(64)
                if 200 <= resp.status < 400:
                    return mirror, time.monotonic() - start
        except Exception:
            return mirror, None
    return mirror, None


def select_best_mirror(
    mirrors: List[MirrorConfig],
    probe_url: str,
    timeout_sec: int = 6,
    preferred_id: str = "auto",
) -> Tuple[MirrorConfig, List[Tuple[MirrorConfig, Optional[float]]]]:
    """并发测速所有镜像；若用户指定了具体镜像则优先返回。"""
    if preferred_id and preferred_id != "auto":
        for m in mirrors:
            if m.id == preferred_id:
                return m, [(m, 0.0)]

    results: List[Tuple[MirrorConfig, Optional[float]]] = []
    with ThreadPoolExecutor(max_workers=min(len(mirrors), 6)) as pool:
        futures = [pool.submit(_probe_single_mirror, m, probe_url, timeout_sec) for m in mirrors]
        for fut in as_completed(futures):
            results.append(fut.result())

    reachable = [item for item in results if item[1] is not None]
    reachable.sort(key=lambda item: item[1] or 999.0)
    results.sort(key=lambda item: item[1] if item[1] is not None else 999.0)
    if reachable:
        return reachable[0][0], results
    return mirrors[0], results


def verify_checksum(file_path: Path, expected_hex: str, algorithm: str = "sha256") -> bool:
    hasher = hashlib.new(algorithm)
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 256), b""):
            hasher.update(chunk)
    return hasher.hexdigest().lower() == expected_hex.strip().lower()


def download_file(
    url: str,
    dest: Path,
    *,
    mirrors: Optional[List[MirrorConfig]] = None,
    timeout_sec: int = 30,
    expected_sha256: Optional[str] = None,
    expected_sha512: Optional[str] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> Path:
    """带原子落盘、多镜像回退（含自定义鉴权头）与可选哈希校验的文件下载器。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    candidates: List[Tuple[str, Dict[str, str]]] = []
    seen_urls = set()

    if mirrors:
        for m in mirrors:
            rewritten = rewrite_github_url(url, m)
            if rewritten not in seen_urls:
                headers = m.build_headers() if rewritten != url or m.is_custom else {"User-Agent": USER_AGENT}
                candidates.append((rewritten, headers))
                seen_urls.add(rewritten)
    if url not in seen_urls:
        candidates.append((url, {"User-Agent": USER_AGENT}))

    last_error: Optional[Exception] = None
    tmp_path = dest.with_suffix(dest.suffix + ".part")

    for target_url, headers in candidates:
        try:
            req = urllib.request.Request(target_url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                total = int(resp.headers.get("Content-Length") or 0)
                downloaded = 0
                with tmp_path.open("wb") as out:
                    while True:
                        chunk = resp.read(1024 * 128)
                        if not chunk:
                            break
                        out.write(chunk)
                        downloaded += len(chunk)
                        if progress_cb:
                            progress_cb(downloaded, total)

            if expected_sha256 and not verify_checksum(tmp_path, expected_sha256, "sha256"):
                raise ValueError(f"SHA256 校验失败: {target_url}")
            if expected_sha512 and not verify_checksum(tmp_path, expected_sha512, "sha512"):
                raise ValueError(f"SHA512 校验失败: {target_url}")

            tmp_path.replace(dest)
            return dest
        except Exception as exc:
            last_error = exc
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    raise RuntimeError(f"下载失败（已尝试 {len(candidates)} 个地址）: {url} -> {last_error}")


def fetch_json(
    url: str,
    timeout_sec: int = 15,
    headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_latest_github_release(
    repo: str,
    api_base: str = "https://api.github.com",
    timeout_sec: int = 15,
) -> Optional[Dict[str, Any]]:
    """获取仓库最新 Release；若无 Release（404）返回 None 以供回退到源码归档。"""
    url = f"{api_base.rstrip('/')}/repos/{repo}/releases/latest"
    try:
        return fetch_json(url, timeout_sec=timeout_sec)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise
