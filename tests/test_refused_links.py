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

import sys
from typing import Any

from yt_dlp.extractor.common import InfoExtractor

from offline_bot import OfflineYDL, answers, offline_bot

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


def main() -> int:
    OfflineYDL.short_links = SHORT_LINKS
    OfflineYDL.own_extractors = [Fifty]
    main_py = offline_bot("handle_message", "music_command")

    def says(text: str, chat: str = "private") -> list[str]:
        """What the bot writes back."""
        return answers(main_py, text, chat)

    def verdict(link: str, sound: bool = False) -> str:
        said = says(f"/music {link}" if sound else link)
        if said == [REFUSAL]:
            return "refused"
        return "taken" if said and said[-1].startswith(("sound ", "video ")) else "\n".join(said)

    def others(expected: str, links: list[str], **how: Any) -> dict[str, str]:
        """Links that got another verdict."""
        return {link: got for link in links if (got := verdict(link, **how)) != expected}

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
            return says(text)
        finally:
            sema._value = free

    too_long = "Видео слишком длинное. Максимальная длительность 10 минут."
    cases = {
        "profiles, channels, tags and search are refused": (others("refused", STREAMS), {}),
        "profiles and channels in /music are refused": (others("refused", STREAMS_IN_MUSIC, sound=True), {}),
        "videos, posts, stories and playlists are taken": (others("taken", SINGLE_AND_PLAYLISTS), {}),
        "tracks and playlists are taken in /music": (others("taken", MUSIC, sound=True), {}),
        "a track of Yandex that did not open is not called unsupported": (
            verdict("https://music.yandex.ru/track/1", sound=True), "Не удалось загрузить музыку."),
        "a playlist: only the first ten are looked at": (
            looked_at(sound=False), (10, too_long)),
        "a playlist in /music: only the first ten are looked at": (
            looked_at(sound=True), (10, "Трек слишком длинный. Максимальная длительность 10 минут.")),
        "a profile in a private chat: the bot says that it is not supported": (says("https://www.tiktok.com/@someone"), [REFUSAL]),
        "the same with words around": (says("Смотри https://www.youtube.com/@someone класс"), [REFUSAL]),
        "a profile of a musician": (says("https://soundcloud.com/someone"), [REFUSAL]),
        "a channel in /music": (says("/music https://www.youtube.com/@someone"), [REFUSAL]),
        "a command gets an answer in a group too": (says("/music https://www.youtube.com/@someone", "supergroup"), [REFUSAL]),
        "a link to another site": (says("https://x.com/someone/status/1"), [REFUSAL]),
        "a link to another site with words around is not a song to search for": (
            says("Смотри https://x.com/someone/status/1"), [REFUSAL]),
        "it does not wait for the downloads of others": (busy_answers("https://x.com/someone/status/1"), [REFUSAL]),
        "a profile in a group: silence": (says("https://www.tiktok.com/@someone", "supergroup"), []),
        "the same with a mention of the bot": (says("@the_bot https://www.tiktok.com/@someone", "supergroup"), []),
        "a profile of a musician in a group": (says("https://soundcloud.com/someone", "supergroup"), []),
        "a link to another site in a group": (says("https://x.com/someone/status/1", "supergroup"), []),
        "a video in a group is taken": (
            says("https://www.tiktok.com/@someone/video/1", "supergroup"), ["video https://www.tiktok.com/@someone/video/1"]),
        "a group is still told why a video was not sent": (says(FIFTY, "supergroup"), [too_long]),
    }
    failures = 0
    for name, (got, expected) in cases.items():
        ok = got == expected
        failures += not ok
        print("OK  " if ok else "FAIL", name, "" if ok else f"\n       expected {expected}\n       got      {got}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
