"""Assemble a full `StockSnapshot` (indicators + fundamentals + news) per ticker.

Fresh snapshots come from the SQLite cache; everything else is fetched once
(prices batched, fundamentals/news in parallel) and written back to the cache.
Big universes are pre-screened on prices first, so only the best few need the
slow per-stock fundamentals and news calls.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pandas as pd
from sqlalchemy.orm import Session

from app.analysis.candidate_scoring import prescreen_tickers
from app.analysis.fundamentals_extractor import company_display_name, extract_fundamental_metrics
from app.analysis.technical_indicators import compute_technical_indicators
from app.core.app_settings import AppSettings
from app.data_sources.default_stock_universe import DEFAULT_UNIVERSE_BY_TICKER
from app.data_sources.news_headlines_client import fetch_recent_headlines
from app.data_sources.yfinance_market_data_client import fetch_company_profile, fetch_daily_bars
from app.db.repositories.market_data_cache_repository import load_fresh_cached_snapshots, save_snapshots_to_cache
from app.schemas.market_data_schemas import StockSnapshot, TechnicalIndicators, UniverseStock

logger = logging.getLogger(__name__)

# Price-only indicators for pre-screened universes share the snapshot cache under this key prefix.
PRICE_CACHE_PREFIX = "PX:"

NO_PRICE_HISTORY_REASON = "No price history found — check the symbol and exchange suffix (e.g. .NS / .BO)."


@dataclass
class SnapshotBuildResult:
    snapshots: list[StockSnapshot]
    skipped: dict[str, str] = field(default_factory=dict)
    screened_count: int = 0  # how many tickers were looked at (more than `snapshots` after a pre-screen)


def build_stock_snapshots(
    session: Session,
    tickers: list[str],
    settings: AppSettings,
    *,
    known: dict[str, UniverseStock] | None = None,
    risk_level: int | None = None,
    prescreen_limit: int | None = None,
) -> SnapshotBuildResult:
    """Snapshots for `tickers`.

    With `risk_level` and `prescreen_limit` set and more tickers than the limit
    (e.g. NIFTY 500), every ticker is first ranked on prices alone and only the
    best `prescreen_limit` get the slow fundamentals + news fetch.
    `known` supplies names and sectors (e.g. from an index list) when Yahoo has none.
    """
    known = known or {}
    screened_count = len(tickers)
    skipped: dict[str, str] = {}
    technicals: dict[str, TechnicalIndicators] = {}
    if risk_level is not None and prescreen_limit is not None and len(tickers) > prescreen_limit:
        technicals, skipped = _technicals_for_all(session, tickers, settings)
        sectors = {t: stock.sector for t in technicals if (stock := _known_stock(t, known))}
        tickers = prescreen_tickers(technicals, sectors, risk_level, prescreen_limit)
        logger.info("Pre-screened %d stocks on prices -> %d", screened_count, len(tickers))

    cached = load_fresh_cached_snapshots(
        session, tickers, max_age=timedelta(minutes=settings.market_data_cache_ttl_minutes)
    )
    to_fetch = [t for t in tickers if t not in cached]
    logger.info("Snapshots: %d from cache, %d to fetch", len(cached), len(to_fetch))

    fetched: list[StockSnapshot] = []
    if to_fetch:
        need_prices = [t for t in to_fetch if t not in technicals]
        bars_by_ticker = fetch_daily_bars(need_prices, settings.price_history_period) if need_prices else {}
        skipped.update({t: NO_PRICE_HISTORY_REASON for t in need_prices if t not in bars_by_ticker})
        technicals.update({t: _indicators(bars) for t, bars in bars_by_ticker.items()})
        ready = [t for t in to_fetch if t in technicals]

        with ThreadPoolExecutor(max_workers=settings.market_data_fetch_workers) as pool:
            fetched = list(
                pool.map(lambda t: _build_single_snapshot(t, technicals[t], _known_stock(t, known), settings), ready)
            )
        save_snapshots_to_cache(session, {s.ticker: s for s in fetched}, fetched_at=datetime.now(timezone.utc))

    by_ticker = {**cached, **{s.ticker: s for s in fetched}}
    ordered = [by_ticker[t] for t in tickers if t in by_ticker]
    return SnapshotBuildResult(snapshots=ordered, skipped=skipped, screened_count=screened_count)


def _technicals_for_all(
    session: Session, tickers: list[str], settings: AppSettings
) -> tuple[dict[str, TechnicalIndicators], dict[str, str]]:
    """Price indicators for every ticker: from full snapshots or the price-only cache when fresh."""
    max_age = timedelta(minutes=settings.market_data_cache_ttl_minutes)
    technicals = {t: s.technicals for t, s in load_fresh_cached_snapshots(session, tickers, max_age=max_age).items()}
    price_keys = {PRICE_CACHE_PREFIX + t: t for t in tickers if t not in technicals}
    for key, cached in load_fresh_cached_snapshots(
        session, list(price_keys), max_age=max_age, model=TechnicalIndicators
    ).items():
        technicals[price_keys[key]] = cached

    missing = [t for t in tickers if t not in technicals]
    skipped: dict[str, str] = {}
    if missing:
        bars_by_ticker = fetch_daily_bars(missing, settings.price_history_period)
        skipped = {t: NO_PRICE_HISTORY_REASON for t in missing if t not in bars_by_ticker}
        fresh = {t: _indicators(bars) for t, bars in bars_by_ticker.items()}
        technicals.update(fresh)
        save_snapshots_to_cache(
            session, {PRICE_CACHE_PREFIX + t: v for t, v in fresh.items()}, fetched_at=datetime.now(timezone.utc)
        )
    logger.info("Price screen: %d tickers, %d downloaded, %d without prices", len(tickers), len(missing), len(skipped))
    return technicals, skipped


def _indicators(bars: pd.DataFrame) -> TechnicalIndicators:
    return compute_technical_indicators(bars["Close"], highs=bars["High"], lows=bars["Low"])


def _known_stock(ticker: str, known: dict[str, UniverseStock]) -> UniverseStock | None:
    return known.get(ticker) or DEFAULT_UNIVERSE_BY_TICKER.get(ticker)


def _build_single_snapshot(
    ticker: str, technicals: TechnicalIndicators, known: UniverseStock | None, settings: AppSettings
) -> StockSnapshot:
    profile = fetch_company_profile(ticker)
    company_name = company_display_name(profile, known.company_name if known else ticker)
    return StockSnapshot(
        ticker=ticker,
        company_name=company_name,
        sector=profile.get("sector") or (known.sector if known else None),
        currency=profile.get("currency"),
        technicals=technicals,
        fundamentals=extract_fundamental_metrics(profile),
        headlines=fetch_recent_headlines(
            ticker, company_name, settings.news_headlines_per_stock, settings.finnhub_api_key
        ),
        fetched_at=datetime.now(timezone.utc),
    )
