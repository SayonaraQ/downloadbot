"""
Offline checks for the download limits and share links in main.py — no network.

A live stream has neither a duration nor a Content-Length, so without explicit
guards it records until the disk is full. Share links must never lead outside
the site they belong to.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import ast
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterable
from urllib.parse import urljoin

MAIN_PY = Path(__file__).resolve().parent.parent / "main.py"
NAMES = {
    "UserFacingDownloadError", "FileTooBigError", "_highlight_address", "_ADDRESS_FORMS", "_known_addresses",
    "INSTAGRAM_RE", "VK_RE", "SOUNDCLOUD_RE", "SHARE_LINK_RE",
    "_SHARE_LINK_TARGETS", "_SHARE_LINK_MAX_HOPS", "_resolve_share_link", "_LIVE_STATUSES",
    "_is_live_info", "_reject_live", "_download_bytes_cap", "_make_download_guard",
    "_iter_entries", "_check_duration_limit", "_check_rate_limit",
}


def load(redirects: dict[str, str]) -> tuple[dict[str, Any], list[str]]:
    """Run the definitions listed in NAMES without importing main.py (it needs .env)."""
    fetched: list[str] = []

    class Response:
        def __init__(self, url: str) -> None:
            self.headers = {"Location": redirects[url]} if url in redirects else {}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def get(url: str, **kwargs):
        assert kwargs["allow_redirects"] is False
        fetched.append(url)
        return Response(url)

    ns: dict[str, Any] = {
        "re": re, "time": time, "Any": Any, "Iterable": Iterable, "urljoin": urljoin,
        "requests": SimpleNamespace(get=get), "MAX_SIZE_MB": 48, "MAX_DURATION_SEC": 600,
        "MAX_DOWNLOAD_SEC": 600, "ADMIN_ID": 1, "RATE_LIMIT_WINDOW_SEC": 600,
        "RATE_LIMIT_PER_CHAT": 0, "RATE_LIMIT_WINDOW_CHAT_SEC": 60, "_user_request_log": {},
        "_chat_request_log": {}, "_metrics_inc": lambda *a: None,
        "_RATE_LIMITS_PER_USER": {"download": 2, "search": 3, "inline": 1},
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
    return ns, fetched


def refused(func, *args, **kwargs) -> bool:
    try:
        func(*args, **kwargs)
    except ValueError:  # UserFacingDownloadError
        return True
    return False


def main() -> int:
    ns, fetched = load({
        "https://vk.cc/ok": "https://vk.com/video-1_2",
        "https://vk.cc/hop": "https://vk.cc/ok",
        "https://vk.cc/evil": "http://127.0.0.1:8090/admin",
        "https://vk.cc/trick": "http://10.0.0.1/?u=https://vk.com/video-1_2",
        "https://vk.cc/loop": "https://vk.cc/loop",
        "https://on.soundcloud.com/ok": "https://soundcloud.com/a/b?si=1",
        "https://on.soundcloud.com/trick": "http://10.0.0.1/?u=https://soundcloud.com/a/b",
    })
    resolve = ns["_resolve_share_link"]
    guard = ns["_make_download_guard"]()
    mb = 1024 * 1024
    checks = {
        "live rejected": refused(ns["_reject_live"], {"is_live": True}),
        "upcoming rejected": refused(ns["_reject_live"], {"live_status": "is_upcoming"}),
        "finished stream kept": not refused(ns["_reject_live"], {"live_status": "was_live"}, incomplete=True),
        "photo without duration kept": not refused(ns["_check_duration_limit"], {"id": "x"}),
        "live inside a playlist": refused(ns["_check_duration_limit"], {"entries": [{"duration": 5}, {"is_live": True}]}),
        "too long": refused(ns["_check_duration_limit"], {"duration": 601}),
        "size under cap": not refused(guard, {"status": "downloading", "downloaded_bytes": 90 * mb}),
        "size told beforehand and over the limit": refused(guard, {"status": "downloading", "downloaded_bytes": 1, "total_bytes": 49 * mb}),
        "size told beforehand and fits": not refused(guard, {"status": "downloading", "downloaded_bytes": 1, "total_bytes": 48 * mb}),
        "size over cap": refused(guard, {"status": "downloading", "downloaded_bytes": 97 * mb}),
        "vk.cc -> vk.com": resolve("https://vk.cc/ok", "vk") == "https://vk.com/video-1_2",
        "vk.cc two hops": resolve("https://vk.cc/hop", "vk") == "https://vk.com/video-1_2",
        "vk.cc -> loopback": refused(resolve, "https://vk.cc/evil", "vk"),
        "vk.cc -> supported url in query": refused(resolve, "https://vk.cc/trick", "vk"),
        "vk.cc loop": refused(resolve, "https://vk.cc/loop", "vk"),
        "vk.cc without redirect": refused(resolve, "https://vk.cc/none", "vk"),
        "soundcloud share": resolve("https://on.soundcloud.com/ok", "soundcloud") == "https://soundcloud.com/a/b?si=1",
        "soundcloud -> supported url in query": refused(resolve, "https://on.soundcloud.com/trick", "soundcloud"),
        "ordinary link untouched": resolve("https://vk.com/video-1_2", "vk") == "https://vk.com/video-1_2",
        "only share hosts were requested": all(ns["SHARE_LINK_RE"].match(u) for u in fetched),
    }
    ns["MAX_DOWNLOAD_SEC"] = -1
    checks["too slow"] = refused(guard, {"status": "downloading", "downloaded_bytes": 1})

    limit = ns["_check_rate_limit"]
    checks["download limit"] = [limit(7)[0] for _ in range(3)] == [True, True, False]
    checks["search has its own bucket"] = [limit(7, scope="search")[0] for _ in range(4)] == [True] * 3 + [False]
    checks["inline has its own bucket"] = [limit(7, scope="inline")[0] for _ in range(2)] == [True, False]
    checks["admin unlimited"] = all(limit(1, scope="inline")[0] for _ in range(5))

    for name, ok in checks.items():
        print("OK  " if ok else "FAIL", name)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
