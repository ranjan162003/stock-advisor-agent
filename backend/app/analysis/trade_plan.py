"""Rule-based entry, stop-loss and target levels, and position sizes that respect a loss limit.

The LLM chooses stocks and weights; the price levels come from here so they are
reproducible, testable and explainable:

- entry: the last close, or the top of nearby support when the stock looks
  stretched (RSI above 70) and it's worth waiting for a pullback
- stop-loss: a few average daily moves (ATR) below the entry, nudged under
  60-day support when that is close, so normal swings don't trigger it
- target: at least twice the risk (2:1 reward-to-risk), or the move the stock's
  volatility makes plausible over the horizon, capped near its 52-week high

Position sizes then make sure that if every stop is hit, the total loss stays
within the investor's limit. Later, `plan_status` replays the daily prices to
say whether each stock reached its target or its stop.
"""
from __future__ import annotations

import calendar
import math
from dataclasses import dataclass
from datetime import date

import pandas as pd

from app.schemas.market_data_schemas import TechnicalIndicators
from app.schemas.recommendation_schemas import EntryAction, StockTradePlan, TradePlanStatus, TradePlanSummary

TRADING_DAYS_PER_YEAR = 252
OVERBOUGHT_RSI = 70
MIN_REWARD_TO_RISK = 2.0
# Entry zones never reach deeper than this many average daily moves below the last close.
MAX_ENTRY_ZONE_DEPTH_ATR = 2.0
# Stops are never more than half the entry price away.
DEEPEST_STOP_FRACTION = 0.5
FALLBACK_VOLATILITY_PERCENT = 30.0


@dataclass(frozen=True)
class TradeLevels:
    action: EntryAction
    entry_price: float
    entry_zone_low: float
    entry_zone_high: float
    stop_loss: float
    target_price: float

    @property
    def risk_per_share(self) -> float:
        return self.entry_price - self.stop_loss

    @property
    def potential_gain_percent(self) -> float:
        return (self.target_price / self.entry_price - 1) * 100

    @property
    def potential_loss_percent(self) -> float:
        return (1 - self.stop_loss / self.entry_price) * 100

    @property
    def reward_to_risk(self) -> float:
        return (self.target_price - self.entry_price) / self.risk_per_share


def stop_distance_in_atr(horizon_months: int) -> float:
    """Longer plans need room for bigger swings before the thesis is wrong."""
    if horizon_months <= 3:
        return 1.5
    if horizon_months <= 12:
        return 2.0
    return 2.5


def typical_daily_move(t: TechnicalIndicators) -> float:
    """ATR, or (for snapshots cached before ATR existed) an estimate from volatility."""
    if t.atr_14:
        return t.atr_14
    volatility = (t.annualized_volatility_percent or FALLBACK_VOLATILITY_PERCENT) / 100
    return t.last_close * volatility / math.sqrt(TRADING_DAYS_PER_YEAR) * 1.25


def compute_trade_levels(t: TechnicalIndicators, horizon_months: int) -> TradeLevels:
    last = t.last_close
    atr = max(typical_daily_move(t), last * 0.005)  # a flat price history must still leave room for a stop

    supports_below = [level for level in (t.support_20d, t.sma_50) if level and level < last]
    zone_low = max(supports_below) if supports_below else last
    zone_low = max(zone_low, last - MAX_ENTRY_ZONE_DEPTH_ATR * atr)

    stretched = t.rsi_14 is not None and t.rsi_14 > OVERBOUGHT_RSI
    wait = stretched and zone_low < last * 0.995
    entry = zone_low if wait else last

    stop = entry - stop_distance_in_atr(horizon_months) * atr
    if t.support_60d and t.support_60d < entry:
        just_below_support = t.support_60d * 0.99
        if stop - atr <= just_below_support < stop:  # support sits just under the stop: hide the stop beneath it
            stop = just_below_support
    stop = max(stop, entry * DEEPEST_STOP_FRACTION)

    risk = entry - stop
    volatility = (t.annualized_volatility_percent or FALLBACK_VOLATILITY_PERCENT) / 100
    plausible_move = entry * 0.5 * volatility * math.sqrt(horizon_months / 12)
    target = max(entry + MIN_REWARD_TO_RISK * risk, entry + plausible_move)
    if t.resistance_52w:
        stretch = 1.25 + 0.25 * max(0.0, horizon_months / 12 - 1)  # longer horizons may run further past the high
        target = min(target, t.resistance_52w * stretch)

    return TradeLevels(
        action=EntryAction.WAIT_FOR_PULLBACK if wait else EntryAction.BUY_NOW,
        entry_price=round(entry, 2),
        entry_zone_low=round(zone_low, 2),
        entry_zone_high=round(last, 2),
        stop_loss=round(stop, 2),
        target_price=round(target, 2),
    )


@dataclass(frozen=True)
class WeightedPick:
    ticker: str
    weight_percent: float
    levels: TradeLevels


def size_positions(
    picks: list[WeightedPick],
    capital: float,
    max_loss_percent: float,
) -> dict[str, StockTradePlan]:
    """Whole shares per pick, so that hitting every stop loses at most `max_loss_percent` of capital.

    Each pick may spend its weight's share of the capital and lose its weight's
    share of the loss budget, whichever allows fewer shares.
    """
    loss_budget = capital * max_loss_percent / 100
    plans: dict[str, StockTradePlan] = {}
    for pick in picks:
        levels = pick.levels
        spend_cap = capital * pick.weight_percent / 100
        risk_cap = loss_budget * pick.weight_percent / 100
        shares = math.floor(min(spend_cap / levels.entry_price, risk_cap / levels.risk_per_share))
        shares = max(shares, 0)
        plans[pick.ticker] = StockTradePlan(
            action=levels.action,
            entry_price=levels.entry_price,
            entry_zone_low=levels.entry_zone_low,
            entry_zone_high=levels.entry_zone_high,
            stop_loss=levels.stop_loss,
            target_price=levels.target_price,
            potential_gain_percent=round(levels.potential_gain_percent, 2),
            potential_loss_percent=round(levels.potential_loss_percent, 2),
            reward_to_risk=round(levels.reward_to_risk, 2),
            shares=shares,
            position_cost=round(shares * levels.entry_price, 2),
            loss_if_stopped=round(shares * levels.risk_per_share, 2),
            gain_if_target=round(shares * (levels.target_price - levels.entry_price), 2),
        )
    return plans


def summarize_trade_plan(
    plans: list[StockTradePlan],
    capital: float,
    horizon_months: int,
    target_return_percent: float,
    max_loss_percent: float,
    start: date,
) -> TradePlanSummary:
    invested = sum(p.position_cost for p in plans)
    gain = sum(p.gain_if_target for p in plans)
    loss = sum(p.loss_if_stopped for p in plans)
    planned_return = gain / capital * 100
    loss_percent = loss / capital * 100
    meets_target = planned_return >= target_return_percent
    return TradePlanSummary(
        horizon_months=horizon_months,
        review_by=add_months(start, horizon_months),
        capital=capital,
        target_return_percent=target_return_percent,
        max_loss_percent=max_loss_percent,
        invested=round(invested, 2),
        cash_held_back=round(capital - invested, 2),
        gain_if_all_targets=round(gain, 2),
        planned_return_percent=round(planned_return, 2),
        loss_if_all_stops=round(loss, 2),
        loss_if_all_stops_percent=round(loss_percent, 2),
        meets_target=meets_target,
        note=_plan_note(planned_return, loss_percent, capital - invested, capital, horizon_months,
                        target_return_percent, max_loss_percent, meets_target),
    )


def _plan_note(
    planned_return: float,
    loss_percent: float,
    cash_held_back: float,
    capital: float,
    horizon_months: int,
    target_return_percent: float,
    max_loss_percent: float,
    meets_target: bool,
) -> str:
    horizon = f"{horizon_months} month{'s' if horizon_months != 1 else ''}"
    if meets_target:
        text = (
            f"If every target is hit within {horizon}, the plan returns about {planned_return:.1f}% — at or above "
            f"your {target_return_percent:g}% target. If every stop-loss is hit you lose {loss_percent:.1f}%, "
            f"within your {max_loss_percent:g}% limit."
        )
    else:
        text = (
            f"This plan aims for about {planned_return:.1f}% if every target is hit — short of your "
            f"{target_return_percent:g}% target in {horizon}."
        )
        loss_limit_binds = loss_percent >= max_loss_percent * 0.9 or cash_held_back > capital * 0.05
        if loss_limit_binds:
            text += (
                f" Your {max_loss_percent:g}% loss limit keeps the positions small. To get closer, raise the loss "
                "limit, choose a longer horizon, or lower the target."
            )
        else:
            text += (
                f" The loss limit isn't the constraint (only {loss_percent:.1f}% is at risk): these stocks can't "
                f"plausibly move that far in {horizon}. A longer horizon or a lower target fits them better."
            )
    if cash_held_back > capital * 0.05:
        text += (
            f" About {cash_held_back / capital * 100:.0f}% of the capital stays in cash, because the stop-losses "
            "limit how much each position can risk."
        )
    return text


def add_months(start: date, months: int) -> date:
    month_index = start.month - 1 + months
    year, month = start.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def plan_status(plan: StockTradePlan, bars: pd.DataFrame | None, review_by: date, today: date) -> TradePlanStatus:
    """Walk the daily bars since the recommendation: entry filled? then stop or target first?

    A day that touches both the stop and the target counts as the stop (the cautious reading).
    """
    entered = plan.action is EntryAction.BUY_NOW
    if bars is not None:
        for _, bar in bars.iterrows():
            low = bar["Low"] if pd.notna(bar["Low"]) else bar["Close"]
            high = bar["High"] if pd.notna(bar["High"]) else bar["Close"]
            if not entered:
                if low > plan.entry_price:
                    continue
                entered = True
            if low <= plan.stop_loss:
                return TradePlanStatus.STOP_HIT
            if high >= plan.target_price:
                return TradePlanStatus.TARGET_HIT
    if today > review_by:
        return TradePlanStatus.HORIZON_PASSED
    return TradePlanStatus.OPEN if entered else TradePlanStatus.WAITING_FOR_ENTRY
