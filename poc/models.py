"""The decision the model returns."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


_MANAGE_ACTIONS = {"leave", "close", "move_sl_to_breakeven", "cancel"}
_SIDES = {"buy": "buy", "sell": "sell", "long": "buy", "short": "sell"}
_IDLE = {"none", "hold", "wait", "flat", "no_trade", "leave"}


_BLANK = {"", "none", "null", "n/a", "na", "nan"}
_PENDING_WORDS = {"limit", "stop", "pending"}
_FLAT_ACTIONS = {"close", "flatten", "exit"}


def _token(value: object) -> str:
    text = str(value or "").strip().lower().replace("-", " ").replace("_", " ")
    return "_".join(part for part in text.split() if part)


def _optional_number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _BLANK:
            return None
        value = text
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _has_entry(value: object) -> bool:
    if value is None or value == "":
        return False
    try:
        float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return True


def _shape_action(data: dict[str, object]) -> None:
    """buy and sell belong in side. action stays none, market, or pending."""
    action = _token(data.get("action"))
    side = _token(data.get("side"))
    if side in _SIDES:
        data["side"] = _SIDES[side]
    else:
        data["side"] = None
    if action in _SIDES:
        data["side"] = _SIDES[action]
        data["action"] = "pending" if _has_entry(data.get("entry_price")) else "market"
        return
    if action in {"buy_limit", "sell_limit", "buy_stop", "sell_stop"}:
        data["side"] = "buy" if action.startswith("buy") else "sell"
        data["action"] = "pending"
        return
    if action in _IDLE or action in _FLAT_ACTIONS:
        data["action"] = "none"
        return
    if action in _PENDING_WORDS:
        data["action"] = "pending"
        return
    if action == "market":
        data["action"] = "market"
        return
    if data.get("side") in {"buy", "sell"}:
        data["action"] = "pending" if _has_entry(data.get("entry_price")) else "market"
        return
    data["action"] = "none"


def _manage_item(item: object) -> dict[str, object] | None:
    if isinstance(item, str):
        parts = item.strip().split()
        if len(parts) == 2 and parts[0].lower() in _MANAGE_ACTIONS and parts[0].lower() != "leave":
            return {"position_id": parts[1], "action": parts[0].lower()}
        return None
    if not isinstance(item, dict):
        return None
    action = str(item.get("action") or "").strip().lower()
    position_id = item.get("position_id")
    if action not in _MANAGE_ACTIONS or position_id is None or str(position_id).strip() == "":
        return None
    if action == "leave":
        return None
    kept = dict(item)
    kept["action"] = action
    kept["position_id"] = str(position_id)
    for key in ("new_sl", "new_tp"):
        if key in item:
            kept[key] = _optional_number(item.get(key))
    return kept


_ALERT_TYPES = {"support": "support", "resistance": "resistance", "custom": "custom"}


def _alert_type(value: object) -> str:
    """poc, vah, and val are prices. The type field stays support, resistance, or custom."""
    raw = str(value or "custom").strip().lower().replace("-", "_").replace(" ", "_")
    return _ALERT_TYPES.get(raw, "custom")


def _alert_item(item: object) -> dict[str, object] | None:
    if isinstance(item, bool):
        return None
    if isinstance(item, (int, float)):
        return {"price": item, "type": "custom"}
    if isinstance(item, str):
        try:
            return {"price": float(item), "type": "custom"}
        except ValueError:
            return None
    if isinstance(item, dict):
        try:
            price = float(item["price"])  # type: ignore[arg-type]
        except (KeyError, TypeError, ValueError):
            return None
        return {"price": price, "type": _alert_type(item.get("type"))}
    return None


class AlertLevel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    price: float
    type: Literal["support", "resistance", "custom"] = "custom"

    @field_validator("type", mode="before")
    @classmethod
    def _type(cls, value: object) -> str:
        return _alert_type(value)


class ManageItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    position_id: str
    action: Literal["leave", "close", "move_sl_to_breakeven", "cancel"]
    new_sl: float | None = None
    new_tp: float | None = None


class Decision(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: Literal["none", "market", "pending"]
    side: Literal["buy", "sell"] | None = None
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    volume: float | None = None
    confidence: float = Field(default=0, ge=0, le=100)
    reasoning: str = ""
    alert_levels: list[AlertLevel] = Field(default_factory=list)
    manage_existing: list[ManageItem] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _shape(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        data = dict(value)
        _shape_action(data)
        return data

    @field_validator("alert_levels", mode="before")
    @classmethod
    def _alert_levels(cls, value: object) -> object:
        """A bare price is an alert. One bad item does not drop the decision."""
        if value is None or value == "":
            return []
        if isinstance(value, (int, float, str, dict)) and not isinstance(value, bool):
            value = [value]
        if not isinstance(value, list):
            return value
        levels: list[object] = []
        for item in value:
            level = _alert_item(item)
            if level is not None:
                levels.append(level)
        return levels

    @field_validator("manage_existing", mode="before")
    @classmethod
    def _manage_existing(cls, value: object) -> object:
        """The word leave means change nothing. One bad item does not drop the decision."""
        if value is None or value == "" or (isinstance(value, str) and value.strip().lower() == "leave"):
            return []
        if isinstance(value, dict) or isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            return []
        items: list[object] = []
        for item in value:
            managed = _manage_item(item)
            if managed is not None:
                items.append(managed)
        return items

    @field_validator("entry_price", "stop_loss", "take_profit", "volume", mode="before")
    @classmethod
    def _blank_number(cls, value: object) -> float | None:
        return _optional_number(value)

    @field_validator("reasoning", mode="before")
    @classmethod
    def _reasoning(cls, value: object) -> str:
        if value is None:
            return ""
        return value if isinstance(value, str) else str(value)

    @field_validator("confidence", mode="before")
    @classmethod
    def _confidence_scale(cls, value: object) -> float:
        if isinstance(value, str):
            value = value.strip().lower().replace("%", "").replace("percent", "").strip()
            if value in _BLANK:
                return 0
        number = _optional_number(value)
        if number is None:
            return 0
        if 0 < number <= 1:
            number = round(number * 100, 2)
        return min(100.0, max(0.0, number))
