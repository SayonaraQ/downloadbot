"""
Offline checks for Instagram photos in main.py — no outside network.

A photo post and a carousel of photos and videos must come out whole, in the order of the post,
photos in full size, and reach the chat as one album. Real yt-dlp with its real Instagram extractor
and real python-telegram-bot: only the answers of Instagram and Telegram are made up (same shape as
the real ones), media are served by a local HTTP server.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yt_dlp
from telegram import Bot, Chat, Message, Update
from telegram.request import BaseRequest
from yt_dlp.extractor import instagram

from main_parts import load

KB = 1024


class Media(BaseHTTPRequestHandler):
    """/<size in KB>/<name> — a file of that size that starts with <name>."""

    def do_GET(self):
        size, name = self.path[1:].split("/", 1)
        self.send_response(200)
        self.send_header("Content-Length", str(int(size) * KB))
        self.end_headers()
        try:
            self.wfile.write(name.encode().ljust(int(size) * KB, b"\0"))
        except OSError:
            pass  # yt-dlp hangs up on a file that is too big

    def log_message(self, *_):
        pass


class InstagramIE(instagram.InstagramIE):
    """The real extractor; only its requests are answered here."""

    _can_impersonate = True
    _lsd_token = "token"
    post: dict[str, Any] = {}

    def _download_json(self, url, *_, **__):
        return {"data": {"xig_polaris_media": {"if_not_gated_logged_out": self.post}}} if "graphql" in url else {}


class OfflineYDL(yt_dlp.YoutubeDL):
    def __init__(self, params):
        super().__init__(params, auto_init=False)
        self.add_info_extractor(InstagramIE())


class Telegram(BaseRequest):
    """Telegram's side: remembers every message as ([kinds of files in it], caption)."""

    read_timeout = 5

    def __init__(self):
        self.sent: list[tuple[list[str], Any]] = []

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def do_request(self, url, method, request_data=None, **_):
        fields, files = request_data.json_parameters, request_data.multipart_data or {}
        kinds, caption = [url.rsplit("/send", 1)[1].lower()], fields.get("caption")
        if kinds == ["mediagroup"]:
            media = json.loads(fields["media"])
            if any(m.get("media", "").removeprefix("attach://") not in files for m in media):
                return 400, b'{"ok": false, "description": "Can\'t parse inputmedia: media not found"}'
            kinds, caption = [m["type"] for m in media], media[0].get("caption")
        self.sent.append((kinds, caption))
        file = {"file_id": "new", "file_unique_id": "new", "width": 1, "height": 1, "duration": 1}
        messages = [
            {"message_id": 7 + i, "date": 0, "chat": {"id": 1, "type": "private"}, kind: [file] if kind == "photo" else file}
            for i, kind in enumerate(kinds)
        ]
        return 200, json.dumps({"ok": True, "result": messages if len(kinds) > 1 else messages[0]}).encode()


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Media)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"

    def pictures(code: str) -> dict[str, Any]:
        """The whole picture comes first; shrunk and cropped copies follow."""
        copies = ("whole", "p720x720", "p240x240", "c0.135.1080.1080a_s1080x1080", "c0.135.1080.1080a_s150x150")
        return {"candidates": [{"url": f"{base}/9/{code}.jpg?stp={copy}"} for copy in copies]}

    def photo(code: str) -> dict[str, Any]:
        return {"pk": instagram._id_to_pk(code), "image_versions2": pictures(code)}

    def video(code: str, **size_kb: int) -> dict[str, Any]:
        """size_kb: p1080=3000 — a 1080x1920 file of 3000 KB."""
        return {**photo(code), "video_versions": [
            {"url": f"{base}/{kb}/{code}-{name}.mp4", "id": name, "width": int(name[1:]), "height": int(name[1:]) * 16 // 9}
            for name, kb in size_kb.items()
        ]}

    def download(*media: dict[str, Any], link: str = "p", **settings: Any) -> Any:
        """Names of the files that came out for a post of these media, or the error."""
        InstagramIE.post = media[0] if len(media) == 1 else {"pk": 1, "carousel_media": list(media)}
        run = load(
            "_download_media_with_cookie", YoutubeDL=OfflineYDL, MAX_SIZE_MB=1, MAX_DOWNLOAD_SEC=60,
            MAX_DURATION_SEC=600, MAX_ITEMS_PER_LINK=10, MERGE_OUTPUT_FORMAT="mp4",
            IMPERSONATE_TARGET="", _impersonate_available_at_runtime=lambda: False, _normalize_downloaded_files=lambda files: files,
            _stream_kinds_for_file=lambda path: (path.suffix == ".mp4", False),
            **{"VIDEO_FORMAT": "best", "INSTAGRAM_VIDEO_FORMAT": "best[ext=mp4]/best", **settings},
        )["_download_media_with_cookie"]
        with tempfile.TemporaryDirectory() as tmp:
            try:
                files = run(f"https://www.instagram.com/{link}/A1/", Path(tmp), cookiefile=None, site="instagram")["files"]
                return [Path(file).read_bytes().rstrip(b"\0").decode() for file in files]
            except yt_dlp.utils.YoutubeDLError as exc:
                return f"{type(exc).__name__}: {exc}"

    def send(*suffixes: str, file_id: str | None = None) -> Any:
        """How files with an ad under them are sent: the messages, id of the one with the ad, ids of the files."""
        telegram = Telegram()
        bot = Bot("1:token", request=telegram, get_updates_request=telegram)
        message = Message(1, datetime.now(), Chat(1, "private"))
        message.set_bot(bot)
        with tempfile.TemporaryDirectory() as tmp:
            run = load(
                "send_cache_entry", _cache_dir_for_key=lambda _: Path(tmp), _write_cache_entry=lambda _: None,
                _video_upload_kwargs=lambda _: {}, _build_ad_caption=None, _build_ad_video_caption=lambda: ("ad", "HTML"),
            )["send_cache_entry"]
            items = []
            for number, suffix in enumerate(suffixes):
                Path(tmp, f"{number}{suffix}").write_bytes(b"x")
                items.append({
                    "kind": "photo" if suffix == ".jpg" else "video",
                    "local_filename": f"{number}{suffix}", "tg_file_id": file_id,
                })
            message_id = asyncio.run(run(
                Update(1, message=message), SimpleNamespace(bot=bot), {"key": "k", "items": items}, video_caption="ad",
            ))
        return telegram.sent, message_id, [item["tg_file_id"] for item in items]

    whole = "{}.jpg?stp=whole".format
    cases = {
        "a photo: the whole picture in full size": (download(photo("A1")), [whole("A1")]),
        "a carousel of photos and videos: everything, in the order of the post": (
            download(photo("C1"), video("A1", p720=500), photo("B1")), [whole("C1"), "A1-p720.mp4", whole("B1")]),
        "a video over the limit steps down, the photo next to it stays": (
            download(photo("B1"), video("A1", p480=700, p1080=3000)), [whole("B1"), "A1-p480.mp4"]),
        "photos do not depend on the format setting": (
            download(photo("A1"), INSTAGRAM_VIDEO_FORMAT="best[ext=mp4]"), [whole("A1")]),
        "a reel without a file: an error, not its cover": (type(download(photo("A1"), link="reel")), str),
        "a photo with an ad is sent as a photo": (send(".jpg"), ([(["photo"], "ad")], 7, ["new"])),
        "the same photo sent again by its id": (send(".jpg", file_id="id"), ([(["photo"], "ad")], 7, ["new"])),
        "a video with an ad is still sent as a video": (send(".mp4"), ([(["video"], "ad")], 7, ["new"])),
        "a carousel is one album": (send(".jpg", ".mp4"), ([(["photo", "video"], "ad")], 7, ["new", "new"])),
    }
    failures = 0
    for name, (got, expected) in cases.items():
        ok = got == expected
        failures += not ok
        print("OK  " if ok else "FAIL", name, "" if ok else f"\n       expected {expected}\n       got      {got}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
