"""The bot's own handlers with real yt-dlp and no network, for the offline checks of links."""
from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace
from typing import Any

import yt_dlp
from yt_dlp.networking import Response

from main_parts import load


class Taken(BaseException):
    """yt-dlp has opened a site. Not an Exception, so that main.py does not take it for a failed download."""


class OfflineYDL(yt_dlp.YoutubeDL):
    """Real yt-dlp with all its extractors: its first request to a site tells which address it was given, and what for."""

    short_links: dict[str, str] = {}
    own_extractors: list[type] = []
    asked: str | None = None

    def __init__(self, params):
        super().__init__(params, auto_init=False)
        for extractor in self.own_extractors:
            self.add_info_extractor(extractor())
        self.add_default_info_extractors()

    def to_stderr(self, *_, **__):
        pass  # the errors expected here are compared, not read

    def extract_info(self, url, *args, **kwargs):
        self.asked = self.asked or url
        return super().extract_info(url, *args, **kwargs)

    def urlopen(self, req):
        url = req if isinstance(req, str) else req.url
        if url in self.short_links:
            return Response(io.BytesIO(), self.short_links[url], {})
        sound = any(step["key"] == "FFmpegExtractAudio" for step in self.params.get("postprocessors") or [])
        raise Taken(f"{'sound' if sound else 'video'} {self.asked}")


class Redirect:
    """The answer to a short link that main.py opens itself."""

    def __init__(self, url: str, **_: Any):
        self.headers = {"Location": OfflineYDL.short_links[url]}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


async def _username(_: Any) -> str:
    return "the_bot"


async def _nothing_found(*_: Any) -> list[Any]:
    return []


def offline_bot(*wanted: str, **given: Any) -> dict[str, Any]:
    """main.py with everything that the wanted definitions need, except for the network, cookies and the cache."""
    return load(
        *wanted, **{
            "settings": load("Settings")["Settings"](_env_file=None), "YoutubeDL": OfflineYDL,
            "requests": SimpleNamespace(get=Redirect), "_impersonate_available_at_runtime": lambda: False,
            "_cookie_files_for_site": lambda *_, **__: [], "_cookie_files_for_audio_site": lambda _: [],
            "_cache_index": {}, "_cache_count": lambda *_: None, "_get_or_create_lock": lambda _: asyncio.Lock(),
            "_purge_cache_entry": lambda _: None, "_metrics_inc": lambda *_: None, "save_user": lambda _: None,
            "_check_rate_limit": lambda *_, **__: (True, 0.0), "_get_bot_username": _username,
            "_search_music_multi_async": _nothing_found, **given,
        },
    )


def answers(main_py: dict[str, Any], text: str, chat: str = "private", reply_to: Any = None) -> list[str]:
    """What the bot writes back to a message; the last line is the address if it was given to yt-dlp."""
    said: list[str] = []

    async def say(words: str, **_: Any) -> Any:
        said.append(words)
        return SimpleNamespace(edit_text=say)

    message = SimpleNamespace(
        text=text, chat_id=1, chat=SimpleNamespace(type=chat), from_user=SimpleNamespace(id=2),
        reply_text=say, reply_to_message=reply_to,
    )
    update = SimpleNamespace(message=message, effective_user=message.from_user, effective_chat=message.chat)
    handler = main_py["music_command" if text.startswith("/music") else "handle_message"]
    try:
        asyncio.run(asyncio.wait_for(handler(update, SimpleNamespace(user_data={}, bot=None)), 10))
    except Taken as taken:
        said.append(str(taken))
    except TimeoutError:
        said.append("no answer")
    return said
