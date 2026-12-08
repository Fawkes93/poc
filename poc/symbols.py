"""One process can run several pairs. Each pair keeps its own file. Telegram polls once."""

from __future__ import annotations

from dataclasses import dataclass, replace

from poc.config import ROOT, Settings

_REFUSED = {"XAGUSD", "XPTUSD", "XPDUSD", "BTCUSD", "ETHUSD"}


@dataclass(frozen=True)
class Pair:
    broker: str
    candle: str
    contract: float
    digits: int
    session: str


def normalize_symbol(raw: str) -> str:
    return raw.strip().upper().replace(" ", "").replace("_", "").replace("/", "")


def resolve_pair(raw: str) -> Pair:
    key = normalize_symbol(raw)
    if key == "XAUUSD":
        return Pair("XAUUSD", "XAU/USD", 100.0, 2, "gold")
    if len(key) == 6 and key.startswith("USD") and key.isalpha():
        raise SystemExit(
            f"{key} is quoted in {key[3:]}, so the dollar stop checks would be wrong. "
            "Use EURUSD or another pair quoted in USD, such as GBPUSD."
        )
    if key in _REFUSED:
        raise SystemExit(
            f"{key} is not set up. Dollar stops assume a forex pair quoted in USD. "
            "Use EURUSD or another pair such as GBPUSD."
        )
    if len(key) == 6 and key.endswith("USD") and key.isalpha():
        return Pair(key, f"{key[:3]}/{key[3:]}", 100_000.0, 5, "fx")
    raise SystemExit(f"unknown symbol {raw}. Use XAUUSD or a pair like EURUSD.")


def _extra_port(broker: str) -> int:
    if broker == "EURUSD":
        return 8788
    return 8789 + (sum(ord(char) for char in broker) % 100)


def apply_symbol(
    settings: Settings,
    raw: str,
    *,
    port: int | None = None,
    poll_telegram: bool = False,
) -> Settings:
    """Point this process at one pair. The gold book keeps its database and port."""
    pair = resolve_pair(raw)
    settings.broker_symbol = pair.broker
    settings.candle_symbol = pair.candle
    settings.oz_per_lot = pair.contract
    settings.digits = pair.digits
    settings.session = pair.session
    if pair.broker != "XAUUSD":
        settings.poll_telegram = bool(poll_telegram)
        if not settings.db_path:
            settings.db_path = str(ROOT / f"poc-{pair.broker.lower()}.sqlite")
        if port is None and settings.log_http_port == 8787:
            settings.log_http_port = _extra_port(pair.broker)
    if port is not None:
        settings.log_http_port = port
    return settings


def configure_books(
    base: Settings,
    symbols: list[str],
    *,
    port: int | None = None,
    poll_telegram: bool = False,
) -> list[Settings]:
    """One settings object per pair. Several pairs share one log port and one Telegram poll."""
    names: list[str] = []
    seen: set[str] = set()
    for raw in symbols:
        for piece in raw.replace(",", " ").split():
            key = normalize_symbol(piece)
            if not key or key in seen:
                continue
            seen.add(key)
            names.append(piece)
    if not names:
        return [base]
    books: list[Settings] = []
    for raw in names:
        book = replace(base)
        apply_symbol(book, raw, port=port, poll_telegram=poll_telegram)
        books.append(book)
    if len(books) > 1:
        if port is not None:
            shared = port
        elif any(book.broker_symbol == "XAUUSD" for book in books):
            shared = next(book.log_http_port for book in books if book.broker_symbol == "XAUUSD")
        else:
            shared = books[0].log_http_port
        for book in books:
            book.log_http_port = shared
    for book in books:
        book.poll_telegram = True
    return books


def command_books(names: list[str], requested: str, *, require_pair: bool) -> tuple[list[str] | None, str | None]:
    """Pairs a Telegram command should touch, or a reply when it should not run."""
    cleaned = [normalize_symbol(name) for name in names]
    if requested.strip():
        key = normalize_symbol(requested)
        if key not in cleaned:
            return None, f"No {key} book. Running {', '.join(cleaned)}."
        return [key], None
    if require_pair and len(cleaned) > 1:
        return None, "Name a pair: " + " ".join(f"/flat {name}" for name in cleaned)
    return cleaned, None


def positions_for_symbol(rows: list, symbol: str) -> list[dict]:
    """Keep this pair. A row with no symbol stays, so older payloads still count."""
    want = normalize_symbol(symbol)
    kept: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw = row.get("symbol")
        if raw is None or str(raw).strip() == "":
            kept.append(row)
            continue
        if normalize_symbol(str(raw)) == want:
            kept.append(row)
    return kept
