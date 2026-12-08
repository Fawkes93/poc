"""Local page for the SQLite log. Binds to localhost unless LOG_HTTP_HOST says otherwise."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

from poc.config import Settings
from poc.market import as_utc
from poc.store import Store, log_cutoff

_LEVELS = (
    ("", "All"),
    ("info", "Info"),
    ("warn", "Warning"),
    ("error", "Error"),
)
_WHENS = (
    ("", "All"),
    ("today", "Today"),
    ("yesterday", "Yesterday"),
    ("week", "Last week"),
)
_LABELS = {"info": "Info", "warn": "Warning", "error": "Error"}


class LogServer:
    def __init__(self, http: ThreadingHTTPServer, thread: threading.Thread, url: str) -> None:
        self.http = http
        self.thread = thread
        self.url = url

    def shutdown(self) -> None:
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=2)


def start_monitor(
    settings: Settings,
    store: Store,
    books: list[tuple[str, Store]] | None = None,
) -> LogServer | None:
    if not settings.log_http:
        return None
    sources = books if books else [("", store)]
    try:
        server = ThreadingHTTPServer(
            (settings.log_http_host, settings.log_http_port),
            _handler(sources),
        )
    except OSError as exc:
        print(f"log server failed: {exc}", flush=True)
        return None
    thread = threading.Thread(target=server.serve_forever, name="poc-log-http", daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    return LogServer(server, thread, f"http://{host}:{port}/")


def _merged_rows(
    sources: list[tuple[str, Store]],
    level: str,
    since: datetime | None,
    until: datetime | None,
    now: datetime,
) -> list[dict]:
    merged: list[dict] = []
    for symbol, store in sources:
        store.prune_logs(log_cutoff(now))
        for row in store.recent_events(level, since=since, until=until):
            if symbol:
                row = dict(row)
                row["event"] = f"{symbol} {row['event']}"
            merged.append(row)
    merged.sort(key=lambda item: item["created_at"], reverse=True)
    return merged[:200]


def _handler(sources: list[tuple[str, Store]]):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            level = _query_level(parsed.query)
            when = _query_when(parsed.query)
            theme = _query_theme(parsed.query)
            now = datetime.now(timezone.utc)
            since, until = _window(when, now)
            if parsed.path == "/logs.json":
                rows = _merged_rows(sources, level, since, until, now)
                body = json.dumps(
                    {"level": level or "all", "when": when or "all", "rows": rows}
                ).encode()
                self._send(200, "application/json; charset=utf-8", body)
                return
            if parsed.path == "/chart.json":
                body = json.dumps(_charts(sources, now)).encode()
                self._send(200, "application/json; charset=utf-8", body)
                return
            if parsed.path not in {"", "/"}:
                self._send(404, "text/plain; charset=utf-8", b"not found")
                return
            sections = _sections(sources, level, since, until, now)
            symbols = [symbol for symbol, _rows, chart in sections if symbol and chart]
            pair = _query_pair(parsed.query, symbols)
            self._send(200, "text/html; charset=utf-8", _page(sections, level, when, theme, pair).encode())

        def log_message(self, fmt: str, *args: object) -> None:
            return

        def _send(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def _query_level(query: str) -> str:
    raw = parse_qs(query).get("level", [""])[0]
    text = raw.strip().lower()
    if text in {"warning", "warnings"}:
        return "warn"
    if text in {"info", "warn", "error"}:
        return text
    return ""


def _query_when(query: str) -> str:
    text = parse_qs(query).get("when", [""])[0].strip().lower()
    if text in {"last-week", "lastweek", "last_week"}:
        return "week"
    if text in {"today", "yesterday", "week"}:
        return text
    return ""


def _window(when: str, now: datetime) -> tuple[datetime, datetime | None]:
    """UTC day bounds. Last week is the previous Monday through Sunday."""
    moment = as_utc(now)
    today = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    if when == "today":
        return today, today + timedelta(days=1)
    if when == "yesterday":
        return today - timedelta(days=1), today
    if when == "week":
        this_monday = today - timedelta(days=today.weekday())
        return this_monday - timedelta(days=7), this_monday
    return log_cutoff(moment), None


def format_when(stamp: str) -> str:
    moment = as_utc(datetime.fromisoformat(str(stamp).replace("Z", "+00:00")))
    return f"{moment.day} {moment.strftime('%b')} {moment.strftime('%H:%M')}"


def _query_theme(query: str) -> str:
    text = parse_qs(query).get("theme", [""])[0].strip().lower()
    return "light" if text == "light" else "dark"


def _query_pair(query: str, symbols: list[str]) -> str:
    raw = parse_qs(query).get("pair", [""])[0].strip().upper().replace("/", "")
    if raw in symbols:
        return raw
    return symbols[0] if symbols else ""


def _href(level: str, when: str, theme: str, pair: str = "") -> str:
    params = {}
    if level:
        params["level"] = level
    if when:
        params["when"] = when
    if theme == "light":
        params["theme"] = "light"
    if pair:
        params["pair"] = pair
    query = urlencode(params)
    return f"/?{query}" if query else "/"


def _links(
    options: tuple[tuple[str, str], ...],
    selected: str,
    level: str,
    when: str,
    kind: str,
    theme: str,
    pair: str = "",
) -> str:
    links = []
    for value, label in options:
        current_level = value if kind == "level" else level
        current_when = value if kind == "when" else when
        mark = " on" if value == selected else ""
        links.append(
            f'<a class="{mark.strip()}" href="{_href(current_level, current_when, theme, pair)}">{label}</a>'
        )
    return "".join(links)


def _theme_links(theme: str, level: str, when: str, pair: str = "") -> str:
    links = []
    for value, label in (("dark", "Dark"), ("light", "Light")):
        mark = " on" if value == theme else ""
        links.append(f'<a class="{mark.strip()}" href="{_href(level, when, value, pair)}">{label}</a>')
    return "".join(links)


def _pair_links(symbols: list[str], selected: str, level: str, when: str, theme: str) -> str:
    if len(symbols) < 2:
        return ""
    links = []
    for symbol in symbols:
        mark = " on" if symbol == selected else ""
        links.append(
            f'<a class="{mark.strip()}" href="{_href(level, when, theme, symbol)}">{escape(symbol)}</a>'
        )
    return "".join(links)


def _sections(
    sources: list[tuple[str, Store]],
    level: str,
    since: datetime | None,
    until: datetime | None,
    now: datetime,
) -> list[tuple[str, list[dict], dict | None]]:
    found: list[tuple[str, list[dict], dict | None]] = []
    for symbol, store in sources:
        store.prune_logs(log_cutoff(now))
        rows = store.recent_events(level, since=since, until=until)
        chart = chart_view(symbol, store, now) if symbol else None
        found.append((symbol, rows, chart))
    return found


def _num(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _latest_cycle(store: Store) -> dict:
    for row in store.recent_events("info", limit=200):
        if row.get("event") != "cycle":
            continue
        try:
            parsed = json.loads(row.get("detail") or "")
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return {}


def _digits(symbol: str) -> int:
    if symbol in {"XAUUSD", "XAGUSD"}:
        return 2
    return 5


def _add_line(lines: list[dict], title: str, value: object, color: str, style: str, digits: int) -> None:
    number = _num(value)
    if number is None:
        return
    price = round(number, digits)
    if any(line["title"] == title and line["price"] == price for line in lines):
        return
    lines.append({"title": title, "price": price, "color": color, "style": style})


def chart_view(symbol: str, store: Store, now: datetime | None = None) -> dict:
    """Candles plus the value area, zones, alerts, and the working order."""
    moment = as_utc(now or datetime.now(timezone.utc))
    digits = _digits(symbol)
    candles = []
    for bar in store.load_bars(moment - timedelta(days=7)):
        candles.append(
            {
                "time": int(bar.open_time.timestamp()),
                "open": bar.open,
                "high": bar.high,
                "low": bar.low,
                "close": bar.close,
            }
        )
    cycle = _latest_cycle(store)
    prior = cycle.get("prior") if isinstance(cycle.get("prior"), dict) else {}
    developing = cycle.get("developing") if isinstance(cycle.get("developing"), dict) else {}
    lines: list[dict] = []
    _add_line(lines, "prior POC", prior.get("poc"), "#f59e0b", "solid", digits)
    _add_line(lines, "prior VAH", prior.get("vah"), "#38bdf8", "solid", digits)
    _add_line(lines, "prior VAL", prior.get("val"), "#34d399", "solid", digits)
    _add_line(lines, "week POC", developing.get("poc"), "#fbbf24", "dashed", digits)
    _add_line(lines, "week VAH", developing.get("vah"), "#7dd3fc", "dashed", digits)
    _add_line(lines, "week VAL", developing.get("val"), "#6ee7b7", "dashed", digits)
    _add_line(lines, "support", cycle.get("nearest_support"), "#86efac", "solid", digits)
    _add_line(lines, "resistance", cycle.get("nearest_resistance"), "#fca5a5", "solid", digits)
    zones = cycle.get("zones") if isinstance(cycle.get("zones"), list) else []
    for zone in zones[:8]:
        if isinstance(zone, dict):
            _add_line(lines, str(zone.get("kind") or "zone"), zone.get("price"), "#a8a29e", "dashed", digits)
    for alert in store.alerts():
        _add_line(lines, f"alert {alert['type']}", alert.get("price"), "#c4b5fd", "dashed", digits)
    pending = store.pending() or {}
    _add_line(lines, "entry", pending.get("entry_price"), "#e7e5e4", "solid", digits)
    _add_line(lines, "stop", pending.get("stop_loss"), "#f87171", "solid", digits)
    _add_line(lines, "target", pending.get("take_profit"), "#4ade80", "solid", digits)
    _add_line(lines, "price", cycle.get("price"), "#ffffff", "dotted", digits)
    return {"symbol": symbol, "digits": digits, "candles": candles, "lines": lines}


def _charts(sources: list[tuple[str, Store]], now: datetime) -> list[dict]:
    return [chart_view(symbol, store, now) for symbol, store in sources if symbol]


def _legend(chart: dict) -> str:
    if not chart["lines"]:
        return '<p class="empty">No levels yet.</p>'
    digits = int(chart["digits"])
    items = []
    for line in chart["lines"]:
        items.append(
            f'<li><i style="background:{escape(line["color"])}"></i>'
            f'{escape(line["title"])} {line["price"]:.{digits}f}</li>'
        )
    return f'<ul class="legend">{"".join(items)}</ul>'


def _table(rows: list[dict]) -> str:
    if not rows:
        return '<p class="empty">No rows for this filter.</p>'
    body = ["<table><thead><tr><th>Time</th><th>Level</th><th>Event</th><th>Detail</th></tr></thead><tbody>"]
    for row in rows:
        name = _LABELS.get(row["level"], escape(str(row["level"])))
        css = escape(str(row["level"]))
        body.append(
            "<tr>"
            f"<td class=\"when\">{escape(format_when(str(row['created_at'])))}</td>"
            f'<td class="{css}">{name}</td>'
            f"<td>{escape(str(row['event']))}</td>"
            f"<td class=\"detail\">{escape(str(row['detail']))}</td>"
            "</tr>"
        )
    body.append("</tbody></table>")
    return "".join(body)


def _page(
    sections: list[tuple[str, list[dict], dict | None]],
    level: str,
    when: str,
    theme: str = "dark",
    pair: str = "",
) -> str:
    charts = [chart for _symbol, _rows, chart in sections if chart and chart["symbol"] == pair]
    symbols = [symbol for symbol, _rows, chart in sections if symbol and chart]
    blocks = []
    for symbol, rows, chart in sections:
        if chart is None:
            blocks.append(_table(rows))
            continue
        shown = symbol == pair
        if shown and chart["candles"]:
            plot = f'<div class="chart" data-symbol="{escape(symbol)}"></div>'
        elif shown:
            plot = '<p class="empty">No bars yet.</p>'
        else:
            plot = ""
        hidden = "" if shown else " hidden"
        blocks.append(
            f'<section id="{escape(symbol)}"{hidden}><h2>{escape(symbol)}</h2>'
            f"{plot}{_legend(chart)}{_table(rows)}</section>"
        )
    payload = json.dumps(charts).replace("<", "\\u003c")
    script = ""
    if charts:
        script = (
            '<script src="https://unpkg.com/lightweight-charts@4.2.3/dist/lightweight-charts.standalone.production.js"></script>'
            f'<script id="chart-data" type="application/json">{payload}</script>'
            "<script>"
            "const rows = JSON.parse(document.getElementById('chart-data').textContent);"
            "if (window.LightweightCharts) {"
            "const dark = document.documentElement.dataset.theme !== 'light';"
            "const bg = dark ? '#0c0a09' : '#fafaf9';"
            "const fg = dark ? '#e7e5e4' : '#1c1917';"
            "const grid = dark ? '#292524' : '#e7e5e4';"
            "for (const book of rows) {"
            "const host = document.querySelector('.chart[data-symbol=\"' + book.symbol + '\"]');"
            "if (!host || !book.candles.length) continue;"
            "const chart = LightweightCharts.createChart(host, {"
            "width: host.clientWidth, height: 840,"
            "layout: {background: {color: bg}, textColor: fg},"
            "grid: {vertLines: {color: grid}, horzLines: {color: grid}},"
            "rightPriceScale: {borderColor: grid},"
            "timeScale: {borderColor: grid, timeVisible: true, secondsVisible: false}"
            "});"
            "const series = chart.addCandlestickSeries({"
            "upColor: '#34d399', downColor: '#f87171', borderVisible: false,"
            "wickUpColor: '#34d399', wickDownColor: '#f87171',"
            "priceFormat: {type: 'price', precision: book.digits, minMove: Math.pow(10, -book.digits)}"
            "});"
            "series.setData(book.candles);"
            "for (const line of book.lines) {"
            "series.createPriceLine({price: line.price, color: line.color, lineWidth: 1,"
            "lineStyle: line.style === 'dashed' ? 2 : line.style === 'dotted' ? 1 : 0,"
            "axisLabelVisible: true, title: line.title});"
            "}"
            "chart.timeScale().fitContent();"
            "window.addEventListener('resize', () => chart.applyOptions({width: host.clientWidth}));"
            "}}"
            "</script>"
        )
    return (
        f"<!DOCTYPE html><html lang=\"en\" data-theme=\"{theme}\"><head><meta charset=\"utf-8\">"
        "<meta http-equiv=\"refresh\" content=\"30\">"
        "<title>POC logs</title><style>"
        ":root{color-scheme:dark;--bg:#0c0a09;--fg:#e7e5e4;--line:#292524;--muted:#a8a29e;"
        "--chip:#44403c;--on:#e7e5e4;--on-fg:#0c0a09;--warn:#fdba74;--error:#fca5a5}"
        "html[data-theme=light]{color-scheme:light;--bg:#fafaf9;--fg:#1c1917;--line:#e7e5e4;--muted:#78716c;"
        "--chip:#d6d3d1;--on:#1c1917;--on-fg:#fafaf9;--warn:#9a3412;--error:#b91c1c}"
        "body{font:14px/1.45 ui-sans-serif,system-ui,sans-serif;margin:24px;color:var(--fg);background:var(--bg)}"
        "h1{font-size:18px;font-weight:600;margin:0 0 16px}"
        "h2{font-size:16px;font-weight:600;margin:28px 0 10px}"
        "nav{margin:0 0 10px}"
        "nav a{display:inline-block;margin:0 8px 0 0;padding:4px 10px;border:1px solid var(--chip);border-radius:999px;"
        "color:inherit;text-decoration:none}"
        "nav a.on{background:var(--on);color:var(--on-fg);border-color:var(--on)}"
        ".chart{width:100%;height:840px}"
        ".legend{display:flex;flex-wrap:wrap;gap:8px 16px;list-style:none;padding:8px 0 0;margin:0}"
        ".legend li{display:flex;align-items:center;gap:6px;font-variant-numeric:tabular-nums}"
        ".legend i{width:12px;height:12px;border-radius:2px;display:inline-block}"
        "table{width:100%;border-collapse:collapse;margin-top:16px}"
        "th,td{text-align:left;vertical-align:top;padding:8px 10px;border-top:1px solid var(--line)}"
        "th{font-size:12px;color:var(--muted);font-weight:600}"
        ".when{white-space:nowrap;font-variant-numeric:tabular-nums}"
        ".detail{white-space:pre-wrap;word-break:break-word;font-family:ui-monospace,monospace;font-size:12px}"
        ".warn{color:var(--warn)}.error{color:var(--error)}.empty{color:var(--muted)}"
        "</style></head><body><h1>POC logs</h1>"
        f"<nav>{_pair_links(symbols, pair, level, when, theme)}</nav>"
        f"<nav>{_links(_WHENS, when, level, when, 'when', theme, pair)}</nav>"
        f"<nav>{_links(_LEVELS, level, level, when, 'level', theme, pair)}</nav>"
        f"<nav>{_theme_links(theme, level, when, pair)}</nav>"
        + "".join(blocks)
        + script
        + "</body></html>"
    )
