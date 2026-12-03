"""NSE index lists and the price-only pre-screen that keeps big universes fast (no network)."""
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.analysis import stock_snapshot_builder
from app.analysis.candidate_scoring import prescreen_tickers, shortlist_candidates
from app.core.app_settings import AppSettings
from app.data_sources import nse_index_catalog
from app.data_sources.nse_index_catalog import (
    NSE_INDICES,
    combine_index_constituents,
    get_index_constituents,
    parse_index_csv,
)
from app.db.database_session import OrmBase
from app.schemas.market_data_schemas import FundamentalMetrics, StockSnapshot, TechnicalIndicators, UniverseStock

SAMPLE_CSV = (
    "﻿Company Name,Industry,Symbol,Series,ISIN Code\n"
    "Mahindra & Mahindra Ltd.,Automobile and Auto Components,M&M,EQ,INE101A01026\n"
    "Bajaj Auto Ltd.,Automobile and Auto Components,BAJAJ-AUTO,EQ,INE917I01010\n"
    ",,,,\n"
)


def test_csv_rows_become_nse_tickers_with_industry_as_sector():
    stocks = parse_index_csv(SAMPLE_CSV)
    assert [s.ticker for s in stocks] == ["M&M.NS", "BAJAJ-AUTO.NS"]
    assert stocks[0].company_name == "Mahindra & Mahindra Ltd."
    assert stocks[0].sector == "Automobile and Auto Components"


def test_every_index_has_a_bundled_list():
    for index in NSE_INDICES:
        assert len(get_index_constituents(index.id, live_fetch=False)) >= 10, index.id


def test_live_list_is_used_and_cached_when_nse_answers(monkeypatch):
    calls = []
    monkeypatch.setattr(nse_index_catalog, "_download_index_csv", lambda name: calls.append(name) or SAMPLE_CSV)
    assert len(get_index_constituents("NIFTY_AUTO")) == 2
    assert len(get_index_constituents("NIFTY_AUTO")) == 2
    assert calls == ["ind_niftyautolist.csv"]  # second call served from the daily cache


def test_falls_back_to_the_bundled_list_when_nse_is_down():
    # conftest makes every download fail
    assert len(get_index_constituents("NIFTY_50")) == 50


def test_combining_indices_keeps_each_stock_once():
    combined = combine_index_constituents(["NIFTY_50", "NIFTY_NEXT_50", "NIFTY_100"], live_fetch=False)
    assert len(combined) == len({s.ticker for s in combined}) == 100


def technicals(six_month_return: float, volatility: float = 27.0) -> TechnicalIndicators:
    return TechnicalIndicators(
        last_close=100, return_6m_percent=six_month_return, annualized_volatility_percent=volatility
    )


def test_prescreen_prefers_momentum_and_spreads_sectors():
    by_ticker = {f"BANK{i}.NS": technicals(40 - i) for i in range(20)} | {"IT1.NS": technicals(5), "IT2.NS": technicals(4)}
    sectors = {t: "Bank" if t.startswith("BANK") else "IT" for t in by_ticker}
    picked = prescreen_tickers(by_ticker, sectors, risk_level=3, limit=14)
    assert picked[0] == "BANK0.NS"
    assert {"IT1.NS", "IT2.NS"} <= set(picked)  # per-sector cap (12) leaves room for other sectors
    assert len(picked) == 14


def snapshot(ticker: str, sector: str, six_month_return: float) -> StockSnapshot:
    return StockSnapshot(
        ticker=ticker, company_name=ticker, sector=sector, technicals=technicals(six_month_return),
        fundamentals=FundamentalMetrics(), fetched_at=datetime.now(timezone.utc),
    )


def test_sector_cap_can_be_lifted_for_a_single_sector_index():
    banks = [snapshot(f"B{i}.NS", "Financial Services", 30 - i) for i in range(14)]
    assert len(shortlist_candidates(banks, risk_level=3, limit=8)) == 3  # capped by default
    shortlisted = shortlist_candidates(banks, risk_level=3, limit=8, per_sector_cap=None)
    assert [c.snapshot.ticker for c in shortlisted] == [f"B{i}.NS" for i in range(8)]


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    OrmBase.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        yield db


@pytest.fixture
def fake_market(monkeypatch):
    """Prices trending from -25% to +28% a year as the ticker number grows; records every Yahoo call."""
    calls = {"price_batches": [], "profiles": []}

    def closes(ticker: str) -> pd.Series:
        slope = (int(ticker[1:].split(".")[0]) - 100) / 400
        return pd.Series(100 * np.exp(slope * np.linspace(0, 1, 250)))

    def fake_prices(tickers, period):
        calls["price_batches"].append(list(tickers))
        return {
            t: pd.DataFrame({"High": closes(t) * 1.01, "Low": closes(t) * 0.99, "Close": closes(t)})
            for t in tickers
            if not t.startswith("DEAD")
        }

    def fake_profile(ticker):
        calls["profiles"].append(ticker)
        return {"sector": "Yahoo sector", "longName": f"{ticker} Ltd"}

    monkeypatch.setattr(stock_snapshot_builder, "fetch_daily_bars", fake_prices)
    monkeypatch.setattr(stock_snapshot_builder, "fetch_company_profile", fake_profile)
    monkeypatch.setattr(stock_snapshot_builder, "fetch_recent_headlines", lambda *args: [])
    return calls


def universe(count: int) -> dict[str, UniverseStock]:
    return {f"S{i}.NS": UniverseStock(ticker=f"S{i}.NS", company_name=f"Stock {i}", sector=f"Sector {i % 10}") for i in range(count)}


def test_big_universe_fetches_fundamentals_for_the_prescreened_few_only(session, fake_market):
    known = universe(200)
    tickers = list(known) + ["DEAD.NS"]
    result = stock_snapshot_builder.build_stock_snapshots(
        session, tickers, AppSettings(), known=known, risk_level=5, prescreen_limit=60
    )
    assert result.screened_count == 201
    assert len(result.snapshots) == 60
    assert len(fake_market["profiles"]) == 60  # not 200
    assert fake_market["price_batches"] == [tickers]  # prices downloaded once, not again for the 60
    assert result.skipped == {"DEAD.NS": stock_snapshot_builder.NO_PRICE_HISTORY_REASON}
    assert "S199.NS" in {s.ticker for s in result.snapshots}  # strongest momentum survives the screen

    # A second run inside the cache window needs no downloads at all.
    stock_snapshot_builder.build_stock_snapshots(
        session, list(known), AppSettings(), known=known, risk_level=5, prescreen_limit=60
    )
    assert len(fake_market["price_batches"]) == 1 and len(fake_market["profiles"]) == 60


def test_small_universe_is_not_prescreened(session, fake_market):
    known = universe(24)
    result = stock_snapshot_builder.build_stock_snapshots(
        session, list(known), AppSettings(), known=known, risk_level=3, prescreen_limit=60
    )
    assert len(result.snapshots) == 24 and len(fake_market["profiles"]) == 24
    assert result.snapshots[0].company_name == "S0.NS Ltd"
