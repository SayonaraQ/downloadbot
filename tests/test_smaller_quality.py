"""
Offline checks for stepping the quality down in main.py — no outside network.

When a site does not tell sizes beforehand, the bot finds out during the download that
the file is over the limit and must try a smaller quality instead of giving up. Real yt-dlp, media served by a local HTTP server.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import copy
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yt_dlp

from main_parts import load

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


def downloader(info: dict[str, Any]) -> Any:
    """_download_media_with_cookie that finds this info under any link."""

    class FakeSite(yt_dlp.YoutubeDL):
        def extract_info(self, url, download=True, process=True, **_):
            raw = copy.deepcopy(info)
            return self.process_ie_result(raw, download=download) if process else raw

    formats = load("_DEFAULT_VIDEO_FORMAT", "_DEFAULT_INSTAGRAM_VIDEO_FORMAT")
    return load(
        "_download_media_with_cookie", YoutubeDL=FakeSite, MAX_SIZE_MB=1, MAX_ITEMS_PER_LINK=10,
        MAX_DURATION_SEC=600, MAX_DOWNLOAD_SEC=60, time=SimpleNamespace(monotonic=lambda: clock[0]),
        MERGE_OUTPUT_FORMAT="mp4", VIDEO_FORMAT=formats["_DEFAULT_VIDEO_FORMAT"],
        INSTAGRAM_VIDEO_FORMAT=formats["_DEFAULT_INSTAGRAM_VIDEO_FORMAT"],
        IMPERSONATE_TARGET="", _impersonate_available_at_runtime=lambda: False,
        _normalize_downloaded_files=lambda files: files,
        _stream_kinds_for_file=lambda path: (path.suffix == ".mp4", False),
    )["_download_media_with_cookie"]


def converted(seconds: int) -> str:
    """A noisy clip that iPhone cannot play, after the conversion."""
    convert = load(
        "_normalize_video_for_ios", MAX_SIZE_MB=1, IOS_TRANSCODE_ENABLED=True, IOS_TRANSCODE_PRESET="ultrafast",
        IOS_TRANSCODE_CRF=28, IOS_TRANSCODE_MAX_WIDTH=1280, IOS_TRANSCODE_MAX_HEIGHT=720, IOS_TRANSCODE_MAX_FPS=30,
        IOS_TRANSCODE_MAX_PARALLEL=1, ios_transcode_sema=threading.Semaphore(),
    )
    with tempfile.TemporaryDirectory() as tmp:
        clip = Path(tmp, "clip.mp4")
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size=640x360:duration={seconds},noise=alls=40:allf=t",
            "-f", "lavfi", "-i", f"sine=duration={seconds}", "-b:v", "250k", "-b:a", "32k", "-pix_fmt", "yuv444p", str(clip),
        ], check=True)
        assert clip.stat().st_size < KB * KB, "the clip has to fit before the conversion"
        result = convert["_normalize_video_for_ios"](clip)
        streams = [s.get("pix_fmt") or s["codec_name"] for s in convert["_probe_media"](result)["streams"]]
        return f"{'fits' if result.stat().st_size <= KB * KB else 'too big'}: {', '.join(streams)}"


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
                files = downloader(info)("u", Path(tmp), cookiefile=None, site=site)["files"]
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

    # Fresh Instagram clips: one picture size in many bitrates, none of them H.264; only the big ready-made file is.
    fresh_reel = video(
        fmt("sound", 100, None, vcodec="none", ext="m4a", tbr=67), fmt("ready", 3000, None, vcodec=None, acodec=None),
        *(fmt(f"{kbit}k", kb, 720, vcodec="vp09.00.31.0", acodec="none", tbr=kbit) for kbit, kb in ((265, 200), (418, 700), (772, 1300), (1451, 2500))),
    )
    # A step that joins picture and sound, then one that takes a ready-made file.
    mixed_kinds = video(
        fmt("sound", 100, None, vcodec="none", ext="m4a"), fmt("ready480p", 700, 480, vcodec=None, acodec=None),
        fmt("v720p", 1500, 720, vcodec="vp9", acodec="none"), fmt("ready1080p", 3000, 1080, vcodec=None, acodec=None),
    )

    cases = {
        "one picture size in many bitrates: down by bitrate": (
            run(fresh_reel, "instagram"), (["ready", "1451k", "772k", "418k", "sound"], [800])),
        "a ready-made file after a joined pair": (run(mixed_kinds), (["ready1080p", "v720p", "ready480p"], [700])),
        "the conversion for iPhone keeps to the limit": (converted(20), "fits: yuv420p, aac"),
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
