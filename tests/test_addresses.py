"""
Offline checks for the addresses that the bot understands in main.py — no network.

One video has many addresses: of the mobile site, of a player on another site, from a playlist, typed without https://.
yt-dlp knows only some of them, so the bot turns each into the one that yt-dlp knows. It has to do so wherever a link
can come from: a message, /music, the answer to its question, a short link, the inline mode, a mention in another chat.

Real handlers and real yt-dlp: the tables tell what is sent and which address yt-dlp was given, for the sound or the video.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace
from typing import Any

from offline_bot import OfflineYDL, Taken, answers, offline_bot

REFUSAL = "Неподдерживаемая ссылка, пришлите ссылку на видео или музыку."
OLAK = "OLAK5uy_l1m0thk3g31NmIIz_vMIbWtyv7eZixlH0"
PLAYLIST = "ed.2042ead9-189e-094a-b8d9-d6c8cd0ba35c"

SHORT_LINKS = {
    "https://vk.cc/ru": "https://vk.ru/video-1_2",
    "https://vk.cc/mobile": "https://m.vk.com/video-1_2?from=feed",
    "https://vk.cc/playlist": "https://vkvideo.ru/playlist/-1_3/video-1_2",
    "https://www.instagram.com/share/mobile/": "https://m.instagram.com/reel/A1/",
}
VIDEO = {
    "https://tiktok.com/@some.one/video/1?_r=1": "https://www.tiktok.com/@some.one/video/1?_r=1",
    "https://m.tiktok.com/@some.one/video/1": "https://www.tiktok.com/@some.one/video/1",
    "https://m.tiktok.com/v/1.html?u_code=2": "https://www.tiktok.com/@/video/1?u_code=2",
    "https://www.tiktok.com/embed/1": "https://www.tiktok.com/@/video/1",
    "https://www.tiktok.com/embed/v2/1?lang=ru": "https://www.tiktok.com/@/video/1?lang=ru",
    "https://www.tiktok.com/player/v1/1?music_info=1": "https://www.tiktok.com/@/video/1?music_info=1",
    "https://m.tiktokv.com/share/video/1/?region=RU": "https://www.tiktok.com/@/video/1/?region=RU",
    "https://m.instagram.com/reel/A1/": "https://www.instagram.com/reel/A1/",
    "http://instagr.am/p/A1/": "https://www.instagram.com/p/A1/",
    "https://www.instagram.com/s/aGlnaGxpZ2h0OjE3ODk3OTYwNjA2OTY5NDI3?story_media_id=3_4&igsh=A": (
        "https://www.instagram.com/stories/highlights/17897960606969427/?story_media_id=3_4&igsh=A"),
    "https://www.instagram.com/share/mobile/": "https://www.instagram.com/reel/A1/",
    "https://m.youtube.com/watch?v=jNQXAC9IVRw": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
    "https://www.youtu.be/jNQXAC9IVRw?t=5": "https://youtu.be/jNQXAC9IVRw?t=5",
    "https://www.youtube-nocookie.com/embed/jNQXAC9IVRw": "https://www.youtube.com/embed/jNQXAC9IVRw",
    "https://www.youtubekids.com/watch?v=jNQXAC9IVRw": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
    "https://gaming.youtube.com/watch?v=jNQXAC9IVRw": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
    "https://m.vk.com/video-1_2": "https://vk.com/video-1_2",
    "https://m.vk.com/clip-1_2": "https://vk.com/clip-1_2",
    "https://vk.ru/video-1_2": "https://vk.com/video-1_2",
    "https://m.vk.ru/wall-1_2": "https://vk.com/wall-1_2",
    "https://vk.ru/wall-1_2?hash=a": "https://vk.com/wall-1_2?hash=a",
    "https://vk.ru/feed?z=video-1_2%2Fa": "https://vk.com/feed?z=video-1_2%2Fa",
    "https://vk.ru/video_ext.php?oid=-1&id=2&hash=a": "https://vk.com/video-1_2",
    "https://vkvideo.ru/video_ext.php?autoplay=1&oid=1&id=2": "https://vkvideo.ru/video1_2",
    "https://vk.ru/video/playlist/-1_2": "https://vk.com/video/playlist/-1_2",
    "https://vk.com/live-1_2": "https://vk.com/video-1_2",
    "https://m.vkvideo.ru/video-1_2?t=1m": "https://vkvideo.ru/video-1_2?t=1m",
    "https://www.vkvideo.ru/clip-1_2": "https://vkvideo.ru/clip-1_2",
    "https://vksport.vkvideo.ru/video-1_2": "https://vkvideo.ru/video-1_2",
    "https://vkvideo.ru/playlist/-1_3/video-1_2": "https://vkvideo.ru/video-1_2",
    "https://vkvideo.ru/playlist/1_-2/live-1_2?a=b": "https://vkvideo.ru/video-1_2?a=b",
    "https://vkvideo.ru/@someone/clip-1_2": "https://vkvideo.ru/clip-1_2",
    "https://vk.cc/ru": "https://vk.com/video-1_2",
    "https://vk.cc/mobile": "https://vk.com/video-1_2?from=feed",
    "https://vk.cc/playlist": "https://vkvideo.ru/video-1_2",
}
SOUND = {
    "https://music.youtube.com/watch?v=jNQXAC9IVRw&si=a": "https://music.youtube.com/watch?v=jNQXAC9IVRw&si=a",
    "https://music.youtube.com/watch?v=jNQXAC9IVRw&list=RDAMVMjNQXAC9IVRw": (
        "https://music.youtube.com/watch?v=jNQXAC9IVRw&list=RDAMVMjNQXAC9IVRw"),
    f"https://music.youtube.com/playlist?list={OLAK}": f"https://music.youtube.com/playlist?list={OLAK}",
    "https://music.youtube.com/browse/MPREb_gTAcphH99wE": "https://music.youtube.com/browse/MPREb_gTAcphH99wE",
    f"https://music.youtube.com/browse/VL{OLAK}": f"https://music.youtube.com/browse/VL{OLAK}",
    "https://m.soundcloud.com/someone/track": "https://m.soundcloud.com/someone/track",
    "https://music.yandex.com/album/1/track/2": "https://music.yandex.ru/album/1/track/2",
    "https://music.yandex.uz/album/1/track/2?a=b": "https://music.yandex.ru/album/1/track/2?a=b",
    "https://music.yandex.com.tr/album/1/track/2": "https://music.yandex.ru/album/1/track/2",
    "https://m.music.yandex.kz/users/someone/playlists/3": "https://music.yandex.ru/users/someone/playlists/3",
    "https://music.yandex.by/album/1": "https://music.yandex.ru/album/1",
    "https://next.music.yandex.ru/album/1": "https://music.yandex.ru/album/1",
}
WITHOUT_HTTPS = {
    "vt.tiktok.com/ZS1/": "video https://vt.tiktok.com/ZS1/",
    "tiktok.com/@someone/video/1": "video https://www.tiktok.com/@someone/video/1",
    "www.instagram.com/reel/A1/": "video https://www.instagram.com/reel/A1/",
    "youtu.be/jNQXAC9IVRw": "video https://youtu.be/jNQXAC9IVRw",
    "m.youtube.com/shorts/jNQXAC9IVRw": "video https://www.youtube.com/shorts/jNQXAC9IVRw",
    "VK.com/video-1_2": "video https://vk.com/video-1_2",
    "m.vkvideo.ru/video-1_2": "video https://vkvideo.ru/video-1_2",
    "vk.cc/ru": "video https://vk.com/video-1_2",
    "soundcloud.com/someone/track": "sound https://soundcloud.com/someone/track",
    "music.youtube.com/watch?v=jNQXAC9IVRw": "sound https://music.youtube.com/watch?v=jNQXAC9IVRw",
    "music.yandex.ru/album/1/track/2": "sound https://music.yandex.ru/album/1/track/2",
    "Смотри vk.ru/video-1_2 класс": "video https://vk.com/video-1_2",
    "Кот (youtu.be/jNQXAC9IVRw)": "video https://youtu.be/jNQXAC9IVRw",
}
REFUSED = [
    "https://music.youtube.com/channel/UC1234567890123456789012",
    "https://music.youtube.com/@someone",
    "https://music.youtube.com/browse/UC1234567890123456789012",
    "https://music.youtube.com/search?q=cats",
    "https://music.youtube.com/explore",
    "https://m.vk.com/someone",
    "https://vk.ru/video/@someone",
    "https://m.vkvideo.ru/@someone",
    "https://m.tiktok.com/@someone",
    "https://music.yandex.com/artist/1",
    "https://www.instagram.com/s/aGlnaGxpZ2h0O?igsh=cut",
    "tiktok.com/@someone",
    "Смотри youtube.com/@someone класс",
]
NOT_LINKS = [
    "vk.com",
    "notvk.com/video-1_2",
    "someone@vk.com/video-1_2",
    "Queen - Bohemian Rhapsody",
]


def main() -> int:
    OfflineYDL.short_links = SHORT_LINKS
    main_py = offline_bot("handle_message", "music_command")
    ask = SimpleNamespace(from_user=SimpleNamespace(is_bot=True), text="Напиши название трека или исполнителя:")

    def prepare(*_: Any, kind: str, source: str, **__: Any) -> Any:
        raise Taken(f"{'sound' if kind == 'audio' else 'video'} {source}")

    async def answer_guest(_: str, result: dict[str, Any]) -> None:
        got.append(result["title"])

    elsewhere_py = offline_bot(
        "handle_inline_query", "handle_guest_update", INLINE_CACHE_CHAT_ID=1, _answer_guest_query=answer_guest,
        _get_or_schedule_inline_cache_prepare=prepare, _answer_guest_from_entry_or_prepare=prepare,
    )
    got: list[str] = []

    def others(sent: dict[str, str], what: str = "", before: str = "", chat: str = "private") -> dict[str, list[str]]:
        """Links after which yt-dlp was given something else."""
        return {
            link: got for link, address in sent.items()
            if (got := answers(main_py, before + link, chat)) != [what + address]
        }

    def elsewhere(text: str) -> list[str]:
        """What is prepared for the same text in the inline mode and after a mention in another chat."""
        async def answer(results: list[Any], **_: Any) -> None:
            got.append(results[0].title)

        query = SimpleNamespace(query=text, from_user=SimpleNamespace(id=2), answer=answer)
        guest = {"guest_query_id": "1", "text": f"@the_bot {text}", "from": {"id": 2}}
        got.clear()
        for handler, update in (
            ("handle_inline_query", SimpleNamespace(inline_query=query)),
            ("handle_guest_update", SimpleNamespace(guest_message=guest)),
        ):
            try:
                asyncio.run(elsewhere_py[handler](update, SimpleNamespace(bot=None)))
            except Taken as taken:
                got.append(str(taken))
        return [*got]

    cases = {
        "every form of the address of a video": (others(VIDEO, "video "), {}),
        "an address that yt-dlp knows is not changed": (
            others({known: known for known in VIDEO.values()}, "video ") | others({known: known for known in SOUND.values()}, "sound "), {}),
        "music comes as sound": (others(SOUND, "sound "), {}),
        "the same in /music": (others(SOUND, "sound ", before="/music "), {}),
        "the same in a group": (others(VIDEO, "video ", chat="supergroup") | others(SOUND, "sound ", chat="supergroup"), {}),
        "a link without https://": (others(WITHOUT_HTTPS), {}),
        "a link to a video from YouTube without https:// in /music": (
            answers(main_py, "/music youtu.be/jNQXAC9IVRw"), ["sound https://youtu.be/jNQXAC9IVRw"]),
        "a link among words in /music": (
            answers(main_py, "/music вот m.soundcloud.com/a/b"), ["sound https://m.soundcloud.com/a/b"]),
        "a link in answer to the question of /music": (
            answers(main_py, "https://m.youtube.com/watch?v=jNQXAC9IVRw", "supergroup", ask),
            ["sound https://www.youtube.com/watch?v=jNQXAC9IVRw"]),
        "a name in answer to the question of /music": (
            answers(main_py, "Queen", "supergroup", ask), ["Ищу…", "Ничего не найдено."]),
        "artists, profiles and search are refused": (
            {link: got for link in REFUSED if (got := answers(main_py, link)) != [REFUSAL]}, {}),
        "the same in a group: silence": (
            {link: got for link in REFUSED if (got := answers(main_py, link, "supergroup"))}, {}),
        "what only looks like a link is searched for": (
            {text: got for text in NOT_LINKS if (got := answers(main_py, text)) != ["Ищу…", "Ничего не найдено."]}, {}),
        "a talk about a link without https:// in a group: silence": (
            answers(main_py, "Смотри vk.com/video-1_2", "supergroup"), []),
        "a video in another chat": (elsewhere("https://m.vk.com/video-1_2"), ["video https://vk.com/video-1_2"] * 2),
        "a video in another chat without https://": (elsewhere("youtu.be/1"), ["video https://youtu.be/1"] * 2),
        "music in another chat": (
            elsewhere("https://music.youtube.com/watch?v=1"), ["sound https://music.youtube.com/watch?v=1"] * 2),
        "a video from YouTube in another chat is still a video": (
            elsewhere("https://m.youtube.com/watch?v=1"), ["video https://www.youtube.com/watch?v=1"] * 2),
    }
    failures = 0
    for name, (got, expected) in cases.items():
        ok = got == expected
        failures += not ok
        print("OK  " if ok else "FAIL", name)
        if not ok and isinstance(got, dict):
            print(*(f"       {link}\n              -> {answer}" for link, answer in got.items()), sep="\n")
        elif not ok:
            print(f"       expected {expected}\n       got      {got}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
