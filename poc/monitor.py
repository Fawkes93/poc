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


def start_monitor(settings: Settings, store: Store) -> LogServer | None:
    if not settings.log_http:
        return None
    try:
        server = ThreadingHTTPServer(
            (settings.log_http_host, settings.log_http_port),
            _handler(store),
        )
    except OSError as exc:
        print(f"log server failed: {exc}", flush=True)
        return None
    thread = threading.Thread(target=server.serve_forever, name="poc-log-http", daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    return LogServer(server, thread, f"http://{host}:{port}/")


def _handler(store: Store):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            level = _query_level(parsed.query)
            when = _query_when(parsed.query)
            theme = _query_theme(parsed.query)
            now = datetime.now(timezone.utc)
            store.prune_logs(log_cutoff(now))
            since, until = _window(when, now)
            rows = store.recent_events(level, since=since, until=until)
            if parsed.path == "/logs.json":
                body = json.dumps(
                    {"level": level or "all", "when": when or "all", "rows": rows}
                ).encode()
                self._send(200, "application/json; charset=utf-8", body)
                return
            if parsed.path not in {"", "/"}:
                self._send(404, "text/plain; charset=utf-8", b"not found")
                return
            self._send(200, "text/html; charset=utf-8", _page(rows, level, when, theme).encode())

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


def _href(level: str, when: str, theme: str) -> str:
    params = {}
    if level:
        params["level"] = level
    if when:
        params["when"] = when
    if theme == "light":
        params["theme"] = "light"
    query = urlencode(params)
    return f"/?{query}" if query else "/"


def _links(options: tuple[tuple[str, str], ...], selected: str, level: str, when: str, kind: str, theme: str) -> str:
    links = []
    for value, label in options:
        current_level = value if kind == "level" else level
        current_when = value if kind == "when" else when
        mark = " on" if value == selected else ""
        links.append(f'<a class="{mark.strip()}" href="{_href(current_level, current_when, theme)}">{label}</a>')
    return "".join(links)


def _theme_links(theme: str, level: str, when: str) -> str:
    links = []
    for value, label in (("dark", "Dark"), ("light", "Light")):
        mark = " on" if value == theme else ""
        links.append(f'<a class="{mark.strip()}" href="{_href(level, when, value)}">{label}</a>')
    return "".join(links)


def _page(rows: list[dict], level: str, when: str, theme: str = "dark") -> str:
    body = []
    if not rows:
        body.append('<p class="empty">No rows for this filter.</p>')
    else:
        body.append("<table><thead><tr><th>Time</th><th>Level</th><th>Event</th><th>Detail</th></tr></thead><tbody>")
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
    return (
        f"<!DOCTYPE html><html lang=\"en\" data-theme=\"{theme}\"><head><meta charset=\"utf-8\">"
        "<meta http-equiv=\"refresh\" content=\"5\">"
        "<title>POC logs</title><style>"
        ":root{color-scheme:dark;--bg:#0c0a09;--fg:#e7e5e4;--line:#292524;--muted:#a8a29e;"
        "--chip:#44403c;--on:#e7e5e4;--on-fg:#0c0a09;--warn:#fdba74;--error:#fca5a5}"
        "html[data-theme=light]{color-scheme:light;--bg:#fafaf9;--fg:#1c1917;--line:#e7e5e4;--muted:#78716c;"
        "--chip:#d6d3d1;--on:#1c1917;--on-fg:#fafaf9;--warn:#9a3412;--error:#b91c1c}"
        "body{font:14px/1.45 ui-sans-serif,system-ui,sans-serif;margin:24px;color:var(--fg);background:var(--bg)}"
        "h1{font-size:18px;font-weight:600;margin:0 0 16px}"
        "nav{margin:0 0 10px}"
        "nav a{display:inline-block;margin:0 8px 0 0;padding:4px 10px;border:1px solid var(--chip);border-radius:999px;"
        "color:inherit;text-decoration:none}"
        "nav a.on{background:var(--on);color:var(--on-fg);border-color:var(--on)}"
        "table{width:100%;border-collapse:collapse;margin-top:16px}"
        "th,td{text-align:left;vertical-align:top;padding:8px 10px;border-top:1px solid var(--line)}"
        "th{font-size:12px;color:var(--muted);font-weight:600}"
        ".when{white-space:nowrap;font-variant-numeric:tabular-nums}"
        ".detail{white-space:pre-wrap;word-break:break-word;font-family:ui-monospace,monospace;font-size:12px}"
        ".warn{color:var(--warn)}.error{color:var(--error)}.empty{color:var(--muted)}"
        "</style></head><body><h1>POC logs</h1>"
        f"<nav>{_links(_WHENS, when, level, when, 'when', theme)}</nav>"
        f"<nav>{_links(_LEVELS, level, level, when, 'level', theme)}</nav>"
        f"<nav>{_theme_links(theme, level, when)}</nav>"
        + "".join(body)
        + "</body></html>"
    )
