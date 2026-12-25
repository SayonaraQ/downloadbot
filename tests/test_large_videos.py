"""
Offline checks for sending large videos in main.py — no network.

Telegram looks into the videos of bots for the size of the picture, the length and a preview only up to 10 MB.
About a larger one it writes down what the bot tells, and shows an empty square of 0 seconds if told nothing.

Real ffmpeg and real python-telegram-bot; only the answers of Telegram are made up, as they were on 2026-12-25.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import asyncio
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from telegram import Bot, Chat, Message, Update
from telegram.request import BaseRequest

from main_parts import load

MB = 1_000_000
PARSED_UP_TO = 10 * 1024 * 1024


class Telegram(BaseRequest):
    """Telegram's side: remembers what the chat shows about every video."""

    read_timeout = 5

    def __init__(self, refuses_albums: bool):
        self.refuses_albums = refuses_albums
        self.shown: list[str] = []
        self.pictures: list[bytes] = []

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    def look(self, told: dict[str, Any], video: bytes | None, files: dict[str, Any]) -> dict[str, Any]:
        width, height, duration, preview = (told.get(name) for name in ("width", "height", "duration", "thumbnail"))
        if video is None:
            self.shown.append("known already" + ", told again" * bool(width or preview))
        elif len(video) <= PARSED_UP_TO:
            self.shown.append("looks itself" + ", the preview was made in vain" * bool(preview))
        else:
            picture = "no preview"
            if preview:
                self.pictures.append(files[preview.removeprefix("attach://")][1])
                picture = "preview " + jpeg_size(self.pictures[-1])
            self.shown.append(f"{width or 320}x{height or 320}, {duration or 0} s, {picture}")
        return {"video": {"file_id": f"id{len(self.shown)}", "file_unique_id": "u", "width": 1, "height": 1, "duration": 1}}

    async def do_request(self, url, method, request_data=None, **_):
        fields, files = request_data.parameters, request_data.multipart_data or {}
        if url.endswith("/sendMediaGroup"):
            if self.refuses_albums:
                return 413, json.dumps({"ok": False, "description": "Request Entity Too Large"}).encode()
            media = [(told, files[told["media"].removeprefix("attach://")][1]) for told in fields["media"]]
        else:
            media = [(fields, files["video"][1] if "video" in files else None)]
        messages = [{"message_id": 1, "date": 0, "chat": {"id": 1, "type": "private"}, **self.look(*one, files)} for one in media]
        return 200, json.dumps({"ok": True, "result": messages if url.endswith("Group") else messages[0]}).encode()


def jpeg_size(picture: bytes) -> str:
    """Telegram takes a JPEG of up to 200 kB."""
    if not picture.startswith(b"\xff\xd8\xff") or len(picture) >= 200_000:
        return f"refused: {len(picture)} bytes, {picture[:4]!r}"
    frame = picture.index(b"\xff\xc0")
    height, width = struct.unpack(">HH", picture[frame + 5:frame + 9])
    return f"{width}x{height}"


def ffmpeg(*args: Any, **more: Any) -> bytes:
    return subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True, stdout=subprocess.PIPE, **more).stdout


def main() -> int:
    in_the_way: set[str] = set()  # programs that the bot waited for with everything else standing still

    def run_program(command: list[str], **more: Any) -> Any:
        name = Path(command[0]).name
        if threading.current_thread() is threading.main_thread():
            in_the_way.add(name)
        if name in trouble:
            raise trouble[name]
        return subprocess.run(command, **more)

    hangs = subprocess.TimeoutExpired("", 30)
    trouble: dict[str, Exception] = {}
    folder = Path(tempfile.mkdtemp())
    source = "testsrc2=size=640x360:rate=10:duration=4"

    def clip(name: str, *args: Any, size: int = 11 * MB, source: Any = source) -> str:
        """A video of four seconds, 640x360, with an empty box after it, which makes the file as large as wanted."""
        path = folder / name
        where = ["-f", "lavfi", "-i", source] if isinstance(source, str) else source
        ffmpeg(*where, *(args or ("-pix_fmt", "yuv420p")), "-movflags", "+faststart", path)
        with path.open("ab") as f:
            f.write(struct.pack(">I", size - f.tell()) + b"free")
            f.truncate(size)
        return name

    def send(*names: str, ad: bool = True, inline: bool = False, refuses_albums: bool = False, again: bool = False) -> Any:
        """What the chat shows after the files are sent."""
        telegram = Telegram(refuses_albums)
        bot = Bot("1:token", request=telegram, get_updates_request=telegram)
        message = Message(1, datetime.now(), Chat(1, "private"))
        message.set_bot(bot)
        main_py = load(
            "send_cache_entry", "_upload_inline_cache_item", _cache_dir_for_key=lambda _: folder, _write_cache_entry=lambda _: None,
            _build_ad_caption=None, _build_ad_video_caption=lambda: ("ad", "HTML"),
            subprocess=SimpleNamespace(**{**vars(subprocess), "run": run_program}),
        )
        context = SimpleNamespace(bot=bot)
        entry = {"key": "k", "items": [{"kind": "video", "local_filename": name, "tg_file_id": None} for name in names]}

        async def go() -> None:
            for _ in range(1 + again):
                if inline:
                    await main_py["_upload_inline_cache_item"](context, chat_id=1, kind="video", path=folder / names[0])
                else:
                    await main_py["send_cache_entry"](
                        Update(1, message=message), context, entry, video_caption="ad" if ad else None)

        asyncio.run(go())
        picture[:] = telegram.pictures
        return telegram.shown if len(telegram.shown) > 1 else telegram.shown[0]

    picture: list[bytes] = []
    large, small = clip("large.mp4"), clip("small.mp4", size=9 * MB)
    turned = clip("turned.mp4", "-c", "copy", source=["-display_rotation", 90, "-i", folder / small])
    upside_down = clip("upside_down.mp4", "-c", "copy", source=["-display_rotation", 180, "-i", folder / small])
    dark = clip("dark.mp4", "-vf", "drawbox=enable='gte(t,0.5)':color=white:t=fill", "-pix_fmt", "yuv420p",
                source="color=black:size=640x360:rate=10:duration=4")
    short = clip("short.mp4", source="testsrc2=size=640x360:rate=10:duration=0.6")
    big_picture = clip("big_picture.mp4", source="testsrc2=size=1080x1920:rate=10:duration=4")
    damaged = clip("damaged.mp4")
    with (folder / damaged).open("r+b") as f:
        start = f.read().index(b"mdat") + 4
        f.seek(start)
        f.write(bytes((folder / small).stat().st_size // 100))  # the description is whole, the pictures are not
    not_a_video = "not_a_video.mp4"
    (folder / not_a_video).write_bytes(bytes(11 * MB))

    whole = "640x360, 4 s, preview 320x180"
    cases = {
        "a large video with an ad under it": (send(large), whole),
        "a large video without an ad": (send(large, ad=False), whole),
        "an album of large videos": (send(large, large), [whole] * 2),
        "the album is too big and they go one by one": (send(large, large, refuses_albums=True), [whole] * 2),
        "a large video for the inline mode": (send(large, inline=True), whole),
        "the same video again: Telegram has it already": (send(large, again=True), [whole, "known already"]),
        "a video from a phone held upright": (send(turned), "360x640, 4 s, preview 180x320"),
        "a video from a phone held upside down": (send(upside_down), whole),
        "a vertical video": (send(big_picture), "1080x1920, 4 s, preview 180x320"),
        "a small video: Telegram makes the preview itself": (send(small), "looks itself"),
        "a video that begins with darkness": (send(dark), whole),
        "its preview is not dark": (
            ffmpeg("-i", "-", "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "gray", "-", input=picture[0])[0] > 200
            if picture else "no preview", True),
        "a video shorter than a second": (send(short), "640x360, 1 s, no preview"),
        "the same in an album": (send(large, short), [whole, "640x360, 1 s, no preview"]),
        "a damaged video: it is sent without a preview": (send(damaged), "640x360, 4 s, no preview"),
        "not a video at all: it is sent as it is": (send(not_a_video), "320x320, 0 s, no preview"),
    }
    trouble["ffmpeg"] = hangs
    cases["the preview takes too long: the video is sent without it"] = (send(large), "640x360, 4 s, no preview")
    trouble["ffmpeg"] = FileNotFoundError("ffmpeg")
    cases["there is nothing to make a preview with"] = (send(large), "640x360, 4 s, no preview")
    trouble["ffprobe"] = hangs
    cases["the file cannot be looked into: it is sent as it is"] = (send(large), "320x320, 0 s, no preview")
    path, os.environ["PATH"] = os.environ["PATH"], ""
    cases["no ffmpeg on the server: the video is sent as it is"] = (send(large), "320x320, 0 s, no preview")
    os.environ["PATH"] = path
    cases["the bot answers others meanwhile"] = (in_the_way, set())

    failures = 0
    for name, (got, expected) in cases.items():
        ok = got == expected
        failures += not ok
        print("OK  " if ok else "FAIL", name, "" if ok else f"\n       expected {expected}\n       got      {got}")
    for file in folder.iterdir():
        file.unlink()
    folder.rmdir()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
