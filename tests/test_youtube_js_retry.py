"""
Offline checks for the YouTube retry in main.py — no network.

Without a JS runtime yt-dlp talks to YouTube through a single quick client that
gets a random 403 on roughly one download in five. With deno the 403s are gone,
but every video takes several seconds longer. So the first try goes without JS
and only a failed one is repeated with it.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import ast
import logging
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from yt_dlp.utils import DownloadError

MAIN_PY = Path(__file__).resolve().parent.parent / "main.py"
NAMES = {
    "UserFacingDownloadError", "UnsupportedLinkError", "YOUTUBE_SITES", "CHANNEL_URL_RE", "_ytdlp_common_opts",
    "_looks_like_unsupported_link", "WWW_ONLY_RE",
    "download_media_with_fallback", "download_audio_with_fallback",
}
FORBIDDEN = "ERROR: unable to download video data: HTTP Error 403: Forbidden"


def load() -> dict[str, Any]:
    """Run the definitions listed in NAMES without importing main.py (it needs .env)."""
    log = logging.getLogger("test")
    log.disabled = True
    ns: dict[str, Any] = {
        "Any": Any, "Path": Path, "os": os, "re": re, "shutil": shutil, "logger": log,
        "DownloadError": DownloadError, "YandexMusicPreviewError": type("YMPE", (Exception,), {}),
        "MAX_SIZE_MB": 48, "IMPERSONATE_SITES": set(), "YA_TOKEN": "", "TRY_NO_COOKIES_FIRST": True,
        "_reject_live": None, "_make_download_guard": lambda: None, "_download_bytes_cap": lambda: 1,
        "_impersonate_available_at_runtime": lambda: False, "_looks_like_impersonate_missing": lambda _: False,
        "_looks_like_cookie_failure": lambda _: False, "_remember_successful_cookie": lambda *_: None,
        "_resolve_share_link": lambda url, _: url, "_cleanup_tmp_dir": lambda _: None,
        "_cookie_files_for_site": lambda *_, **__: [], "_cookie_files_for_audio_site": lambda _: [],
        "_ordered_download_attempts": lambda *_: [None], "_proxy_for_audio_site": lambda _: "socks5h://p",
        "_extract_audio_url": lambda s: s if "://" in s else None, "_looks_like_url": lambda s: "://" in s,
        "_audio_site_for_url": lambda u: "youtube" if "youtu" in u else "soundcloud",
    }
    found = set()
    for node in ast.parse(MAIN_PY.read_text(encoding="utf-8")).body:
        name = getattr(node, "name", None) or (
            node.targets[0].id
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None
        )
        if name in NAMES:
            exec(compile(ast.Module([node], []), str(MAIN_PY), "exec"), ns)
            found.add(name)
    assert found == NAMES, f"not found in main.py: {NAMES - found}"
    return ns


def run(ns: dict[str, Any], kind: str, source: str, site: str, errors: list[Exception]) -> tuple[list, bool]:
    """Fail the first len(errors) tries; return (js, proxy) of every try and whether it ended well."""
    tries: list[tuple[bool, bool]] = []

    def fake(*_, js: bool = False, proxy: str | None = None, **__):
        tries.append((js, bool(proxy)))
        if len(tries) <= len(errors):
            raise errors[len(tries) - 1]
        return {"files": ["x"]}

    ns[f"_download_{kind}_with_cookie"] = fake
    with tempfile.TemporaryDirectory() as tmp:
        try:
            if kind == "media":
                ns["download_media_with_fallback"](source, Path(tmp), site=site)
            else:
                ns["download_audio_with_fallback"](source, Path(tmp))
        except Exception:
            return tries, False
    return tries, True


def main() -> int:
    ns = load()
    opts = ns["_ytdlp_common_opts"]
    err = DownloadError(FORBIDDEN)
    yt, tt = "https://youtu.be/x", "https://vt.tiktok.com/x"
    checks = {
        "youtube without JS by default": opts("o", site="youtube").get("js_runtimes") == {},
        "music search without JS by default": opts("o", site="youtube_search").get("js_runtimes") == {},
        "JS on request": "js_runtimes" not in opts("o", site="youtube", js=True),
        "other sites untouched": "js_runtimes" not in opts("o", site="tiktok"),
        "video: 403, then JS": run(ns, "media", yt, "youtube", [err]) == ([(False, False), (True, False)], True),
        "video: no second try when the first is fine": run(ns, "media", yt, "youtube", []) == ([(False, False)], True),
        "video: two tries at most": run(ns, "media", yt, "youtube", [err] * 9) == ([(False, False), (True, False)], False),
        "video: a final refusal is not repeated": run(
            ns, "media", yt, "youtube", [ns["UserFacingDownloadError"]("too long")]) == ([(False, False)], False),
        "tiktok: still one try": run(ns, "media", tt, "tiktok", [err] * 9) == ([(False, False)], False),
        "audio: 403, then JS, then proxy": run(ns, "audio", yt, "", [err] * 2) == (
            [(False, False), (True, False), (True, True)], True),
        "audio by text: same order": run(ns, "audio", "song", "", [err]) == ([(False, False), (True, False)], True),
        "soundcloud: direct, then proxy": run(ns, "audio", "https://soundcloud.com/a/b", "", [err]) == (
            [(False, False), (False, True)], True),
    }
    for name, ok in checks.items():
        print("OK  " if ok else "FAIL", name)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
