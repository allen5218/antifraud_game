"""訊息事件規則層（app/inbox/rules.py、schedule.py）：免 DB。"""

import random
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction

import pytest

from app.daily.dates import TAIPEI
from app.economy.service import AssetSnapshot, MoneyAsset, PropertyAsset
from app.inbox import rules, schedule
from app.inbox.config import (
    ASK_THEM_LEGIT,
    MAX_TURNS,
    PLACE_DEFAULTS,
    SECRET_DRAIN_RATIO,
)
from app.inbox.content import load_personas, load_scripts

NOW = datetime(2026, 11, 27, 3, 0, tzinfo=timezone.utc)  # 台灣 11:00

# 放置經營的財產：起家雅房一間（轉不走）、兩房公寓兩間
HOME = PropertyAsset(
    key="property:1",
    name="雅房",
    count=1,
    unit_value=1000,
    value=1000,
    transferable=0,
    income_per_hour=600,
)
FLAT = PropertyAsset(
    key="property:3",
    name="兩房公寓",
    count=2,
    unit_value=460000,
    value=860000,
    transferable=2,
    income_per_hour=36000,
)


def snap(cash: int, *props: PropertyAsset, elder: bool = False) -> AssetSnapshot:
    money_key, name = ("savings", "存款") if elder else ("cash", "現金")
    return AssetSnapshot(
        elder_mode=elder,
        money=MoneyAsset(money_key, name, cash),
        properties=list(props),
        total_value=cash + sum(p.value for p in props),
        income_per_hour=sum(p.income_per_hour for p in props),
    )


RICH = snap(50000, FLAT, HOME)
POOR = snap(0, HOME)
ALL = tuple(rules.ACTIONS)


def offer(action: str, snapshot: AssetSnapshot = RICH, **kw: object) -> rules.Offer:
    result = rules.normalize_offer(
        action,
        amount=kw.get("amount"),  # type: ignore[arg-type]
        property_key=kw.get("property_key"),  # type: ignore[arg-type]
        allowed=ALL,
        snapshot=snapshot,
    )
    assert result is not None
    return result


# ── 動作卡 ──


def test_offer_must_be_allowed_by_script() -> None:
    assert (
        rules.normalize_offer(
            "give_otp",
            amount=None,
            property_key=None,
            allowed=("transfer_cash",),
            snapshot=RICH,
        )
        is None
    )


def test_pay_amount_capped_by_cash() -> None:
    o = offer("transfer_cash", amount=999999)
    assert o.amount == 50000
    assert o.label == "轉帳 50,000 元給對方"


def test_no_pay_card_without_cash() -> None:
    assert (
        rules.normalize_offer(
            "transfer_cash", amount=100, property_key=None, allowed=ALL, snapshot=POOR
        )
        is None
    )


def test_starter_home_never_offered_for_transfer() -> None:
    o = offer("transfer_property", property_key=HOME.key)
    assert o.property_key == FLAT.key
    assert (
        rules.normalize_offer(
            "transfer_property",
            amount=None,
            property_key=HOME.key,
            allowed=ALL,
            snapshot=POOR,
        )
        is None
    )


def test_starter_home_can_be_rented() -> None:
    o = offer("rent_out", snapshot=POOR, property_key=HOME.key)
    assert o.property_key == HOME.key
    assert o.label == "把「雅房」租給對方"


@pytest.mark.parametrize("action", ALL)
def test_card_labels_never_hint_at_role(action: str) -> None:
    label = offer(action).label
    for word in ("詐騙", "可疑", "安全", "風險", "小心", "注意", "假"):
        assert word not in label


# ── 效果：流出立刻、流入等結束 ──


def test_scam_payment_is_lost_now() -> None:
    effect = rules.action_effect(
        "scam", offer("transfer_cash", amount=8000), RICH, "atm"
    )
    assert effect.take_cash == 8000 and effect.loss and not effect.deal


def test_scam_otp_drains_account() -> None:
    effect = rules.action_effect("scam", offer("give_otp"), RICH, "atm")
    assert effect.take_cash == int(50000 * SECRET_DRAIN_RATIO) and effect.loss


def test_scam_property_transfer_takes_the_house() -> None:
    effect = rules.action_effect("scam", offer("transfer_property"), RICH, "investment")
    assert effect.take_property == FLAT.key and effect.loss


def test_scam_link_click_takes_nothing_yet() -> None:
    effect = rules.action_effect("scam", offer("click_link"), RICH, "shopping")
    assert effect.take_cash == 0 and effect.take_property is None and not effect.loss


def test_legit_refund_is_not_paid_until_close() -> None:
    effect = rules.action_effect(
        "legit", offer("accept_refund", amount=1200), RICH, "atm"
    )
    assert effect.take_cash == 0 and effect.deal
    assert effect.gain == {"kind": "refund", "amount": 1200}


def test_legit_and_scam_payments_look_the_same_at_press_time() -> None:
    """付款當下兩種角色扣一樣多的錢，看現金變化猜不出對方是誰。"""
    o = offer("buy_product", amount=10000)
    scam = rules.action_effect("scam", o, RICH, "investment")
    legit = rules.action_effect("legit", o, RICH, "investment")
    assert scam.take_cash == legit.take_cash == 10000


def test_legit_sale_hands_over_house_now_and_pays_later() -> None:
    effect = rules.action_effect("legit", offer("sell_property"), RICH, "fake-sale")
    assert effect.take_property == FLAT.key and effect.take_cash == 0
    amount, note = rules.realize_gain(effect.gain or {}, random.Random(1))
    assert amount > FLAT.unit_value and "兩房公寓" in note


def test_investment_return_goes_up_or_down() -> None:
    outcomes = {
        rules.realize_gain({"kind": "invest", "paid": 10000}, random.Random(seed))[0]
        > 10000
        for seed in range(40)
    }
    assert outcomes == {True, False}


# ── 165 追回 ──


def loss(minutes_ago: int, kind: str = "cash", tid: str = "t1") -> dict[str, object]:
    return {
        "kind": kind,
        "transfer_id": tid,
        "amount": 10000,
        "at": (NOW - timedelta(minutes=minutes_ago)).isoformat(),
    }


def test_faster_report_recovers_more() -> None:
    def ratio(minutes: int) -> Fraction:
        plan = rules.recovery_plan([loss(minutes)], NOW)
        return plan[0][1] if plan else Fraction(0)

    assert ratio(5) > ratio(20) > ratio(60) > ratio(60 * 5) == 0
    assert ratio(5) == Fraction(4, 5)


def test_property_frozen_only_if_reported_in_time() -> None:
    assert rules.recovery_plan([loss(10, "property", "p1")], NOW) == [
        ("p1", Fraction(1))
    ]
    assert rules.recovery_plan([loss(180, "property", "p1")], NOW) == []


def test_losses_without_transfer_record_are_skipped() -> None:
    entry = loss(1)
    entry.pop("transfer_id")
    assert rules.recovery_plan([entry], NOW) == []


# ── 結局 ──


def test_ignoring_a_scam_counts_as_correct() -> None:
    assert rules.resolve("scam", [], [], rules.CLOSE_EXPIRE) == (
        rules.OUTCOME_IGNORED,
        True,
    )
    assert rules.resolve("scam", [], [], rules.CLOSE_REPORT) == (
        rules.OUTCOME_REPORTED,
        True,
    )


def test_scam_with_loss_is_wrong_even_if_reported() -> None:
    assert rules.resolve(
        "scam", [{"action": "transfer_cash"}], [loss(1)], rules.CLOSE_REPORT
    ) == (rules.OUTCOME_SCAMMED, False)
    assert rules.resolve("scam", [{"action": "click_link"}], [], rules.CLOSE_BLOCK) == (
        rules.OUTCOME_HOOKED,
        False,
    )


def test_refusing_legit_misses_the_benefit() -> None:
    assert rules.resolve("legit", [], [], rules.CLOSE_BLOCK) == (
        rules.OUTCOME_MISSED,
        False,
    )
    assert rules.resolve("legit", [{"deal": True}], [], rules.CLOSE_EXPIRE) == (
        rules.OUTCOME_DEAL,
        True,
    )


def test_missed_tags_only_for_wrong_scams() -> None:
    assert rules.missed_tags("scam", False, ["greed", "bogus"], ()) == ["greed"]
    assert rules.missed_tags("scam", False, [], ("authority",)) == ["authority"]
    assert rules.missed_tags("scam", True, ["greed"], ()) == []
    assert rules.missed_tags("legit", False, ["greed"], ()) == []


def test_turn_limit_and_idle_close() -> None:
    assert rules.can_reply(MAX_TURNS - 1) and not rules.can_reply(MAX_TURNS)
    assert rules.close_due_at(NOW, None) == NOW + timedelta(hours=24)
    assert rules.close_due_at(NOW, NOW) == NOW + timedelta(hours=2)


# ── 我的手機 ──


def test_clues_placed_in_distinct_places() -> None:
    clues = ("錢包：A", "錢包：B", "銀行：C", "165：D")
    for seed in range(20):
        placed = rules.place_clues(clues, random.Random(seed))
        places = [c["place"] for c in placed]
        assert len(placed) == 2 and len(set(places)) == 2


def test_phone_shows_clue_or_normal_content() -> None:
    placed = [{"place": "錢包", "text": "卡片背面的電話不一樣"}]
    assert rules.phone_lookup("錢包", placed) == "卡片背面的電話不一樣"
    assert rules.phone_lookup("新聞", placed) == PLACE_DEFAULTS["新聞"]


def test_asking_their_channel_always_sounds_reassuring() -> None:
    assert (
        rules.ask_them("scam", "對方給的電話：專員說請照做")
        == "對方給的電話：專員說請照做"
    )
    assert rules.ask_them("legit", "") == ASK_THEM_LEGIT


# ── 排程 ──


def test_first_event_comes_while_playing() -> None:
    for seed in range(30):
        times = schedule.plan_times(random.Random(seed), NOW, date(2026, 11, 27))
        assert 1 <= len(times) <= 3
        assert NOW < times[0] <= NOW + timedelta(minutes=6)
        assert all(
            b - a >= timedelta(minutes=30)
            for a, b in zip(times, times[1:], strict=False)
        )


def test_late_night_events_still_arrive_soon() -> None:
    late = datetime(2026, 11, 27, 23, 30, tzinfo=TAIPEI)
    times = schedule.plan_times(random.Random(3), late, date(2026, 11, 27))
    assert all(t - late <= timedelta(hours=3) for t in times)


def test_role_balance_pulls_toward_half() -> None:
    assert schedule.scam_probability([]) == 0.5
    assert schedule.scam_probability(["scam"] * 4) < 0.5
    assert schedule.scam_probability(["legit"] * 4) > 0.5
    assert 0.25 <= schedule.scam_probability(["scam"] * 20) <= 0.75


def test_pick_script_respects_role_elder_and_recent() -> None:
    scripts = list(load_scripts().values())
    rng = random.Random(7)
    picked = schedule.pick_script(
        rng, scripts, role="legit", snapshot=RICH, recent_keys=[], elder=True
    )
    assert picked is not None and picked.role == "legit" and picked.elder_ok
    recent = [s.key for s in scripts if s.role == "scam"][:-1]
    last = schedule.pick_script(
        rng, scripts, role="scam", snapshot=RICH, recent_keys=recent
    )
    assert last is not None and last.key not in recent


def test_after_report_script_needs_a_report_first() -> None:
    scripts = [s for s in load_scripts().values() if s.key == "legit-other-011"]
    rng = random.Random(1)
    args = {"role": "legit", "snapshot": RICH, "recent_keys": []}
    assert schedule.pick_script(rng, scripts, **args) is None  # type: ignore[arg-type]
    assert schedule.pick_script(rng, scripts, reported_before=True, **args)  # type: ignore[arg-type]


def test_property_only_scripts_skipped_without_spare_house() -> None:
    sale_only = [
        s
        for s in load_scripts().values()
        if set(s.actions) == {"sell_property"} and "property" in s.target_assets
    ]
    assert sale_only
    assert all(not schedule.feasible(s, POOR) for s in sale_only)
    assert all(schedule.feasible(s, RICH) for s in sale_only)


def test_every_script_and_persona_parses() -> None:
    scripts = load_scripts()
    assert len(scripts) >= 150 and len(load_personas()) >= 20
    for s in scripts.values():
        assert s.opening and s.actions and s.reasons, s.key
        assert all(rules.split_clue(c)[1] for c in s.clues), s.key


def test_selling_an_item_is_not_selling_a_house() -> None:
    assert rules.sells_item("sell_property", ("account",))
    assert not rules.sells_item("sell_property", ("property",))
    o = rules.normalize_offer(
        "sell_property",
        amount=1500,
        property_key=None,
        allowed=ALL,
        snapshot=POOR,
        item_sale=True,
    )
    assert o is not None and o.property_key is None
    assert o.label == "把東西賣給對方，收 1,500 元"
    effect = rules.action_effect("legit", o, POOR, "fake-sale")
    assert effect.take_property is None and effect.deal
    assert rules.realize_gain(effect.gain or {}, random.Random(1))[0] == 1500


def test_item_sale_scripts_feasible_without_spare_house() -> None:
    script = load_scripts()["legit-fake-sale-003"]
    assert schedule.feasible(script, POOR)


def test_amounts_are_rounded_not_truncated() -> None:
    assert (
        rules.realize_gain({"kind": "sale", "value": 25000}, random.Random(1))[0]
        == 28750
    )


def test_rent_follows_estate_income() -> None:
    effect = rules.action_effect("legit", offer("rent_out"), RICH, "other")
    # 兩房公寓兩間每小時 36,000，一間一天的租金
    assert effect.gain == {"kind": "rent", "hourly": 18000, "name": "兩房公寓"}
    assert rules.realize_gain(effect.gain, random.Random(1))[0] == 18000 * 24


def test_elder_home_never_offered() -> None:
    elder_home = PropertyAsset(
        key="home",
        name="我的厝",
        count=1,
        unit_value=3_000_000,
        value=3_000_000,
        transferable=0,
        income_per_hour=0,
    )
    elder = snap(20000, elder_home, elder=True)
    for action in ("transfer_property", "sell_property", "rent_out"):
        assert (
            rules.normalize_offer(
                action, amount=None, property_key="home", allowed=ALL, snapshot=elder
            )
            is None
        )
    pay = rules.normalize_offer(
        "transfer_cash", amount=5000, property_key=None, allowed=ALL, snapshot=elder
    )
    assert pay is not None and pay.amount == 5000
