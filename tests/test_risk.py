"""Risk rails: $25 on 0.01 lot, one position, and the gold clock."""

from datetime import datetime, timezone

from poc.config import Settings
from poc.models import Decision
from poc.risk import cash_pnl, check_entry, entry_block, lots_for_balance

OPEN = datetime(2026, 11, 11, 12, tzinfo=timezone.utc)
WEEKEND = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)
BREAK = datetime(2026, 11, 12, 21, 30, tzinfo=timezone.utc)
SETTINGS = Settings()


def _decision(**over) -> Decision:
    body = {
        "action": "market",
        "side": "buy",
        "stop_loss": 2380.0,
        "take_profit": 2430.0,
        "confidence": 70,
        "reasoning": "buy the value low",
    }
    body.update(over)
    return Decision.model_validate(body)


def _check(decision: Decision, **over):
    args = {
        "settings": SETTINGS,
        "now": OPEN,
        "price": 2400.0,
        "positions": [],
        "profile_ready": True,
        "daily_loss": 0.0,
    }
    args.update(over)
    return check_entry(decision, **args)


def test_a_twenty_dollar_stop_passes():
    result = _check(_decision())
    assert result.ok
    assert result.volume == 0.01
    assert result.order_type == "market"
    assert result.entry == 2400


def test_stop_closer_than_five_dollars_is_rejected():
    result = _check(_decision(stop_loss=2397, take_profit=2410))
    assert result.reason == "stop_too_tight"


def test_loss_above_twenty_five_dollars_is_rejected():
    result = _check(_decision(stop_loss=2370, take_profit=2450))
    assert result.reason == "loss_cap"


def test_lot_size_steps_with_each_hundred_dollars():
    assert lots_for_balance(0) == 0.01
    assert lots_for_balance(99.99) == 0.01
    assert lots_for_balance(100) == 0.01
    assert lots_for_balance(199.99) == 0.01
    assert lots_for_balance(200) == 0.02
    assert lots_for_balance(350) == 0.03


def test_balance_sets_the_lot_and_keeps_the_price_stop():
    sized = _check(_decision(), balance=200, currency="USD")
    assert sized.ok
    assert sized.volume == 0.02
    wide = _check(_decision(stop_loss=2370, take_profit=2450), balance=200, currency="usd")
    assert wide.reason == "loss_cap"
    small = _check(_decision(), balance=80)
    assert small.ok
    assert small.volume == 0.01
    missing = _check(_decision(), settings=Settings(factor_mode="http"))
    assert missing.reason == "balance"
    assert _check(_decision(), balance=500, currency="EUR").reason == "balance_currency"


def test_cash_pnl_is_the_change_from_one_usd_close():
    assert cash_pnl(100, 82.71, 1, "USD") == -17.29
    assert cash_pnl(100, 80, 2, "USD") is None
    assert cash_pnl(None, 80, 1, "USD") is None
    assert cash_pnl(100, 80, 1, "EUR") is None


def test_stop_risk_above_cash_is_rejected():
    assert _check(_decision(), balance=19, currency="USD").reason == "balance_risk"
    fitted = _check(_decision(stop_loss=2385, take_profit=2420), balance=19, currency="USD")
    assert fitted.ok
    assert fitted.volume == 0.01


def test_low_reward_is_rejected():
    result = _check(_decision(stop_loss=2390, take_profit=2408))
    assert result.reason == "rr"


def test_reward_may_equal_risk_and_a_higher_floor_still_applies():
    assert _check(_decision(stop_loss=2390, take_profit=2410)).ok
    assert _check(_decision(stop_loss=2390, take_profit=2409)).reason == "rr"
    higher = _check(
        _decision(stop_loss=2390, take_profit=2410),
        settings=Settings(min_rr=1.5),
    )
    assert higher.reason == "rr"
    clamped = _check(
        _decision(stop_loss=2390, take_profit=2409),
        settings=Settings(min_rr=0.5),
    )
    assert clamped.reason == "rr"


def test_pending_buy_below_price_is_a_limit():
    result = _check(
        _decision(action="pending", entry_price=2385, stop_loss=2365, take_profit=2420)
    )
    assert result.ok
    assert result.order_type == "limit"
    assert result.entry == 2385


def test_pending_buy_above_price_is_a_stop():
    result = _check(
        _decision(action="pending", entry_price=2410, stop_loss=2390, take_profit=2440)
    )
    assert result.ok
    assert result.order_type == "stop"


def test_second_position_weekend_break_and_halt():
    assert _check(_decision(), positions=[{"position_id": "1"}]).reason == "position_open"
    assert _check(_decision(), now=WEEKEND).reason == "market_closed"
    assert _check(_decision(), now=BREAK).reason == "market_closed"
    pending = _check(
        _decision(action="pending", entry_price=2385, stop_loss=2365, take_profit=2420),
        now=BREAK,
    )
    assert pending.ok
    assert entry_block(
        halted=True, positions=[], pending=None, cancelling_pending=False
    ) == "halted"
    assert entry_block(
        halted=False, positions=[], pending=None, cancelling_pending=False
    ) is None
    assert entry_block(
        halted=False,
        positions=[],
        pending={"order_id": "9"},
        cancelling_pending=False,
    ) == "pending_open"
    assert (
        entry_block(
            halted=False,
            positions=[],
            pending=None,
            cancelling_pending=True,
        )
        is None
    )
