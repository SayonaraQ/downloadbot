"""
Offline checks for stepping the quality down in main.py — no outside network.

When a site does not tell sizes beforehand, the bot finds out during the download that
the file is over the limit and must try a smaller quality instead of giving up. Real yt-dlp, media served by a local HTTP server.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import ast
import copy
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterable

import yt_dlp

MAIN_PY = Path(__file__).resolve().parent.parent / "main.py"
NAMES = {
    "UserFacingDownloadError", "FileTooBigError", "_download_bytes_cap", "_make_download_guard",
    "_fetch_media", "_picked_formats", "VIDEO_EXTENSIONS", "AUDIO_EXTENSIONS", "YOUTUBE_SITES",
    "SMALLER_RESOLUTIONS", "_DEFAULT_VIDEO_FORMAT", "_DEFAULT_INSTAGRAM_VIDEO_FORMAT",
    "_iter_entries", "_ytdlp_common_opts", "_collect_downloaded_files",
    "_select_primary_downloads", "_cleanup_tmp_dir", "_download_media_with_cookie",
}
KB = 1024
requested: list[str] = []
clock = [0.0]


class Media(BaseHTTPRequestHandler):
    """/<name>/<size in KB>.mp4 — a file of that size; a name with "nolen" does not tell it,
    a name with "slow" takes 40 seconds of the test clock."""

    def do_GET(self):
        requested.append(self.path.split("/")[1])
        clock[0] += 40 if "slow" in self.path else 0
        size = int(self.path.split("/")[2].split(".")[0]) * KB
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        if "nolen" not in self.path:
            self.send_header("Content-Length", str(size))
        self.end_headers()
        try:
            self.wfile.write(b"\0" * size)
        except OSError:
            pass  # yt-dlp hangs up on a file that is too big

    def log_message(self, *_):
        pass


def load(info: dict[str, Any]) -> dict[str, Any]:
    """Run the definitions listed in NAMES without importing main.py (it needs .env)."""

    class FakeSite(yt_dlp.YoutubeDL):
        def extract_info(self, url, download=True, **_):
            return self.process_ie_result(copy.deepcopy(info), download=download)

    log = logging.getLogger("test")
    log.disabled = True
    ns: dict[str, Any] = {
        "Any": Any, "Iterable": Iterable, "Path": Path, "os": os, "re": re, "shutil": shutil, "logger": log,
        "YoutubeDL": FakeSite, "MAX_SIZE_MB": 1, "MAX_ITEMS_PER_LINK": 10, "MERGE_OUTPUT_FORMAT": "mp4",
        "IMPERSONATE_SITES": set(), "_impersonate_available_at_runtime": lambda: False,
        "time": SimpleNamespace(monotonic=lambda: clock[0]), "MAX_DOWNLOAD_SEC": 60, "_reject_live": lambda *_, **__: None, "_check_duration_limit": lambda _: None,
        "_extract_ig_story_id": lambda _: None, "_normalize_downloaded_files": lambda files: files,
        "_classify_file": lambda _: "video", "_stream_kinds_for_file": lambda p: (p.suffix == ".mp4", False),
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
    ns["VIDEO_FORMAT"] = ns["_DEFAULT_VIDEO_FORMAT"]
    ns["_video_format_for_site"] = lambda site: ns[
        "_DEFAULT_INSTAGRAM_VIDEO_FORMAT" if site == "instagram" else "_DEFAULT_VIDEO_FORMAT"]
    return ns


def glue(_, info: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """Stands in for ffmpeg: there is no real media here."""
    parts = info["__files_to_merge"]
    Path(info["filepath"]).write_bytes(b"".join(Path(part).read_bytes() for part in parts))
    return parts, info


def main() -> int:
    yt_dlp.postprocessor.FFmpegMergerPP.run = glue
    server = ThreadingHTTPServer(("127.0.0.1", 0), Media)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def fmt(name: str, size_kb: int, short_side: int | None, **extra) -> dict[str, Any]:
        return {
            "format_id": name, "ext": "mp4", "vcodec": "avc1.64001f", "acodec": "mp4a.40.2",
            "url": f"http://127.0.0.1:{server.server_port}/{name}/{size_kb}.mp4", **extra,
            **({"width": short_side, "height": short_side * 16 // 9} if short_side else {}),
        }

    def video(*formats, **extra) -> dict[str, Any]:
        return {"id": "v", "title": "t", "extractor": "x", "extractor_key": "X", "formats": list(formats), **extra}

    def run(info: dict[str, Any], site: str = "vk") -> tuple[list[str], Any]:
        """Names of the requested media files and the size of what came out (or the error)."""
        requested.clear()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                files = load(info)["_download_media_with_cookie"]("u", Path(tmp), cookiefile=None, site=site)["files"]
                return list(requested), [Path(f).stat().st_size // KB for f in files]
            except Exception as exc:
                return list(requested), f"{type(exc).__name__}: {exc}"

    # Vertical clips: the step is about the shorter side, 720x1280 is "720p".
    ladder = [fmt("360p", 200, 360), fmt("480p", 700, 480), fmt("720p", 1500, 720), fmt("1080p", 3000, 1080)]

    # Instagram: ready-made files tell neither size nor picture, smaller ones come only as separate streams.
    def reel(v720_kb: int, sound_kb: int) -> dict[str, Any]:
        sound = "none" if not sound_kb else None
        formats = [
            fmt("ready", 3000, None, vcodec=None, acodec=sound),
            fmt("v504", 600, 504, acodec="none"), fmt("v720", v720_kb, 720, acodec="none"),
        ]
        if sound_kb:
            formats.insert(0, fmt("sound", sound_kb, None, vcodec="none", ext="m4a"))
        return video(*formats)

    cases = {
        "fits: one request, best quality": (run(video(fmt("480p", 300, 480), fmt("1080p", 900, 1080))), (["1080p"], [900])),
        "too big: steps down to what fits": (run(video(*ladder)), (["1080p", "720p", "480p"], [700])),
        "instagram with sound": (run(reel(2000, 100), "instagram"), (["ready", "v720", "v504", "sound"], [700])),
        "instagram without sound": (run(reel(2000, 0), "instagram"), (["v720", "v504"], [600])),
        "picture and sound fit apart but not together": (
            run(reel(900, 300), "instagram"), (["ready", "v720", "sound", "v504", "sound"], [900])),
        "size not told at all: checked once it is here": (
            run(video(fmt("480p", 900, 480), fmt("nolen720p", 1500, 720))), (["nolen720p", "480p"], [900])),
        "size not told at all: a huge file is cut off": (
            run(video(fmt("480p", 900, 480), fmt("nolen720p", 9000, 720))), (["nolen720p", "480p"], [900])),
        "nothing smaller to pick: one request, the user is told why": (
            run(video(fmt("720p", 3000, 720))),
            (["720p"], "FileTooBigError: Файл больше 1 MB — Telegram такой не примет.")),
        "nothing fits: every quality is tried once": (
            run(video(fmt("240p", 1100, 240), fmt("360p", 1500, 360), fmt("720p", 3000, 720))),
            (["720p", "360p", "240p"], "FileTooBigError: Файл больше 1 MB — Telegram такой не примет.")),
        "one time limit for all the steps": (
            run(video(fmt("slow480p", 700, 480), fmt("slow720p", 1500, 720), fmt("slow1080p", 3000, 1080))),
            (["slow1080p", "slow720p", "slow480p"],
             "UserFacingDownloadError: Источник отдаёт файл слишком медленно. Попробуй позже.")),
        "empty post: no extra tries, no talk about size": (
            run({"_type": "playlist", "id": "p", "title": "t", "extractor": "x", "extractor_key": "X", "entries": []}, "instagram"),
            ([], "FileNotFoundError: Не удалось найти скачанные файлы после загрузки.")),
    }
    failures = 0
    for name, (got, expected) in cases.items():
        ok = got == expected
        failures += not ok
        print("OK  " if ok else "FAIL", name, "" if ok else f"\n       expected {expected}\n       got      {got}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
