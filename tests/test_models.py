from poc.models import Decision


def _decision(**over) -> Decision:
    body = {
        "action": "none",
        "confidence": 70,
        "reasoning": "flat",
    }
    body.update(over)
    return Decision.model_validate(body)


def test_a_bare_alert_price_is_kept():
    decision = _decision(alert_levels=[3675, "3600.5", {"price": 3510, "type": "support"}])
    assert [(level.price, level.type) for level in decision.alert_levels] == [
        (3675.0, "custom"),
        (3600.5, "custom"),
        (3510.0, "support"),
    ]


def test_side_none_is_no_trade():
    decision = _decision(action="none", side="none")
    assert decision.action == "none"
    assert decision.side is None


def test_buy_in_action_is_a_market_buy():
    decision = _decision(action="buy", side=None, stop_loss=3660, take_profit=3720)
    assert decision.action == "market"
    assert decision.side == "buy"


def test_buy_with_an_entry_price_is_pending():
    decision = _decision(action="buy", entry_price=3675, stop_loss=3660, take_profit=3720)
    assert decision.action == "pending"
    assert decision.side == "buy"


def test_the_word_leave_means_change_nothing():
    decision = _decision(action="none", manage_existing="leave")
    assert decision.manage_existing == []


def test_one_manage_object_is_a_list():
    decision = _decision(
        manage_existing={"position_id": 96305945, "action": "Cancel"},
    )
    assert len(decision.manage_existing) == 1
    assert decision.manage_existing[0].position_id == "96305945"
    assert decision.manage_existing[0].action == "cancel"


def test_poc_in_the_alert_type_stays_a_decision():
    decision = _decision(
        alert_levels=[
            {"price": 3675, "type": "support"},
            {"price": 3600, "type": "poc"},
            {"price": 3510, "type": "VAH"},
            {"price": "nope", "type": "val"},
        ]
    )
    assert decision.action == "none"
    assert [(level.price, level.type) for level in decision.alert_levels] == [
        (3675.0, "support"),
        (3600.0, "custom"),
        (3510.0, "custom"),
    ]


def test_loose_words_do_not_drop_the_decision():
    decision = _decision(
        action="buy limit",
        side="up",
        entry_price="none",
        stop_loss="",
        take_profit="null",
        volume="n/a",
        confidence="70%",
        reasoning=None,
        manage_existing={"position_id": "9", "action": "close", "new_sl": "none", "new_tp": ""},
    )
    assert decision.action == "pending"
    assert decision.side == "buy"
    assert decision.entry_price is None
    assert decision.stop_loss is None
    assert decision.take_profit is None
    assert decision.volume is None
    assert decision.confidence == 70
    assert decision.reasoning == ""
    assert decision.manage_existing[0].action == "close"
    assert decision.manage_existing[0].new_sl is None
    assert decision.manage_existing[0].new_tp is None


def test_a_missing_action_stays_idle():
    decision = Decision.model_validate({"side": "down", "confidence": None})
    assert decision.action == "none"
    assert decision.side is None
    assert decision.confidence == 0


def test_a_bad_alert_does_not_drop_the_decision():
    decision = _decision(alert_levels=[None, "nearby", 3572.5])
    assert decision.action == "none"
    assert [level.price for level in decision.alert_levels] == [3572.5]
