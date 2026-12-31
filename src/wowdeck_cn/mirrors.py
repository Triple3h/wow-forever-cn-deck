"""可插拔国内专属镜像源管理（支持自建高速反代 / CDN Token 鉴权 / 远程插件清单覆盖）。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from wowdeck_cn import get_repo_root
from wowdeck_cn.env import DeckPaths
from wowdeck_cn.net import MirrorConfig, fetch_json, load_mirrors, select_best_mirror


CUSTOM_MIRRORS_FILENAME = "custom_mirrors.json"


def get_custom_mirrors_file(paths: DeckPaths) -> Path:
    return paths.config_dir / CUSTOM_MIRRORS_FILENAME


def _normalize_prefix(url: str) -> str:
    cleaned = url.strip()
    if cleaned and not cleaned.endswith("/"):
        cleaned += "/"
    return cleaned


def load_custom_mirrors(paths: DeckPaths) -> List[MirrorConfig]:
    """加载用户持久化配置的专属镜像源 + 环境变量注入的临时专属镜像。"""
    result: List[MirrorConfig] = []

    env_url = os.environ.get("WOWDECK_MIRROR_URL", "").strip()
    if env_url:
        result.append(
            MirrorConfig(
                id="env_custom",
                name=os.environ.get("WOWDECK_MIRROR_NAME", "环境变量专属加速源"),
                github_prefix=_normalize_prefix(env_url),
                auth_token=os.environ.get("WOWDECK_MIRROR_TOKEN", "").strip(),
                auth_header=os.environ.get("WOWDECK_MIRROR_AUTH_HEADER", "Authorization").strip() or "Authorization",
                auth_scheme=os.environ.get("WOWDECK_MIRROR_AUTH_SCHEME", "Bearer").strip(),
                manifest_url=os.environ.get("WOWDECK_MANIFEST_URL", "").strip(),
                is_custom=True,
            )
        )

    cfg_file = get_custom_mirrors_file(paths)
    if cfg_file.is_file():
        try:
            raw = json.loads(cfg_file.read_text(encoding="utf-8"))
            for item in raw.get("mirrors", []):
                mid = str(item.get("id") or "vip_custom")
                if any(m.id == mid for m in result):
                    continue
                result.append(
                    MirrorConfig(
                        id=mid,
                        name=str(item.get("name") or "专属国内高速源"),
                        github_prefix=_normalize_prefix(str(item.get("github_prefix", ""))),
                        api_base=str(item.get("api_base") or "https://api.github.com"),
                        auth_token=str(item.get("auth_token", "")),
                        auth_header=str(item.get("auth_header") or "Authorization"),
                        auth_scheme=str(item.get("auth_scheme", "Bearer")),
                        manifest_url=str(item.get("manifest_url", "")),
                        is_custom=True,
                    )
                )
        except (OSError, json.JSONDecodeError):
            pass

    return result


def save_custom_mirror(
    paths: DeckPaths,
    *,
    mirror_id: str = "vip_custom",
    name: str = "专属国内高速源",
    github_prefix: str,
    auth_token: str = "",
    auth_header: str = "Authorization",
    auth_scheme: str = "Bearer",
    manifest_url: str = "",
) -> MirrorConfig:
    """新增或更新一个可插拔专属镜像源配置（持久化在 ~/.config/wow-forever-cn-deck/custom_mirrors.json）。"""
    normalized_prefix = _normalize_prefix(github_prefix)
    if not normalized_prefix.startswith(("http://", "https://")):
        raise ValueError(f"镜像源地址必须以 http:// 或 https:// 开头: {github_prefix}")

    cfg_file = get_custom_mirrors_file(paths)
    existing: List[Dict[str, Any]] = []
    if cfg_file.is_file():
        try:
            existing = list(json.loads(cfg_file.read_text(encoding="utf-8")).get("mirrors", []))
        except (OSError, json.JSONDecodeError):
            existing = []

    entry = {
        "id": mirror_id,
        "name": name,
        "github_prefix": normalized_prefix,
        "auth_token": auth_token.strip(),
        "auth_header": auth_header.strip() or "Authorization",
        "auth_scheme": auth_scheme.strip(),
        "manifest_url": manifest_url.strip(),
        "is_custom": True,
    }
    updated = [m for m in existing if m.get("id") != mirror_id]
    updated.insert(0, entry)

    paths.config_dir.mkdir(parents=True, exist_ok=True)
    tmp = cfg_file.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps({"schema_version": 1, "mirrors": updated}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(cfg_file)
    try:
        cfg_file.chmod(0o600)
    except OSError:
        pass

    return MirrorConfig(**entry)


def remove_custom_mirror(paths: DeckPaths, mirror_id: str) -> bool:
    cfg_file = get_custom_mirrors_file(paths)
    if not cfg_file.is_file():
        return False
    try:
        data = json.loads(cfg_file.read_text(encoding="utf-8"))
        mirrors = list(data.get("mirrors", []))
    except (OSError, json.JSONDecodeError):
        return False

    filtered = [m for m in mirrors if m.get("id") != mirror_id]
    if len(filtered) == len(mirrors):
        return False

    tmp = cfg_file.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps({"schema_version": 1, "mirrors": filtered}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(cfg_file)
    return True


def load_effective_mirrors(paths: DeckPaths) -> Tuple[List[MirrorConfig], str, int]:
    """合并专属自定义镜像（置顶优先）与内置公共镜像。"""
    builtin, probe_url, timeout_sec = load_mirrors(get_repo_root() / "manifests" / "mirrors.json")
    custom = load_custom_mirrors(paths)
    merged: List[MirrorConfig] = list(custom)
    custom_ids = {m.id for m in custom}
    for m in builtin:
        if m.id not in custom_ids:
            merged.append(m)
    return merged, probe_url, timeout_sec


def resolve_mirrors_for_session(
    paths: DeckPaths,
    preferred_id: str = "auto",
) -> Tuple[MirrorConfig, List[MirrorConfig], List[Tuple[MirrorConfig, Optional[float]]]]:
    """
    返回 (primary_mirror, ordered_fallback_list, probe_rankings)。
    若存在环境变量专属镜像或显式指定的专属镜像，会优先排在最前，失败时自动回退到公共镜像。
    """
    all_mirrors, probe_url, timeout_sec = load_effective_mirrors(paths)
    effective_pref = preferred_id
    if effective_pref == "auto" and any(m.id == "env_custom" for m in all_mirrors):
        effective_pref = "env_custom"

    best, ranked = select_best_mirror(
        all_mirrors,
        probe_url,
        timeout_sec=timeout_sec,
        preferred_id=effective_pref,
    )
    ordered = [best] + [m for m, _ in ranked if m.id != best.id]
    for m in all_mirrors:
        if all(x.id != m.id for x in ordered):
            ordered.append(m)
    return best, ordered, ranked


def fetch_remote_manifest_override(mirror: MirrorConfig, timeout_sec: int = 10) -> Optional[Dict[str, Any]]:
    """
    若专属镜像配置了 manifest_url（例如会员 CDN 托管的最新 addons.json），
    拉取并校验基本字段；拉取失败时静默返回 None 以无缝回退到本地内置清单。
    """
    url = mirror.manifest_url.strip() or os.environ.get("WOWDECK_MANIFEST_URL", "").strip()
    if not url:
        return None
    try:
        data = fetch_json(url, timeout_sec=timeout_sec, headers=mirror.build_headers())
        if isinstance(data, dict) and "addons" in data and "profiles" in data:
            return data
    except Exception:
        return None
    return None
