"""
Offline checks for what the bot makes of a message in main.py — no network.

People add words to a link. In a private chat the bot must find the link among them;
in a group it must keep out of the talk unless it is mentioned.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import asyncio
import sys
from types import SimpleNamespace
from typing import Any

from main_parts import load

REEL = "https://www.instagram.com/reel/A1/"


def ask(text: str, chat: str = "private") -> list[str]:
    """What the bot does with the message; nothing means that it stays silent."""
    done: list[str] = []

    def does(what: str) -> Any:
        async def step(source: str, *_: Any, **__: Any) -> list[Any]:
            done.append(f"{what} {source}")
            return []
        return step

    async def reply(*_: Any, **__: Any) -> Any:
        return SimpleNamespace(edit_text=reply)

    async def nothing(*_: Any, **__: Any) -> None:
        pass

    async def username(_: Any) -> str:
        return "the_bot"

    message = SimpleNamespace(
        text=text, chat_id=1, chat=SimpleNamespace(type=chat), from_user=SimpleNamespace(id=2),
        reply_text=reply, reply_to_message=None,
    )
    run = load(
        "handle_message", sema=asyncio.Semaphore(1), MUSIC_SEARCH_RESULTS=5, AD_VIDEO_TEXT="", AD_VIDEO_DELAY_SEC=1,
        save_user=lambda _: None, broadcast_text_input=nothing, _bcast_is_admin=lambda _: False, _get_bot_username=username,
        _check_rate_limit=lambda *_, **__: (True, 0.0), _build_ad_video_caption=lambda: None, send_cache_entry=nothing,
        _get_or_download_media_entry=does("download"), _get_or_download_audio_entry=does("audio"),
        _search_music_multi_async=does("search"),
        MAX_SIZE_MB=48, _music_search_keyboard=None, _session_page=None, _create_music_session=None,
    )["handle_message"]
    update = SimpleNamespace(message=message, effective_user=message.from_user, effective_chat=message.chat)
    asyncio.run(run(update, SimpleNamespace(user_data={}, bot=None)))
    return done


def main() -> int:
    cases = {
        "a link alone": (ask(REEL), [f"download {REEL}"]),
        "a link alone keeps its parameters": (
            ask("https://www.tiktok.com/@a/video/1?_r=1&_t=x"), ["download https://www.tiktok.com/@a/video/1?_r=1&_t=x"]),
        "words before the link": (ask(f"Смотри! {REEL}"), [f"download {REEL}"]),
        "words after the link": (ask(f"{REEL} смотри какой"), [f"download {REEL}"]),
        "words on the lines around": (ask(f"Смотри:\n{REEL}\nкласс"), [f"download {REEL}"]),
        "a link in brackets": (ask(f"Кот ({REEL})."), [f"download {REEL}"]),
        "a track among words": (
            ask("Огонь https://soundcloud.com/a/b послушай"), ["audio https://soundcloud.com/a/b"]),
        "the name of a song is still searched for": (
            ask("Queen - Bohemian Rhapsody"), ["search Queen - Bohemian Rhapsody"]),
        "only the sound of a video, if asked so": (ask(f"music {REEL}"), [f"audio {REEL}"]),
        "a link alone in a group": (ask(REEL, "supergroup"), [f"download {REEL}"]),
        "a talk about a link in a group: silence": (ask(f"Смотри! {REEL}", "supergroup"), []),
        "the same with a mention of the bot": (ask(f"@the_bot смотри! {REEL}", "supergroup"), [f"download {REEL}"]),
    }
    failures = 0
    for name, (got, expected) in cases.items():
        ok = got == expected
        failures += not ok
        print("OK  " if ok else "FAIL", name, "" if ok else f"\n       expected {expected}\n       got      {got}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
