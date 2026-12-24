"""
Offline checks for the yt-dlp update in main.py — no network, nothing is installed.

pip replaces yt-dlp on disk, but a running process keeps the one it has imported. So the bot must start anew
after an update: when nobody waits for a file, without losing messages, and only if it can start with the new one.

Exit code: 0 — all passed, 1 — at least one case failed (details in stdout).
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
from types import SimpleNamespace
from typing import Any

from main_parts import load


class Restarted(BaseException):
    """execve does not return: this process is over."""


class Bot:
    """The parts of main.py about the update, with a made-up disk, clock and Telegram; remembers what happened."""

    def __init__(self, *, on_disk: str = "1", released: str = "1", starts: bool = True, env: dict[str, str] | None = None):
        self.did: list[Any] = []
        self.on_disk, self.released, self.starts = on_disk, released, starts
        self.busy: dict[str, Any] = {"_bg_tasks": set(), "_inline_prepare_tasks": {}, "_music_search_sessions": {}}
        self.downloads = 0
        self.crowded = False  # as soon as one is served, the next one comes
        self.waited = 0.0

        def update() -> None:
            self.on_disk = self.released

        def run(command: list[str], *, check: bool = False, **_: Any) -> Any:
            self.did.append("tries to start")
            if check and not self.starts:
                raise subprocess.CalledProcessError(1, command, stderr="ImportError")

        def execve(path: str, command: list[str], environ: dict[str, str]) -> None:
            self.did.append("starts anew")
            self.next_env = environ
            raise Restarted

        async def sleep(seconds: float) -> None:
            self.did.append("waits")
            self.waited += seconds
            if self.crowded and self.waited < 86400:
                return
            self.downloads = 0
            for work in self.busy.values():
                work.clear()

        def build_application() -> Any:
            self.did.append("goes online")
            return SimpleNamespace(run_webhook=self.online, stop_running=lambda: self.did.append("stops"))

        nothing = dict.fromkeys((
            "_ensure_dirs", "_cleanup_orphan_tmp_dirs", "_users_db_init", "_banned_users_reload", "_cache_db_init",
            "_load_cache_index_from_disk", "_start_metrics_server",
        ), lambda: None)
        self.main_py = load(
            "main", "ytdlp_update_job", auto_update_ytdlp=update, build_application=build_application,
            importlib=SimpleNamespace(metadata=SimpleNamespace(version=lambda _: self.on_disk, PackageNotFoundError=KeyError)),
            subprocess=SimpleNamespace(run=run, SubprocessError=subprocess.SubprocessError), asyncio=SimpleNamespace(sleep=sleep, to_thread=asyncio.to_thread),
            os=SimpleNamespace(execve=execve, environ=env or {}), _sema_in_use=lambda: self.downloads,
            time=SimpleNamespace(monotonic=lambda: self.waited),
            WEBHOOK_URL="https://bot", WEBHOOK_PATH="", TOKEN="", WEBHOOK_LISTEN="", WEBHOOK_PORT=1, WEBHOOK_SECRET_TOKEN="",
            __file__="/app/main.py", **nothing, **self.busy,
        )
        self.next_release: str | None = None

    def online(self, *, drop_pending_updates: bool, **_: Any) -> None:
        """Telegram's part of the work: ends when the bot stops, by itself or by Docker."""
        self.did.append("forgets old messages" if drop_pending_updates else "keeps messages")
        if self.next_release:
            self.released = self.next_release
            app = SimpleNamespace(stop_running=lambda: self.did.append("stops"))
            asyncio.run(self.main_py["ytdlp_update_job"](SimpleNamespace(application=app)))

    def start(self, next_release: str | None = None) -> list[Any]:
        """From start to end; next_release comes out while the bot works."""
        self.next_release = next_release
        try:
            self.main_py["main"]()
        except Restarted:
            pass
        return self.did


def main() -> int:
    online = ["goes online", "forgets old messages"]

    def busy(**work: Any) -> list[Any]:
        """A new release while the bot is busy with this work."""
        bot = Bot()
        bot.downloads = work.pop("downloads", 0)
        for name, value in work.items():
            bot.busy[name].update(value)
        return bot.start("2")[2:]

    crowded = Bot()
    crowded.crowded, crowded.downloads = True, 1
    crowded.start("2")
    after_update = Bot()
    after_update.start("2")
    again = Bot(on_disk="2", released="2", env=getattr(after_update, "next_env", {}))
    restart = ["tries to start", "stops", "starts anew"]
    cases = {
        "nothing new: the bot works on": (Bot().start("1"), online),
        "a new version: the bot starts anew": (Bot().start("2"), online + restart),
        "Docker stops the bot: it does not come back by itself": (Bot().start(), online),
        "messages sent during its own restart are not lost": (again.start(), ["goes online", "keeps messages"]),
        "it does not start anew twice": (again.did, ["goes online", "keeps messages"]),
        "somebody waits for a file: later": (busy(downloads=1), ["tries to start", "waits", "stops", "starts anew"]),
        "an ad is still under a video: later": (busy(_bg_tasks={1}), ["tries to start", "waits", "stops", "starts anew"]),
        "a file for inline mode is on its way: later": (
            busy(_inline_prepare_tasks={"k": 1}), ["tries to start", "waits", "stops", "starts anew"]),
        "the buttons of a search are still there: later": (
            busy(_music_search_sessions={"k": 1}), ["tries to start", "waits", "stops", "starts anew"]),
        "somebody comes all the time: it waits for half an hour, not forever": (
            [crowded.waited, *crowded.did[-2:]], [1800, "stops", "starts anew"]),
        "the bot cannot start with the new version: it keeps the old one": (
            Bot(starts=False).start("2"), online + ["tries to start"]),
        "the image has an old version: starts anew before going online": (
            Bot(released="2").start(), ["tries to start", "starts anew"]),
        "the image is old and the new version is broken: works on the old one": (
            Bot(released="2", starts=False).start(), ["tries to start"] + online),
    }
    failures = 0
    for name, (got, expected) in cases.items():
        ok = got == expected
        failures += not ok
        print("OK  " if ok else "FAIL", name, "" if ok else f"\n       expected {expected}\n       got      {got}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
