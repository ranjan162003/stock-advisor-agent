"""Entry / stop-loss / target levels, loss-limited position sizing and the target verdict."""
import random
from datetime import date

import pandas as pd
import pytest

from app.analysis.technical_indicators import average_true_range, compute_technical_indicators
from app.analysis.trade_plan import (
    TradeLevels,
    WeightedPick,
    add_months,
    compute_trade_levels,
    plan_status,
    size_positions,
    summarize_trade_plan,
)
from app.schemas.market_data_schemas import TechnicalIndicators
from app.schemas.recommendation_schemas import EntryAction, TradePlanStatus


def indicators(**overrides) -> TechnicalIndicators:
    values = dict(
        last_close=1000.0, sma_50=960.0, rsi_14=55.0, annualized_volatility_percent=25.0,
        atr_14=20.0, support_20d=950.0, support_60d=900.0, resistance_52w=1100.0,
    )
    return TechnicalIndicators(**(values | overrides))


def test_atr_and_support_from_daily_bars():
    closes = pd.Series([100.0, 102, 101, 103, 104] * 6)
    highs, lows = closes + 2, closes - 2
    assert average_true_range(highs, lows, closes, period=5) == pytest.approx(4.0, abs=0.5)
    t = compute_technical_indicators(closes, highs=highs, lows=lows)
    assert t.support_20d == 98 and t.resistance_52w == 106 and t.atr_14


def test_normal_stock_buys_now_with_stop_below_and_two_to_one_target():
    levels = compute_trade_levels(indicators(), horizon_months=12)
    assert levels.action is EntryAction.BUY_NOW and levels.entry_price == 1000
    assert levels.stop_loss == 960  # 2 x ATR for a 12-month plan
    assert levels.reward_to_risk >= 2
    assert levels.entry_zone_low == 960  # the higher of 20-day support and the 50-day average


def test_stretched_stock_waits_for_a_pullback():
    levels = compute_trade_levels(indicators(rsi_14=78), horizon_months=12)
    assert levels.action is EntryAction.WAIT_FOR_PULLBACK
    assert levels.entry_price == levels.entry_zone_low == 960
    assert levels.stop_loss < levels.entry_price < levels.target_price


def test_stop_hides_under_nearby_support():
    # ATR stop would be 960; 60-day support at 955 is just below it, so the stop moves under the support.
    levels = compute_trade_levels(indicators(support_60d=955.0), horizon_months=12)
    assert levels.stop_loss == pytest.approx(955 * 0.99)


def test_longer_horizons_get_wider_stops_and_targets():
    short = compute_trade_levels(indicators(), horizon_months=1)
    long = compute_trade_levels(indicators(), horizon_months=36)
    assert short.stop_loss > long.stop_loss
    assert short.target_price < long.target_price


def test_target_is_capped_near_the_52_week_high():
    levels = compute_trade_levels(indicators(annualized_volatility_percent=90, resistance_52w=1010.0), horizon_months=12)
    assert levels.target_price == pytest.approx(1010 * 1.25)


def test_old_cached_snapshot_without_atr_still_gets_levels():
    levels = compute_trade_levels(
        indicators(atr_14=None, support_20d=None, support_60d=None, resistance_52w=None), horizon_months=6
    )
    assert levels.stop_loss < levels.entry_price < levels.target_price


def test_flat_price_history_still_leaves_room_for_a_stop():
    levels = compute_trade_levels(indicators(atr_14=0.0, annualized_volatility_percent=0.0), horizon_months=3)
    assert levels.risk_per_share > 0


def level(entry: float, stop: float, target: float) -> TradeLevels:
    return TradeLevels(EntryAction.BUY_NOW, entry, entry, entry, stop, target)


def test_hitting_every_stop_never_loses_more_than_the_limit():
    rng = random.Random(7)
    for _ in range(300):
        picks, weights = [], [rng.uniform(5, 40) for _ in range(rng.randint(2, 6))]
        for i, weight in enumerate(weights):
            entry = rng.uniform(20, 5000)
            stop = entry * rng.uniform(0.5, 0.98)
            picks.append(WeightedPick(f"S{i}", weight / sum(weights) * 100, level(entry, stop, entry * 1.3)))
        capital, max_loss = rng.uniform(10_000, 1_000_000), rng.uniform(1, 30)
        plans = size_positions(picks, capital, max_loss)
        assert sum(p.loss_if_stopped for p in plans.values()) <= capital * max_loss / 100 + 0.01
        for pick in picks:
            assert plans[pick.ticker].position_cost <= capital * pick.weight_percent / 100 + 0.01


def test_tight_loss_limit_shrinks_positions_and_keeps_cash():
    picks = [WeightedPick("A", 50, level(100, 90, 120)), WeightedPick("B", 50, level(200, 180, 240))]
    plans = size_positions(picks, capital=100_000, max_loss_percent=2)
    assert plans["A"].shares == 100 and plans["A"].loss_if_stopped == 1000  # 1% of capital at risk
    summary = summarize_trade_plan(list(plans.values()), 100_000, 12, 20, 2, date(2026, 12, 3))
    assert plans["B"].shares == 50  # also 1% at risk: 50 x (200 - 180)
    assert summary.cash_held_back == 80_000 and "stays in cash" in summary.note
    assert summary.loss_if_all_stops_percent == 2


def test_target_verdict():
    picks = [WeightedPick("A", 100, level(100, 95, 130))]
    plans = list(size_positions(picks, capital=10_000, max_loss_percent=10).values())
    met = summarize_trade_plan(plans, 10_000, 12, 20, 10, date(2026, 12, 3))
    assert met.meets_target and met.planned_return_percent == 30 and "at or above your 20% target" in met.note
    missed = summarize_trade_plan(plans, 10_000, 12, 50, 10, date(2026, 12, 3))
    assert not missed.meets_target and "short of your 50% target" in missed.note
    assert "loss limit isn't the constraint (only 5.0% is at risk)" in missed.note  # stocks can't move that far


def test_review_date_handles_month_ends():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 12, 3), 36) == date(2029, 12, 3)


def bars(*days: tuple[float, float]) -> pd.DataFrame:
    """(low, high) per day."""
    return pd.DataFrame({"Low": [d[0] for d in days], "High": [d[1] for d in days], "Close": [d[0] for d in days]})


@pytest.mark.parametrize(
    "action, days, expected",
    [
        (EntryAction.BUY_NOW, [(98, 104), (96, 121)], TradePlanStatus.TARGET_HIT),
        (EntryAction.BUY_NOW, [(98, 104), (89, 101)], TradePlanStatus.STOP_HIT),
        (EntryAction.BUY_NOW, [(89, 125)], TradePlanStatus.STOP_HIT),  # both in one day: assume the worst
        (EntryAction.BUY_NOW, [(95, 110)], TradePlanStatus.OPEN),
        (EntryAction.WAIT_FOR_PULLBACK, [(101, 125)], TradePlanStatus.WAITING_FOR_ENTRY),  # target before entry
        (EntryAction.WAIT_FOR_PULLBACK, [(99, 104), (98, 121)], TradePlanStatus.TARGET_HIT),
    ],
)
def test_plan_status_replays_daily_prices(action, days, expected):
    plan = size_positions([WeightedPick("A", 100, TradeLevels(action, 100, 100, 104, 90, 120))], 10_000, 10)["A"]
    assert plan_status(plan, bars(*days), review_by=date(2027, 1, 1), today=date(2026, 12, 3)) is expected


def test_open_plan_past_its_horizon_needs_review():
    plan = size_positions([WeightedPick("A", 100, level(100, 90, 120))], 10_000, 10)["A"]
    status = plan_status(plan, bars((95, 110)), review_by=date(2026, 6, 1), today=date(2026, 12, 3))
    assert status is TradePlanStatus.HORIZON_PASSED
