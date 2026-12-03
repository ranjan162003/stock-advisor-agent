"""Request/response contracts for generating and listing recommendations."""
from __future__ import annotations

from datetime import date
from enum import Enum

from pydantic import BaseModel, Field, model_validator

from app.core.utc_time import UtcDatetime
from app.data_sources.nse_index_catalog import DEFAULT_INDEX_IDS, NSE_INDEX_BY_ID
from app.schemas.market_data_schemas import CandidateScore, NewsHeadline
from app.schemas.mutual_fund_schemas import FundScore
from app.schemas.provider_schemas import ProviderId

RECOMMENDATION_DISCLAIMER = (
    "AI-generated opinion for personal research and education only — not licensed "
    "financial advice. Data may be stale or incomplete and the model can be wrong. "
    "Any investment decision, and its risk, is entirely yours."
)


class InvestmentMode(str, Enum):
    ONE_TIME = "one_time"
    RECURRING = "recurring"


class RecurringFrequency(str, Enum):
    MONTHLY = "monthly"
    YEARLY = "yearly"


class AssetMix(str, Enum):
    STOCKS = "stocks"
    MUTUAL_FUNDS = "mutual_funds"
    MIXED = "mixed"


class AssetType(str, Enum):
    STOCK = "stock"
    MUTUAL_FUND = "mutual_fund"


class StockUniverseSource(str, Enum):
    DEFAULT = "default"  # the built-in default: NIFTY 100 (same as INDEX with index_ids=["NIFTY_100"])
    INDEX = "index"
    WATCHLIST = "watchlist"
    CUSTOM = "custom"


# How long a one-time stock plan runs before the investor reviews or exits it.
TRADE_PLAN_HORIZON_MONTHS = (1, 3, 6, 12, 24, 36)


class EntryAction(str, Enum):
    BUY_NOW = "buy_now"
    WAIT_FOR_PULLBACK = "wait_for_pullback"


class TradePlanStatus(str, Enum):
    WAITING_FOR_ENTRY = "waiting_for_entry"
    OPEN = "open"
    TARGET_HIT = "target_hit"
    STOP_HIT = "stop_hit"
    HORIZON_PASSED = "horizon_passed"


RISK_LEVEL_LABELS = {
    1: "very conservative",
    2: "conservative",
    3: "balanced",
    4: "growth-oriented",
    5: "aggressive",
}


class RecommendationRequest(BaseModel):
    investment_mode: InvestmentMode
    amount: float = Field(gt=0, le=1_000_000_000, description="Amount in INR")
    recurring_frequency: RecurringFrequency | None = None
    risk_level: int = Field(ge=1, le=5)
    provider_id: ProviderId
    model_name: str | None = Field(default=None, max_length=64)
    asset_mix: AssetMix = AssetMix.STOCKS
    # Which candidates to consider: NSE indices, your watchlist, or (stocks only) custom tickers.
    universe_source: StockUniverseSource = StockUniverseSource.INDEX
    index_ids: list[str] = Field(default_factory=lambda: list(DEFAULT_INDEX_IDS), max_length=8)
    custom_tickers: list[str] = Field(default_factory=list, max_length=40)
    # Trade plan (one-time stock requests): entry / stop-loss / target per stock, sized to the loss limit.
    horizon_months: int = Field(default=12, description="1, 3, 6, 12, 24 or 36")
    target_return_percent: float = Field(default=12, gt=0, le=200, description="Hoped-for return over the horizon")
    max_loss_percent: float = Field(default=10, ge=1, le=30, description="Most of the capital you accept losing")

    @model_validator(mode="after")
    def _check_mode_specific_fields(self) -> "RecommendationRequest":
        if self.horizon_months not in TRADE_PLAN_HORIZON_MONTHS:
            raise ValueError(f"horizon_months must be one of {', '.join(map(str, TRADE_PLAN_HORIZON_MONTHS))}")
        if self.investment_mode is InvestmentMode.RECURRING and self.recurring_frequency is None:
            raise ValueError("recurring_frequency is required for recurring investments")
        if self.investment_mode is InvestmentMode.ONE_TIME:
            self.recurring_frequency = None
        if self.universe_source is StockUniverseSource.CUSTOM:
            if self.asset_mix is AssetMix.MUTUAL_FUNDS:
                raise ValueError("custom lists are for stocks; add funds to your watchlist instead")
            if not self.custom_tickers:
                raise ValueError("custom_tickers must list at least one ticker")
        if self.universe_source is StockUniverseSource.INDEX:
            if not self.index_ids:
                raise ValueError("index_ids must name at least one NSE index")
            unknown = [i for i in self.index_ids if i not in NSE_INDEX_BY_ID]
            if unknown:
                raise ValueError(f"unknown index id(s): {', '.join(unknown)}")
            self.index_ids = list(dict.fromkeys(self.index_ids))
        return self

    @property
    def has_trade_plan(self) -> bool:
        """Entry/exit plans are for one-time stock portfolios (not SIPs, not funds)."""
        return self.investment_mode is InvestmentMode.ONE_TIME and self.asset_mix is AssetMix.STOCKS

    @property
    def includes_stocks(self) -> bool:
        return self.asset_mix in (AssetMix.STOCKS, AssetMix.MIXED)

    @property
    def includes_funds(self) -> bool:
        return self.asset_mix in (AssetMix.MUTUAL_FUNDS, AssetMix.MIXED)


class StockTradePlan(BaseModel):
    """Rule-based entry, stop-loss and target for one stock, sized so the stop caps the loss."""

    action: EntryAction
    entry_price: float
    entry_zone_low: float
    entry_zone_high: float
    stop_loss: float
    target_price: float
    potential_gain_percent: float = Field(description="Entry to target")
    potential_loss_percent: float = Field(description="Entry to stop-loss, as a positive number")
    reward_to_risk: float
    shares: int
    position_cost: float
    loss_if_stopped: float
    gain_if_target: float


class TradePlanSummary(BaseModel):
    horizon_months: int
    review_by: date = Field(description="End of the horizon: exit or review whatever is still open")
    capital: float
    target_return_percent: float
    max_loss_percent: float
    invested: float
    cash_held_back: float = Field(description="Kept back because the stop-losses cap each position's size")
    gain_if_all_targets: float
    planned_return_percent: float = Field(description="Return on the capital if every target is hit")
    loss_if_all_stops: float
    loss_if_all_stops_percent: float
    meets_target: bool
    note: str


class PortfolioAllocation(BaseModel):
    ticker: str = Field(description='Stock ticker ("TCS.NS") or fund symbol ("MF:122639")')
    asset_type: AssetType = AssetType.STOCK
    display_name: str | None = Field(default=None, description='Short label, e.g. "TCS" or "Parag Parikh Flexi Cap"')
    company_name: str = Field(description="Company name, or the full scheme name for a fund")
    sector: str | None = Field(default=None, description="Sector for stocks, category for funds")
    weight_percent: float
    amount: float = Field(description="INR for this one-time investment, or for this period if recurring")
    last_price: float = Field(description="Share price, or NAV for a fund")
    approx_whole_shares: int = Field(description="Whole shares the amount buys (0 for funds)")
    approx_units: float | None = Field(default=None, description="Fund units the amount buys (funds only)")
    rationale: str
    trade_plan: StockTradePlan | None = None


class CandidateSummary(BaseModel):
    ticker: str
    asset_type: AssetType = AssetType.STOCK
    display_name: str | None = None
    company_name: str
    sector: str | None = None
    last_price: float
    return_1y_percent: float | None = None
    cagr_3y_percent: float | None = None
    annualized_volatility_percent: float | None = None
    trailing_pe: float | None = None
    score: CandidateScore | FundScore
    headlines: list[NewsHeadline] = []
    was_picked: bool


class RecommendationResponse(BaseModel):
    id: int
    created_at: UtcDatetime
    investment_mode: InvestmentMode
    recurring_frequency: RecurringFrequency | None
    amount: float
    risk_level: int
    provider_id: ProviderId
    model_name: str
    asset_mix: AssetMix = AssetMix.STOCKS
    allocations: list[PortfolioAllocation]
    summary: str
    risk_notes: list[str]
    candidates_considered: list[CandidateSummary]
    skipped_tickers: dict[str, str] = Field(default_factory=dict, description="ticker -> why it was skipped")
    stock_universe_label: str | None = Field(default=None, description='Where the stocks came from, e.g. "NIFTY 100"')
    stocks_screened: int = Field(default=0, description="Stocks looked at before the shortlist")
    trade_plan_summary: TradePlanSummary | None = None
    disclaimer: str = RECOMMENDATION_DISCLAIMER


class RecommendationHistoryItem(BaseModel):
    id: int
    created_at: UtcDatetime
    investment_mode: InvestmentMode
    recurring_frequency: RecurringFrequency | None
    amount: float
    risk_level: int
    provider_id: ProviderId
    model_name: str
    asset_mix: AssetMix = AssetMix.STOCKS
    picked_tickers: list[str]
    picked_labels: list[str] = Field(default_factory=list)


class HoldingPerformance(BaseModel):
    ticker: str
    display_name: str
    asset_type: AssetType
    weight_percent: float
    price_then: float = Field(description="Share price / NAV when the recommendation was made")
    price_now: float | None = Field(description="Latest close / NAV; None if it couldn't be fetched")
    change_percent: float | None
    plan_status: TradePlanStatus | None = Field(default=None, description="Only for stocks with a trade plan")


class RecommendationPerformance(BaseModel):
    """How the recommended split has moved since it was made (prices only, before costs and taxes)."""

    recommendation_id: int
    created_at: UtcDatetime
    checked_at: UtcDatetime
    holdings: list[HoldingPerformance]
    portfolio_change_percent: float | None = Field(description="Weighted by the recommended split")
    amount: float
    value_now: float | None = Field(description="What `amount` invested in this split would be worth now")
