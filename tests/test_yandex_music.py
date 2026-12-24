"""
Offline checks for the links to Yandex Music in main.py — no network.

yt-dlp cannot open albums and playlists of Yandex, so the bot takes them, like single tracks, through the library.
Of a long album only the first MAX_ITEMS_PER_LINK tracks are sent; audiobooks and podcasts are albums too, so chapters
over the limit of duration are refused, as in the playlists of other sites.

The real library; only its requests are answered here.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import requests

from offline_bot import OfflineYDL, Taken, offline_bot

SITE = "https://music.yandex.ru"
NAMESAKE = {"title": "Song"}
LONG_NAME = "Симфонический оркестр " * 12


def track(number: int, minutes: int = 3, **more: Any) -> dict[str, Any]:
    return {
        "id": str(number), "title": f"Song {number}", "artists": [{"id": 1, "name": "Band"}], "available": True,
        "durationMs": minutes * 60_000, **more,
    }


TRACKS = {
    number: track(number, **more) for number, more in {
        **{number: {} for number in range(1, 31)},
        40: {"minutes": 45}, 41: {"available": False}, 42: NAMESAKE, 43: NAMESAKE, 44: {"title": LONG_NAME}, 45: {}, 46: {},
    }.items()
}
ALBUMS = {
    1: [[1, 2], [3]],  # two discs
    2: [range(1, 31)],
    3: [[1, 40]],
    4: [[1, 41, 2]],
    5: [[42, 43]],
    6: [[44]],
    7: [[1, 45, 2]],
    8: [[45]],
}
PLAYLISTS = {
    "/users/some.one/playlists/1000": [3, 1],
    "/users/some.one/playlists/3": [*[41] * 15, *range(1, 31), *[30] * 3000],  # the oldest tracks are closed
    "/playlist/lk.0-1": [2, 5],
    "/users/the.bot/playlists/1001": [4],
    "/playlist/closed.0-1": [4],
    "/users/some.one/playlists/7": [4],
}
# Yandex opens closed playlists to their owner, and the owner of the token is one too
VISIBILITY = {"/users/the.bot/playlists/1001": "private", "/playlist/closed.0-1": "private", "/users/some.one/playlists/7": None}
BROKEN = 45  # Yandex gives the track, but not its file
POOR = 46  # has no 320 kbit/s


class Yandex:
    """Answers the library in place of Yandex and remembers what was asked for."""

    asked: list[str] = []
    most_tracks = 0  # asked for at once

    @classmethod
    def request(cls, method: str, url: str, data: Any = None, **_: Any) -> Any:
        path = re.sub(r"^https://api\.music\.yandex\.net", "", url)
        cls.asked.append(path)
        status, body = 200, None
        if path == "/account/status":
            body = {"account": {"uid": 1, "now": "", "serviceAvailable": True}, "permissions": None}
        elif path == "/tracks":
            cls.most_tracks = max(cls.most_tracks, len(data["track-ids"]))
            body = [TRACKS[int(str(track_id).split(":")[0])] for track_id in data["track-ids"]]
        elif m := re.fullmatch(r"/albums/(\d+)/with-tracks", path):
            discs = ALBUMS.get(int(m[1]))
            body = discs and {"id": int(m[1]), "title": "Album", "volumes": [[TRACKS[n] for n in disc] for disc in discs]}
        elif path in PLAYLISTS:
            body = {"kind": 1000, "title": "Mine", "visibility": VISIBILITY.get(path, "public"), "tracks": [
                {"id": n, "albumId": 1, "timestamp": ""} for n in PLAYLISTS[path]]}
        elif m := re.fullmatch(r"/tracks/(\d+)/download-info", path):
            body = [] if int(m[1]) == BROKEN else [{
                "codec": "mp3", "gain": False, "preview": False, "direct": False,
                "bitrateInKbps": 192 if int(m[1]) == POOR else 320,
                "downloadInfoUrl": f"https://storage/{m[1]}"}]
        elif path.startswith("https://storage/"):
            number = path.rsplit("/")[-1]
            xml = f"<download-info><host>file</host><path>/{number}</path><ts>1</ts><s>s</s></download-info>"
            return SimpleNamespace(status_code=200, content=xml.encode())
        elif path.startswith("https://file/"):
            return SimpleNamespace(status_code=200, content=b"sound of " + path.rsplit("/")[-1].encode())
        if body is None:
            status, body = 404, {"name": "not-found", "message": "Not found"}
        return SimpleNamespace(status_code=status, content=json.dumps({"result": body}).encode())


def main() -> int:
    requests.request = Yandex.request
    OfflineYDL.short_links = {}
    main_py = offline_bot("download_audio_with_fallback", YA_TOKEN="token", YA_PROXY="", RU_PROXY="")

    def sent(link: str, names: bool = False) -> Any:
        """Tracks that come after the link: the title and the sound of each, or the name of its file; or why there are none."""
        Yandex.asked = []
        with tempfile.TemporaryDirectory() as tmp:
            try:
                result = main_py["download_audio_with_fallback"](SITE + link, Path(tmp))
            except Taken:
                return "left to yt-dlp"
            except Exception as exc:
                return str(exc)
            if names:
                return [Path(f).name for f in result["files"]]
            meta = {m["filename"]: m for m in result["file_meta"]}
            return [(meta[Path(f).name]["title"], Path(f).read_text()) for f in result["files"]]

    def songs(*numbers: int) -> list[tuple[str, str]]:
        return [(TRACKS[n]["title"], f"sound of {n}") for n in numbers]

    def files_asked(link: str) -> int:
        sent(link)
        return sum(path.startswith("https://file/") for path in Yandex.asked)

    too_long = "Трек слишком длинный. Максимальная длительность 10 минут."
    unsupported = "Неподдерживаемая ссылка, пришлите ссылку на видео или музыку."
    failed = "Не удалось загрузить музыку."
    cases = {
        "a track": (sent("/album/12/track/2"), songs(2)),
        "a track without the best quality": (sent("/track/46"), songs(46)),
        "a track without its album": (sent("/track/2?utm_source=web"), songs(2)),
        "the file of a single track is named after the song": (sent("/track/2", names=True), ["Band - Song 2.mp3"]),
        "a single long track is still given": (sent("/track/40"), songs(40)),
        "an album: the tracks of all its discs in order": (sent("/album/1"), songs(1, 2, 3)),
        "an album with parameters in the link": (sent("/album/1?utm_source=desktop&utm_medium=copy_link"), songs(1, 2, 3)),
        "a long album: the first ten": (sent("/album/2"), songs(*range(1, 11))),
        "the rest of a long album is not downloaded": (files_asked("/album/2"), 10),
        "a playlist of a user": (sent("/users/some.one/playlists/1000"), songs(3, 1)),
        "a playlist with closed tracks at its beginning: ten open ones": (
            sent("/users/some.one/playlists/3"), songs(*range(1, 11))),
        "a playlist of thousands: Yandex is asked about a hundred": (Yandex.most_tracks, 100),
        "a playlist by its new address": (sent("/playlists/lk.0-1?utm_source=web"), songs(2, 5)),
        "a closed playlist of the account that the bot uses": (sent("/users/the.bot/playlists/1001"), failed),
        "nothing more is asked about it": (Yandex.asked[-1], "/users/the.bot/playlists/1001"),
        "the same by its new address": (sent("/playlists/closed.0-1"), failed),
        "a playlist that does not say who may see it": (sent("/users/some.one/playlists/7"), failed),
        "an audiobook": (sent("/album/3"), too_long),
        "an audiobook: nothing is downloaded": (files_asked("/album/3"), 0),
        "a track closed by its owner is left out": (sent("/album/4"), songs(1, 2)),
        "a track that did not download is left out": (sent("/album/7"), songs(1, 2)),
        "nothing downloaded: yt-dlp gets its try": (sent("/album/8"), "left to yt-dlp"),
        "two songs of the same name": (sent("/album/5"), songs(42, 43)),
        "a very long name": (sent("/track/44"), songs(44)),
        "an artist: refused without a request": ((sent("/artist/1"), Yandex.asked), (unsupported, [])),
        "a deleted album is not called unsupported": (sent("/album/9"), "left to yt-dlp"),
    }
    failures = 0
    for name, (got, expected) in cases.items():
        ok = got == expected
        failures += not ok
        print("OK  " if ok else "FAIL", name, "" if ok else f"\n       expected {expected}\n       got      {got}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
