"""
Offline checks for posts of Instagram, TikTok and VK in main.py — no outside network.

A photo post and a post of photos and videos must come out whole, in the order of the post,
photos in full size, and reach the chat as one album, or several if there are more than ten of them.
Real yt-dlp with its real extractors and real python-telegram-bot: only the answers of Instagram, TikTok, VK
and Telegram are made up (same shape as the real ones), media are served by a local HTTP server.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import asyncio
import html
import io
import json
import sys
import tempfile
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import yt_dlp
from telegram import Bot, Chat, Message, Update
from telegram.error import TelegramError
from telegram.request import BaseRequest
from yt_dlp.extractor import instagram, tiktok, vk
from yt_dlp.networking import Response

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
    tiktok_page = ""
    vk_post = ""  # the page of the post -1_2, the only one there is
    vk_videos: dict[str, tuple[str, str | None]] = {}  # id: address of the file, the key it opens with

    def __init__(self, params):
        super().__init__(params, auto_init=False)
        for extractor in (InstagramIE, tiktok.TikTokIE, tiktok.TikTokVMIE, vk.VKIE, vk.VKWallPostIE):
            self.add_info_extractor(extractor())

    def to_stderr(self, *_, **__):
        pass  # the errors expected here are compared, not read

    def _vk_answer(self, path: str, asked: dict[str, str]) -> list[Any]:
        """VK's side: a refusal is an answer number 8."""
        if path == "/wkview.php":
            return ["0", [False, self.vk_post]] if asked["w"] == "wall-1_2" and self.vk_post else ["8", ['"Post not found"']]
        address, key = self.vk_videos[asked["video"]]
        if key != asked.get("list"):
            return ["8", ['"Access restricted"']]
        return ["0", ["", "", {"mvData": {"title": "Video", "duration": 5}, "player": {"params": [{"url720": address}]}}]]

    def urlopen(self, req):
        """TikTok's side: a short link leads to a photo post, any other one has the same page."""
        url = req if isinstance(req, str) else req.url
        if "//vk.com/" in url:
            answer = {"payload": self._vk_answer(urlsplit(url).path, dict(parse_qsl(req.data.decode())))}
            return Response(io.BytesIO(json.dumps(answer).encode()), url, {"Content-Type": "application/json"})
        if "tiktok.com/" not in url:
            return super().urlopen(req)
        final = "https://www.tiktok.com/@someone/photo/1?_r=1" if "//vt." in url else url
        return Response(io.BytesIO(self.tiktok_page.encode()), final, {"Content-Type": "text/html"})


class Telegram(BaseRequest):
    """Telegram's side: remembers every message as ([kinds of files in it], caption)."""

    read_timeout = 5

    def __init__(self, refusals: dict[int, tuple[int, dict[str, Any]]]):
        self.sent: list[tuple[list[str], Any]] = []
        self.refusals = refusals  # number of the request: HTTP status and "parameters" of the answer
        self.requests = 0

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def do_request(self, url, method, request_data=None, **_):
        self.requests += 1
        if self.requests in self.refusals:
            status, parameters = self.refusals[self.requests]
            return status, json.dumps({"ok": False, "description": "refused", "parameters": parameters}).encode()
        fields, files = request_data.json_parameters, request_data.multipart_data or {}
        kind = url.rsplit("/send", 1)[1].lower()
        if kind == "mediagroup":
            media = json.loads(fields["media"])
            if not 2 <= len(media) <= 10:
                return 400, b'{"ok": false, "description": "Bad Request: wrong number of files in an album"}'
            media = [(m["type"], m["media"], m.get("caption")) for m in media]
        else:
            media = [(kind, fields.get(kind, f"attach://{kind}"), fields.get("caption"))]
        messages = []
        for number, (kind, source, _) in enumerate(media):
            name = source.removeprefix("attach://")
            if name != source and name not in files:
                return 400, b'{"ok": false, "description": "Can\'t parse inputmedia: media not found"}'
            # A file gets an id that tells its content, so a mix-up is seen.
            file_id = source if name == source else files[name][1].decode()
            file = {"file_id": file_id, "file_unique_id": file_id, "width": 1, "height": 1, "duration": 1}
            messages.append({
                "message_id": 100 * len(self.sent) + 100 + number, "date": 0, "chat": {"id": 1, "type": "private"},
                kind: [file] if kind == "photo" else file,
            })
        self.sent.append(([kind for kind, *_ in media], media[0][2]))
        return 200, json.dumps({"ok": True, "result": messages if len(media) > 1 else messages[0]}).encode()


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
        """Names of the files that came out for an Instagram post of these media, or the error."""
        InstagramIE.post = media[0] if len(media) == 1 else {"pk": 1, "carousel_media": list(media)}
        return fetch(f"https://www.instagram.com/{link}/A1/", "instagram", **settings)

    def tiktok_post(link: str, *photos: str, status: int = 0, **post: Any) -> Any:
        """The same for a TikTok post of these photos. Every photo is told with two addresses, as in the real page."""
        images = [{"imageURL": {"urlList": [f"{base}/9/{name}", f"{base}/9/{name}-mirror"]}} for name in photos]
        if images:
            post |= {"imagePost": {"images": images}, "video": {"id": "1", "duration": 0, "playAddr": ""}}
        detail = {"statusCode": status, "itemInfo": {"itemStruct": {"id": "1", "desc": "", **post}}}
        page = json.dumps({"__DEFAULT_SCOPE__": {"webapp.video-detail": detail}})
        OfflineYDL.tiktok_page = f'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">{page}</script>'
        return fetch(link, "tiktok")

    def vk_photo(name: str) -> dict[str, Any]:
        """The sizes are not in order, and some copies are cropped."""
        sizes = {"s": (75, 56), "x": (604, 453), "w": (2560, 1920), "r": (510, 340), "y": (807, 605)}
        return {"type": "photo", "photo": {"owner_id": -1, "id": 9, "access_key": "9f", "sizes": [
            {"type": size, "width": width, "height": height, "url": f"{base}/9/{name}-{size}"}
            for size, (width, height) in sizes.items()
        ]}}

    def vk_video(number: int, key: str | None = None, kind: str = "video") -> dict[str, Any]:
        OfflineYDL.vk_videos[f"-1_{number}"] = f"{base}/9/video{number}", key
        return {"type": kind, kind: {"owner_id": -1, "id": number, "duration": 5} | ({"access_key": key} if key else {})}

    def vk_post(*blocks: list[dict[str, Any]], link: str = "wall-1_2") -> Any:
        """The same for a VK post. Every block is what is attached; a repost has two: its own and of the original post."""
        body = "".join(
            '<div class="PostContentContainer" data-exec="%s"></div>'
            % html.escape(json.dumps({"PostContentContainer/init": {"item": {"attachments": block}}}).replace("/", r"\/"))
            for block in blocks
        )
        comment = '<a href="/video-7_7" data-video="-7_7" data-exec="{&quot;Reply&quot;:1}">a video in a comment</a>'
        OfflineYDL.vk_post = body and f'<div id="wl_post"><div id="wl_post_body">{body}</div>{comment}</div>'
        return fetch(f"https://vk.com/{link}", "vk")

    vk_music = {"type": "audio", "audio": {"owner_id": -1, "id": 8, "title": "Song", "url": ""}}
    vk_link = {"type": "link", "link": {"url": "https://example.com", "photo": vk_photo("preview")["photo"]}}

    def fetch(url: str, site: str, **settings: Any) -> Any:
        run = load(
            "_download_media_with_cookie", YoutubeDL=OfflineYDL, MAX_SIZE_MB=1, MAX_DOWNLOAD_SEC=60,
            MAX_DURATION_SEC=600, MAX_ITEMS_PER_LINK=10, MERGE_OUTPUT_FORMAT="mp4",
            IMPERSONATE_TARGET="", _impersonate_available_at_runtime=lambda: False, _normalize_downloaded_files=lambda files: files,
            _stream_kinds_for_file=lambda path: (path.suffix == ".mp4", False),
            **{"VIDEO_FORMAT": "best", "INSTAGRAM_VIDEO_FORMAT": "best[ext=mp4]/best", **settings},
        )["_download_media_with_cookie"]
        with tempfile.TemporaryDirectory() as tmp:
            try:
                files = run(url, Path(tmp), cookiefile=None, site=site)["files"]
                return [Path(file).read_bytes().rstrip(b"\0").decode() for file in files]
            except (yt_dlp.utils.YoutubeDLError, OSError) as exc:
                return f"{type(exc).__name__}: {exc}"

    def keep(url: str, count: int) -> list[str]:
        """Names of the files that are left for sending if so many were downloaded from the link."""

        def fetched(_url, workdir, *_):
            files = [workdir / f"{number:02}.jpg" for number in range(count)]
            for file in files:
                file.touch()
            return {"files": files}

        with tempfile.TemporaryDirectory() as tmp:
            entry = asyncio.run(load(
                "_get_or_download_media_entry", download_media_with_fallback=fetched, MAX_ITEMS_PER_LINK=10,
                CACHE_TTL_SECONDS=1, _cache_dir_for_key=lambda _: Path(tmp), _cache_key=lambda _: "key",
                _cache_index={}, _cache_count=lambda *_: None, _get_or_create_lock=lambda _: asyncio.Lock(),
                _write_cache_entry=lambda _: None, _purge_cache_entry=lambda _: None,
                _metrics_inc=lambda *_: None, _metrics_observe=lambda *_: None,
            )["_get_or_download_media_entry"](url, requester_id=None))
        return [item["local_filename"] for item in entry["items"]]

    def send(*suffixes: str, by_id: bool = False, **refusals: tuple[int, dict[str, Any]]) -> Any:
        """How files with an ad under them are sent: the messages, id of the one with the ad, ids of the files, waits.

        refusals: request2=(429, {"retry_after": 30}) — Telegram refuses the second request.
        """
        telegram = Telegram({int(name.removeprefix("request")): answer for name, answer in refusals.items()})
        bot = Bot("1:token", request=telegram, get_updates_request=telegram)
        message = Message(1, datetime.now(), Chat(1, "private"))
        message.set_bot(bot)
        waits: list[float] = []

        async def sleep(seconds: float) -> None:
            waits.append(seconds)

        with tempfile.TemporaryDirectory() as tmp:
            run = load(
                "send_cache_entry", _cache_dir_for_key=lambda _: Path(tmp), _write_cache_entry=lambda _: None,
                _video_upload_kwargs=lambda _: {}, _build_ad_caption=None, _build_ad_video_caption=lambda: ("ad", "HTML"),
                asyncio=SimpleNamespace(sleep=sleep, to_thread=asyncio.to_thread),
            )["send_cache_entry"]
            items = []
            for number, suffix in enumerate(suffixes):
                Path(tmp, f"{number}{suffix}").write_text(f"id{number}")
                items.append({
                    "kind": "photo" if suffix == ".jpg" else "video",
                    "local_filename": f"{number}{suffix}", "tg_file_id": f"id{number}" if by_id else None,
                })
            try:
                message_id = asyncio.run(run(
                    Update(1, message=message), SimpleNamespace(bot=bot), {"key": "k", "items": items}, video_caption="ad",
                ))
            except TelegramError as exc:
                return telegram.sent, f"{type(exc).__name__}: {exc}", [], waits
        return telegram.sent, message_id, [item["tg_file_id"] for item in items], waits

    whole = "{}.jpg?stp=whole".format
    long_post = [f"{letter}1" for letter in "LKJIHGFEDCBA"]
    longest_tiktok = [f"p{number}" for number in range(35, 0, -1)]

    def ids(count: int) -> list[str]:
        return [f"id{number}" for number in range(count)]

    def refused(seconds: int) -> str:
        return f"RetryAfter: Flood control exceeded. Retry in {seconds} seconds"

    cases = {
        "a photo: the whole picture in full size": (download(photo("A1")), [whole("A1")]),
        "a carousel of photos and videos: everything, in the order of the post": (
            download(photo("C1"), video("A1", p720=500), photo("B1")), [whole("C1"), "A1-p720.mp4", whole("B1")]),
        "a video over the limit steps down, the photo next to it stays": (
            download(photo("B1"), video("A1", p480=700, p1080=3000)), [whole("B1"), "A1-p480.mp4"]),
        "photos do not depend on the format setting": (
            download(photo("A1"), INSTAGRAM_VIDEO_FORMAT="best[ext=mp4]"), [whole("A1")]),
        "a reel without a file: an error, not its cover": (type(download(photo("A1"), link="reel")), str),
        "a post of twelve: every item, in the order of the post": (
            download(*map(photo, long_post)), [whole(code) for code in long_post]),
        "a post of twelve: nothing is cut off before sending": (len(keep("https://www.instagram.com/p/A1/", 12)), 12),
        "a shared link to a post of twelve: the same": (len(keep("https://www.instagram.com/share/A1/", 12)), 12),
        "stories are still limited by the setting": (len(keep("https://www.instagram.com/stories/someone/", 12)), 10),
        "a TikTok photo post: every photo, in the order of the post": (
            tiktok_post("https://www.tiktok.com/@someone/photo/1", "C", "A", "B"), ["C", "A", "B"]),
        "the same by a short link, as many as TikTok allows": (
            tiktok_post("https://vt.tiktok.com/ZS1/", *longest_tiktok), longest_tiktok),
        "nothing of it is cut off before sending": (
            [len(keep(f"https://{link}/", 35)) for link in ("vt.tiktok.com/ZS1", "www.tiktok.com/t/ZS1", "www.tiktok.com/@a/photo/1")],
            [35] * 3),
        "a TikTok video is still a video": (
            tiktok_post("https://www.tiktok.com/@someone/video/1", video={"playAddr": f"{base}/9/video", "duration": 5}), ["video"]),
        "a photo link that has a video behind it": (
            tiktok_post("https://www.tiktok.com/@someone/photo/1", video={"playAddr": f"{base}/9/video", "duration": 5}), ["video"]),
        "a photo post for friends only: an error that tells why": (
            "do not have permission" in str(tiktok_post("https://www.tiktok.com/@someone/photo/1", "A", status=10222)), True),
        "a VK post with photos and videos: everything, in the order of the post, photos in full size": (
            vk_post([vk_photo("C"), vk_video(5), vk_photo("A"), vk_photo("B")]), ["C-w", "video5", "A-w", "B-w"]),
        "a video of a VK post that opens only with the key from it": (vk_post([vk_video(5, key="5f")]), ["video5"]),
        "a clip in a VK post": (vk_post([vk_video(6, kind="clip")]), ["video6"]),
        "a VK repost: what was added to it, then the original post": (
            vk_post([vk_photo("A")], [vk_video(5), vk_photo("B")]), ["A-w", "video5", "B-w"]),
        "a VK repost without a word: the original post": (vk_post(None, [vk_video(5)]), ["video5"]),
        "music and links of a VK post do not get in the way": (vk_post([vk_music, vk_link, vk_photo("A")]), ["A-w"]),
        "a VK post opened over the page of a community": (vk_post([vk_video(5)], link="club1?w=wall-1_2%2Fall"), ["video5"]),
        "a VK post that is gone: an error that tells why": ("Post not found" in str(vk_post()), True),
        "a VK video is still a video": (fetch("https://vk.com/video-1_5", "vk"), ["video5"]),
        "a photo with an ad is sent as a photo": (send(".jpg"), ([(["photo"], "ad")], 100, ["id0"], [])),
        "the same photo sent again by its id": (send(".jpg", by_id=True), ([(["photo"], "ad")], 100, ["id0"], [])),
        "a video with an ad is still sent as a video": (send(".mp4"), ([(["video"], "ad")], 100, ["id0"], [])),
        "a carousel is one album": (
            send(".jpg", ".mp4"), ([(["photo", "video"], "ad")], 100, ["id0", "id1"], [])),
        "ten are still one album": (send(*[".jpg"] * 10), ([(["photo"] * 10, "ad")], 100, ids(10), [])),
        "eleven are two albums, the ad is under the first": (
            send(*[".jpg"] * 11), ([(["photo"] * 6, "ad"), (["photo"] * 5, None)], 100, ids(11), [])),
        "twenty sent again by their ids": (
            send(*[".jpg"] * 20, by_id=True), ([(["photo"] * 10, "ad"), (["photo"] * 10, None)], 100, ids(20), [])),
        "Telegram asks to wait before the second album: it comes later, whole": (
            send(*[".jpg"] * 11, request2=(429, {"retry_after": 30})),
            ([(["photo"] * 6, "ad"), (["photo"] * 5, None)], 100, ids(11), [30.5])),
        "an album is too big and goes one by one, Telegram asks to wait: nothing is lost": (
            send(".mp4", ".mp4", request1=(413, {}), request3=(429, {"retry_after": 5})),
            ([(["video"], "ad"), (["video"], None)], 100, ids(2), [5.5])),
        "Telegram asks to wait twice: a minute at most for the whole post": (
            send(*[".jpg"] * 11, request1=(429, {"retry_after": 40}), request3=(429, {"retry_after": 40})),
            ([(["photo"] * 6, "ad")], refused(40), [], [40.5])),
        "Telegram asks to wait for an hour: no waiting, no more requests": (
            send(".jpg", ".jpg", request1=(429, {"retry_after": 3600})), ([], refused(3600), [], [])),
        "the same while files go one by one": (
            send(".mp4", ".mp4", request1=(413, {}), request2=(429, {"retry_after": 3600})), ([], refused(3600), [], [])),
    }
    failures = 0
    for name, (got, expected) in cases.items():
        ok = got == expected
        failures += not ok
        print("OK  " if ok else "FAIL", name, "" if ok else f"\n       expected {expected}\n       got      {got}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
