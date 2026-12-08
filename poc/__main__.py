"""Run one check, or the hourly schedule, the price alerts, and Telegram.

    python -m poc --once
    python -m poc
    python -m poc --symbol XAUUSD --symbol EURUSD
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

from dotenv import load_dotenv

from poc.broker import build_broker
from poc.config import ROOT, Settings
from poc.cycle import flatten, run_cycle, status_text
from poc.monitor import start_monitor
from poc.notify import polling_error, send_message, start_bot
from poc.scheduler import hourly_job, next_check, poll_price_alerts
from poc.store import Store
from poc.symbols import command_books, configure_books


@dataclass
class Book:
    settings: Settings
    store: Store
    factor: object


def _home(books: list[Book]) -> Book:
    for book in books:
        if book.settings.broker_symbol == "XAUUSD":
            return book
    return books[0]


def _notify(book: Book, home: Book, many: bool):
    def send(text: str) -> None:
        if many or book.settings.broker_symbol != "XAUUSD":
            text = f"{book.settings.broker_symbol}\n{text}"
        print(text, flush=True)
        try:
            send_message(book.settings, book.store, text, inbox=home.store)
        except Exception as exc:
            book.store.error(str(exc))
            print(f"telegram send failed: {exc}", flush=True)

    return send


def _open_books(settings_list: list[Settings]) -> list[Book]:
    return [
        Book(item, Store(item.database_path()), build_broker(item))
        for item in settings_list
    ]


def _once(books: list[Book]) -> int:
    home = _home(books)
    many = len(books) > 1
    for book in books:
        result = run_cycle(
            settings=book.settings,
            store=book.store,
            factor=book.factor,
            trigger="manual",
            notify=_notify(book, home, many),
        )
        print(result.message or result.reason or result.final, flush=True)
    return 0


def _chosen(books: list[Book], names: list[str]) -> list[Book]:
    wanted = set(names)
    return [book for book in books if book.settings.broker_symbol in wanted]


async def _serve(books: list[Book]) -> None:
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    from poc.quote import live_mid

    home = _home(books)
    many = len(books) > 1
    settings = home.settings

    def run_one(book: Book, trigger: str = "schedule", now=None):
        return run_cycle(
            settings=book.settings,
            store=book.store,
            factor=book.factor,
            trigger=trigger,
            now=now,
            notify=_notify(book, home, many),
        )

    def run_all() -> None:
        for book in books:
            run_one(book, "schedule")

    async def analysis() -> None:
        await asyncio.to_thread(run_all)

    async def alerts(book: Book) -> None:
        state: dict = {}

        def cycle(trigger: str = "alert", now=None):
            return run_one(book, trigger, now)

        while True:
            if book.store.get("halted", "0") == "1":
                await asyncio.sleep(book.settings.alert_poll_sec)
                continue
            try:
                await asyncio.to_thread(
                    poll_price_alerts,
                    book.settings,
                    book.store,
                    book.factor,
                    lambda book=book: live_mid(book.settings, book.factor),
                    state,
                    cycle,
                )
            except Exception as exc:
                book.store.error(str(exc))
                print(f"{book.settings.broker_symbol} alert poll failed: {exc}", flush=True)
            await asyncio.sleep(book.settings.alert_poll_sec)

    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(analysis, "cron", id="check", **hourly_job(settings.check_minute))
    scheduler.start()
    sources = [(book.settings.broker_symbol, book.store) for book in books]
    monitor = start_monitor(settings, home.store, sources)
    upcoming = next_check(datetime.now(timezone.utc))
    symbols = ",".join(book.settings.broker_symbol for book in books)
    databases = ",".join(book.settings.database_path().name for book in books)
    print(
        f"POC up symbols={symbols} mode={settings.factor_mode} "
        f"label={settings.label} db={databases} next={upcoming.strftime('%Y-%m-%d %H:%M')}Z"
        + (f" logs={monitor.url}" if monitor is not None else ""),
        flush=True,
    )
    alert_tasks = [asyncio.create_task(alerts(book)) for book in books]

    if settings.telegram_bot_token and settings.poll_telegram:
        names = [book.settings.broker_symbol for book in books]

        def on_status() -> str:
            return "\n\n".join(status_text(book.settings, book.store, book.factor) for book in books)

        def on_halt(pair: str) -> str:
            chosen, reply = command_books(names, pair, require_pair=False)
            if reply or chosen is None:
                return reply or "No book."
            lines = []
            for book in _chosen(books, chosen):
                book.store.set("halted", "1")
                book.store.log("info", "halt", "entries stopped")
                lines.append(f"{book.settings.broker_symbol} halted. Open positions stay. /resume allows a new entry.")
            return "\n".join(lines)

        def on_resume(pair: str) -> str:
            chosen, reply = command_books(names, pair, require_pair=False)
            if reply or chosen is None:
                return reply or "No book."
            lines = []
            for book in _chosen(books, chosen):
                book.store.set("halted", "0")
                book.store.log("info", "resume", "entries allowed")
                lines.append(f"{book.settings.broker_symbol} resumed.")
            return "\n".join(lines)

        def on_check(pair: str) -> str:
            chosen, reply = command_books(names, pair, require_pair=False)
            if reply or chosen is None:
                return reply or "No book."
            lines = []
            for book in _chosen(books, chosen):
                result = run_one(book, "manual")
                text = result.message or result.reason or result.final or "done"
                lines.append(f"{book.settings.broker_symbol}\n{text}" if many else text)
            return "\n".join(lines)

        def on_flat(pair: str) -> str:
            chosen, reply = command_books(names, pair, require_pair=True)
            if reply or chosen is None:
                return reply or "No book."
            lines = []
            for book in _chosen(books, chosen):
                text = flatten(book.settings, book.store, book.factor)
                print(text, flush=True)
                lines.append(f"{book.settings.broker_symbol}\n{text}" if many else text)
            return "\n".join(lines)

        app = start_bot(
            settings,
            home.store,
            on_status=on_status,
            on_halt=on_halt,
            on_resume=on_resume,
            on_flat=on_flat,
            on_check=on_check,
        )
        await app.initialize()
        await app.start()
        await app.updater.start_polling(error_callback=polling_error)
        print(
            "telegram commands: /start /subscribe /unsubscribe /status /check [PAIR] /halt [PAIR] /resume [PAIR] /flat [PAIR]",
            flush=True,
        )
    elif settings.telegram_bot_token:
        print("telegram token is set, but this process is not listening for commands", flush=True)
    else:
        print("telegram token missing — pushes and commands wait for TELEGRAM_BOT_TOKEN", flush=True)

    try:
        await asyncio.Event().wait()
    finally:
        for task in alert_tasks:
            task.cancel()
        scheduler.shutdown(wait=False)
        if monitor is not None:
            monitor.shutdown()


def main(argv: list[str] | None = None) -> None:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description="Weekly value-area bot")
    parser.add_argument("--once", action="store_true", help="run one cycle and exit")
    parser.add_argument(
        "--symbol",
        action="append",
        default=[],
        help="pair to run. Repeat to keep another pair in this same process",
    )
    parser.add_argument("--port", type=int, default=None, help="log page port")
    parser.add_argument(
        "--poll-telegram",
        action="store_true",
        help="listen for Telegram commands. A process that includes XAUUSD already listens once",
    )
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    configured = configure_books(
        settings,
        args.symbol,
        port=args.port,
        poll_telegram=args.poll_telegram,
    )
    for item in configured:
        item.require_runtime()
    if settings.factor_mode == "http" and not settings.factor_base_url:
        print("FACTOR_BASE_URL is empty — order calls have no host", flush=True)
    if settings.factor_mode == "http" and not settings.factor_api_token:
        print("FACTOR_API_TOKEN is empty — order calls will be rejected", flush=True)
    books = _open_books(configured)
    if args.once:
        sys.exit(_once(books))
    asyncio.run(_serve(books))


if __name__ == "__main__":
    main()
