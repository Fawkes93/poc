"""A second pair keeps its own book and prices stops in that pair's dollars."""

from datetime import datetime, timezone

import pytest

from poc.ai.prompt import system_prompt
from poc.config import Settings
from poc.market import Bar
from poc.models import Decision
from poc.profile import build_profile, with_location, Profile
from poc.risk import check_entry, price_move
from poc.symbols import apply_symbol, command_books, configure_books, positions_for_symbol, resolve_pair

OPEN = datetime(2026, 11, 11, 12, tzinfo=timezone.utc)
BREAK = datetime(2026, 11, 12, 21, 30, tzinfo=timezone.utc)


def test_xauusd_keeps_the_live_book():
    settings = Settings()
    apply_symbol(settings, "XAUUSD")
    assert settings.broker_symbol == "XAUUSD"
    assert settings.oz_per_lot == 100
    assert settings.db_path == ""
    assert settings.database_path().name == "poc.sqlite"
    assert settings.log_http_port == 8787
    assert settings.poll_telegram is True
    assert price_move(settings.oz_per_lot, 5) == 5


def test_eurusd_gets_its_own_book():
    settings = Settings(label="POC")
    apply_symbol(settings, "eur/usd")
    assert settings.broker_symbol == "EURUSD"
    assert settings.candle_symbol == "EUR/USD"
    assert settings.oz_per_lot == 100_000
    assert settings.digits == 5
    assert settings.session == "fx"
    assert settings.poll_telegram is False
    assert settings.label == "POC"
    assert settings.database_path().name == "poc-eurusd.sqlite"
    assert settings.log_http_port == 8788
    assert resolve_pair("GBPUSD").contract == 100_000


def test_one_process_runs_gold_and_euro_and_polls_once():
    settings = Settings(label="POC")
    books = configure_books(settings, ["XAUUSD, EURUSD"])
    assert [book.broker_symbol for book in books] == ["XAUUSD", "EURUSD"]
    assert books[0].database_path().name == "poc.sqlite"
    assert books[1].database_path().name == "poc-eurusd.sqlite"
    assert books[0].log_http_port == books[1].log_http_port == 8787
    assert books[0].poll_telegram is True
    assert books[1].poll_telegram is True
    assert settings.broker_symbol == "XAUUSD"
    names, reply = command_books(["XAUUSD", "EURUSD"], "", require_pair=True)
    assert names is None
    assert reply is not None and "/flat EURUSD" in reply
    assert command_books(["XAUUSD", "EURUSD"], "eurusd", require_pair=True)[0] == ["EURUSD"]
    assert command_books(["XAUUSD", "EURUSD"], "", require_pair=False)[0] == ["XAUUSD", "EURUSD"]


def test_a_lone_euro_process_listens():
    books = configure_books(Settings(), ["EURUSD"])
    assert len(books) == 1
    assert books[0].poll_telegram is True
    assert books[0].log_http_port == 8788


def test_port_can_be_set():
    settings = Settings()
    apply_symbol(settings, "EURUSD", poll_telegram=True, port=8791)
    assert settings.poll_telegram is True
    assert settings.log_http_port == 8791


def test_usdjpy_is_refused():
    with pytest.raises(SystemExit, match="USDJPY"):
        resolve_pair("USDJPY")


def test_each_process_keeps_its_own_positions():
    rows = [
        {"position_id": "gold", "symbol": "XAUUSD"},
        {"position_id": "euro", "symbol": "EUR/USD"},
        {"position_id": "old"},
    ]
    assert [row["position_id"] for row in positions_for_symbol(rows, "EURUSD")] == ["euro", "old"]
    assert [row["position_id"] for row in positions_for_symbol(rows, "XAUUSD")] == ["gold", "old"]


def _euro_decision(**over) -> Decision:
    entry = 1.08
    risk = price_move(100_000, 5)
    body = {
        "action": "market",
        "side": "buy",
        "stop_loss": entry - risk,
        "take_profit": entry + risk * 1.2,
        "confidence": 70,
        "reasoning": "buy the value low",
    }
    body.update(over)
    return Decision.model_validate(body)


def _euro_check(decision: Decision, **over):
    args = {
        "settings": Settings(
            broker_symbol="EURUSD",
            oz_per_lot=100_000,
            session="fx",
            digits=5,
        ),
        "now": OPEN,
        "price": 1.08,
        "positions": [],
        "profile_ready": True,
        "daily_loss": 0.0,
    }
    args.update(over)
    return check_entry(decision, **args)


def test_eurusd_stop_is_five_dollars_not_five_price():
    assert _euro_check(_euro_decision()).ok
    tight = price_move(100_000, 4)
    assert _euro_check(_euro_decision(stop_loss=1.08 - tight, take_profit=1.09)).reason == "stop_too_tight"
    wide = price_move(100_000, 30)
    assert _euro_check(_euro_decision(stop_loss=1.08 - wide, take_profit=1.08 + wide * 2)).reason == "loss_cap"


def test_eurusd_can_enter_during_the_gold_break():
    assert _euro_check(_euro_decision(), now=BREAK).ok
    gold = Settings()
    closed = check_entry(
        Decision.model_validate(
            {
                "action": "market",
                "side": "buy",
                "stop_loss": 2380,
                "take_profit": 2430,
                "confidence": 70,
                "reasoning": "gold",
            }
        ),
        settings=gold,
        now=BREAK,
        price=2400,
        positions=[],
        profile_ready=True,
        daily_loss=0,
    )
    assert closed.reason == "market_closed"


def test_eurusd_prompt_names_the_pair():
    text = system_prompt("EURUSD", "POC", "fx")
    assert "one EURUSD book" in text
    assert "the market is open" in text
    assert "gold is open" not in text
    gold = system_prompt()
    assert "one XAUUSD book" in gold
    assert "the label POC." in gold
    assert "gold is open" in gold


def test_eurusd_value_area_uses_pips():
    start = datetime(2026, 11, 2, tzinfo=timezone.utc)
    end = datetime(2026, 11, 9, tzinfo=timezone.utc)
    bars = [
        Bar(
            open_time=datetime(2026, 11, 4, 12, tzinfo=timezone.utc),
            open=1.0800,
            high=1.0810,
            low=1.0795,
            close=1.0805,
            tick_count=40,
        ),
        Bar(
            open_time=datetime(2026, 11, 4, 13, tzinfo=timezone.utc),
            open=1.0820,
            high=1.0830,
            low=1.0815,
            close=1.0825,
            tick_count=10,
        ),
    ]
    coarse = build_profile(bars, start, end, digits=2)
    fine = build_profile(bars, start, end, digits=5)
    assert coarse.vah is not None and coarse.val is not None
    assert fine.vah is not None and fine.val is not None
    assert fine.vah - fine.val < coarse.vah - coarse.val
    near = Profile(start=None, end=None, poc=1.085, vah=1.09, val=1.08, bars=1, digits=5)
    assert with_location(near, 1.081, 0.002).location == "lower_value"
