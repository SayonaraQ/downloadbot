"""
Offline checks for the links that the bot refuses in main.py — no network.

A page that is a stream of posts (a profile, a channel, a tag, a search) is not for the bot. It must refuse without
a request to the site, by a short link too: in a private chat it says so, in a group it keeps silent, as with links to
other sites. Single videos, posts, stories, tracks and playlists must still be taken, however their address is written,
and only the beginning of a long playlist is looked at.

Real yt-dlp with all its extractors: its first request to a site tells that the link was taken.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import asyncio
import io
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yt_dlp
from yt_dlp.extractor.common import InfoExtractor
from yt_dlp.networking import Response

from main_parts import load

REFUSAL = "Неподдерживаемая ссылка, пришлите ссылку на видео или музыку."
FIFTY = "https://www.youtube.com/playlist?list=fifty"

SHORT_LINKS = {
    "https://vm.tiktok.com/ZProfile/": "https://www.tiktok.com/@someone?_r=1",
    "https://vm.tiktok.com/ZVideo/": "https://www.tiktok.com/@someone/video/1?_r=1",
    "https://www.tiktok.com/t/ZPhoto/": "https://www.tiktok.com/@someone/photo/1?_r=1",
    "https://www.instagram.com/share/profile/": "https://www.instagram.com/someone/",
    "https://www.instagram.com/share/post/": "https://www.instagram.com/p/A1/",
    "https://vk.cc/profile": "https://vk.com/video/@someone",
    "https://vk.cc/video": "https://vk.com/video-1_2",
    "https://on.soundcloud.com/profile": "https://soundcloud.com/someone",
    "https://on.soundcloud.com/track": "https://soundcloud.com/someone/track",
}
STREAMS = [
    "https://www.tiktok.com/@some.one",
    "https://tiktok.com/@someone/?lang=en",
    "https://vm.tiktok.com/ZProfile/",
    "https://www.youtube.com/@someone",
    "https://youtube.com/@someone?si=abc",
    "https://m.youtube.com/@someone/shorts",
    "https://www.youtube.com/c/someone",
    "https://www.youtube.com/user/someone/videos",
    "https://www.youtube.com/channel/UC1234567890123456789012",
    "https://www.youtube.com/someone",
    "https://www.youtube.com/watchmojo/videos",
    "https://www.youtube.com/feed/trending",
    "https://www.youtube.com/hashtag/cats",
    "https://www.youtube.com/results?search_query=cats",
    "https://www.tiktok.com/tag/cats",
    "https://www.tiktok.com/music/original-sound-1",
    "https://www.instagram.com/explore/tags/cats/",
    "https://www.instagram.com/some.one/",
    "https://www.instagram.com/someone?igsh=abc",
    "https://www.instagram.com/share/profile/",
    "https://vk.com/someone",
    "https://vk.com/video/@someone",
    "https://vkvideo.ru/@someone/all",
    "https://vk.cc/profile",
]
STREAMS_IN_MUSIC = [
    "https://www.youtube.com/@someone",
    "https://soundcloud.com/someone",
    "https://soundcloud.com/someone/tracks",
    "https://on.soundcloud.com/profile",
    "https://music.yandex.ru/artist/1",
    "https://music.yandex.ru/artist/1/tracks",
    "https://music.yandex.ru/artist/1/albums",
]
SINGLE_AND_PLAYLISTS = [
    "https://www.tiktok.com/@someone/video/1?_r=1",
    "https://www.tiktok.com/@someone/photo/1",
    "https://tiktok.com/@someone/video/1",
    "https://vm.tiktok.com/ZVideo/",
    "https://www.tiktok.com/t/ZPhoto/",
    "https://www.youtube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com/watch?v=jNQXAC9IVRw&list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
    "https://youtu.be/jNQXAC9IVRw?si=abc",
    "https://www.youtube.com/shorts/jNQXAC9IVRw",
    "https://www.youtube.com/live/jNQXAC9IVRw",
    "https://www.youtube.com/embed/jNQXAC9IVRw",
    "https://www.youtube.com/?v=jNQXAC9IVRw",
    "https://www.youtube.com/clip/UgytZKpehg-hEMBSn3F4AaABCQ",
    "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
    "https://www.instagram.com/p/A1/",
    "https://www.instagram.com/reel/A1/?igsh=abc",
    "https://www.instagram.com/someone/reel/A1/",
    "https://m.instagram.com/reel/A1/",
    "https://www.instagram.com/stories/someone/",
    "https://www.instagram.com/stories/someone/1/",
    "https://www.instagram.com/share/post/",
    "https://vk.com/video-1_2",
    "https://vk.com/clip-1_2",
    "https://vk.com/wall-1_2",
    "https://vk.com/video/playlist/-1_2",
    "https://vk.com/video/@someone?z=video-1_2%2Fclub1",
    "https://vkvideo.ru/@someone?z=video-1_2",
    "https://vkvideo.ru/video-1_2",
    "https://vkvideo.ru/playlist/-1_2",
    "https://vk.cc/video",
]
MUSIC = [
    "https://www.youtube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
    "https://soundcloud.com/someone/track",
    "https://soundcloud.com/someone/sets/album",
    "https://on.soundcloud.com/track",
    "https://music.yandex.ru/album/1/track/2",
    "https://music.yandex.ru/users/someone/playlists/1000",
]


class Taken(BaseException):
    """yt-dlp has opened the site. Not an Exception, so that main.py does not take it for a failed download."""


class Fifty(InfoExtractor):
    """A playlist of fifty videos, too long for the bot; remembers how many of them were looked at."""

    _VALID_URL = r"https://www\.youtube\.com/playlist\?list=fifty"
    looked_at = 0

    def _real_extract(self, url):
        def look():
            for number in range(50):
                Fifty.looked_at += 1
                formats = [{"format_id": "0", "ext": "mp4", "url": "https://nowhere/"}]
                yield {"id": str(number), "title": "", "duration": 10**6, "formats": formats}

        return self.playlist_result(look(), "fifty")


class OfflineYDL(yt_dlp.YoutubeDL):
    def __init__(self, params):
        super().__init__(params, auto_init=False)
        self.add_info_extractor(Fifty())
        self.add_default_info_extractors()

    def to_stderr(self, *_, **__):
        pass  # the errors expected here are compared, not read

    def urlopen(self, req):
        url = req if isinstance(req, str) else req.url
        if url in SHORT_LINKS:
            return Response(io.BytesIO(), SHORT_LINKS[url], {})
        raise Taken(url)


class Redirect:
    """The answer to a short link that main.py opens itself."""

    def __init__(self, url: str, **_: Any):
        self.headers = {"Location": SHORT_LINKS[url]}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def main() -> int:
    async def username(_: Any) -> str:
        return "the_bot"

    async def nothing_found(*_: Any) -> list[Any]:
        return []

    main_py = load(
        "download_media_with_fallback", "download_audio_with_fallback", "_site_for_url", "handle_message", "music_command",
        settings=load("Settings")["Settings"](_env_file=None), YoutubeDL=OfflineYDL, requests=SimpleNamespace(get=Redirect),
        _impersonate_available_at_runtime=lambda: False, _cookie_files_for_site=lambda *_, **__: [],
        _cookie_files_for_audio_site=lambda _: [], _cache_index={}, _cache_count=lambda *_: None,
        _get_or_create_lock=lambda _: asyncio.Lock(), _purge_cache_entry=lambda _: None, _metrics_inc=lambda *_: None,
        _check_rate_limit=lambda *_, **__: (True, 0.0), _get_bot_username=username, save_user=lambda _: None,
        _search_music_multi_async=nothing_found,
    )

    def verdict(link: str, sound: bool = False) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                if sound:
                    main_py["download_audio_with_fallback"](link, Path(tmp))
                else:
                    main_py["download_media_with_fallback"](link, Path(tmp), main_py["_site_for_url"](link))
            except Taken:
                return "taken"
            except Exception as exc:
                return "refused" if str(exc) == REFUSAL else f"{type(exc).__name__}: {exc}"
        return "nothing"

    def others(expected: str, links: list[str], **how: Any) -> dict[str, str]:
        """Links that got another verdict."""
        return {link: got for link in links if (got := verdict(link, **how)) != expected}

    def answers(text: str, chat: str = "private") -> list[str]:
        """What the bot writes back."""
        said: list[str] = []

        async def say(words: str, **_: Any) -> Any:
            said.append(words)
            return SimpleNamespace(edit_text=say)

        message = SimpleNamespace(
            text=text, chat_id=1, chat=SimpleNamespace(type=chat), from_user=SimpleNamespace(id=2),
            reply_text=say, reply_to_message=None,
        )
        update = SimpleNamespace(message=message, effective_user=message.from_user, effective_chat=message.chat)
        handler = main_py["music_command" if text.startswith("/music") else "handle_message"]
        try:
            asyncio.run(asyncio.wait_for(handler(update, SimpleNamespace(user_data={}, bot=None)), 10))
        except Taken:
            said.append("taken")
        except TimeoutError:
            said.append("no answer")
        return said

    def looked_at(sound: bool) -> tuple[int, str]:
        """How much of a playlist of fifty was looked at, and what came out."""
        Fifty.looked_at = 0
        result = verdict(FIFTY, sound)
        return Fifty.looked_at, result

    def busy_answers(text: str) -> list[str]:
        """The same while all the download slots are taken."""
        sema = main_py["sema"]
        free, sema._value = sema._value, 0
        try:
            return answers(text)
        finally:
            sema._value = free

    too_long = "Видео слишком длинное. Максимальная длительность 10 минут."
    cases = {
        "profiles, channels, tags and search are refused": (others("refused", STREAMS), {}),
        "profiles and channels in /music are refused": (others("refused", STREAMS_IN_MUSIC, sound=True), {}),
        "videos, posts, stories and playlists are taken": (others("taken", SINGLE_AND_PLAYLISTS), {}),
        "tracks and playlists are taken in /music": (others("taken", MUSIC, sound=True), {}),
        "a track of Yandex that did not open is not called unsupported": (
            verdict("https://music.yandex.ru/track/1", sound=True) == "refused", False),
        "a playlist: only the first ten are looked at": (
            looked_at(sound=False), (10, f"UserFacingDownloadError: {too_long}")),
        "a playlist in /music: only the first ten are looked at": (
            looked_at(sound=True), (10, "UserFacingDownloadError: Трек слишком длинный. Максимальная длительность 10 минут.")),
        "a profile in a private chat: the bot says that it is not supported": (answers("https://www.tiktok.com/@someone"), [REFUSAL]),
        "the same with words around": (answers("Смотри https://www.youtube.com/@someone класс"), [REFUSAL]),
        "a profile of a musician": (answers("https://soundcloud.com/someone"), [REFUSAL]),
        "a channel in /music": (answers("/music https://www.youtube.com/@someone"), [REFUSAL]),
        "a command gets an answer in a group too": (answers("/music https://www.youtube.com/@someone", "supergroup"), [REFUSAL]),
        "a link to another site": (answers("https://x.com/someone/status/1"), [REFUSAL]),
        "a link to another site with words around is not a song to search for": (
            answers("Смотри https://x.com/someone/status/1"), [REFUSAL]),
        "it does not wait for the downloads of others": (busy_answers("https://x.com/someone/status/1"), [REFUSAL]),
        "a profile in a group: silence": (answers("https://www.tiktok.com/@someone", "supergroup"), []),
        "the same with a mention of the bot": (answers("@the_bot https://www.tiktok.com/@someone", "supergroup"), []),
        "a profile of a musician in a group": (answers("https://soundcloud.com/someone", "supergroup"), []),
        "a link to another site in a group": (answers("https://x.com/someone/status/1", "supergroup"), []),
        "a video in a group is taken": (answers("https://www.tiktok.com/@someone/video/1", "supergroup"), ["taken"]),
        "a group is still told why a video was not sent": (answers(FIFTY, "supergroup"), [too_long]),
    }
    failures = 0
    for name, (got, expected) in cases.items():
        ok = got == expected
        failures += not ok
        print("OK  " if ok else "FAIL", name, "" if ok else f"\n       expected {expected}\n       got      {got}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
