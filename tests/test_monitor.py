"""The log page filters info, warnings, and errors, and today, yesterday, and last week."""

import json
import re
from datetime import datetime, timedelta, timezone
from urllib.request import urlopen

from poc.config import Settings
from poc.market import as_utc
from poc.monitor import format_when, start_monitor
from poc.store import Store, log_cutoff


def test_log_page_filters_info_warnings_and_errors(tmp_path):
    store = Store(tmp_path / "poc.sqlite")
    store.log("info", "cycle", "hourly check")
    store.log("warn", "quote", "slow quote")
    store.log("error", "positions", "positions down")
    store.error("broker rejected <id>")

    monitor = start_monitor(Settings(log_http=True, log_http_host="127.0.0.1", log_http_port=0), store)
    assert monitor is not None
    try:
        with urlopen(monitor.url + "logs.json?level=warning") as response:
            warning = json.load(response)
        assert [row["event"] for row in warning["rows"]] == ["quote"]
        assert warning["level"] == "warn"

        page = urlopen(monitor.url + "?level=error").read().decode()
        assert "positions down" in page
        assert "broker rejected &lt;id&gt;" in page
        assert "hourly check" not in page
        assert "slow quote" not in page
        assert 'href="/?level=error"' in page

        info = urlopen(monitor.url + "?level=info").read().decode()
        assert "hourly check" in info
        assert "slow quote" not in info
        assert "positions down" not in info
        assert re.search(r"\d{1,2} [A-Z][a-z]{2} \d{2}:\d{2}", info)
        assert "T" not in info.split("hourly check")[0].split("<td class=\"when\">")[-1][:20]
    finally:
        monitor.shutdown()


def test_log_page_filters_today_yesterday_and_last_week(tmp_path):
    now = as_utc(datetime.now(timezone.utc))
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    this_monday = today - timedelta(days=today.weekday())
    stamps = {
        "today row": today + timedelta(hours=9),
        "yesterday row": today - timedelta(hours=5),
        "last week row": this_monday - timedelta(days=3, hours=-4),
        "old row": log_cutoff(now) - timedelta(days=2),
    }
    store = Store(tmp_path / "poc.sqlite")
    with store._connect() as conn:
        for detail, moment in stamps.items():
            conn.execute(
                "INSERT INTO logs (created_at, level, event, detail) VALUES (?, 'info', 'cycle', ?)",
                (moment.strftime("%Y-%m-%dT%H:%M:%SZ"), detail),
            )
        conn.commit()
    assert format_when("2026-11-21T18:05:02Z") == "21 Nov 18:05"

    monitor = start_monitor(Settings(log_http=True, log_http_host="127.0.0.1", log_http_port=0), store)
    assert monitor is not None
    try:
        yesterday = urlopen(monitor.url + "?when=yesterday").read().decode()
        assert "yesterday row" in yesterday
        assert "today row" not in yesterday
        assert "last week row" not in yesterday
        assert "old row" not in yesterday

        week = urlopen(monitor.url + "?when=week").read().decode()
        assert "last week row" in week
        assert "yesterday row" not in week
        assert "today row" not in week

        kept = {row["detail"] for row in store.recent_events()}
        assert "old row" not in kept
        assert "today row" in kept
    finally:
        monitor.shutdown()


def test_log_page_is_dark_and_light_keeps_the_filters(tmp_path):
    store = Store(tmp_path / "poc.sqlite")
    store.log("info", "cycle", "hourly check")
    store.log("warn", "quote", "slow quote")

    monitor = start_monitor(Settings(log_http=True, log_http_host="127.0.0.1", log_http_port=0), store)
    assert monitor is not None
    try:
        page = urlopen(monitor.url).read().decode()
        assert 'data-theme="dark"' in page
        assert 'href="/?theme=light"' in page
        assert '<a class="on" href="/">Dark</a>' in page

        light = urlopen(monitor.url + "?theme=light&level=warning&when=today").read().decode()
        assert 'data-theme="light"' in light
        assert "slow quote" in light
        assert "hourly check" not in light
        assert 'href="/?level=warn&when=today&theme=light"' in light
        assert 'href="/?level=warn&when=today"' in light
    finally:
        monitor.shutdown()


def test_each_pair_has_its_own_chart_and_log(tmp_path):
    from poc.market import Bar

    opened = as_utc(datetime.now(timezone.utc)) - timedelta(days=1)
    gold = Store(tmp_path / "gold.sqlite")
    euro = Store(tmp_path / "euro.sqlite")
    gold.save_bars([Bar(opened, 2390, 2405, 2380, 2400, tick_count=10)])
    gold.log(
        "info",
        "cycle",
        json.dumps(
            {
                "price": 2400,
                "prior": {"poc": 2390, "vah": 2410, "val": 2370},
                "developing": {"poc": 2395, "vah": 2415, "val": 2375},
                "nearest_support": 2360,
                "nearest_resistance": 2420,
                "zones": [
                    {"price": 2360, "kind": "support"},
                    {"price": 2350, "kind": "support"},
                    {"price": 2340, "kind": "support"},
                    {"price": 2420, "kind": "resistance"},
                    {"price": 2430, "kind": "resistance"},
                    {"price": 2440, "kind": "resistance"},
                ],
            }
        ),
    )
    gold.set_alerts([{"price": 2412.5, "type": "resistance"}])
    gold.set_pending(
        {
            "entry_price": 2410,
            "stop_loss": 2425,
            "take_profit": 2380,
            "side": "sell",
            "order_id": "1",
        }
    )
    gold.log("info", "quote", "gold quote")
    euro.save_bars([Bar(opened, 1.08, 1.081, 1.079, 1.0805, tick_count=10)])
    euro.log(
        "info",
        "cycle",
        json.dumps({"price": 1.0805, "prior": {"poc": 1.075, "vah": 1.09, "val": 1.06}}),
    )
    euro.log("warn", "quote", "euro quote")

    monitor = start_monitor(
        Settings(log_http=True, log_http_host="127.0.0.1", log_http_port=0),
        gold,
        [("XAUUSD", gold), ("EURUSD", euro)],
    )
    assert monitor is not None
    try:
        page = urlopen(monitor.url).read().decode()
        assert page.index("<h2>XAUUSD <span class=\"meta\">15m · last 7 days</span></h2>") < page.index(
            "gold quote"
        )
        assert page.index("gold quote") < page.index(
            "<h2>EURUSD <span class=\"meta\">15m · last 7 days</span></h2>"
        )
        assert page.index("<h2>EURUSD <span class=\"meta\">15m · last 7 days</span></h2>") < page.index(
            "euro quote"
        )
        assert "entry 2410.00" in page
        assert "stop 2425.00" in page
        assert "target 2380.00" in page
        assert "price 2400.00" in page
        assert "prior POC" not in page
        assert "alert resistance" not in page
        assert "week POC" not in page
        assert "support 2360" not in page
        assert "resistance 2420" not in page
        assert "lightweight-charts" in page
        assert "height:840" in page
        assert 'href="/?pair=XAUUSD"' in page
        assert 'href="/?pair=EURUSD"' in page
        assert '<section id="EURUSD" hidden>' in page
        euro = urlopen(monitor.url + "?pair=EURUSD").read().decode()
        assert '<section id="XAUUSD" hidden>' in euro
        assert '<section id="EURUSD">' in euro
        assert 'href="/?pair=EURUSD"' in euro
        assert "price 1.08050" in euro
        assert "entry" not in euro.split('<section id="EURUSD">', 1)[1].split("</section>", 1)[0]
        with urlopen(monitor.url + "chart.json") as response:
            charts = json.load(response)
        assert [item["symbol"] for item in charts] == ["XAUUSD", "EURUSD"]
        assert charts[0]["interval"] == "15m"
        assert charts[0]["window"] == "last 7 days"
        assert charts[0]["candles"][0]["close"] == 2400
        titles = [line["title"] for line in charts[0]["lines"]]
        assert titles == [
            "entry",
            "stop",
            "target",
            "price",
        ]
        assert [line["title"] for line in charts[1]["lines"]] == ["price"]
        assert any(line["title"] == "entry" and line["price"] == 2410 for line in charts[0]["lines"])
        assert any(line["title"] == "price" and line["price"] == 1.0805 for line in charts[1]["lines"])
    finally:
        monitor.shutdown()


def test_log_server_stays_off_when_disabled(tmp_path):
    store = Store(tmp_path / "poc.sqlite")
    assert start_monitor(Settings(log_http=False), store) is None
